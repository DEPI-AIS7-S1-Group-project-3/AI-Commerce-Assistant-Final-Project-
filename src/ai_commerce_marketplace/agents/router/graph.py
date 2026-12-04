"""The assistant graph: one chat message in, one reply out.

    prepare -> confirm -> (reply ready?) -> plan -> dispatch -> task (one or more) -> aggregate
            -> guard -> persist

``plan`` splits a compound message into tasks (``planner.py``). ``dispatch`` starts every task
whose dependencies are done, all at once; each ``task`` answers with one agent and hands control
back to ``dispatch``, which starts the next ones or moves on to ``aggregate``. A message for one
agent is a plan of one task, so it takes the same path. Details in ``execution.py``.

LangGraph is used for the control flow only. Every LLM call goes through our own ``llm``
client, so provider switching and fallback keep working. Identity is built here from the
authenticated user and passed to the agents as a ``ToolContext``; the model never sees it.

``handle_chat`` is the only function the API calls.
"""

import operator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, StateGraph
from langgraph.types import Send
from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_commerce_marketplace.agents.catalog import AGENTS
from ai_commerce_marketplace.agents.order_actions import tools as oa_tools
from ai_commerce_marketplace.agents.router import cards, guards, planner, planner_llm, store
from ai_commerce_marketplace.agents.router.classify import classify
from ai_commerce_marketplace.agents.router.confirm import is_yes
from ai_commerce_marketplace.agents.router.execution import (
    CARD_TOOLS,
    TaskResult,
    TaskRunner,
    compose,
    merge_traces,
)
from ai_commerce_marketplace.agents.router.rules import Agent, Role, route
from ai_commerce_marketplace.agents.seller import tools as seller_tools
from ai_commerce_marketplace.agents.shopping import tools as shopping_tools
from ai_commerce_marketplace.agents.support import tools as support_tools
from ai_commerce_marketplace.core.config import settings
from ai_commerce_marketplace.core.exceptions import AppError
from ai_commerce_marketplace.database.models.conversation import Conversation
from ai_commerce_marketplace.database.models.seller import Seller
from ai_commerce_marketplace.database.models.user import User
from ai_commerce_marketplace.llm import LLMClient, Message
from ai_commerce_marketplace.services.rerank import LLMReranker

REJECTED = "Message must be 1 to 2000 characters"


class EmptyMessageError(AppError):
    status_code = 422
    code = "invalid_message"
    message = REJECTED


@dataclass(frozen=True)
class ChatResult:
    conversation_id: str
    reply: str
    agent: str
    products: list[dict[str, Any]] = field(default_factory=list)
    needs_confirmation: dict[str, str] | None = None
    trace: dict[str, Any] = field(default_factory=dict)


class State(TypedDict, total=False):
    message: str
    conv: Conversation
    history: list[Message]
    role: Role
    agent: Agent
    reply: str | None
    products: list[dict[str, Any]]
    needs_confirmation: dict[str, str] | None
    trace: dict[str, Any]
    tool_results: list[tuple[str, dict[str, Any]]]
    action_done: bool
    tasks: list[planner.Task]
    # Finished tasks by id. Tasks that run together each add their own entry.
    done: Annotated[dict[str, TaskResult], operator.or_]
    reports: list[guards.GuardReport]


class TaskInput(TypedDict):
    """What one ``task`` node is given. It runs in a branch, so it does not see the State."""

    task: planner.Task
    message: str
    history: list[Message]
    before: list[TaskResult]
    compound: bool


def role_of(user: User | None) -> Role:
    if user is None:
        return "visitor"
    return "seller" if user.role == "seller" else "customer"


def _context(session: Session, user: User | None, agent: Agent, llm: LLMClient) -> Any:
    """Build the agent's ToolContext from the authenticated user. Never from the model."""
    if agent == "seller":
        seller_id = (
            session.scalar(select(Seller.id).where(Seller.user_id == user.id)) if user else None
        )
        return seller_tools.ToolContext(session=session, seller_id=seller_id or -1)
    customer_id = user.id if user is not None else None
    if agent == "order_actions":
        return oa_tools.ToolContext(session=session, customer_id=customer_id or -1)
    if agent == "support":
        reranker = LLMReranker(llm) if settings.rag_rerank else None
        return support_tools.ToolContext(
            session=session, customer_id=customer_id, reranker=reranker
        )
    return shopping_tools.ToolContext(session=session, customer_id=customer_id)


def build_graph(
    session: Session,
    llm: LLMClient,
    user: User | None,
    now: datetime,
    planner_mode: str = "hybrid",
):
    tool_names = {n for spec in AGENTS.values() for n in spec.registry}

    def prepare(state: State) -> State:
        conv = state["conv"]
        return {"history": store.history(session, conv), "trace": state.get("trace", {})}

    def confirm(state: State) -> State:
        conv = state["conv"]
        pending = store.live_pending(conv, now)
        if pending is None:
            # A bare "yes" after an order action whose confirmation expired (or never existed):
            # never run anything, and do not let the model guess what the user agreed to.
            if conv.last_agent == "order_actions" and is_yes(state["message"]):
                return {"reply": guards.NO_PENDING_REPLY, "agent": "order_actions"}
            return {}
        store.clear_pending(conv)  # one try: a yes runs it, anything else drops it
        if not is_yes(state["message"]):
            return {}
        # Only a customer can have a pending action, and only in their own conversation.
        ctx = oa_tools.ToolContext(session=session, customer_id=conv.user_id or -1)
        result = oa_tools.execute_confirmed(ctx, pending)
        reply = str(result.get("message_ar") or guards.LEAK_REPLACEMENT)
        trace = {
            **state["trace"],
            "confirmation": {
                "tool": pending.get("tool"),
                "ok": result.get("ok"),
                "done": result.get("done", False),
            },
        }
        return {
            "reply": reply,
            "agent": "order_actions",
            "action_done": bool(result.get("done")),
            "tool_results": [("execute_confirmed", result)],
            "trace": trace,
        }

    def after_confirm(state: State) -> str:
        return "guard" if state.get("reply") else "plan"

    def plan(state: State) -> State:
        message, role = state["message"], state["role"]
        trace = dict(state["trace"])
        conv = state["conv"]
        last: Agent | None = conv.last_agent  # type: ignore[assignment]
        decision = route(message, role, last)

        planned = planner_llm.make_plan(
            llm, message, role, last, planner_mode, decision.agent if decision else None
        )
        if planned.plan is not None:
            tasks = planned.plan.tasks
            trace["route"] = {"agent": tasks[0].agent, "by": planned.by}
            if planned.provider:
                trace["route"]["provider"] = planned.provider
            trace["plan"] = planned.plan.as_trace()
            return {"tasks": list(tasks), "agent": tasks[-1].agent, "trace": trace}

        # 3. One agent, as before. The model was already asked, so a plan that failed its checks
        #    (or a model that is down) is not followed by a second call for the same question:
        #    the default agent answers.
        asked = planned.asked
        if decision is not None:
            trace["route"] = {
                "agent": decision.agent,
                "by": decision.reason,
                "detail": decision.detail,
            }
            chosen: Agent = decision.agent
        elif asked:
            chosen = "shopping" if role != "seller" else "seller"
            trace["route"] = {"agent": chosen, "by": "default"}
        else:
            agent, resp2 = classify(llm, message, role, last)
            chosen = agent or ("shopping" if role != "seller" else "seller")
            trace["route"] = {
                "agent": chosen,
                "by": "llm" if agent else "default",
                "provider": resp2.provider,
            }
        return {"tasks": [planner.Task("t1", chosen, message)], "agent": chosen, "trace": trace}

    runner_ = TaskRunner(
        llm=llm,
        now=now,
        tool_names=tool_names,
        make_context=lambda a: _context(session, user, a, llm),
    )

    def dispatch(state: State) -> State:
        return {}

    def fan_out(state: State) -> list[Send] | str:
        """Start every task that has not run and whose dependencies are done."""
        done = state.get("done", {})
        tasks = state["tasks"]
        ready = [t for t in tasks if t.id not in done and all(d in done for d in t.after)]
        if not ready:
            return "aggregate"
        return [
            Send(
                "task",
                TaskInput(
                    task=t,
                    message=state["message"],
                    history=state["history"],
                    before=[done[d] for d in t.after],
                    compound=len(tasks) > 1,
                ),
            )
            for t in ready
        ]

    def task(state: TaskInput) -> State:
        result = runner_.run(
            state["task"],
            state["message"],
            state["history"],
            state["before"],
            state["compound"],
        )
        return {"done": {state["task"].id: result}}

    def aggregate(state: State) -> State:
        tasks = state["tasks"]
        results = [state["done"][t.id] for t in tasks]
        answered = [r for r in results if r.error is None]
        if not answered:
            raise results[0].error  # type: ignore[misc]  # all failed: the API answers 503
        pending = next((r for r in answered if r.pending), None)
        if pending is not None:
            store.set_pending(state["conv"], pending.pending or {}, now)
        trace = {**state["trace"], **merge_traces(results)}
        confirm_ = next((r.question for r in answered if r.question), None)
        update: State = {
            "reply": compose(results),
            "products": next((r.products for r in answered if r.products), []),
            "needs_confirmation": {"question": confirm_} if confirm_ else None,
            "tool_results": [x for r in answered for x in r.tool_results],
            "reports": [r.report for r in answered if r.report],
            "trace": trace,
        }
        if pending is not None:
            update["agent"] = "order_actions"
        return update

    def guard(state: State) -> State:
        parts = state.get("reports") or []
        if len(state.get("tasks", [])) > 1:
            # Every part was checked on its own; here the reports are only added up.
            reply = state["reply"] or ""
            report = guards.GuardReport(
                leaked=any(r.leaked for r in parts),
                false_action_claim=any(r.false_action_claim for r in parts),
                unsupported_numbers=sorted({n for r in parts for n in r.unsupported_numbers}),
                internal_terms=sorted({t for r in parts for t in r.internal_terms}),
                removed_citations=[c for r in parts for c in r.removed_citations],
            )
        else:
            reply, report = guards.check_reply(
                state["reply"] or "",
                state.get("tool_results", []),
                state["message"],
                tool_names,
                state.get("action_done", False),
                frozenset({now.day, now.month, now.year}),  # today's date is not an invented number
                check_citations=state.get("agent") == "support",
            )
        trace = {
            **state["trace"],
            "guard": {
                "leaked": report.leaked,
                "false_action_claim": report.false_action_claim,
                "unsupported_numbers": report.unsupported_numbers,
                "internal_terms": report.internal_terms,
                "removed_citations": report.removed_citations,
                "jailbreak_pattern": guards.looks_like_jailbreak(state["message"]),
            },
        }
        update: State = {"reply": reply, "trace": trace}
        # Cards = the products the final reply talks about, not just the last search result
        update["products"] = cards.pick_cards(
            reply, state.get("tool_results", []), CARD_TOOLS, state.get("products") or []
        )
        if report.changed and len(state.get("tasks", [])) <= 1:
            update["products"] = []
            update["needs_confirmation"] = None
            store.clear_pending(state["conv"])
        return update

    def persist(state: State) -> State:
        store.add_turn(
            session,
            state["conv"],
            state["message"],
            state["reply"] or "",
            state["agent"],
            # `shown` lets the next turn resolve "the second one" / "compare them" to real ids
            [{**state["trace"], "shown": store.shown_summary(state.get("products") or [])}],
        )
        return {}

    g = StateGraph(State)
    g.add_node("prepare", prepare)
    g.add_node("confirm", confirm)
    g.add_node("plan", plan)
    g.add_node("dispatch", dispatch)
    g.add_node("task", task, input_schema=TaskInput)
    g.add_node("aggregate", aggregate)
    g.add_node("guard", guard)
    g.add_node("persist", persist)
    g.set_entry_point("prepare")
    g.add_edge("prepare", "confirm")
    g.add_conditional_edges("confirm", after_confirm, {"guard": "guard", "plan": "plan"})
    g.add_edge("plan", "dispatch")
    g.add_conditional_edges("dispatch", fan_out, ["task", "aggregate"])
    g.add_edge("task", "dispatch")
    g.add_edge("aggregate", "guard")
    g.add_edge("guard", "persist")
    g.add_edge("persist", END)
    return g.compile()


def handle_chat(
    session: Session,
    llm: LLMClient,
    user: User | None,
    message: str,
    conversation_id: str | None = None,
    now: datetime | None = None,
    planner_mode: str | None = None,
) -> ChatResult:
    """Answer one chat message. LLM failures propagate; the API turns them into a 503."""
    text = guards.clean_message(message)
    if not text or len(text) > guards.MAX_MESSAGE_CHARS:
        raise EmptyMessageError()
    now = now or datetime.now(UTC)
    role = role_of(user)
    conv = store.open_conversation(session, conversation_id, user.id if user else None, role)
    graph = build_graph(session, llm, user, now, planner_mode or settings.planner_mode)
    out = graph.invoke({"message": text, "conv": conv, "role": role, "trace": {}})
    return ChatResult(
        conversation_id=str(conv.id),
        reply=out["reply"] or "",
        agent=out["agent"],
        products=out.get("products", []),
        needs_confirmation=out.get("needs_confirmation"),
        trace=out["trace"],
    )


__all__ = ["ChatResult", "EmptyMessageError", "build_graph", "handle_chat", "role_of"]

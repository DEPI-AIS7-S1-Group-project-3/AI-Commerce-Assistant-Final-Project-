"""Running the tasks of a plan and putting their answers together.

``TaskRunner.run`` answers one task with its agent. In a compound message the agent is asked
only its own part. Seeing the whole message made each agent mention the other parts ("that is
for the shopping assistant") in its answer. A part that points back at an earlier one waits for
it and gets its answer as context, so it does not need the rest.

The graph calls it once per task, several at the same time when the tasks do not depend on each
other (LangGraph runs the branches of one step in parallel threads). ``aggregate`` then builds the
single reply.

Two things make parallel runs safe:

- One lock guards every tool call. The agents share one database session, which is not meant
  for two threads at once; the slow part of a task is the LLM call, which is not locked.
- A task never writes the conversation. A confirmation to store comes back in the task's result
  and ``aggregate`` stores it, in one place, after every task has finished.

The aggregator joins the guarded answers in plan order and puts a confirmation question last.
It makes no LLM call: another call would cost quota and could change a number, a source or the
confirmation question that the earlier checks verified.
"""

import re
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from ai_commerce_marketplace.agents import runner
from ai_commerce_marketplace.agents.catalog import AGENTS
from ai_commerce_marketplace.agents.router import guards, store
from ai_commerce_marketplace.agents.router.planner import Task
from ai_commerce_marketplace.agents.router.rules import Agent
from ai_commerce_marketplace.agents.runner import AgentSpec
from ai_commerce_marketplace.llm import LLMError, Message
from ai_commerce_marketplace.services.seller_analytics import cairo_today

CARD_TOOLS = {"search_products", "products_compare", "product_get"}
# What an agent is about, to say which part of a message could not be answered.
TOPIC = {
    "shopping": "المنتجات",
    "support": "السياسات أو الطلبات",
    "order_actions": "تعديل الطلب",
    "seller": "المتجر",
}
PART_FAILED = "مقدرتش أجاوب على الجزء الخاص بـ{topic} دلوقتي. جرّب تسأل عنه تاني بعد شوية."


@dataclass
class TaskResult:
    task: Task
    reply: str = ""
    error: LLMError | None = None  # the LLM failed: there is no answer
    products: list[dict[str, Any]] = field(default_factory=list)
    question: str | None = None  # the fixed confirmation question
    pending: dict[str, Any] | None = None  # the action to store until the customer says yes
    tool_results: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    trace: dict[str, Any] = field(default_factory=dict)
    report: guards.GuardReport | None = None


@dataclass
class TaskRunner:
    llm: Any
    now: datetime
    tool_names: set[str]
    make_context: Callable[[Agent], Any]
    lock: threading.Lock = field(default_factory=threading.Lock)

    def _spec(self, agent: Agent) -> AgentSpec:
        spec = AGENTS[agent]

        def call_tool(ctx: Any, name: str, args: dict[str, Any]) -> dict[str, Any]:
            with self.lock:
                return spec.call_tool(ctx, name, args)

        return replace(spec, call_tool=call_tool)

    def run(
        self,
        task: Task,
        message: str,
        history: Sequence[Message],
        before: Sequence[TaskResult],
        compound: bool,
    ) -> TaskResult:
        """Answer one task. ``before`` are the finished tasks it waited for."""
        context: list[Message] = []
        for earlier in before:
            if earlier.error is None:
                note = store.with_shown_note(earlier.reply, store.shown_summary(earlier.products))
                context += [Message("user", earlier.task.text), Message("assistant", note)]
        try:
            result = runner.run_agent(
                self.llm,
                self._spec(task.agent),
                self.make_context(task.agent),
                task.text if compound else message,
                [*history, *context],
                today=cairo_today(self.now),  # the user's day, not the server's
                max_rounds=AGENTS[task.agent].max_rounds,
            )
        except LLMError as e:
            return TaskResult(task, error=e, trace={"failed": e.code})

        out = TaskResult(task, reply=result.reply, tool_results=list(result.tool_results))
        for name, res in result.tool_results:
            if name in CARD_TOOLS and res.get("ok"):
                out.products = list(res.get("products") or res.get("items") or out.products)
            if res.get("needs_confirmation") and res.get("pending_action"):
                out.pending = res["pending_action"]
                out.question = str(res.get("confirm_question_ar") or "")
                out.reply = out.question or out.reply  # a fixed question, not the model's words
        out.trace = {
            "tools": [
                {"tool": t.tool, "args": t.arguments, "ok": t.ok, "error": t.error, "ms": t.ms}
                for t in result.trace
            ],
            "rounds": result.rounds,
            "finish": result.finish,
            "provider": result.provider,
            "model": result.model,
            "failed_providers": list(result.failed_providers),
            "tokens": {"in": result.usage.input_tokens, "out": result.usage.output_tokens},
        }
        if compound:
            # Each part is checked on its own, so one bad part does not replace the others.
            out.reply, out.report = guards.check_reply(
                out.reply,
                out.tool_results,
                message,
                self.tool_names,
                False,
                frozenset({self.now.day, self.now.month, self.now.year}),
                check_citations=task.agent == "support",
            )
            if out.report.changed:
                out.products, out.question, out.pending = [], None, None
        return out


# A greeting sentence at the start of a part: "أهلاً بك في دكان تك!" up to its first mark.
_GREETING = re.compile(r"^\s*(?:أهلا|اهلا|أهلاً|مرحبا|مرحباً|صباح|مساء|هلا)[^.!؟?\n]{0,60}[.!]\s*")


def without_greeting(text: str) -> str:
    """The text without its opening greeting; a text that is only a greeting is kept."""
    stripped = _GREETING.sub("", text, count=1)
    return stripped if stripped.strip() else text


def compose(results: Sequence[TaskResult]) -> str:
    """The answers in plan order; a confirmation question goes last, a failed part is said.

    Each part opens with its own greeting, so only the first part keeps one.
    """
    parts: list[str] = []
    for r in sorted(results, key=lambda r: r.question is not None):
        text = r.reply if r.error is None else PART_FAILED.format(topic=TOPIC[r.task.agent])
        parts.append(without_greeting(text) if parts else text)
    return "\n\n".join(p for p in parts if p)


def merge_traces(results: Sequence[TaskResult]) -> dict[str, Any]:
    """Totals in the same keys a single agent uses, and every task under ``tasks``."""
    answered = [r for r in results if r.error is None]
    last = answered[-1].trace
    tokens = {key: sum(r.trace["tokens"][key] for r in answered) for key in ("in", "out")}
    return {
        "tools": [{"task": r.task.id, **t} for r in answered for t in r.trace["tools"]],
        "rounds": sum(r.trace["rounds"] for r in answered),
        "finish": last["finish"],
        "provider": last["provider"],
        "model": last["model"],
        "failed_providers": sorted({p for r in answered for p in r.trace["failed_providers"]}),
        "tokens": tokens,
        "tasks": [
            {
                "id": r.task.id,
                "agent": r.task.agent,
                "after": list(r.task.after),
                **({"failed": r.trace["failed"]} if r.error else _task_summary(r)),
            }
            for r in results
        ],
    }


def _task_summary(r: TaskResult) -> dict[str, Any]:
    keys = ("finish", "rounds", "provider", "model")
    return {**{k: r.trace[k] for k in keys}, "tools": len(r.trace["tools"])}

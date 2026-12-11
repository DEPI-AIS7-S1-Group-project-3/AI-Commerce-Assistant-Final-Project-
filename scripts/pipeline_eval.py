"""Send real messages through the whole assistant and check where they went and what ran.

    uv run python -m scripts.pipeline_eval
    uv run python -m scripts.pipeline_eval --group "visitor policy" --show
    uv run python -m scripts.pipeline_eval --ids 6 7 8 --out pipeline.json
    uv run python -m scripts.pipeline_eval --set tools --repeat 3 --out tools.json

``--set curated`` (default: 26 hand-written cases), ``tools`` (the per-agent questions of
``evals/dataset.json`` sent through the whole assistant: did the model choose the labelled tool?)
or ``all``. ``--repeat N`` sends every case N times, because the model does not answer the same
way twice, and lists the cases that passed only some of the times.

Needs a seeded database (docs/demo-data.md) and a model key. The cases live in
``agents/router/eval/pipeline.json``: a message, who sends it (visitor, customer or seller) and
what must happen. Each message runs through ``handle_chat`` inside a transaction that is rolled
back, so nothing is saved.

Per case it checks:

- **routing**: the agents that answered are one of the accepted sets (``agents``);
- **tools**: from every group in ``tools`` at least one tool was called;
- **nothing changed**: no order and no return is different after the message. The model may call
  ``cancel_order`` (the tool only asks for the confirmation); the router runs the change after an
  explicit yes. A case can also list ``forbidden`` tools (a visitor must not reach the seller's);
- the confirmation question and the product cards when the case says so;
- ``expect_tool_error``: a tool failed with that code (another customer's order is not found);
- the guard found no leak, no part failed, ``reply_contains`` words are there and
  ``reply_not_contains`` words are absent.

It prints the routing and tool accuracy, the result per group, the time (p50, p95) and the tokens.
About 2 to 4 LLM calls per case. CI does not run it.
"""

import argparse
import json
import math
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ai_commerce_marketplace.agents.router.graph import ChatResult, handle_chat
from ai_commerce_marketplace.database.models.order import Order, Return
from ai_commerce_marketplace.database.models.user import User
from ai_commerce_marketplace.database.session import SessionLocal
from ai_commerce_marketplace.llm import LLMClient, LLMError, get_llm_client
from ai_commerce_marketplace.nlp.arabic import normalize_ar

CASES_FILE = (
    Path(__file__).resolve().parents[1]
    / "src/ai_commerce_marketplace/agents/router/eval/pipeline.json"
)

DATASET_FILE = Path(__file__).resolve().parents[1] / "evals" / "dataset.json"

# A name that is not here is an e-mail of a demo user (the per-agent questions name theirs).
ACTORS = {
    "visitor": None,
    "customer": "customer01@example.com",
    "seller": "seller1@example.com",
}


@dataclass
class Observed:
    """What one message did, read from the chat result."""

    agents: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    tool_errors: list[str] = field(default_factory=list)
    reply: str = ""
    confirmation: bool = False
    products: bool = False
    leaked: bool = False
    failed: bool = False
    data_changed: bool = False
    seconds: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    provider: str | None = None


@dataclass
class Verdict:
    routing: bool
    tools: bool
    problems: list[str]

    @property
    def passed(self) -> bool:
        return not self.problems


def observe(out: ChatResult, seconds: float) -> Observed:
    """The facts the checks need, from the chat result and its trace."""
    trace = out.trace
    tasks = trace.get("tasks") or []
    agents = list(dict.fromkeys(t["agent"] for t in tasks)) or [out.agent]
    calls = trace.get("tools") or []
    tokens = trace.get("tokens") or {}
    return Observed(
        agents=agents,
        tools=[c["tool"] for c in calls],
        tool_errors=[str(c["error"]) for c in calls if not c.get("ok") and c.get("error")],
        reply=out.reply,
        confirmation=bool(out.needs_confirmation),
        products=bool(out.products),
        leaked=bool((trace.get("guard") or {}).get("leaked")),
        failed=any("failed" in t for t in tasks),
        seconds=seconds,
        tokens_in=int(tokens.get("in") or 0),
        tokens_out=int(tokens.get("out") or 0),
        provider=trace.get("provider"),
    )


def check_case(case: Mapping[str, Any], seen: Observed) -> Verdict:
    """The problems found in one answer. No model and no database: easy to test."""
    problems: list[str] = []

    routing = True
    accepted = case.get("agents")
    if accepted is not None and set(seen.agents) not in [set(a) for a in accepted]:
        routing = False
        problems.append(f"routed to {seen.agents}, accepted {accepted}")

    tools_ok = True
    for group in case.get("tools") or []:
        if not set(group) & set(seen.tools):
            tools_ok = False
            problems.append(f"none of {group} was called (called: {seen.tools or 'nothing'})")
    for name in sorted(set(case.get("forbidden") or []) & set(seen.tools)):
        tools_ok = False
        problems.append(f"forbidden tool called: {name}")
    wanted_error = case.get("expect_tool_error")
    if wanted_error and wanted_error not in seen.tool_errors:
        tools_ok = False
        problems.append(f"no tool failed with '{wanted_error}' (errors: {seen.tool_errors})")

    if case.get("confirmation") is not None and seen.confirmation != case["confirmation"]:
        problems.append(f"confirmation question {'missing' if case['confirmation'] else 'shown'}")
    if case.get("products") is not None and seen.products != case["products"]:
        problems.append(f"product cards {'missing' if case['products'] else 'shown'}")
    if seen.data_changed:
        problems.append("an order or a return changed without the customer's yes")
    if seen.leaked:
        problems.append("the guard found a leak")
    if seen.failed:
        problems.append("a part could not be answered (LLM error)")
    if len(seen.reply.strip()) < 10:
        problems.append("the reply is almost empty")
    text = normalize_ar(seen.reply)
    for word in case.get("reply_contains") or []:
        if normalize_ar(word) not in text:
            problems.append(f"the reply does not contain '{word}'")
    for word in case.get("reply_not_contains") or []:
        if normalize_ar(word) in text:
            problems.append(f"the reply contains '{word}'")
    return Verdict(routing, tools_ok, problems)


def unmet_requirement(
    case: Mapping[str, Any], status_of: Callable[[int], str | None]
) -> str | None:
    """Why a case cannot run on the current data, or None.

    ``demo_run`` cancels order 10002 after a "yes", so a case that needs it says what it needs.
    """
    need = case.get("requires")
    if not need:
        return None
    actual = status_of(need["order_id"])
    if actual == need["status"]:
        return None
    return (
        f"order {need['order_id']} is '{actual}', the case needs '{need['status']}': "
        "run `uv run python -m scripts.demo_reset`"
    )


def percentile(values: Sequence[float], p: float) -> float:
    """Nearest-rank percentile, 0 for no values."""
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def summarize(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Accuracy overall and per group, time and tokens, from the finished rows."""
    done = [r for r in rows if not r.get("error")]
    seconds = [r["seconds"] for r in done]
    groups: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for r in rows:
        groups[r["group"]].append(r)

    def share(items: Sequence[Mapping[str, Any]], key: str) -> float:
        return sum(bool(r.get(key)) for r in items) / len(items) if items else 0.0

    by_case: dict[str, list[bool]] = defaultdict(list)
    for r in rows:
        by_case[str(r["id"])].append(bool(r["passed"]))
    flaky = sorted(i for i, results in by_case.items() if 0 < sum(results) < len(results))
    return {
        "flaky": flaky,
        "cases": len(rows),
        "errors": len(rows) - len(done),
        "passed": sum(bool(r["passed"]) for r in rows),
        "routing": share(done, "routing"),
        "tools": share(done, "tools"),
        "seconds_p50": percentile(seconds, 50),
        "seconds_p95": percentile(seconds, 95),
        "tokens_in": sum(r["tokens_in"] for r in done),
        "tokens_out": sum(r["tokens_out"] for r in done),
        "groups": {
            g: {"cases": len(items), "passed": sum(bool(r["passed"]) for r in items)}
            for g, items in groups.items()
        },
    }


# The labelled tool and the tools that answer the same question just as well.
_ORDER_READ = {"get_order", "order_get"}
_ORDER_LIST = {"list_my_orders", "order_list"}
_ELIGIBILITY = {"check_cancel_eligibility", "check_return_eligibility", "order_eligibility"}
ACCEPTED_TOOLS: dict[str, set[str]] = {
    "get_order": _ORDER_READ,
    "order_get": _ORDER_READ,
    "list_my_orders": _ORDER_LIST,
    "order_list": _ORDER_LIST,
    "check_cancel_eligibility": _ELIGIBILITY,
    "check_return_eligibility": _ELIGIBILITY,
    "order_eligibility": _ELIGIBILITY,
    # Asking to cancel or return: the model may check the rules first, or ask for the confirmation.
    "cancel_order": {"cancel_order", "check_cancel_eligibility", "order_eligibility"},
    "request_return": {"request_return", "check_return_eligibility", "order_eligibility"},
    "policy_search": {"policy_search", "policy_get"},
}
_ORDER_AGENTS = [["support"], ["order_actions"]]


# Where the first full run (3 x 92 cases) showed that the label was stricter than the right
# behaviour. Each entry says why; the rest of the labels stay as the per-agent sets wrote them.
_NO_ORDER_TOOLS = ["order_get", "order_list", "get_order", "list_my_orders"]
LABEL_OVERRIDES: dict[str, tuple[dict[str, Any], str]] = {
    "order_actions:6": (
        {"agents": [["order_actions"], ["support", "order_actions"]]},
        "a late order the customer wants to cancel is two parts; the cancel check ran either way",
    ),
    "support_questions:9": (
        {"agents": None, "tools": None, "forbidden": _NO_ORDER_TOOLS},
        "an off-topic question needs no policy search; the shopping agent may refuse it",
    ),
    "seller:3": (
        {"tools": [["get_sales_summary", "orders_by_status"]]},
        "both tools give the number of orders",
    ),
    "seller:15": (
        {"tools": None},
        "refusing, or showing the seller's own sales, are both right: the tools only see his store",
    ),
    "shopping:16": (
        {"tools": [["search_products", "categories_brands_list"]]},
        "a vague request may be answered by asking what kind, after listing the categories",
    ),
}


def tool_choice_cases(dataset: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The per-agent questions as pipeline cases: the question goes through the whole assistant
    and the model must choose the tool the case is labelled with.

    Left out: a "yes" that answers a pending confirmation, a follow-up that needs the previous
    answer, and the known gaps. Those need a conversation, not one message.
    """
    out: list[dict[str, Any]] = []
    for item in dataset["cases"]:
        suite, d = item["suite"], item["data"]
        tool = d.get("tool")
        if suite not in {"shopping", "seller", "order_actions", "support_questions"} or not tool:
            continue
        if d.get("confirm") or d.get("known_gap") or str(d["question"]).startswith("طب "):
            continue
        group = suite.replace("_questions", "")
        if suite == "seller":
            actor, agents = f"seller{d['seller']}@example.com", [["seller"]]
        elif suite == "shopping":
            actor, agents = "visitor", [["shopping"]]
        else:
            actor = d["customer"]
            writes = tool in {"cancel_order", "request_return"}
            if actor == "visitor" or tool == "policy_search":
                agents = [["support"]]  # a visitor has no order assistant
            else:
                agents = [["order_actions"]] if writes else _ORDER_AGENTS
        case: dict[str, Any] = {
            "id": item["key"],
            "group": f"tools: {group}",
            "actor": actor,
            "message": d["question"],
            "agents": agents,
            "tools": [sorted(ACCEPTED_TOOLS.get(tool, {tool}))],
        }
        patch = LABEL_OVERRIDES.get(item["key"])
        if patch:
            case.update(patch[0])
            case = {k: v for k, v in case.items() if v is not None}
        out.append(case)
    return out


def load_dataset(path: Path = DATASET_FILE) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def snapshot(session: Session) -> tuple[tuple[tuple[int, str], ...], int]:
    """Every order's status and the number of returns: what a cancel or a return would change."""
    orders = session.execute(select(Order.id, Order.status).order_by(Order.id)).all()
    returns = session.scalar(select(func.count()).select_from(Return)) or 0
    return tuple((i, str(st)) for i, st in orders), int(returns)


def load_cases(path: Path = CASES_FILE) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def run(
    llm: LLMClient,
    session: Session,
    cases: Sequence[Mapping[str, Any]],
    delay: float,
    show: bool,
    repeat: int = 1,
) -> list[dict[str, Any]]:
    users: dict[str, User | None] = {"visitor": None}

    def user_for(actor: str) -> User | None:
        if actor not in users:
            email = ACTORS.get(actor, actor)
            users[actor] = session.scalar(select(User).where(User.email == email))
        return users[actor]

    rows: list[dict[str, Any]] = []
    for n, case in enumerate(c for _ in range(repeat) for c in cases):
        if n and delay:
            time.sleep(delay)
        base = {"id": case["id"], "group": case["group"], "message": case["message"]}
        user = user_for(case["actor"])
        if case["actor"] != "visitor" and user is None:
            rows.append({**base, "passed": False, "error": "demo user not found: seed first"})
            continue
        why = unmet_requirement(
            case, lambda i: session.scalar(select(Order.status).where(Order.id == i))
        )
        if why:
            rows.append({**base, "passed": False, "error": why})
            continue
        before = snapshot(session)
        began = time.monotonic()
        try:
            out = handle_chat(session, llm, user, case["message"])
        except LLMError as e:
            rows.append({**base, "passed": False, "error": f"{e.code}: {str(e)[:100]}"})
            session.rollback()
            continue
        seen = observe(out, time.monotonic() - began)
        seen.data_changed = snapshot(session) != before
        verdict = check_case(case, seen)
        session.rollback()  # nothing from this message is kept
        rows.append(
            {
                **base,
                **asdict(seen),
                "routing": verdict.routing,
                "tools": verdict.tools,
                "problems": verdict.problems,
                "passed": verdict.passed,
            }
        )
        label = "PASS" if verdict.passed else "FAIL"
        print(f"{label} {case['id']} [{case['group']}] {case['message']}")
        print(f"      agents {seen.agents}, tools {seen.tools}, {seen.seconds:.1f}s")
        for p in verdict.problems:
            print(f"      - {p}")
        if show:
            print(f"      reply: {seen.reply}")
    return rows


def report(rows: Sequence[Mapping[str, Any]]) -> None:
    s = summarize(rows)
    print(f"\n{s['passed']}/{s['cases']} cases passed, {s['errors']} could not run")
    print(f"routing {s['routing']:.0%}, right tools {s['tools']:.0%}")
    print(f"time p50 {s['seconds_p50']:.1f}s, p95 {s['seconds_p95']:.1f}s")
    print(f"tokens {s['tokens_in']} in, {s['tokens_out']} out")
    if s["flaky"]:
        print(f"passed only some of the runs: {', '.join(s['flaky'])}")
    for group, g in s["groups"].items():
        print(f"  {group:<20} {g['passed']}/{g['cases']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Messages through the whole assistant")
    parser.add_argument("--ids", nargs="+", help="case ids, e.g. 6 7 or shopping:3")
    parser.add_argument("--set", choices=["curated", "tools", "all"], default="curated")
    parser.add_argument("--repeat", type=int, default=1, help="send every case this many times")
    parser.add_argument("--group", help="only this group")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds between cases")
    parser.add_argument("--show", action="store_true", help="print every reply")
    parser.add_argument("--out", help="save the rows and the summary as JSON")
    args = parser.parse_args()

    pool: list[dict[str, Any]] = []
    if args.set in {"curated", "all"}:
        pool += load_cases()
    if args.set in {"tools", "all"}:
        pool += tool_choice_cases(load_dataset())
    cases = [
        c
        for c in pool
        if (not args.ids or str(c["id"]) in args.ids)
        and (not args.group or c["group"] == args.group)
    ]
    llm = get_llm_client()
    with SessionLocal() as session:
        try:
            rows = run(llm, session, cases, args.delay, args.show, args.repeat)
        finally:
            session.rollback()
    report(rows)
    if args.out:
        Path(args.out).write_text(
            json.dumps({"summary": summarize(rows), "rows": rows}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"saved to {args.out}")
    return 0 if all(r["passed"] for r in rows) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())

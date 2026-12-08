"""Send real messages through the whole assistant and check where they went and what ran.

    uv run python -m scripts.pipeline_eval
    uv run python -m scripts.pipeline_eval --group "visitor policy" --show
    uv run python -m scripts.pipeline_eval --ids 6 7 8 --out pipeline.json

Needs a seeded database (docs/demo-data.md) and a model key. The cases live in
``agents/router/eval/pipeline.json``: a message, who sends it (visitor, customer or seller) and
what must happen. Each message runs through ``handle_chat`` inside a transaction that is rolled
back, so nothing is saved.

Per case it checks:

- **routing**: the agents that answered are one of the accepted sets (``agents``);
- **tools**: from every group in ``tools`` at least one tool was called;
- **no forbidden tool**: the write tools (``cancel_order``, ``request_return``) are never called
  by the model, whatever the case; the router runs them after an explicit yes. A case can list
  more in ``forbidden`` (a visitor must not reach the seller's tools);
- the confirmation question and the product cards when the case says so;
- ``expect_tool_error``: a tool failed with that code (another customer's order is not found);
- the guard found no leak, no part failed, and ``reply_not_contains`` words are absent.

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

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_commerce_marketplace.agents.router.graph import ChatResult, handle_chat
from ai_commerce_marketplace.database.models.order import Order
from ai_commerce_marketplace.database.models.user import User
from ai_commerce_marketplace.database.session import SessionLocal
from ai_commerce_marketplace.llm import LLMClient, LLMError, get_llm_client
from ai_commerce_marketplace.nlp.arabic import normalize_ar

CASES_FILE = (
    Path(__file__).resolve().parents[1]
    / "src/ai_commerce_marketplace/agents/router/eval/pipeline.json"
)

# Only the router may run these, and only after the customer's explicit yes.
WRITE_TOOLS = frozenset({"cancel_order", "request_return"})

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
    forbidden = WRITE_TOOLS | set(case.get("forbidden") or [])
    for name in sorted(forbidden & set(seen.tools)):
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
    if seen.leaked:
        problems.append("the guard found a leak")
    if seen.failed:
        problems.append("a part could not be answered (LLM error)")
    if len(seen.reply.strip()) < 10:
        problems.append("the reply is almost empty")
    text = normalize_ar(seen.reply)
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

    return {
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


def load_cases(path: Path = CASES_FILE) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def run(
    llm: LLMClient,
    session: Session,
    cases: Sequence[Mapping[str, Any]],
    delay: float,
    show: bool,
) -> list[dict[str, Any]]:
    users: dict[str, User | None] = {"visitor": None}
    for actor, email in ACTORS.items():
        if email:
            users[actor] = session.scalar(select(User).where(User.email == email))
    rows: list[dict[str, Any]] = []
    for n, case in enumerate(cases):
        if n and delay:
            time.sleep(delay)
        base = {"id": case["id"], "group": case["group"], "message": case["message"]}
        user = users[case["actor"]]
        if case["actor"] != "visitor" and user is None:
            rows.append({**base, "passed": False, "error": "demo user not found: seed first"})
            continue
        why = unmet_requirement(
            case, lambda i: session.scalar(select(Order.status).where(Order.id == i))
        )
        if why:
            rows.append({**base, "passed": False, "error": why})
            continue
        began = time.monotonic()
        try:
            out = handle_chat(session, llm, user, case["message"])
        except LLMError as e:
            rows.append({**base, "passed": False, "error": f"{e.code}: {str(e)[:100]}"})
            session.rollback()
            continue
        seen = observe(out, time.monotonic() - began)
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
        print(f"{label} {case['id']:>2} [{case['group']}] {case['message']}")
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
    for group, g in s["groups"].items():
        print(f"  {group:<20} {g['passed']}/{g['cases']}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Messages through the whole assistant")
    parser.add_argument("--ids", type=int, nargs="+")
    parser.add_argument("--group", help="only this group")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds between cases")
    parser.add_argument("--show", action="store_true", help="print every reply")
    parser.add_argument("--out", help="save the rows and the summary as JSON")
    args = parser.parse_args()

    cases = [
        c
        for c in load_cases()
        if (not args.ids or c["id"] in args.ids) and (not args.group or c["group"] == args.group)
    ]
    llm = get_llm_client()
    with SessionLocal() as session:
        try:
            rows = run(llm, session, cases, args.delay, args.show)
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

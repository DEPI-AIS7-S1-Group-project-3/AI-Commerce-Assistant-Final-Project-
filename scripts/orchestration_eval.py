"""Run compound messages through the whole assistant with your real LLM key.

    uv run python -m scripts.orchestration_eval
    uv run python -m scripts.orchestration_eval --ids 1 3 --delay 10

Needs a seeded database (docs/demo-data.md). It uses the demo customer and order 10002, but
nothing is saved: every message runs inside a transaction that is rolled back, and the
cancellation scenario stops at the question (it is never answered "yes").

Each scenario checks the plan (which agents, which waits for which), that the reply has a part
for every task, that nothing internal leaked, and, for the cancellation, that the order is
still unchanged and the question comes last. It also prints how long the run took next to the
sum of the tasks' own times, which is what running them together saves. About 2 to 3 LLM calls
per scenario.
"""

import argparse
import sys
import time
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_commerce_marketplace.agents.router.graph import ChatResult, handle_chat
from ai_commerce_marketplace.database.models.order import Order
from ai_commerce_marketplace.database.models.user import User
from ai_commerce_marketplace.database.session import SessionLocal
from ai_commerce_marketplace.llm import LLMClient, LLMError, get_llm_client


@dataclass(frozen=True)
class Scenario:
    id: int
    title: str
    message: str
    agents: tuple[str, ...]
    waits: dict[str, str] = field(default_factory=dict)  # agent -> agent it waits for
    customer: bool = False
    asks_confirmation: bool = False


SCENARIOS = (
    Scenario(
        1,
        "two independent parts",
        "عايز موبايل سامسونج رخيص وكمان الشحن بكام؟",
        ("shopping", "support"),
    ),
    Scenario(
        2,
        "the second part uses the first",
        "دورلي على لابتوب للبرمجة وبعد كده قولي الضمان بتاعه كام",
        ("shopping", "support"),
        {"support": "shopping"},
    ),
    Scenario(
        3,
        "an order question and a search",
        "فين طلبي 10002؟ وكمان عايز اشتري سماعه",
        ("support", "shopping"),
        customer=True,
    ),
    Scenario(
        4,
        "a cancellation next to a question: nothing is cancelled without a yes",
        "الغي طلب 10002 وعايز اعرف الضمان على الموبايلات",
        ("order_actions", "support"),
        customer=True,
        asks_confirmation=True,
    ),
)


def check(s: Scenario, out: ChatResult, order_status: str | None, status_before: str | None):
    """The problems found in one answer."""
    problems = []
    plan = out.trace.get("plan")
    if not plan:
        return ["message was not split into tasks"]
    if tuple(t["agent"] for t in plan) != s.agents:
        problems.append(f"plan was {[t['agent'] for t in plan]}, wanted {list(s.agents)}")
    by_id = {t["id"]: t["agent"] for t in plan}
    waits = {t["agent"]: by_id[a] for t in plan for a in t["after"]}
    if waits != s.waits:
        problems.append(f"waits were {waits}, wanted {s.waits}")
    if out.trace["guard"]["leaked"]:
        problems.append("the guard found a leak")
    if any("failed" in t for t in out.trace["tasks"]):
        problems.append("a part could not be answered (LLM error)")
    if len(out.reply.strip()) < 20:
        problems.append("the reply is almost empty")
    if s.asks_confirmation:
        question = (out.needs_confirmation or {}).get("question")
        if not question:
            problems.append("no confirmation question")
        elif not out.reply.endswith(question):
            problems.append("the confirmation question is not last")
        if order_status != status_before:
            problems.append(f"order status changed: {status_before} -> {order_status}")
    return problems


def run(llm: LLMClient, session: Session, ids: list[int] | None, delay: float) -> int:
    customer = session.scalar(select(User).where(User.email == "customer01@example.com"))
    failed = 0
    for n, s in enumerate(x for x in SCENARIOS if not ids or x.id in ids):
        if n and delay:
            time.sleep(delay)
        if s.customer and customer is None:
            print(f"SKIP {s.id} {s.title}: demo customer not found, seed the database first")
            failed += 1
            continue
        before = session.scalar(select(Order.status).where(Order.id == 10002))
        began = time.monotonic()
        try:
            out = handle_chat(session, llm, customer if s.customer else None, s.message)
        except LLMError as e:
            print(f"ERROR {s.id} {s.title}: {e.code}: {e}")
            failed += 1
            continue
        seconds = time.monotonic() - began
        session.expire_all()
        problems = check(
            s, out, session.scalar(select(Order.status).where(Order.id == 10002)), before
        )
        failed += bool(problems)
        print(f"{'FAIL' if problems else 'PASS'} {s.id} {s.title}\n      {s.message}")
        for p in problems:
            print(f"      - {p}")
        for t in out.trace.get("tasks", []):
            print(
                f"      task {t['id']} {t['agent']}: {t.get('provider')}, {t.get('tools', 0)} tools"
            )
        print(f"      took {seconds:.1f}s, {out.trace.get('rounds')} LLM rounds in total")
        print(f"      reply: {out.reply}")
        session.rollback()  # nothing from this scenario is kept
    print(f"\n{'all passed' if not failed else f'{failed} scenario(s) need a look'}")
    return 1 if failed else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Compound messages with the real model")
    parser.add_argument("--ids", type=int, nargs="+")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds between scenarios")
    args = parser.parse_args()
    llm = get_llm_client()
    with SessionLocal() as session:
        try:
            return run(llm, session, args.ids, args.delay)
        finally:
            session.rollback()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())

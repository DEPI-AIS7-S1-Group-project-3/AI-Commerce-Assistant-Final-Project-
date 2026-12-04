"""Score the planner on labelled messages.

    uv run python -m scripts.planner_eval                  # keyword rules: no model, a second
    uv run python -m scripts.planner_eval --mode hybrid    # rules, and the model where they fail
    uv run python -m scripts.planner_eval --mode llm       # the model for every message
    uv run python -m scripts.planner_eval --mode hybrid --delay 5 --show
    uv run python -m scripts.planner_eval --mode llm --raw   # also print the model's reply per miss

The modes are the ones of ``PLANNER_MODE``; "hybrid" and "llm" need an LLM key (about one call per
message in "llm", far fewer in "hybrid") and print how many calls were made.

Each case says which tasks the message should become (the agent of each, and the agents it waits
for), or ``null`` when one agent should answer all of it. In "rules" mode a case with
``known_gap`` is a message the keyword rules get wrong (shown, not counted). In the other modes
every case is counted, and the known gaps are scored on their own: that is the number that says
whether the model is worth its calls.

The cases were written by the author of the planner. The first ones were used to tune the rules,
so the rules score shows no regression, not accuracy on real customers' messages. The model is
compared on all of them, and on the later ones, which the rules were not tuned for.
"""

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from ai_commerce_marketplace.agents.router.planner import Plan, plan
from ai_commerce_marketplace.agents.router.planner_llm import make_plan
from ai_commerce_marketplace.agents.router.rules import route
from ai_commerce_marketplace.llm import LLMClient, LLMError, get_llm_client

EVAL = (
    Path(__file__).resolve().parents[1]
    / "src/ai_commerce_marketplace/agents/router/eval/plans.json"
)


def shape(result: Plan | None) -> list[dict[str, Any]] | None:
    """A plan as the cases write it: agents, and the agents each one waits for."""
    if result is None:
        return None
    agent = {t.id: t.agent for t in result.tasks}
    return [{"agent": t.agent, "after": sorted(agent[a] for a in t.after)} for t in result.tasks]


def normalize(expected: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    if expected is None:
        return None
    return [{"agent": t["agent"], "after": sorted(t["after"])} for t in expected]


class Counting:
    """An LLM client that counts the calls made through it, and the ones that failed.

    The planner treats a model failure as "no plan", so without this a provider outage would
    look like a wrong answer.
    """

    def __init__(self, inner: LLMClient) -> None:
        self.inner, self.calls, self.failed = inner, 0, 0
        self.last = ""  # the text of the last reply, for --raw

    def chat(self, *args: Any, **kwargs: Any) -> Any:
        self.calls += 1
        try:
            reply = self.inner.chat(*args, **kwargs)
            self.last = f"[{getattr(reply, 'provider', '?')}] {reply.text}"
            return reply
        except LLMError:
            self.failed += 1
            raise


def planned(case: dict[str, Any], mode: str, llm: Any) -> list[dict[str, Any]] | None:
    """What the planner makes of a message, with the real router's decision logic.

    A message the planner leaves to one agent is the single-task answer ``None``; a one-task
    plan from the model counts the same (one agent answers it either way).
    """
    role, message = case["role"], case["message"]
    if mode == "rules":
        return shape(plan(message, role))
    decision = route(message, role, None)
    result = make_plan(llm, message, role, None, mode, decision.agent if decision else None)
    shaped = shape(result.plan)
    if shaped is not None and len(shaped) == 1:
        return None
    return shaped


def main() -> int:
    parser = argparse.ArgumentParser(description="Score the planner")
    parser.add_argument("--mode", choices=["rules", "hybrid", "llm"], default="rules")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds between model calls")
    parser.add_argument("--raw", action="store_true", help="print the model's reply for each miss")
    parser.add_argument("--show", action="store_true", help="print every case, not only misses")
    args = parser.parse_args()
    cases = json.loads(EVAL.read_text(encoding="utf-8"))
    llm = Counting(get_llm_client()) if args.mode != "rules" else None

    right = {"all": 0, "gap": 0, "rest": 0}
    total = {"all": 0, "gap": 0, "rest": 0}
    errors = unreached = 0
    for c in cases:
        gap = "known_gap" in c
        before = llm.calls if llm else 0
        failed_before = llm.failed if llm else 0
        try:
            got = planned(c, args.mode, llm)
        except LLMError as e:
            errors += 1
            print(f"ERROR      {c['message']!r}: {e.code}")
            continue
        used = (llm.calls - before) if llm else 0
        if llm and llm.failed > failed_before:
            unreached += 1  # every provider failed: not a verdict on the planner
            print(f"NO ANSWER  {c['message']!r}  [all providers failed]")
            continue
        if used and args.delay:
            time.sleep(args.delay)
        ok = got == normalize(c["expected"])
        if args.mode == "rules":
            if not gap:
                total["all"] += 1
                right["all"] += ok
            status = (
                ("FIXED: remove known_gap" if ok else "KNOWN GAP")
                if gap
                else ("PASS" if ok else "FAIL")
            )
        else:
            group = "gap" if gap else "rest"
            for key in ("all", group):
                total[key] += 1
                right[key] += ok
            status = "PASS" if ok else "FAIL"
        if args.show or not ok:
            suffix = f"  [{used} model call(s)]" if llm else ""
            print(f"{status:10} {c['message']!r}{suffix}")
            if not ok and not (gap and args.mode == "rules"):
                print(f"           wanted {c['expected']}\n           got    {got}")
                if args.raw and llm and used:
                    print(f"           model  {llm.last}")

    print()
    if args.mode == "rules":
        print(f"{right['all']}/{total['all']} correct")
        return 0 if right["all"] == total["all"] else 1
    print(f"mode {args.mode}: {right['all']}/{total['all']} correct, {errors} error(s)")
    if unreached:
        print(f"  not scored, every provider failed: {unreached} (run again for those)")
    print(f"  messages the rules get right: {right['rest']}/{total['rest']}")
    print(f"  messages the rules get wrong: {right['gap']}/{total['gap']}")
    assert llm is not None
    print(f"  model calls: {llm.calls} for {len(cases)} messages")
    return 0 if right["all"] == total["all"] and not errors and not unreached else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(main())

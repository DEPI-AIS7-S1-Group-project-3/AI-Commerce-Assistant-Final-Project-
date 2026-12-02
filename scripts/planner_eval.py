"""Score the planner on labelled messages. No LLM and no database: it runs in a second.

    uv run python -m scripts.planner_eval

Each case says which tasks the message should become (agent of each, and which agents it waits
for), or ``null`` when one agent should answer all of it. A case with ``known_gap`` is a message
the planner is known to get wrong, with the reason; it is shown but not counted.
"""

import json
import sys
from pathlib import Path
from typing import Any

from ai_commerce_marketplace.agents.router.planner import Plan, plan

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


def main() -> int:
    cases = json.loads(EVAL.read_text(encoding="utf-8"))
    counted = wrong = 0
    for c in cases:
        got = shape(plan(c["message"], c["role"]))
        ok = got == normalize(c["expected"])
        gap = c.get("known_gap")
        if not gap:
            counted += 1
            wrong += not ok
        if gap:
            status = "FIXED: remove known_gap" if ok else "KNOWN GAP"
        else:
            status = "PASS" if ok else "FAIL"
        print(f"{status:10} {c['message']!r}")
        if not ok and not gap:
            print(f"           wanted {c['expected']}\n           got    {got}")
    print(f"\n{counted - wrong}/{counted} correct ({100 * (counted - wrong) // counted}%)")
    return 0 if wrong == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

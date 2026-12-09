"""Fail the build when the routing scores drop. Needs no model key and spends no tokens.

    uv run python -m scripts.eval_gate

It checks the two offline scores from the evaluation report:

- every labelled planner case must still be placed correctly by the rules;
- every router message the rules decide must still be decided correctly, and the rules must
  keep deciding at least MIN_RULE_DECIDED of them. Without that floor, a change that makes the
  rules decide nothing would pass.

Exit status 0 when both hold, 1 otherwise.
"""

import json
import sys
from typing import Any

from scripts.evaluation_report import DATASET, routing_scores

MIN_RULE_DECIDED = 29  # of the 35 router messages, as the rules decide them today


def failures(scores: dict[str, Any]) -> list[str]:
    """Human-readable reasons the gate fails; an empty list means it passes."""
    problems: list[str] = []
    if scores["planner_right"] != scores["planner_total"]:
        problems.append(
            f"planner: {scores['planner_right']}/{scores['planner_total']} cases placed correctly"
        )
    if scores["router_by_rules_right"] != scores["router_by_rules"]:
        wrong = scores["router_by_rules"] - scores["router_by_rules_right"]
        problems.append(f"router: the rules got {wrong} decided message(s) wrong")
    if scores["router_by_rules"] < MIN_RULE_DECIDED:
        problems.append(
            f"router coverage: the rules decide {scores['router_by_rules']} messages, "
            f"below the floor of {MIN_RULE_DECIDED}"
        )
    return problems


def main(argv: list[str] | None = None) -> int:
    cases = json.loads(DATASET.read_text(encoding="utf-8"))["cases"]
    scores = routing_scores(cases)
    problems = failures(scores)
    print(
        f"planner {scores['planner_right']}/{scores['planner_total']}, "
        f"router rules {scores['router_by_rules_right']}/{scores['router_by_rules']} "
        f"(floor {MIN_RULE_DECIDED})"
    )
    for problem in problems:
        print(f"FAIL {problem}")
    if not problems:
        print("PASS")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

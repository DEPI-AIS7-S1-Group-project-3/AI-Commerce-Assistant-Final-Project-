"""The routing gate: it passes on the current scores and fails on each kind of regression."""

from scripts.eval_gate import MIN_RULE_DECIDED, failures, main


def scores(**changes):
    base = {
        "planner_total": 46,
        "planner_right": 46,
        "router_total": 33,
        "router_by_rules": 27,
        "router_by_rules_right": 27,
    }
    base.update(changes)
    return base


def test_the_current_scores_pass():
    assert failures(scores()) == []


def test_a_planner_case_that_stops_passing_fails_the_gate():
    problems = failures(scores(planner_right=45))
    assert any("planner" in p and "45/46" in p for p in problems)


def test_a_decided_router_message_that_goes_wrong_fails_the_gate():
    problems = failures(scores(router_by_rules_right=26))
    assert any("router" in p and "1 decided" in p for p in problems)


def test_the_rules_must_keep_deciding_enough_messages():
    # Every decision is right, but the rules decide almost nothing: the model does everything.
    problems = failures(scores(router_by_rules=MIN_RULE_DECIDED - 1, router_by_rules_right=20))
    assert any("coverage" in p for p in problems)


def test_the_gate_command_passes_on_the_real_dataset():
    assert main([]) == 0

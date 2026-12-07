"""The planner: how a message becomes tasks. Pure, no database and no model."""

import json

import pytest
from scripts.planner_eval import EVAL, normalize, shape

from ai_commerce_marketplace.agents.router.planner import MAX_TASKS, plan

CASES = json.loads(EVAL.read_text(encoding="utf-8"))


def agents(message, role="customer"):
    result = plan(message, role)
    return None if result is None else [t.agent for t in result.tasks]


@pytest.mark.parametrize("case", [c for c in CASES if "known_gap" not in c], ids=lambda c: c["id"])
def test_labelled_messages(case):
    assert shape(plan(case["message"], case["role"])) == normalize(case["expected"])


@pytest.mark.parametrize("case", [c for c in CASES if "known_gap" in c], ids=lambda c: c["id"])
def test_known_gaps_are_still_gaps(case):
    # When one is fixed this fails: remove its known_gap so it counts from then on.
    assert shape(plan(case["message"], case["role"])) != normalize(case["expected"])


def test_the_eval_file_is_well_formed():
    assert [c["id"] for c in CASES] == list(range(1, len(CASES) + 1))
    assert all(c["role"] in {"visitor", "customer", "seller"} for c in CASES)
    compound = [c for c in CASES if c["expected"]]
    assert len(compound) >= 10 and len(compound) < len(CASES)


def test_tasks_hold_the_clauses_of_their_agent():
    result = plan("عايز موبايل تحت 10000 جنيه وكمان الشحن بكام؟", "visitor")
    assert [(t.id, t.agent, t.text) for t in result.tasks] == [
        ("t1", "shopping", "عايز موبايل تحت 10000 جنيه"),
        ("t2", "support", "الشحن بكام"),
    ]


def test_clauses_of_one_agent_become_one_task():
    result = plan("عايز موبايل. الشحن بكام؟ وعايز ارخص لابتوب", "visitor")
    assert [(t.agent, t.text) for t in result.tasks] == [
        ("shopping", "عايز موبايل وعايز ارخص لابتوب"),
        ("support", "الشحن بكام"),
    ]


def test_a_clause_without_a_signal_joins_the_one_before():
    result = plan("عايز موبايل، من النوع الكويس. الشحن بكام؟", "visitor")
    assert result.tasks[0].text == "عايز موبايل من النوع الكويس"


def test_a_leading_clause_without_a_signal_joins_the_next():
    result = plan("يا ريت. عايز موبايل. الشحن بكام؟", "visitor")
    assert result.tasks[0].text == "يا ريت عايز موبايل"


@pytest.mark.parametrize(
    ("message", "after"),
    [
        ("ابحث لي عن لابتوب وبعد كده قولي الضمان", True),  # a sequence word
        ("دورلي على لابتوب والضمان بتاعه كام", True),  # points back: "بتاعه"
        ("الطلب 10003 وصل ولا لسه؟ ولو وصل ارجعه", True),  # conditional
        ("دورلي على لابتوب وكمان الضمان كام", False),  # "also": independent
    ],
)
def test_when_a_task_waits(message, after):
    result = plan(message, "visitor" if "ارجعه" not in message else "customer")
    assert bool(result.tasks[1].after) is after


def test_a_task_only_waits_for_an_earlier_task():
    # the first clause points back at nothing, so it cannot wait
    result = plan("الضمان ده كام وكمان دورلي على لابتوب", "visitor")
    assert result.tasks[0].after == ()


def test_a_visitor_has_no_action_agent_and_a_seller_has_no_plan():
    assert agents("عايز موبايل وكمان الغي طلب 10001", "visitor") == ["shopping", "support"]
    assert plan("عايز اعرف مبيعاتي وكمان الشحن بكام", "seller") is None


def test_the_number_of_tasks_is_capped():
    assert MAX_TASKS == 3  # one per agent a customer can reach
    result = plan("عايز موبايل وكمان الشحن بكام وكمان الغي طلب 10001", "customer")
    assert len(result.tasks) == 3


def test_the_trace_form_of_a_plan():
    result = plan("دورلي على لابتوب والضمان بتاعه كام", "visitor")
    assert result.as_trace()[1] == {
        "id": "t2",
        "agent": "support",
        "text": "والضمان بتاعه كام",
        "after": ["t1"],
    }


@pytest.mark.parametrize(
    "message",
    [
        "الشحن بياخد كام يوم وبكام؟",  # demo question 05: "and how much" asks about shipping
        "الضمان كام سنة وسعره كام",
        "عايز موبايل وبكام",
    ],
)
def test_a_price_word_alone_is_not_a_second_request(message):
    assert plan(message, "visitor") is None


def test_a_price_word_with_a_topic_of_its_own_is_still_a_second_request():
    result = plan("عايز موبايل وسعر الشحن", "visitor")
    assert [t.agent for t in result.tasks] == ["shopping", "support"]

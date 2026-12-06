"""The model planner: what it asks for, and what it is never allowed to get away with."""

import json

import pytest

from ai_commerce_marketplace.agents.router.planner import suspect
from ai_commerce_marketplace.agents.router.planner_llm import (
    parse,
    plan_with_llm,
    system_prompt,
)
from tests.fakes import FakeLLM, say

MESSAGE = "ايه الفرق بين الموبايلين دول وايه ضمانهم"


def reply(*tasks):
    return json.dumps(
        {"tasks": [{"agent": a, "text": t, "after": after} for a, t, after in tasks]},
        ensure_ascii=False,
    )


def shape(plan):
    return None if plan is None else [(t.agent, t.text, t.after) for t in plan.tasks]


def test_a_good_plan_is_accepted():
    text = reply(("shopping", "ايه الفرق بين الموبايلين دول", []), ("support", "وايه ضمانهم", [1]))
    assert shape(parse(text, MESSAGE, "customer")) == [
        ("shopping", "ايه الفرق بين الموبايلين دول", ()),
        ("support", "وايه ضمانهم", ("t1",)),
    ]


def test_json_in_a_code_fence_is_read():
    text = "```json\n" + reply(("support", "وايه ضمانهم", [])) + "\n```"
    assert parse(text, MESSAGE, "customer").tasks[0].agent == "support"


@pytest.mark.parametrize(
    "text",
    [
        "not json at all",
        '{"tasks": []}',
        '{"tasks": "support"}',
        '{"tasks": [1]}',
        '{"agent": "support"}',
        reply(("billing", "وايه ضمانهم", [])),  # an agent that does not exist
        reply(("seller", "وايه ضمانهم", [])),  # a customer is not a seller
        reply(("support", "", [])),
    ],
)
def test_a_malformed_plan_is_rejected(text):
    assert parse(text, MESSAGE, "customer") is None


def test_a_visitor_cannot_be_given_the_action_agent():
    message = "الغي طلب 10002 وعايز موبايل"
    text = reply(("order_actions", "الغي طلب 10002", []), ("shopping", "وعايز موبايل", []))
    assert parse(text, message, "visitor") is None
    assert parse(text, message, "customer") is not None


def test_the_model_cannot_invent_an_order_number():
    message = "الغي طلبي وعايز موبايل"
    text = reply(("order_actions", "الغي طلب 10005", []), ("shopping", "وعايز موبايل", []))
    assert parse(text, message, "customer") is None


def test_arabic_digits_count_as_the_same_number():
    message = "الغي طلب ١٠٠٠٢ وعايز موبايل"
    text = reply(("order_actions", "الغي طلب 10002", []), ("shopping", "وعايز موبايل", []))
    assert parse(text, message, "customer") is not None


def test_a_rewritten_task_is_rejected():
    text = reply(("support", "Customer wants warranty information for phones", []))
    assert parse(text, MESSAGE, "customer") is None


def test_an_action_task_needs_an_action_in_its_own_words():
    # The model labels a question as an action: it could cancel something nobody asked to cancel.
    message = "ينفع الغي طلب 10002 ولا لا وعايز موبايل"
    ok = reply(("order_actions", "الغي طلب 10002", []), ("shopping", "وعايز موبايل", []))
    bad = reply(("order_actions", "وعايز موبايل", []), ("shopping", "ينفع", []))
    assert parse(ok, message, "customer") is not None
    assert parse(bad, message, "customer") is None


def test_more_than_three_tasks_are_rejected():
    tasks = [("shopping", "ايه الفرق", [])] * 4
    assert parse(reply(*tasks), MESSAGE, "customer") is None


def test_tasks_of_one_agent_are_joined():
    text = reply(
        ("shopping", "ايه الفرق", []),
        ("support", "وايه ضمانهم", []),
        ("shopping", "بين الموبايلين دول", []),
    )
    assert shape(parse(text, MESSAGE, "customer")) == [
        ("shopping", "ايه الفرق بين الموبايلين دول", ()),
        ("support", "وايه ضمانهم", ("t1",)),  # "ضمانهم" points back at the phones
    ]


@pytest.mark.parametrize("after", [[2], [1], [9], ["x"], None, "t1"])
def test_a_task_waits_only_for_an_earlier_task(after):
    text = json.dumps(
        {
            "tasks": [
                {"agent": "shopping", "text": "ايه الفرق", "after": after},
                {"agent": "support", "text": "وايه ضمانهم", "after": []},
            ]
        },
        ensure_ascii=False,
    )
    assert parse(text, MESSAGE, "customer").tasks[0].after == ()


def test_the_prompt_lists_only_the_agents_of_the_role():
    assert "order_actions" in system_prompt("customer")
    assert '"order_actions":' not in system_prompt("visitor")
    assert "seller" not in system_prompt("customer").split("Rules:")[0]


def test_the_model_is_asked_with_the_message_and_no_creativity():
    llm = FakeLLM(say(reply(("support", "وايه ضمانهم", []))))
    plan, response = plan_with_llm(llm, MESSAGE, "customer", "shopping")
    assert plan.tasks[0].agent == "support" and response.text
    messages = llm.sent[0][0]
    system, user = messages[0].content, messages[1].content
    assert user == f"Message: {MESSAGE}" and "previous message was answered by: shopping" in system


def test_a_bare_label_still_chooses_the_agent():
    plan, _ = plan_with_llm(FakeLLM(say('{"agent": "support"}')), "اهلا", "customer", None)
    assert [(t.agent, t.text) for t in plan.tasks] == [("support", "اهلا")]
    plan, _ = plan_with_llm(FakeLLM(say('{"agent": "order_actions"}')), "اهلا", "visitor", None)
    assert plan is None


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        (MESSAGE, False),  # "الفرق بين" is a comparison and "ضمانهم" a warranty: rules place both
        ("show me a phone under 9000 then what is the return policy", False),  # rules place it
        ("عايز موبايل وسعره كام", False),  # both parts shopping
        ("الشحن بكام والضمان كام سنة", False),  # both parts support
        ("الشحن بكام للصعيد", False),  # nothing to cut
        ("مساء الخير", False),
    ],
)
def test_which_messages_are_worth_a_model_call(message, expected):
    assert suspect(message, "customer") is expected


def test_a_role_with_one_agent_is_never_suspect():
    assert suspect(MESSAGE, "seller") is False


@pytest.mark.parametrize(
    ("message", "first", "second", "agents"),
    [
        (
            "اعرفني سياسة الارجاع وبعد كده دورلي على سماعه بلوتوث",
            "اعرفني سياسة الارجاع",
            "دورلي على سماعه بلوتوث",
            ("support", "shopping"),
        ),
        (
            "show me a phone then what is the return policy",
            "show me a phone",
            "what is the return policy",
            ("shopping", "support"),
        ),
    ],
)
def test_a_wait_the_message_shows_is_kept_when_the_model_leaves_it_out(
    message, first, second, agents
):
    text = reply((agents[0], first, []), (agents[1], second, []))
    plan = parse(text, message, "customer")
    assert [t.after for t in plan.tasks] == [(), ("t1",)]


def test_two_parts_with_nothing_linking_them_run_together():
    message = "عايز موبايل وكمان الشحن بكام"
    text = reply(("shopping", "عايز موبايل", []), ("support", "الشحن بكام", []))
    assert [t.after for t in parse(text, message, "customer").tasks] == [(), ()]


def test_a_cancel_written_with_a_prefix_is_an_action():
    message = "طلبي 10001 اتأخر وعايز اكنسله"
    text = reply(("support", "طلبي 10001 اتأخر", []), ("order_actions", "وعايز اكنسله", []))
    assert [t.agent for t in parse(text, message, "customer").tasks] == ["support", "order_actions"]

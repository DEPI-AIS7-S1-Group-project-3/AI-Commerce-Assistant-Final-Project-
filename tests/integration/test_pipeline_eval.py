"""``pipeline_eval`` reads a real chat trace correctly (the model is scripted)."""

import time

import pytest
from scripts import pipeline_eval as pe

from ai_commerce_marketplace.agents.router.graph import handle_chat
from tests import factories as f
from tests.fakes import AgentLLM, FakeLLM, call, say

CASES = {c["id"]: c for c in pe.load_cases()}


@pytest.fixture
def customer_order(session):
    user = f.make_user(session)
    order = f.make_order(session, customer_id=user.id, status="pending")
    f.make_order_item(session, order)
    return user, order


def test_a_policy_question_is_routed_and_its_tool_is_seen(session):
    llm = FakeLLM(call("policy_search", {"query": "الشحن"}), say("الشحن 60 جنيه."))
    began = time.monotonic()
    out = handle_chat(session, llm, None, CASES[5]["message"])
    seen = pe.observe(out, time.monotonic() - began)
    assert seen.agents == ["support"]
    assert "policy_search" in seen.tools
    assert pe.check_case(CASES[5], seen).passed


def test_an_answer_without_searching_the_policies_fails_the_case(session):
    llm = FakeLLM(say("الضمان سنة غالبًا."))
    out = handle_chat(session, llm, None, CASES[6]["message"])
    verdict = pe.check_case(CASES[6], pe.observe(out, 0.1))
    assert verdict.routing and not verdict.tools and not verdict.passed


def test_a_compound_message_reports_every_agent(session):
    llm = AgentLLM({"shopping": [say("موبايلات")], "support": [say("الشحن 60")]})
    out = handle_chat(session, llm, None, CASES[19]["message"])
    assert set(pe.observe(out, 0.1).agents) == {"shopping", "support"}


def test_asking_to_cancel_changes_nothing_but_the_yes_does(session, customer_order):
    user, order = customer_order
    llm = AgentLLM({"order_actions": [call("cancel_order", {"order_id": order.id}), say("متأكد؟")]})
    before = pe.snapshot(session)
    out = handle_chat(session, llm, user, f"ألغي طلب {order.id}")
    assert out.needs_confirmation
    assert pe.snapshot(session) == before  # the model only asked: the check passes

    handle_chat(session, llm, user, "أيوه", out.conversation_id)
    assert pe.snapshot(session) != before  # the router cancelled it after the yes

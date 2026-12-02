"""Compound messages: planned into tasks, run together or in order, answered as one reply."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from ai_commerce_marketplace.agents.router.execution import without_greeting
from ai_commerce_marketplace.agents.router.graph import handle_chat
from ai_commerce_marketplace.database.models.conversation import ChatMessage, Conversation
from ai_commerce_marketplace.database.models.user import User
from ai_commerce_marketplace.llm import AllProvidersFailed, ProviderUnavailable
from tests import factories as f
from tests.fakes import AgentLLM, FakeLLM, call, say

BOTH = "عايز موبايل تحت 10000 جنيه وكمان الشحن بكام؟"


@pytest.fixture
def customer_order(session):
    user = f.make_user(session)
    order = f.make_order(session, customer_id=user.id, status="pending")
    f.make_order_item(session, order)
    return user, order


def test_independent_parts_run_at_the_same_time(session):
    # meet=2: each agent waits for the other, so this only finishes if they run in parallel
    llm = AgentLLM(
        {"shopping": [say("لقيت لك موبايل بـ 9000 جنيه.")], "support": [say("الشحن مجاني.")]},
        meet=2,
    )
    out = handle_chat(session, llm, None, BOTH)
    assert out.reply == "لقيت لك موبايل بـ 9000 جنيه.\n\nالشحن مجاني."
    assert [t["agent"] for t in out.trace["tasks"]] == ["shopping", "support"]
    assert out.trace["route"]["by"] == "planner"
    assert [t["after"] for t in out.trace["plan"]] == [[], []]


def test_each_agent_is_asked_only_its_own_part(session):
    # Seeing the other part made agents mention it and send the customer to "the other assistant"
    llm = AgentLLM({"shopping": [say("ok")], "support": [say("ok")]})
    handle_chat(session, llm, None, BOTH)
    assert llm.sent["shopping"][0][-1].content == "عايز موبايل تحت 10000 جنيه"
    assert llm.sent["support"][0][-1].content == "الشحن بكام"


def test_a_dependent_part_waits_and_sees_the_answer_it_needs(session):
    llm = AgentLLM({"support": [say("طلبك اتسلّم.")], "shopping": [say("ده سعر السماعة.")]})
    out = handle_chat(session, llm, None, "اعرفني سياسة الارجاع وبعد كده دورلي على سماعه بلوتوث")
    assert llm.order == ["support", "shopping"]  # the second started after the first answered
    context = llm.sent["shopping"][0]
    assert [m.role for m in context][-3:] == ["user", "assistant", "user"]
    assert context[-2].content == "طلبك اتسلّم."
    assert out.trace["plan"][1]["after"] == ["t1"]


def test_one_conversation_turn_is_stored_once(session):
    llm = AgentLLM({"shopping": [say("أ")], "support": [say("ب")]})
    out = handle_chat(session, llm, None, BOTH)
    rows = session.scalars(
        select(ChatMessage).where(ChatMessage.conversation_id == out.conversation_id)
    ).all()
    assert [(m.role, m.content) for m in rows] == [("user", BOTH), ("assistant", "أ\n\nب")]
    assert session.get(Conversation, out.conversation_id).last_agent == "support"


def test_a_message_for_one_agent_is_not_split(session):
    llm = FakeLLM(say("الشحن 60 جنيه."))
    out = handle_chat(session, llm, None, "الشحن بكام والضمان كام سنة")
    assert out.agent == "support" and "plan" not in out.trace and len(llm.sent) == 1


def test_the_cancel_part_still_waits_for_a_yes(session, customer_order):
    user, order = customer_order
    llm = AgentLLM(
        {
            "order_actions": [call("cancel_order", {"order_id": order.id}), say("متأكد؟")],
            "support": [say("الضمان سنة.")],
        }
    )
    message = f"الغي طلب {order.id} وعايز اعرف الضمان على الموبايلات"
    out = handle_chat(session, llm, user, message)
    session.refresh(order)
    assert order.status == "pending"  # nothing changed yet
    question = out.needs_confirmation["question"]
    assert out.reply == f"الضمان سنة.\n\n{question}"  # the question is last, in fixed words
    assert out.agent == "order_actions"

    yes = handle_chat(session, llm, user, "أيوه", out.conversation_id)
    session.refresh(order)
    assert order.status == "cancelled" and "تم إلغاء" in yes.reply


def test_a_visitor_never_gets_the_action_part(session):
    llm = AgentLLM({"shopping": [say("موبايلات")], "support": [say("سجّل دخولك الأول")]})
    out = handle_chat(session, llm, None, "عايز موبايل وكمان الغي طلب 10001")
    assert [t["agent"] for t in out.trace["tasks"]] == ["shopping", "support"]


def test_a_seller_is_never_split(session):
    seller_user = session.get(User, f.make_seller(session).user_id)
    llm = FakeLLM(say("تمام"))
    out = handle_chat(session, llm, seller_user, BOTH)
    assert out.agent == "seller" and "plan" not in out.trace


def test_one_part_failing_does_not_lose_the_other(session):
    llm = AgentLLM({"shopping": [ProviderUnavailable("down")], "support": [say("الشحن مجاني.")]})
    out = handle_chat(session, llm, None, BOTH)
    assert "الشحن مجاني." in out.reply
    assert "المنتجات" in out.reply and "مقدرتش" in out.reply
    assert out.trace["tasks"][0]["failed"] == "unavailable"


def test_every_part_failing_is_an_error_for_the_api(session):
    llm = AgentLLM(
        {"shopping": [ProviderUnavailable("down")], "support": [ProviderUnavailable("down")]}
    )
    with pytest.raises(ProviderUnavailable):
        handle_chat(session, llm, None, BOTH)


def test_a_bad_part_is_replaced_without_touching_the_others(session):
    llm = AgentLLM(
        {
            "shopping": [say("لقيت موبايل بـ 9000 جنيه.")],
            "support": [say("الشحن 60 جنيه (سياسة الشحن، بند 9).")],
        }
    )
    out = handle_chat(session, llm, None, BOTH)
    assert "بند 9" not in out.reply  # the source nothing retrieved is removed
    assert "لقيت موبايل بـ 9000 جنيه." in out.reply
    assert out.trace["guard"]["removed_citations"] == ["(سياسة الشحن، بند 9)"]


def test_a_false_cancel_claim_replaces_only_its_own_part(session, customer_order):
    user, order = customer_order
    llm = AgentLLM(
        {
            "order_actions": [say("تم إلغاء طلبك.")],
            "support": [say("الضمان سنة.")],
        }
    )
    out = handle_chat(session, llm, user, f"الغي طلب {order.id} وعايز اعرف الضمان على الموبايلات")
    assert "الضمان سنة." in out.reply and "تم إلغاء طلبك" not in out.reply
    assert out.trace["guard"]["false_action_claim"] is True
    session.refresh(order)
    assert order.status == "pending"


def test_the_total_cost_is_in_the_trace(session):
    llm = AgentLLM({"shopping": [say("أ")], "support": [say("ب")]})
    out = handle_chat(session, llm, None, BOTH, now=datetime(2026, 11, 4, tzinfo=UTC))
    assert out.trace["tokens"] == {"in": 20, "out": 10} and out.trace["rounds"] == 2
    assert out.trace["tools"] == []


def test_all_parts_failing_with_the_real_error_type(session):
    llm = AgentLLM({"shopping": [AllProvidersFailed("x")], "support": [AllProvidersFailed("x")]})
    with pytest.raises(AllProvidersFailed):
        handle_chat(session, llm, None, BOTH)


def test_agents_can_use_their_tools_at_the_same_time(session):
    # Both agents call a real tool while the other is mid-run; the lock keeps the shared
    # database session to one user at a time.
    llm = AgentLLM(
        {
            "shopping": [call("search_products", {"query": "موبايل"}), say("دي الموبايلات.")],
            "support": [call("policy_search", {"query": "الشحن بكام"}), say("الشحن مجاني.")],
        },
        meet=2,
    )
    out = handle_chat(session, llm, None, BOTH)
    assert out.reply == "دي الموبايلات.\n\nالشحن مجاني."
    tools = {t["tool"]: t for t in out.trace["tools"]}
    assert tools["search_products"]["ok"] and tools["policy_search"]["ok"]
    assert {t["task"] for t in out.trace["tools"]} == {"t1", "t2"}


def test_only_the_first_part_keeps_its_greeting(session):
    llm = AgentLLM(
        {
            "shopping": [say("أهلاً بك في دكان تك! لقيت لك موبايل.")],
            "support": [say("أهلاً بك! الشحن مجاني.")],
        }
    )
    out = handle_chat(session, llm, None, BOTH)
    assert out.reply == "أهلاً بك في دكان تك! لقيت لك موبايل.\n\nالشحن مجاني."


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("اهلا بيك في دكان تك! عينيّ ليك، عندنا سماعات.", "عينيّ ليك، عندنا سماعات."),
        ("أهلاً بك! الشحن مجاني.", "الشحن مجاني."),
        ("أهلاً بك!", "أهلاً بك!"),  # only a greeting: kept
        ("الأهلي فاز.", "الأهلي فاز."),  # not a greeting
        ("مساء الخير. الضمان سنة.", "الضمان سنة."),
    ],
)
def test_without_greeting(text, kept):
    assert without_greeting(text) == kept

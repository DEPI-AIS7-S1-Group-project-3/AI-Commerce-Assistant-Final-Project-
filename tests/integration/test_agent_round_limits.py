"""Each agent gets its own number of model calls per message, and the router uses it.

On 2026-12-11 a visitor asked for a Samsung phone in a budget: the Shopping Agent searched, then
looked up details and reviews for two phones, ran out of its 5 rounds and the visitor got the
apology. The router also ignored the Seller Agent's 7 steps.
"""

from ai_commerce_marketplace.agents.catalog import AGENTS
from ai_commerce_marketplace.agents.router.graph import handle_chat
from ai_commerce_marketplace.agents.runner import APOLOGY, MAX_ROUNDS
from ai_commerce_marketplace.database.models.user import User
from tests import factories as f
from tests.fakes import FakeLLM, call, say


def _six_lookups_then(name, args, answer):
    return FakeLLM(*[call(name, args, id=f"c{i}") for i in range(6)], say(answer))


def test_shopping_answers_after_six_tool_rounds(session):
    llm = _six_lookups_then("categories_brands_list", {}, "لقيت لك موبايلين في الميزانية.")
    out = handle_chat(session, llm, None, "عايز موبايل سامسونج بحدود 15 ألف")
    assert out.reply == "لقيت لك موبايلين في الميزانية."
    assert len(llm.sent) == 7


def test_seller_answers_after_six_tool_rounds(session):
    seller = f.make_seller(session)
    user = session.get(User, seller.user_id)
    args = {"date_from": "2026-11-12", "date_to": "2026-12-12"}
    llm = _six_lookups_then("get_sales_summary", args, "مبيعاتك آخر 30 يوم صفر.")
    out = handle_chat(session, llm, user, "مبيعاتي آخر 30 يوم كام؟")
    assert out.reply == "مبيعاتك آخر 30 يوم صفر."


def test_the_limit_still_ends_in_the_apology(session):
    llm = FakeLLM(*[call("categories_brands_list", {}, id=f"c{i}") for i in range(8)])
    out = handle_chat(session, llm, None, "عايز موبايل سامسونج بحدود 15 ألف")
    assert APOLOGY in out.reply
    assert len(llm.sent) == AGENTS["shopping"].max_rounds


def test_round_limits_per_agent():
    assert {name: spec.max_rounds for name, spec in AGENTS.items()} == {
        "shopping": 7,
        "support": MAX_ROUNDS,
        "order_actions": MAX_ROUNDS,
        "seller": 7,
    }

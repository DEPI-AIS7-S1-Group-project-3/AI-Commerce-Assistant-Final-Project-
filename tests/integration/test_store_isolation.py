"""Gate condition 6: each store's data is isolated from every other store.

A store is a row in ``sellers``. Its id (``store_id``) always comes from the login token through
``seller_analytics.store_id_of``, never from the request or the model. Other tests cover single
routes (``test_seller_api``, ``test_seller_products``, ``test_knowledge_api``,
``test_rag_retrieval``); these check the paths they leave out, with two stores side by side.
"""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from ai_commerce_marketplace.api.main import create_app
from ai_commerce_marketplace.api.routes.assistant import get_llm
from ai_commerce_marketplace.core.security import create_access_token
from ai_commerce_marketplace.database.models import User
from ai_commerce_marketplace.database.session import get_session
from ai_commerce_marketplace.services.seller_analytics import store_id_of
from tests import factories as f
from tests.fakes import FakeLLM, call, say

TODAY = datetime.now(UTC).date()
RANGE = {
    "date_from": (TODAY - timedelta(days=30)).isoformat(),
    "date_to": (TODAY + timedelta(days=1)).isoformat(),
}


def _h(user):
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role)}"}


def _client(session, llm=None):
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    if llm is not None:
        app.dependency_overrides[get_llm] = lambda: llm
    return TestClient(app, raise_server_exceptions=False)


def _sale(session, store, price, qty=1, stock=50):
    product = f.make_product(session, seller_id=store.id, stock_qty=stock)
    order = f.make_order(
        session,
        seller_id=store.id,
        created_at=datetime.now(UTC) - timedelta(days=1),
        subtotal_egp=price * qty,
        shipping_fee_egp=Decimal("60.00"),
        total_egp=price * qty + Decimal("60.00"),
    )
    f.make_order_item(session, order=order, product=product, qty=qty, unit_price=price)
    return product


@pytest.fixture
def two_stores(session):
    """Store A and store B, each with a sale and a product low on stock."""
    a, b = f.make_seller(session), f.make_seller(session)
    a_sold = _sale(session, a, Decimal("100.00"))
    b_sold = _sale(session, b, Decimal("9000.00"), qty=3)
    a_low = f.make_product(session, seller_id=a.id, stock_qty=1)
    b_low = f.make_product(session, seller_id=b.id, stock_qty=1)
    session.flush()
    return {
        "a": a,
        "b": b,
        "a_user": session.get(User, a.user_id),
        "a_products": {a_sold.id, a_low.id},
        "b_products": {b_sold.id, b_low.id},
    }


def _seller_chat(session, user, *script):
    """Send one seller message; return the tool results the model was shown, in order."""
    llm = FakeLLM(*script)
    r = _client(session, llm).post(
        "/assistant/chat", json={"message": "وريني أرقام متجري"}, headers=_h(user)
    )
    assert r.status_code == 200, r.text
    assert r.json()["agent"] == "seller"
    return [json.loads(m.content) for m in llm.sent[-1][0] if m.role == "tool"]


# ---- the store comes from the token ----
def test_a_seller_gets_their_own_store(session, two_stores):
    assert store_id_of(session, two_stores["a_user"]) == two_stores["a"].id


def test_a_customer_has_no_store(session):
    assert store_id_of(session, f.make_user(session)) is None


def test_the_role_in_the_token_decides_not_a_stray_store_row(session):
    customer = f.make_user(session)
    f.make_seller(session, user_id=customer.id)
    assert store_id_of(session, customer) is None


def test_a_visitor_has_no_store(session):
    assert store_id_of(session, None) is None


def test_a_seller_login_without_a_store_row_has_no_store(session):
    assert store_id_of(session, f.make_user(session, role="seller")) is None


# ---- the dashboard ----
def test_the_dashboard_shows_only_the_own_store(session, two_stores):
    r = _client(session).get("/seller/dashboard?days=30", headers=_h(two_stores["a_user"]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["store_name"] == two_stores["a"].store_name
    assert Decimal(body["kpis"]["revenue"]) == Decimal("100.00")
    assert body["kpis"]["orders_count"] == 1
    assert {p["product_id"] for p in body["low_stock"]} <= two_stores["a_products"]


# ---- the seller chat ----
def test_the_seller_chat_sees_only_the_own_sales(session, two_stores):
    sales, top, low = _seller_chat(
        session,
        two_stores["a_user"],
        call("get_sales_summary", RANGE, id="c1"),
        call("top_products", RANGE, id="c2"),
        call("low_stock_products", {}, id="c3"),
        say("ده ملخص متجرك"),
    )
    assert sales["revenue"] == "100.00" and sales["orders_count"] == 1
    assert {p["product_id"] for p in top["products"]} <= two_stores["a_products"]
    assert {p["product_id"] for p in low["products"]} <= two_stores["a_products"]


def test_another_stores_product_looks_missing_in_the_chat(session, two_stores):
    theirs = next(iter(two_stores["b_products"]))
    foreign, missing = _seller_chat(
        session,
        two_stores["a_user"],
        call("get_product_reviews", {"product_id": theirs}, id="c1"),
        call("get_product_reviews", {"product_id": 999999}, id="c2"),
        say("المنتج ده مش موجود"),
    )
    assert foreign["ok"] is False
    assert (foreign["error"], foreign["message"]) == (missing["error"], missing["message"])


@pytest.mark.parametrize("name", ["store_id", "seller_id", "tenant_id"])
def test_the_model_cannot_choose_a_store_in_the_chat(session, two_stores, name):
    (result,) = _seller_chat(
        session,
        two_stores["a_user"],
        call("get_sales_summary", {**RANGE, name: two_stores["b"].id}),
        say("مقدرش"),
    )
    assert result["error"] == "forbidden_argument"


def test_a_seller_login_without_a_store_sees_no_data_in_the_chat(session, two_stores):
    lone = f.make_user(session, role="seller")
    (result,) = _seller_chat(session, lone, call("get_sales_summary", RANGE), say("مفيش"))
    assert result["ok"] is True
    assert result["orders_count"] == 0 and result["empty"] is True

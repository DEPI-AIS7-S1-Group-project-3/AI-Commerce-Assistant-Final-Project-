"""The resolved return window through every path that answers or files a return."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from ai_commerce_marketplace.agents.order_actions import tools as order_tools
from ai_commerce_marketplace.agents.support import tools as support_tools
from ai_commerce_marketplace.api.main import create_app
from ai_commerce_marketplace.core.enums import ReturnReason
from ai_commerce_marketplace.core.exceptions import ConflictError
from ai_commerce_marketplace.core.security import create_access_token
from ai_commerce_marketplace.database.models import KnowledgeDocument, Return, Seller, User
from ai_commerce_marketplace.database.session import get_session
from ai_commerce_marketplace.services import knowledge, orders
from ai_commerce_marketplace.services import order_actions as actions
from tests import factories as f

NOW = datetime.now(UTC)


def delivered_order(session, days_ago, seller_days=None, seller=None):
    customer = f.make_user(session)
    seller = seller or f.make_seller(session, return_window_days=seller_days)
    order = f.make_order(
        session,
        customer_id=customer.id,
        seller_id=seller.id,
        status="delivered",
        created_at=NOW - timedelta(days=days_ago + 3),
        delivered_at=NOW - timedelta(days=days_ago),
    )
    item = f.make_order_item(session, order=order, product=f.make_product(session))
    session.commit()
    return customer, seller, order, item


def auth(user):
    return {"Authorization": f"Bearer {create_access_token(user.id, user.role)}"}


@pytest.fixture
def client(session):
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app)


# (seller setting, days since delivery, allowed, effective window, source)
CASES = [
    (10, 12, True, 14, "platform"),  # stricter seller: the platform protects the customer
    (10, 15, False, 14, "platform"),
    (30, 20, True, 30, "seller"),  # more favorable seller
    (30, 31, False, 30, "seller"),
    (None, 12, True, 14, "platform"),  # no seller policy
    (None, 15, False, 14, "platform"),
]


@pytest.mark.parametrize(("seller_days", "days_ago", "allowed", "window", "source"), CASES)
def test_every_path_gives_the_same_answer(session, seller_days, days_ago, allowed, window, source):
    customer, _, order, item = delivered_order(session, days_ago, seller_days)
    code = "ok" if allowed else "window_expired"

    service = actions.get_return_eligibility(session, customer.id, order.id, item.id, now=NOW)
    assert (service.allowed, service.code) == (allowed, code)

    view = orders.get_order(session, customer.id, order.id, NOW)
    assert (view.items[0].can_return, view.return_window_days) == (allowed, window)
    assert view.return_window_source == source
    assert view.return_deadline == view.delivered_at + timedelta(days=window)

    ctx = support_tools.ToolContext(session=session, customer_id=customer.id, now=NOW)
    support = support_tools.call_tool(ctx, "order_eligibility", {"order_id": order.id})
    assert support["items"][0]["can_return"] is allowed
    assert (support["return_window_days"], support["return_window_source"]) == (window, source)

    ctx = order_tools.ToolContext(session=session, customer_id=customer.id, now=NOW)
    args = {"order_id": order.id, "order_item_id": item.id}
    check = order_tools.call_tool(ctx, "check_return_eligibility", args)
    assert (check["allowed"], check["reason_code"]) == (allowed, code)
    assert check["return_window_days"] == window
    assert check["return_deadline"]
    if not allowed:
        assert f"({window} يوم" in check["message_ar"]
    proposal = order_tools.call_tool(ctx, "request_return", {**args, "reason_code": "changed_mind"})
    assert proposal["needs_confirmation"] is allowed


@pytest.mark.parametrize(("seller_days", "days_ago"), [(10, 12), (30, 20)])
def test_confirmed_return_is_filed(session, seller_days, days_ago):
    customer, _, order, item = delivered_order(session, days_ago, seller_days)
    ctx = order_tools.ToolContext(session=session, customer_id=customer.id, now=NOW)
    args = {"order_id": order.id, "order_item_id": item.id, "reason_code": "changed_mind"}
    pending = order_tools.call_tool(ctx, "request_return", args)["pending_action"]
    assert session.scalars(select(Return)).all() == []
    assert order_tools.execute_confirmed(ctx, pending)["done"] is True
    assert len(session.scalars(select(Return)).all()) == 1


def test_a_window_the_seller_shortens_before_the_yes_does_not_cancel_the_promise(session):
    """The order was placed with 30 days: the seller's later change does not touch it."""
    customer, seller, order, item = delivered_order(session, 20, 30)
    ctx = order_tools.ToolContext(session=session, customer_id=customer.id, now=NOW)
    args = {"order_id": order.id, "order_item_id": item.id, "reason_code": "changed_mind"}
    pending = order_tools.call_tool(ctx, "request_return", args)["pending_action"]
    seller.return_window_days = None
    session.commit()
    assert order_tools.execute_confirmed(ctx, pending)["done"] is True
    assert len(session.scalars(select(Return)).all()) == 1


def test_the_window_is_saved_on_the_order_when_it_is_placed(session):
    seller = f.make_seller(session, return_window_days=30)
    assert f.make_order(session, seller_id=seller.id).return_window_days == 30
    assert f.make_order(session, seller_id=f.make_seller(session).id).return_window_days == 14
    below = f.make_seller(session, return_window_days=7)
    assert f.make_order(session, seller_id=below.id).return_window_days == 14  # never below


@pytest.mark.parametrize(
    ("placed_with", "changed_to", "days_ago", "allowed"),
    [
        (30, None, 20, True),  # the seller shortens it later: this order keeps 30
        (30, 14, 20, True),
        (14, 60, 20, False),  # the seller extends it later: this order does not get it
    ],
)
def test_a_later_change_of_the_seller_does_not_change_an_order_already_placed(
    session, placed_with, changed_to, days_ago, allowed
):
    customer, seller, order, item = delivered_order(
        session, days_ago, None if placed_with == 14 else placed_with
    )
    seller.return_window_days = changed_to
    session.commit()
    verdict = actions.get_return_eligibility(session, customer.id, order.id, item.id, now=NOW)
    assert verdict.allowed is allowed
    view = orders.get_order(session, customer.id, order.id, NOW)
    assert view.return_window_days == placed_with
    assert view.items[0].can_return is allowed


def test_a_new_order_gets_the_window_the_seller_has_now(session):
    seller = f.make_seller(session, return_window_days=30)
    old = f.make_order(session, seller_id=seller.id)
    seller.return_window_days = 45
    session.commit()
    new = f.make_order(session, seller_id=seller.id)
    assert (old.return_window_days, new.return_window_days) == (30, 45)


def test_website_endpoint_uses_the_resolved_window(session, client):
    customer, _, order, item = delivered_order(session, 20, 30)
    url = f"/orders/{order.id}/items/{item.id}/return"
    body = {"reason_code": "changed_mind"}
    assert client.post(url, headers=auth(customer), json=body).status_code == 201

    customer, _, order, item = delivered_order(session, 15, 10)
    url = f"/orders/{order.id}/items/{item.id}/return"
    response = client.post(url, headers=auth(customer), json=body)
    assert (response.status_code, response.json()["code"]) == (409, "window_expired")
    assert "14-day" in response.json()["message"]


def test_one_sellers_window_does_not_apply_to_another(session):
    generous = f.make_seller(session, return_window_days=60)
    customer, _, order, item = delivered_order(session, 20, seller=generous)
    assert actions.get_return_eligibility(session, customer.id, order.id, item.id, now=NOW).allowed
    customer, _, order, item = delivered_order(session, 20)
    with pytest.raises(ConflictError):
        actions.request_return(
            session, customer.id, order.id, item.id, ReturnReason.CHANGED_MIND, None, now=NOW
        )


def test_an_uploaded_document_never_changes_eligibility(session):
    """Conflicting information: the file says 3 days, the structured rules decide."""
    customer, seller, order, item = delivered_order(session, 12)
    text = "# سياسة الإرجاع\nالإرجاع خلال 3 أيام فقط ولا استثناءات.".encode()
    knowledge.ingest_document(session, seller.id, "returns.txt", text)
    assert session.scalars(select(KnowledgeDocument)).one()
    assert actions.get_return_eligibility(session, customer.id, order.id, item.id, now=NOW).allowed


def test_keyword_policy_search_is_unchanged(session):
    f.make_policy(
        session,
        slug="returns",
        category="returns",
        body_md="## 1. مهلة الإرجاع\nترجع المنتج خلال 14 يوم من التسليم.",
    )
    ctx = support_tools.ToolContext(session=session)
    found = support_tools.call_tool(ctx, "policy_search", {"query": "ينفع أرجع المنتج؟"})
    assert found["sections"][0]["section_title"] == "مهلة الإرجاع"


# ---------------------------------------------------------------- seller setting
URL = "/seller/return-policy"


def seller_user(session, **kw):
    seller = f.make_seller(session, **kw)
    return seller, auth(session.get(User, seller.user_id))


def test_seller_reads_the_default(session, client):
    _, headers = seller_user(session)
    assert client.get(URL, headers=headers).json() == {
        "seller_days": None,
        "platform_minimum_days": 14,
        "effective_days": 14,
        "rule": "platform_default",
    }


@pytest.mark.parametrize(
    ("days", "effective", "rule"),
    [
        (10, 14, "seller_below_minimum"),
        (14, 14, "seller_matches_platform"),
        (45, 45, "seller_extended"),
        (None, 14, "platform_default"),
    ],
)
def test_seller_sets_the_window_and_sees_what_applies(session, client, days, effective, rule):
    seller, headers = seller_user(session, return_window_days=20)
    response = client.put(URL, headers=headers, json={"return_window_days": days})
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["seller_days"], body["effective_days"], body["rule"]) == (days, effective, rule)
    assert session.get(Seller, seller.id).return_window_days == days


def test_seller_changes_only_their_own_store(session, client):
    other, _ = seller_user(session)
    _, headers = seller_user(session)
    client.put(URL, headers=headers, json={"return_window_days": 40})
    assert session.get(Seller, other.id).return_window_days is None


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"return_window_days": 0},
        {"return_window_days": 366},
        {"return_window_days": "30"},
        {"return_window_days": True},
        {"return_window_days": 30, "seller_id": 1},
    ],
)
def test_bad_values_are_rejected(session, client, body):
    _, headers = seller_user(session)
    assert client.put(URL, headers=headers, json=body).status_code == 422


def test_only_sellers(session, client):
    assert client.get(URL).status_code == 401
    customer = auth(f.make_user(session))
    assert client.put(URL, headers=customer, json={"return_window_days": 30}).status_code == 403


@pytest.mark.parametrize("days", [0, 366])
def test_database_rejects_an_impossible_window(session, rejected, days):
    with rejected():
        f.make_seller(session, return_window_days=days)

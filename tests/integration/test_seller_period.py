"""The dashboard and the Seller Agent give the same numbers for 'the last 30 days'.

On 2026-12-11 they did not: the dashboard counted back 30 x 24 hours from now and the agent
counted calendar days, so an order on the edge was in one and not the other.
"""

from datetime import timedelta
from decimal import Decimal

from ai_commerce_marketplace.agents.seller.tools import ToolContext, call_tool
from ai_commerce_marketplace.services import seller_analytics as sa
from ai_commerce_marketplace.services.seller_dashboard import dashboard
from tests import factories as f


def _order(session, seller, created_at, price):
    o = f.make_order(session, seller_id=seller.id, status="pending", created_at=created_at)
    f.make_order_item(session, order=o, qty=1, unit_price=Decimal(price))


def test_dashboard_and_assistant_agree_on_the_last_30_days(session):
    seller = f.make_seller(session)
    today = sa.cairo_today()
    first = sa.day_start(today - timedelta(days=29))
    _order(session, seller, first + timedelta(minutes=1), "100.00")  # first minute of day 1: in
    _order(session, seller, first - timedelta(minutes=1), "7000.00")  # the day before: out
    _order(session, seller, sa.day_start(today) + timedelta(minutes=1), "20.00")  # today: in
    session.flush()

    board = dashboard(session, seller.id, days=30)
    period = sa.last_days(30, today)
    chat = call_tool(
        ToolContext(session=session, seller_id=seller.id),
        "get_sales_summary",
        {
            "date_from": period.date_from.date().isoformat(),
            "date_to": period.date_to.date().isoformat(),
        },
    )

    assert chat["ok"] is True, chat
    assert board.kpis.revenue == Decimal(chat["revenue"]) == Decimal("120.00")
    assert board.kpis.orders_count == chat["orders_count"] == 2


def test_the_dashboard_chart_has_one_point_per_day(session):
    seller = f.make_seller(session)
    board = dashboard(session, seller.id, days=30)
    assert len(board.daily) == 30
    assert board.daily[-1].day == sa.cairo_today()

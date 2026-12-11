"""'The last N days' has one meaning: N Cairo calendar days, today included."""

from datetime import UTC, date, datetime

from ai_commerce_marketplace.agents.seller.prompts import build_system_prompt
from ai_commerce_marketplace.agents.seller.tools import _parse_date
from ai_commerce_marketplace.services.seller_analytics import (
    CAIRO,
    cairo_today,
    day_start,
    last_days,
)


def test_last_30_days_is_30_cairo_days_with_today():
    p = last_days(30, date(2026, 12, 11))
    assert p.date_from == datetime(2026, 11, 12, tzinfo=CAIRO)
    assert p.date_to == datetime(2026, 12, 12, tzinfo=CAIRO)  # excluded: the end of today


def test_today_is_the_cairo_date_not_the_server_date():
    late_utc = datetime(2026, 12, 11, 22, 30, tzinfo=UTC)  # 00:30 on the 12th in Cairo
    assert cairo_today(late_utc) == date(2026, 12, 12)


def test_a_date_from_the_model_is_a_cairo_day():
    assert _parse_date("2026-11-12", "date_from") == day_start(date(2026, 11, 12))


def test_the_prompt_dates_match_the_dashboard_period():
    today = date(2026, 12, 11)
    p, prompt = last_days(30, today), build_system_prompt(today)
    assert f"من {p.date_from.date()} إلى {p.date_to.date()}" in prompt


def test_the_reply_names_the_last_day_included():
    assert "من 2026-11-12 لحد 2026-12-11" in build_system_prompt(date(2026, 12, 11))

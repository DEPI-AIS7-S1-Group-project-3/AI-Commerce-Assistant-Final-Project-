"""Platform protection vs seller offer, with no database."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from ai_commerce_marketplace.services.order_rules import check_return_eligibility, return_deadline
from ai_commerce_marketplace.services.return_policy import (
    PLATFORM_MIN_RETURN_DAYS,
    PLATFORM_WINDOW,
    ReturnWindow,
    WindowRule,
    resolve_return_window,
)

DELIVERED = datetime(2026, 11, 1, 12, 0, tzinfo=UTC)


def verdict(seller_days, days_after, **overrides):
    args = {
        "order_status": "delivered",
        "delivered_at": DELIVERED,
        "is_returnable": True,
        "has_active_return": False,
        "now": DELIVERED + timedelta(days=days_after),
        "window": resolve_return_window(seller_days),
    }
    return check_return_eligibility(**{**args, **overrides})


def test_platform_minimum_is_fourteen_days():
    assert PLATFORM_MIN_RETURN_DAYS == PLATFORM_WINDOW.days == 14


@pytest.mark.parametrize("seller_days", [1, 7, 10, 13])
def test_stricter_seller_cannot_shorten_the_window(seller_days):
    window = resolve_return_window(seller_days)
    assert (window.days, window.rule, window.source) == (
        14,
        WindowRule.SELLER_BELOW_MINIMUM,
        "platform",
    )
    assert window.seller_days == seller_days


def test_ten_day_seller_still_accepts_a_return_on_day_twelve():
    assert verdict(10, 12).allowed


@pytest.mark.parametrize("seller_days", [15, 30, 365])
def test_more_favorable_seller_extends_the_window(seller_days):
    window = resolve_return_window(seller_days)
    assert (window.days, window.rule, window.source) == (
        seller_days,
        WindowRule.SELLER_EXTENDED,
        "seller",
    )
    assert verdict(seller_days, seller_days).allowed
    assert not verdict(seller_days, seller_days + 1).allowed


def test_seller_equal_to_the_platform():
    window = resolve_return_window(14)
    assert (window.days, window.rule) == (14, WindowRule.SELLER_MATCHES_PLATFORM)


def test_missing_seller_policy_uses_the_platform_default():
    assert resolve_return_window(None) == PLATFORM_WINDOW
    assert resolve_return_window() == PLATFORM_WINDOW


@pytest.mark.parametrize("bad", [0, -5, 366, True, False, "30", 30.0, [30]])
def test_unusable_seller_value_falls_back_to_the_platform(bad):
    window = resolve_return_window(bad)
    assert (window.days, window.rule, window.seller_days) == (14, WindowRule.SELLER_INVALID, None)


@pytest.mark.parametrize(
    ("seller_days", "days_after", "allowed"),
    [
        (None, 0, True),
        (None, 14, True),
        (None, 15, False),
        (10, 14, True),
        (10, 15, False),
        (30, 20, True),
        (30, 30, True),
        (30, 31, False),
    ],
)
def test_inside_and_outside_the_window(seller_days, days_after, allowed):
    v = verdict(seller_days, days_after)
    assert (v.allowed, v.code) == (allowed, "ok" if allowed else "window_expired")


@pytest.mark.parametrize("seller_days", [None, 30])
def test_the_deadline_itself_is_accepted_and_one_second_later_is_not(seller_days):
    window = resolve_return_window(seller_days)
    last = return_deadline(DELIVERED, window)
    assert verdict(seller_days, 0, now=last).allowed
    assert not verdict(seller_days, 0, now=last + timedelta(seconds=1)).allowed


def test_a_clock_change_does_not_move_the_deadline():
    # Egypt leaves daylight saving time at the end of October.
    delivered = datetime(2026, 10, 25, 12, 0, tzinfo=ZoneInfo("Africa/Cairo"))
    last = return_deadline(delivered, PLATFORM_WINDOW)
    assert last - delivered.astimezone(UTC) == timedelta(days=14)


def test_message_names_the_window_that_applied():
    assert "30-day" in verdict(30, 31).message
    assert "14-day" in verdict(10, 15).message


def test_default_argument_is_the_platform_window():
    now = DELIVERED + timedelta(days=15)
    assert not check_return_eligibility("delivered", DELIVERED, True, False, now).allowed


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        ({"is_returnable": False}, "not_returnable"),
        ({"has_active_return": True}, "return_exists"),
        ({"order_status": "shipped"}, "not_delivered"),
        ({"delivered_at": None}, "not_delivered"),
    ],
)
def test_a_longer_window_does_not_lift_the_other_platform_conditions(overrides, code):
    assert verdict(365, 1, **overrides).code == code


def test_a_window_below_the_minimum_cannot_even_be_built():
    with pytest.raises(ValueError):
        ReturnWindow(10, WindowRule.SELLER_EXTENDED, 10)

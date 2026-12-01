from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ai_commerce_marketplace.core.enums import OrderStatus
from ai_commerce_marketplace.services.return_policy import PLATFORM_WINDOW, ReturnWindow

CANCELLABLE = frozenset({OrderStatus.PENDING, OrderStatus.CONFIRMED})


@dataclass(frozen=True)
class Eligibility:
    allowed: bool
    code: str
    message: str


def check_cancel_eligibility(order_status: str, now: datetime) -> Eligibility:
    """Pure rule: an order can be cancelled only before it ships."""
    if order_status in CANCELLABLE:
        return Eligibility(True, "ok", "The order can be cancelled")
    if order_status == OrderStatus.CANCELLED:
        return Eligibility(False, "already_cancelled", "The order is already cancelled")
    if order_status in {OrderStatus.RETURN_REQUESTED, OrderStatus.RETURNED}:
        return Eligibility(False, "already_returned", "The order is in the return process")
    if order_status == OrderStatus.DELIVERED:
        return Eligibility(False, "already_delivered", "A delivered order cannot be cancelled")
    return Eligibility(False, "already_shipped", "The order has shipped and cannot be cancelled")


def return_deadline(delivered_at: datetime, window: ReturnWindow) -> datetime:
    """The last moment a return is accepted.

    Added in UTC: adding days to a local time would move the deadline by an hour when the
    clocks change (Cairo has daylight saving time).
    """
    return delivered_at.astimezone(UTC) + timedelta(days=window.days)


def check_return_eligibility(
    order_status: str,
    delivered_at: datetime | None,
    is_returnable: bool,
    has_active_return: bool,
    now: datetime,
    window: ReturnWindow = PLATFORM_WINDOW,
) -> Eligibility:
    """Pure rule: delivered, inside the return window, returnable, no active return.

    ``window`` comes from ``return_policy``; it is never shorter than the platform minimum.
    """
    if order_status != OrderStatus.DELIVERED or delivered_at is None:
        return Eligibility(False, "not_delivered", "Only delivered orders can be returned")
    if not is_returnable:
        return Eligibility(False, "not_returnable", "This product cannot be returned")
    if has_active_return:
        return Eligibility(False, "return_exists", "A return is already open for this item")
    if now > return_deadline(delivered_at, window):
        message = f"The {window.days}-day return window has passed"
        return Eligibility(False, "window_expired", message)
    return Eligibility(True, "ok", "The item can be returned")

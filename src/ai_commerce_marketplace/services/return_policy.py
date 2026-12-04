"""Which return window applies to an order: the platform's protection or the seller's offer.

Three kinds of rules:

- **Mandatory (platform).** A customer has at least ``PLATFORM_MIN_RETURN_DAYS`` days from
  delivery. No seller setting can shorten it.
- **Default.** A seller who sets nothing gets exactly the platform minimum.
- **Configurable (seller).** ``sellers.return_window_days`` may only make the window longer.

The other conditions of a return (delivered, returnable product, no open return, quantity)
are platform rules in ``order_rules`` and are not configurable by a seller.

**Fixed at checkout.** The window is copied onto the order when it is placed
(``orders.return_window_days``), so a seller who changes the setting later changes the orders
placed after that, never the ones already placed. The platform minimum still applies to every
order as a floor.

Only this structured setting is used. Text a seller writes or uploads never changes whether
a return is allowed, and no model takes part in the decision.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_commerce_marketplace.database.models.order import Order
from ai_commerce_marketplace.database.models.seller import Seller

PLATFORM_MIN_RETURN_DAYS = 14  # mandatory: the number written in the returns policy
MAX_RETURN_DAYS = 365


class WindowRule(StrEnum):
    """Why the window has its length."""

    PLATFORM_DEFAULT = "platform_default"  # the seller set nothing
    SELLER_EXTENDED = "seller_extended"
    SELLER_MATCHES_PLATFORM = "seller_matches_platform"
    SELLER_BELOW_MINIMUM = "seller_below_minimum"  # ignored: the platform minimum applies
    SELLER_INVALID = "seller_invalid"  # unusable value: the platform minimum applies


@dataclass(frozen=True)
class ReturnWindow:
    days: int
    rule: WindowRule
    seller_days: int | None = None  # what the seller declared, even when it was overridden

    def __post_init__(self) -> None:
        if self.days < PLATFORM_MIN_RETURN_DAYS:
            raise ValueError("A return window cannot be shorter than the platform minimum")

    @property
    def source(self) -> Literal["platform", "seller"]:
        return "seller" if self.rule is WindowRule.SELLER_EXTENDED else "platform"


PLATFORM_WINDOW = ReturnWindow(PLATFORM_MIN_RETURN_DAYS, WindowRule.PLATFORM_DEFAULT)


def resolve_return_window(seller_days: object = None) -> ReturnWindow:
    """The window that applies, given what the seller declared (None = nothing).

    Missing or unusable information never takes a right away: it resolves to the platform
    minimum.
    """
    if seller_days is None:
        return PLATFORM_WINDOW
    minimum = PLATFORM_MIN_RETURN_DAYS
    if (
        isinstance(seller_days, bool)
        or not isinstance(seller_days, int)
        or not 1 <= seller_days <= MAX_RETURN_DAYS
    ):
        return ReturnWindow(minimum, WindowRule.SELLER_INVALID)
    if seller_days > minimum:
        return ReturnWindow(seller_days, WindowRule.SELLER_EXTENDED, seller_days)
    rule = (
        WindowRule.SELLER_MATCHES_PLATFORM
        if seller_days == minimum
        else WindowRule.SELLER_BELOW_MINIMUM
    )
    return ReturnWindow(minimum, rule, seller_days)


def window_for_order(order: Order) -> ReturnWindow:
    """The window of an order: the one saved on it at checkout."""
    return resolve_return_window(order.return_window_days)


def window_for_seller(session: Session, seller_id: int) -> ReturnWindow:
    """The window a new order from this seller gets: the seller's setting right now.

    Used at checkout, which saves the result on the order; not for an order already placed.
    """
    declared = session.scalar(select(Seller.return_window_days).where(Seller.id == seller_id))
    return resolve_return_window(declared)

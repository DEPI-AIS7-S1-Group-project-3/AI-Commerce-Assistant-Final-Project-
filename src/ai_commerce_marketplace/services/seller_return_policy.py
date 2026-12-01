"""A seller reads and changes the return window of their own store."""

from sqlalchemy.orm import Session

from ai_commerce_marketplace.database.models.seller import Seller
from ai_commerce_marketplace.schemas.seller import ReturnPolicyOut
from ai_commerce_marketplace.services.return_policy import (
    PLATFORM_MIN_RETURN_DAYS,
    resolve_return_window,
)


def _out(seller: Seller) -> ReturnPolicyOut:
    window = resolve_return_window(seller.return_window_days)
    return ReturnPolicyOut(
        seller_days=seller.return_window_days,
        platform_minimum_days=PLATFORM_MIN_RETURN_DAYS,
        effective_days=window.days,
        rule=window.rule,
    )


def get_policy(session: Session, seller_id: int) -> ReturnPolicyOut:
    return _out(session.get_one(Seller, seller_id))


def set_window(session: Session, seller_id: int, days: int | None) -> ReturnPolicyOut:
    seller = session.get_one(Seller, seller_id)
    seller.return_window_days = days
    session.commit()
    return _out(seller)

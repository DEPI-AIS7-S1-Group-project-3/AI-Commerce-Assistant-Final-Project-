"""Adapter over this project's own database (through its services)."""

from collections.abc import Callable
from decimal import Decimal

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from ai_commerce_marketplace.adapters.errors import (
    AdapterError,
    AdapterUnavailable,
    InvalidRequest,
    NotFound,
)
from ai_commerce_marketplace.adapters.models import (
    AdapterContext,
    Customer,
    OrderDetail,
    OrderLine,
    OrderSummary,
    ProductDetail,
    ProductSummary,
)
from ai_commerce_marketplace.core.exceptions import AppError, NotFoundError
from ai_commerce_marketplace.database.models.user import User
from ai_commerce_marketplace.services import catalog_details, catalog_search
from ai_commerce_marketplace.services import orders as orders_svc


def _translate[T](fn: Callable[[], T]) -> T:
    """Run a service call and raise only adapter errors."""
    try:
        return fn()
    except NotFoundError as e:
        raise NotFound(e.message, code=e.code) from e
    except AppError as e:
        raise InvalidRequest(e.message, code=e.code) from e
    except OperationalError as e:
        raise AdapterUnavailable("database unavailable") from e


def _customer_id(ctx: AdapterContext) -> int:
    if ctx.customer_id is None:
        raise InvalidRequest("Sign in to continue", code="login_required")
    return ctx.customer_id


class InternalMarketplaceAdapter:
    name = "internal"

    def __init__(self, session: Session) -> None:
        self._s = session

    def search_products(
        self,
        ctx: AdapterContext,
        *,
        query: str | None = None,
        category: str | None = None,
        brand: str | None = None,
        min_price: Decimal | None = None,
        max_price: Decimal | None = None,
        in_stock_only: bool = True,
        limit: int = 5,
    ) -> list[ProductSummary]:
        cards = _translate(
            lambda: catalog_search.search_products(
                self._s,
                query=query,
                category=category,
                brand=brand,
                min_price=min_price,
                max_price=max_price,
                in_stock_only=in_stock_only,
                limit=limit,
            )
        )
        return [
            ProductSummary(
                id=c.id,
                title=c.title_ar,
                brand=c.brand,
                category_slug=c.category_slug,
                price=c.price_egp,
                old_price=c.old_price_egp,
                rating_avg=c.rating_avg,
                rating_count=c.rating_count,
                in_stock=c.in_stock,
            )
            for c in cards
        ]

    def get_product(self, ctx: AdapterContext, product_id: int) -> ProductDetail:
        d = _translate(lambda: catalog_details.get_product(self._s, product_id))
        return ProductDetail(
            id=d.id,
            title=d.title_ar,
            brand=d.brand,
            category_slug=d.category_slug,
            price=d.price_egp,
            old_price=d.old_price_egp,
            rating_avg=d.rating_avg,
            rating_count=d.rating_count,
            in_stock=d.in_stock,
            description=d.description_ar,
            warranty_months=d.warranty_months,
            is_returnable=d.is_returnable,
            stock_qty=d.stock_qty,
            specs=d.specs,
            image_urls=d.image_urls,
        )

    def get_customer(self, ctx: AdapterContext) -> Customer:
        cid = _customer_id(ctx)

        def run() -> User:
            user = self._s.get(User, cid)
            if user is None:
                raise NotFoundError("Customer not found", code="customer_not_found")
            return user

        u = _translate(run)
        return Customer(id=u.id, full_name=u.full_name, email=u.email, phone=u.phone)

    def list_orders(self, ctx: AdapterContext, *, limit: int = 10) -> list[OrderSummary]:
        cid = _customer_id(ctx)
        orders = _translate(lambda: orders_svc.list_orders(self._s, cid))
        return [
            OrderSummary(id=o.id, status=o.status, total=o.total_egp, created_at=o.created_at)
            for o in orders[:limit]
        ]

    def get_order(self, ctx: AdapterContext, order_id: int) -> OrderDetail:
        cid = _customer_id(ctx)
        o = _translate(lambda: orders_svc.get_order(self._s, cid, order_id))
        return OrderDetail(
            id=o.id,
            status=o.status,
            total=o.total_egp,
            created_at=o.created_at,
            payment_method=o.payment_method,
            payment_status=o.payment_status,
            items=[
                OrderLine(
                    product_id=i.product_id, title=i.title, qty=i.qty, unit_price=i.unit_price_egp
                )
                for i in o.items
            ],
        )


__all__ = ["AdapterError", "InternalMarketplaceAdapter"]

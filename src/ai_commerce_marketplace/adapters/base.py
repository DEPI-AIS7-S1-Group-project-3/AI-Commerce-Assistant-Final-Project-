from decimal import Decimal
from typing import Protocol

from ai_commerce_marketplace.adapters.models import (
    AdapterContext,
    Customer,
    OrderDetail,
    OrderSummary,
    ProductDetail,
    ProductSummary,
)


class CommerceAdapter(Protocol):
    """The only way agents read store data. Read-only. Raises adapters.errors.AdapterError."""

    name: str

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
    ) -> list[ProductSummary]: ...

    def get_product(self, ctx: AdapterContext, product_id: int) -> ProductDetail: ...

    def get_customer(self, ctx: AdapterContext) -> Customer: ...

    def list_orders(self, ctx: AdapterContext, *, limit: int = 10) -> list[OrderSummary]: ...

    def get_order(self, ctx: AdapterContext, order_id: int) -> OrderDetail: ...

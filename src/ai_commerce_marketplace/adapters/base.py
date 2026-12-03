from decimal import Decimal
from typing import Any, Protocol

from ai_commerce_marketplace.adapters.models import (
    AdapterContext,
    Brand,
    Category,
    Customer,
    OrderDetail,
    OrderSummary,
    ProductComparison,
    ProductDetail,
    ProductSummary,
    ReviewsSummary,
)
from ai_commerce_marketplace.services.catalog import ProductSort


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
        sort: ProductSort = "newest",
        sort_spec: str | None = None,
        specs: dict[str, Any] | None = None,
        limit: int = 5,
    ) -> list[ProductSummary]: ...

    def list_categories(self, ctx: AdapterContext) -> list[Category]: ...

    def list_brands(self, ctx: AdapterContext) -> list[Brand]: ...

    def compare_products(
        self, ctx: AdapterContext, product_ids: list[int]
    ) -> ProductComparison: ...

    def get_reviews_summary(self, ctx: AdapterContext, product_id: int) -> ReviewsSummary: ...

    def get_product(self, ctx: AdapterContext, product_id: int) -> ProductDetail: ...

    def get_customer(self, ctx: AdapterContext) -> Customer: ...

    def list_orders(self, ctx: AdapterContext, *, limit: int = 10) -> list[OrderSummary]: ...

    def get_order(self, ctx: AdapterContext, order_id: int) -> OrderDetail: ...

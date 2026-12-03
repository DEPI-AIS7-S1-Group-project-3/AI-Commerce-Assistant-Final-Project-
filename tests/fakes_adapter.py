from decimal import Decimal

from ai_commerce_marketplace.adapters.errors import NotFound
from ai_commerce_marketplace.adapters.models import ProductDetail


class FakeAdapter:
    """In-memory adapter: proves an agent tool never needs the database."""

    name = "fake"

    def __init__(self, products: list[ProductDetail] | None = None) -> None:
        self.products = {p.id: p for p in products or []}

    def get_product(self, ctx, product_id: int) -> ProductDetail:
        if product_id not in self.products:
            raise NotFound("Product not found", code="product_not_found")
        return self.products[product_id]


def sample(pid: int = 1) -> ProductDetail:
    return ProductDetail(
        id=pid,
        title="منتج تجريبي",
        brand="Brand",
        category_slug="mobiles",
        price=Decimal("1000.00"),
        in_stock=True,
        description="وصف",
        warranty_months=12,
        is_returnable=True,
        stock_qty=5,
        specs={"ram_gb": 8},
    )

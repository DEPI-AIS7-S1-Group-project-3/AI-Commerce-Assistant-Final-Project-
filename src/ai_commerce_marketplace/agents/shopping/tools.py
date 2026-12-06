"""Tool layer for the Shopping Agent (read-only).

Tools: search_products and categories_brands_list (Person A); product_get, products_compare
and reviews_summary_get (Person B). The LLM never passes customer_id; call_tool rejects it.
All tools read through the CommerceAdapter.
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal, get_args

from pydantic import BaseModel
from sqlalchemy.orm import Session

from ai_commerce_marketplace.adapters.base import CommerceAdapter
from ai_commerce_marketplace.adapters.errors import AdapterError
from ai_commerce_marketplace.adapters.internal import InternalMarketplaceAdapter
from ai_commerce_marketplace.adapters.models import AdapterContext
from ai_commerce_marketplace.core.exceptions import AppError

MAX_LIMIT = 20


@dataclass(frozen=True)
class ToolContext:
    """Injected by the router from the token. Not visible to the LLM."""

    session: Session
    customer_id: int | None = None  # None = anonymous visitor
    adapter: CommerceAdapter | None = None  # None = internal adapter on `session`

    def commerce(self) -> CommerceAdapter:
        return self.adapter or InternalMarketplaceAdapter(self.session)


class ToolInputError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _limit(value: int) -> int:
    if not isinstance(value, int) or value < 1:
        raise ToolInputError("invalid_limit", "limit must be a positive integer")
    return min(value, MAX_LIMIT)


def _jsonable(obj: Any) -> Any:
    """Turn Pydantic models and Decimals into plain JSON-safe values."""
    if isinstance(obj, BaseModel):
        return obj.model_dump(mode="json")
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_jsonable(v) for v in obj]
    return obj


def _safe(fn: Callable[[], Any]) -> dict[str, Any]:
    """Run a tool body and always return a dict (never raise to the agent)."""
    try:
        return {"ok": True, **_jsonable(fn())}
    except ToolInputError as e:
        return {"ok": False, "error": e.code, "message": str(e)}
    except AppError as e:
        return {"ok": False, "error": e.code, "message": e.message}


def _product_id(value: Any) -> int:
    """Accept 12 or "12"; reject bools, floats, text and non-positive numbers."""
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ToolInputError("invalid_product_id", f"Not a valid product id: {value!r}")
    return value


Sort = Literal["newest", "price_asc", "price_desc", "rating"]
SortSpec = Literal[
    "ram_gb", "storage_gb", "battery_mah", "battery_hours", "camera_mp", "screen_inch"
]
SORTS = get_args(Sort)

# What the model sees for `specs` (keys match services/catalog.py SPEC_*_KEYS).
SPECS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        **{f"{k}_min": {"type": "number"} for k in get_args(SortSpec)},
        "network": {"type": "string", "enum": ["4g", "5g"]},
        "os": {"type": "string"},
        "storage_type": {"type": "string"},
        "type": {"type": "string"},
        "connector": {"type": "string"},
        "wireless": {"type": "boolean"},
        "noise_cancelling": {"type": "boolean"},
    },
    "additionalProperties": False,
}


def _opt_text(value: Any, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ToolInputError(f"invalid_{name}", f"{name} must be text")
    return value.strip() or None


def _opt_price(value: Any, name: str) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        raise ToolInputError("invalid_price", f"{name} must be a number")
    try:
        price = Decimal(str(value).strip())
    except InvalidOperation:
        raise ToolInputError("invalid_price", f"{name} must be a number") from None
    if not price.is_finite() or price < 0:
        raise ToolInputError("invalid_price", f"{name} must be 0 or more")
    return price


def _product_ids(values: Any) -> list[int]:
    if not isinstance(values, list | tuple):
        raise ToolInputError("invalid_product_ids", "product_ids must be a list of product ids")
    return [_product_id(v) for v in values]


def _legacy_product(d: Any) -> dict[str, Any]:
    """Adapter product -> the JSON shape the agent, eval and UI already use."""
    return {
        "id": d.id,
        "title_ar": d.title,
        "brand": d.brand,
        "category_slug": d.category_slug,
        "price_egp": d.price,
        "old_price_egp": d.old_price,
        "rating_avg": d.rating_avg,
        "rating_count": d.rating_count,
        "in_stock": d.in_stock,
        "description_ar": d.description,
        "warranty_months": d.warranty_months,
        "is_returnable": d.is_returnable,
        "stock_qty": d.stock_qty,
        "specs": d.specs,
        "image_urls": d.image_urls,
    }


# ---- tools (Person A) ----
def search_products(
    ctx: ToolContext,
    query: str | None = None,
    category: str | None = None,
    brand: str | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    in_stock_only: bool = True,
    sort: Sort = "newest",
    sort_spec: SortSpec | None = None,
    specs: dict[str, Any] | None = None,
    limit: int = 5,
) -> dict[str, Any]:
    """Search active products with filters and a sort order.

    Args:
        query: Free text in Arabic or English, also for CPU or GPU names (e.g. "سامسونج جالاكسي").
        category: Category slug from categories_brands_list (e.g. "mobiles").
        brand: Brand slug from categories_brands_list (e.g. "samsung").
        min_price: Lowest price in EGP (e.g. 9000).
        max_price: Highest price in EGP (e.g. 15000).
        in_stock_only: False to also show out-of-stock products (e.g. true).
        sort: Result order (e.g. "price_asc").
        sort_spec: Sort high to low by this spec instead of sort (e.g. "battery_mah").
        specs: Spec filters, "<key>_min" means at least (e.g. {"ram_gb_min": 8, "network": "5g"}).
        limit: How many products to return, 1 to 20 (e.g. 5).
    """

    def run() -> dict[str, Any]:
        if sort not in SORTS:
            raise ToolInputError("invalid_sort", f"sort must be one of {list(SORTS)}")
        if not isinstance(in_stock_only, bool):
            raise ToolInputError("invalid_in_stock_only", "in_stock_only must be true or false")
        if specs is not None and not isinstance(specs, dict):
            raise ToolInputError("invalid_specs", "specs must be an object")
        try:
            found = ctx.commerce().search_products(
                AdapterContext(customer_id=ctx.customer_id),
                query=_opt_text(query, "query"),
                category=_opt_text(category, "category"),
                brand=_opt_text(brand, "brand"),
                min_price=_opt_price(min_price, "min_price"),
                max_price=_opt_price(max_price, "max_price"),
                in_stock_only=in_stock_only,
                sort=sort,
                sort_spec=_opt_text(sort_spec, "sort_spec"),
                specs=specs,
                limit=_limit(limit),
            )
        except AdapterError as e:
            raise AppError(e.message, code=e.code, details=e.details) from e
        cards = [
            {
                "id": p.id,
                "title_ar": p.title,
                "brand": p.brand,
                "category_slug": p.category_slug,
                "price_egp": p.price,
                "old_price_egp": p.old_price,
                "rating_avg": p.rating_avg,
                "rating_count": p.rating_count,
                "in_stock": p.in_stock,
            }
            for p in found
        ]
        return {"products": cards, "count": len(cards), "empty": not cards}

    return _safe(run)


def categories_brands_list(ctx: ToolContext) -> dict[str, Any]:
    """All categories (with spec_kind) and brands, each with its slug."""

    def run() -> dict[str, Any]:
        try:
            adapter = ctx.commerce()
            actx = AdapterContext(customer_id=ctx.customer_id)
            cats = adapter.list_categories(actx)
            brs = adapter.list_brands(actx)
        except AdapterError as e:
            raise AppError(e.message, code=e.code, details=e.details) from e
        categories = [c.model_dump() for c in cats]
        brands = [b.model_dump() for b in brs]
        return {"categories": categories, "brands": brands, "empty": not categories}

    return _safe(run)


# ---- tools (Person B) ----
def product_get(ctx: ToolContext, product_id: int) -> dict[str, Any]:
    """Full details of one product.

    Args:
        product_id: The product number (e.g. 12).
    """

    def run() -> dict[str, Any]:
        try:
            d = ctx.commerce().get_product(
                AdapterContext(customer_id=ctx.customer_id), _product_id(product_id)
            )
        except AdapterError as e:
            raise AppError(e.message, code=e.code, details=e.details) from e
        return {"product": _legacy_product(d)}

    return _safe(run)


def products_compare(ctx: ToolContext, product_ids: list[int]) -> dict[str, Any]:
    """Compare 2 to 4 products from the same category.

    Args:
        product_ids: The product numbers to compare, 2 to 4 of them (e.g. [12, 15]).
    """

    def run() -> dict[str, Any]:
        try:
            c = ctx.commerce().compare_products(
                AdapterContext(customer_id=ctx.customer_id), _product_ids(product_ids)
            )
        except AdapterError as e:
            raise AppError(e.message, code=e.code, details=e.details) from e
        return {
            "products": [_legacy_product(p) for p in c.products],
            "spec_keys": c.spec_keys,
            "missing_ids": c.missing_ids,
        }

    return _safe(run)


def reviews_summary_get(ctx: ToolContext, product_id: int) -> dict[str, Any]:
    """Rating summary and recent review excerpts of one product.

    Args:
        product_id: The product number (e.g. 12).
    """

    def run() -> dict[str, Any]:
        try:
            r = ctx.commerce().get_reviews_summary(
                AdapterContext(customer_id=ctx.customer_id), _product_id(product_id)
            )
        except AdapterError as e:
            raise AppError(e.message, code=e.code, details=e.details) from e
        return r.model_dump(mode="json")

    return _safe(run)


# What the LLM may fill in. ctx is never listed here.
# Each entry: {"fn": callable, "description": str, "params": [names]}
REGISTRY: dict[str, dict[str, Any]] = {
    "product_get": {
        "fn": product_get,
        "description": (
            "Full details of one product: price, specs, warranty, returnable, stock, rating, "
            "images. in_stock=false means not available now."
        ),
        "params": ["product_id"],
    },
    "products_compare": {
        "fn": products_compare,
        "description": (
            "Compare 2 to 4 products from the same category. Returns each product's details, "
            "the spec_keys to compare on, and missing_ids for ids that do not exist."
        ),
        "params": ["product_ids"],
    },
    "reviews_summary_get": {
        "fn": reviews_summary_get,
        "description": (
            "Rating average, count and 1-5 star distribution of one product, plus up to 5 recent "
            "positive and 5 recent negative review texts. Summarize praise and complaints only "
            "from these texts. empty=true means no reviews yet."
        ),
        "params": ["product_id"],
    },
    "search_products": {
        "fn": search_products,
        "description": (
            "Search products. query is free text (Arabic or English). category and brand are "
            "slugs. min_price and max_price are in EGP. in_stock_only defaults to true. "
            "sort: newest, price_asc, price_desc or rating. specs is an object: use "
            "<key>_min for 'at least' (ram_gb, storage_gb, battery_mah, battery_hours, "
            "camera_mp, screen_inch) and exact values for network (4g/5g), os, storage_type, "
            "type, connector, wireless, noise_cancelling. sort_spec sorts high to low by one "
            "of the *_min keys without the suffix, e.g. battery_mah. "
            "empty=true means nothing matched."
        ),
        "params": [
            "query",
            "category",
            "brand",
            "min_price",
            "max_price",
            "in_stock_only",
            "sort",
            "sort_spec",
            "specs",
            "limit",
        ],
        "param_schema": {"specs": SPECS_SCHEMA},
    },
    "categories_brands_list": {
        "fn": categories_brands_list,
        "description": (
            "All product categories (with spec_kind) and brands, each with the slug to use as "
            "the category or brand argument of search_products. Call it to turn the "
            "customer's words, like a brand or a product type, into slugs."
        ),
        "params": [],
    },
}


def call_tool(ctx: ToolContext, name: str, args: dict[str, Any]) -> dict[str, Any]:
    """Single entry point for the graph/router. Unknown tools and extra args are rejected."""
    spec = REGISTRY.get(name)
    if spec is None:
        return {"ok": False, "error": "unknown_tool", "message": f"No tool named {name}"}
    extra = set(args) - set(spec["params"])
    if extra:
        # e.g. the model tried to pass customer_id
        return {
            "ok": False,
            "error": "forbidden_argument",
            "message": f"Not allowed: {sorted(extra)}",
        }
    try:
        return spec["fn"](ctx, **args)
    except TypeError:
        return {"ok": False, "error": "bad_arguments", "message": "Missing or wrong arguments"}

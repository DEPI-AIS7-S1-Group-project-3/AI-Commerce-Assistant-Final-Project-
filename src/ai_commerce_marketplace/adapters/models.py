"""Platform-neutral shapes. Every adapter returns these, never its own models."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel


class AdapterContext(BaseModel):
    """Who is asking. Built from the token by the router, never by the model."""

    customer_id: int | None = None  # None = anonymous visitor
    store_id: int | None = None  # a row in sellers; reserved, no adapter reads it yet


class ProductSummary(BaseModel):
    id: int
    title: str
    brand: str
    category_slug: str
    price: Decimal
    old_price: Decimal | None = None
    rating_avg: Decimal | None = None
    rating_count: int = 0
    in_stock: bool


class ProductDetail(ProductSummary):
    description: str
    warranty_months: int
    is_returnable: bool
    stock_qty: int
    specs: dict[str, Any]
    image_urls: list[str] = []


class Customer(BaseModel):
    id: int
    full_name: str
    email: str
    phone: str


class OrderLine(BaseModel):
    product_id: int
    title: str
    qty: int
    unit_price: Decimal


class OrderSummary(BaseModel):
    id: int
    status: str
    total: Decimal
    created_at: datetime


class OrderDetail(OrderSummary):
    payment_method: str
    payment_status: str
    items: list[OrderLine]


class Category(BaseModel):
    slug: str
    name_ar: str
    name_en: str
    spec_kind: str | None = None


class Brand(BaseModel):
    slug: str
    name: str
    name_ar: str | None = None


class ProductComparison(BaseModel):
    products: list[ProductDetail]
    spec_keys: list[str]
    missing_ids: list[int]


class ReviewExcerpt(BaseModel):
    rating: int
    text: str
    verified: bool
    date: str


class ReviewsSummary(BaseModel):
    product_id: int
    rating_avg: Decimal | None = None
    rating_count: int
    distribution: dict[str, int]
    positive: list[ReviewExcerpt]
    negative: list[ReviewExcerpt]
    empty: bool

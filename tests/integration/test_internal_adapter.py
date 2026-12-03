from decimal import Decimal

import pytest

from ai_commerce_marketplace.adapters.errors import InvalidRequest, NotFound
from ai_commerce_marketplace.adapters.internal import InternalMarketplaceAdapter
from ai_commerce_marketplace.adapters.models import AdapterContext
from tests import factories as f


@pytest.fixture
def adapter(session):
    return InternalMarketplaceAdapter(session)


def test_search_and_detail_return_neutral_models(session, adapter):
    p = f.make_product(session, price_egp=Decimal("1500.00"), stock_qty=3)
    ctx = AdapterContext()
    found = adapter.search_products(ctx, limit=50)
    assert p.id in [x.id for x in found]
    d = adapter.get_product(ctx, p.id)
    assert d.price == Decimal("1500.00")
    assert d.in_stock is True


def test_unknown_product_is_not_found(adapter):
    with pytest.raises(NotFound):
        adapter.get_product(AdapterContext(), 999999)


def test_orders_need_login(adapter):
    with pytest.raises(InvalidRequest) as e:
        adapter.list_orders(AdapterContext())
    assert e.value.code == "login_required"


def test_customer_sees_only_own_orders(session, adapter):
    me, other = f.make_user(session), f.make_user(session)
    mine = f.make_order(session, customer_id=me.id)
    theirs = f.make_order(session, customer_id=other.id)
    f.make_order_item(session, order=mine)
    ctx = AdapterContext(customer_id=me.id)
    assert [o.id for o in adapter.list_orders(ctx)] == [mine.id]
    assert adapter.get_order(ctx, mine.id).items[0].qty == 1
    with pytest.raises(NotFound):
        adapter.get_order(ctx, theirs.id)


def test_get_customer(session, adapter):
    u = f.make_user(session)
    c = adapter.get_customer(AdapterContext(customer_id=u.id))
    assert c.email == u.email


def test_categories_brands_and_compare(session, adapter):
    ctx = AdapterContext()
    cat = f.make_category(session)
    brand = f.make_brand(session)
    a = f.make_product(session, category_id=cat.id, brand_id=brand.id)
    b = f.make_product(session, category_id=cat.id, brand_id=brand.id)
    assert cat.slug in [c.slug for c in adapter.list_categories(ctx)]
    assert brand.slug in [x.slug for x in adapter.list_brands(ctx)]
    cmp = adapter.compare_products(ctx, [a.id, b.id])
    assert [p.id for p in cmp.products] == [a.id, b.id]


def test_reviews_summary_empty(session, adapter):
    p = f.make_product(session)
    r = adapter.get_reviews_summary(AdapterContext(), p.id)
    assert r.empty is True


def test_search_accepts_sort(session, adapter):
    f.make_product(session)
    assert adapter.search_products(AdapterContext(), sort="price_asc", limit=5) is not None

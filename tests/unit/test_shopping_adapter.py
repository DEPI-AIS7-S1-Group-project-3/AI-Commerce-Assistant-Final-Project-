from ai_commerce_marketplace.agents.shopping.tools import ToolContext, call_tool
from tests.fakes_adapter import FakeAdapter, sample


def test_product_get_works_without_a_database():
    ctx = ToolContext(session=None, adapter=FakeAdapter([sample(7)]))  # type: ignore[arg-type]
    r = call_tool(ctx, "product_get", {"product_id": 7})
    assert r["ok"] is True
    assert r["product"]["title_ar"] == "منتج تجريبي"
    assert r["product"]["price_egp"] == "1000.00"


def test_missing_product_is_an_error_not_a_crash():
    ctx = ToolContext(session=None, adapter=FakeAdapter([]))  # type: ignore[arg-type]
    r = call_tool(ctx, "product_get", {"product_id": 1})
    assert r["ok"] is False
    assert r["error"] == "product_not_found"

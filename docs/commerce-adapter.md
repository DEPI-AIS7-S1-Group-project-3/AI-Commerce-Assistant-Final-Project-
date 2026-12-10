# Commerce Adapter

Agents read store data through a `CommerceAdapter`. The platform behind it (our own database
today, Shopify or WooCommerce later) is hidden. The adapter is read-only.
Shopping tools all read through the adapter (ctx.commerce())

## Operations

| Method | Returns |
|---|---|
| `search_products(ctx, query, category, brand, min_price, max_price, in_stock_only, sort, sort_spec, specs, limit)` | `list[ProductSummary]` |
| `get_product(ctx, product_id)` | `ProductDetail` |
| `list_categories(ctx)` / `list_brands(ctx)` | `list[Category]` / `list[Brand]` |
| `compare_products(ctx, product_ids)` | `ProductComparison` |
| `get_reviews_summary(ctx, product_id)` | `ReviewsSummary` |
| `get_customer(ctx)` | `Customer` (needs `customer_id`) |
| `list_orders(ctx, limit)` / `get_order(ctx, order_id)` | the customer's own orders only |

## Context

`AdapterContext(customer_id, store_id)` is built by the router from the token, never by the
model. `customer_id=None` is a visitor (orders raise `login_required`). `store_id` is a row in
`sellers`; no adapter method reads it yet, because the customer tools cover the whole
marketplace.

## Errors

| Error | Meaning |
|---|---|
| `NotFound` | missing, or not yours |
| `InvalidRequest` | bad input or login required (`code` says which) |
| `AdapterUnavailable` | platform unreachable; safe to retry |

## Using it in a tool

`ToolContext.commerce()` returns the adapter. Tools map `AdapterError` to their own error
format. `product_get` is the reference: see `agents/shopping/tools.py`. Tests pass a
`FakeAdapter` (`tests/fakes_adapter.py`) so no database is needed.

## Writing a new adapter

Implement the methods, return the neutral models in `adapters/models.py`, and map every platform
failure to the three errors above. Prices are `Decimal` in the store currency.

## Not in the adapter yet

Cancel and return (they need user confirmation) and seller analytics stay in their services.

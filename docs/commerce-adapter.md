# Commerce Adapter

Agents read store data only through a `CommerceAdapter`. The platform behind it (our own
database today, Shopify or WooCommerce later) is hidden.

## Operations (read-only)

| Method | Returns | Notes |
|---|---|---|
| `search_products(ctx, query, category, brand, min_price, max_price, in_stock_only, limit)` | `list[ProductSummary]` | active products only |
| `get_product(ctx, product_id)` | `ProductDetail` | `NotFound` if missing |
| `get_customer(ctx)` | `Customer` | needs `ctx.customer_id` |
| `list_orders(ctx, limit)` | `list[OrderSummary]` | the customer's own orders |
| `get_order(ctx, order_id)` | `OrderDetail` | another customer's order is `NotFound` |

## Context

`AdapterContext(customer_id, tenant_id)` is built by the router from the token, never by the
model. `customer_id=None` is a visitor (orders raise `login_required`). `tenant_id` is reserved
for multi-tenancy.

## Errors

| Error | Meaning |
|---|---|
| `NotFound` | the item does not exist or is not yours |
| `InvalidRequest` | bad input or login required (`code` says which) |
| `AdapterUnavailable` | the platform could not be reached; safe to retry |

## Writing a new adapter

Implement the five methods and return the neutral models in `adapters/models.py`. Map every
platform failure to the three errors above. Prices are `Decimal` in the store currency.

## Not in the adapter (yet)

Cancel and return (they need user confirmation) and seller analytics stay in their services.

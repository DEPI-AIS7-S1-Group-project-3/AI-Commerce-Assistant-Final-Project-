# Architecture

## Layers

```
routes  ->  services  ->  repositories  ->  models
```

| Layer | Path | Responsibility |
|---|---|---|
| routes | `api/routes/` | HTTP only: parse the request, call a service, return the response. No business logic, no direct DB queries. |
| services | `services/` | All business rules (cart, checkout, order state, eligibility). The AI agents call these same services. |
| repositories | `database/repositories/` | All SQL / SQLAlchemy queries. |
| models | `database/models/` | SQLAlchemy table definitions. |

## Import rule

A layer may import only from the layer to its right. Never the reverse.
For example, a repository must not import a service, and a route must not import a model or run a query.

## Identity rule

`customer_id` and `seller_id` always come from the auth token, never from the request body.

### Store isolation

A store is a row in `sellers`, and its id is `store_id` (the same number as `seller_id` on
products and orders). A user becomes a store in one place, `services/seller_analytics.py`:

- `store_id_of(session, user)` for the assistant: the store of a signed-in seller, or `None` for
  a visitor, a customer, or a seller login with no store row. The role in the token decides.
- `seller_id_for_user(session, user_id)` for the `/seller` and `/seller/knowledge` routes, after
  `require_role(SELLER)`: the same lookup, but `404 seller_not_found` when there is no store row.

Everything a seller sees is then filtered on that id: the dashboard, orders, products, the return
policy, uploaded documents, and the seller agent's tools. The model never gets a store argument
(`forbidden_argument`). A customer sees a store's own documents only through one of their own
orders (`agents/support/tools.py`). Another store's order, product or document answers exactly
like one that does not exist. The tests are listed in `docs/phase1-gate.md`, condition 6.

## Errors

Every error returns the same shape, with no stack traces:

```json
{ "code": "not_found", "message": "The requested item was not found", "details": null }
```

Every response carries an `X-Request-ID` header (reused from the request if sent, otherwise generated).
Raise `AppError` subclasses (`NotFoundError`, `ForbiddenError`, ...) from services; the handlers in `api/main.py` convert them.

## Running the API

```bash
uv run uvicorn ai_commerce_marketplace.api.main:app --reload
```

Interactive docs: http://localhost:8000/docs

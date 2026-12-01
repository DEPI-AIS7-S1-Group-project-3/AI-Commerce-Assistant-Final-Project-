# Return window: platform protection and seller offers

How the system decides how many days a customer has to return an item. The decision is plain
code (`services/return_policy.py`, `services/order_rules.py`); no model takes part in it.

## Rules

| Kind | Rule | Who can change it |
|---|---|---|
| Mandatory | at least **14 days** from delivery | nobody but the platform (`PLATFORM_MIN_RETURN_DAYS`) |
| Default | a seller who sets nothing gets the 14 days | |
| Configurable | the seller may **extend** the window, up to 365 days | the seller |
| Platform condition | delivered, returnable product, no open return, valid quantity | not configurable by sellers |

`effective window = max(14, seller's days)`

| `sellers.return_window_days` | Effective | `rule` |
|---|---|---|
| empty | 14 | `platform_default` |
| 10 | 14 | `seller_below_minimum` |
| 14 | 14 | `seller_matches_platform` |
| 30 | 30 | `seller_extended` |
| unusable value | 14 | `seller_invalid` |

Example: the seller declares 10 days and the customer asks on day 12. The return is accepted.

The last moment is delivery time plus the window; it is accepted, anything later is not.

Only this structured setting counts. A return policy a seller uploads as a file
([rag-ingestion.md](rag-ingestion.md)) never changes eligibility.

## Where it applies

The same resolved window is used by the website (`can_return`), `POST .../return`, the Order
Actions Agent (check, proposal and the re-check after "yes") and the Support Agent. Order
responses carry `return_window_days`, `return_window_source` (`platform` or `seller`) and
`return_deadline`.

## Seller API (seller token)

| Method | Path | Body | Success |
|---|---|---|---|
| GET | `/seller/return-policy` | | `{seller_days, platform_minimum_days, effective_days, rule}` |
| PUT | `/seller/return-policy` | `{"return_window_days": 30}` or `null` to reset | same shape |

A value below 14 is saved and reported as `seller_below_minimum`; it has no effect.

## Known limits

- The seller's **current** setting applies to every order, including earlier ones. A seller
  who shortens an extended window (30 to 14) also shortens it for orders already placed.
  Saving the window on the order at checkout would fix this.
- The platform policy text describes the 14-day minimum only.
- Only the window length is configurable: other seller conditions (free return shipping,
  accepting non-returnable products) are not modelled.

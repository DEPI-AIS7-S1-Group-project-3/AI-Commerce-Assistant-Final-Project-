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

## Saved at checkout

The window is copied onto the order when it is placed (`orders.return_window_days`, the
effective value: never below 14). From then on it is what the customer was promised:

| The seller later... | Orders already placed | New orders |
|---|---|---|
| shortens 30 to 14 (or resets) | keep 30 | get 14 |
| extends 14 to 60 | keep 14 | get 60 |

Every path reads the saved value (`window_for_order`): the website, `POST .../return`, the Order
Actions Agent (check, proposal and the re-check after "yes") and the Support Agent. The platform
minimum is still applied as a floor when the value is read.

Orders placed before this change had no saved window. The migration filled them with the
seller's setting at that moment (never below 14); that is the best that can be known.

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

- Orders placed before the snapshot migration carry the seller's setting from the day of the
  migration, not from the day they were bought.
- The platform minimum is a floor on every order: if the platform raises it, orders saved with
  less get the new minimum.
- The platform policy text describes the 14-day minimum only.
- Only the window length is configurable: other seller conditions (free return shipping,
  accepting non-returnable products) are not modelled.

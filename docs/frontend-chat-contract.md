# Assistant chat: frontend contract

One endpoint serves the whole assistant. The frontend does not choose an agent: the router does.

## Request

`POST /assistant/chat`

```json
{ "message": "عايز لابتوب في حدود 20 الف", "conversation_id": null }
```

- `message`: 1 to 2000 characters. Empty or longer gives `422 invalid_message`.
- `conversation_id`: `null` for a new conversation, otherwise the id returned earlier.
- The `Authorization: Bearer <token>` header is optional. Without it the caller is a visitor
  (Shopping and Support only). With it the role comes from the token: customer or seller.
- A conversation can be used only by the user who started it; anyone else gets `404`.

## Response (200)

```json
{
  "conversation_id": "6f1c...",
  "reply": "لقيت لك 3 ترشيحات ...",
  "agent": "shopping",
  "products": [
    {
      "id": 28, "title_ar": "أسوس A5R لابتوب ...", "brand": "أسوس", "category_slug": "laptops",
      "price_egp": "25999.00", "old_price_egp": "27999.00",
      "rating_avg": "5.00", "rating_count": 2, "in_stock": true
    }
  ],
  "needs_confirmation": null,
  "trace": null
}
```

| Field | Notes |
|---|---|
| `reply` | Markdown text (tables, bold, lists). Show it as is. |
| `agent` | `shopping`, `support`, `order_actions` or `seller`. Use it for the badge. |
| `products` | Cards for the products the reply talks about, in the order it mentions them. Empty most of the time. Money fields are strings: format them, do not do arithmetic. `category_slug` is a slug: map it to the category name from `/categories`. |
| `needs_confirmation` | `null`, or `{ "question": "..." }` when the assistant waits for a yes or no. |
| `trace` | Development only (`ASSISTANT_DEBUG_TRACE=true`). Ignore it. |

### Confirmation

When `needs_confirmation` is set, `reply` already contains the same question: show it once, and show
two buttons. A button sends the answer as a normal message: **أيوه** or **لأ**. Nothing is executed
before the yes, and the server forgets the pending action after 10 minutes. A yes with nothing waiting
gets a fixed reply ("مفيش حاجة مستنية تأكيدك") and changes nothing.

## Errors

Every error has the shape `{ "code": "...", "message": "...", "details": null }`.

| Status | `code` | When | What the UI should do |
|---|---|---|---|
| 401 | `unauthorized` | token missing where needed, expired or invalid | send the user to log in |
| 404 | `not_found` | `conversation_id` unknown or not yours | start a new conversation |
| 422 | `invalid_message` | empty or too long message | show a short validation message |
| 429 | `rate_limited` | more than 20 messages a minute (`details.retry_after_s` says how long) | disable sending for that many seconds and say why |
| 503 | `assistant_unavailable` | every language model failed or is rate limited | show "the assistant is busy, try again in a minute"; keep the typed text |

Never show the raw error text to the customer.

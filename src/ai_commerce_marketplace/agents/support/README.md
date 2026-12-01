# Support Agent

Answers customers' questions about **their own orders** and about the **store policies**
(shipping, returns, warranty, cancellation). It is **read-only**: it never cancels or returns
anything. Those actions belong to the Order Actions agent, after an explicit confirmation.

## Status

Connected to the router graph. Policy questions are answered from the retrieval index, with a
source note the reply guard verifies.

## Rules

1. `customer_id` comes from `ToolContext` (the token). It is never a tool argument; passing it
   returns `forbidden_argument`.
2. An order that is not the customer's is reported as `order_not_found`, exactly like a
   missing order.
3. Tools never raise. They return `{"ok": true, ...}` or `{"ok": false, "error", "message"}`.
   An empty search is `empty: true`, not an error.
4. Every number and date comes from a service. Warranty end dates and cancel/return
   eligibility are computed in the backend, never by the model.
5. Policy tools are open to visitors. Order tools need a signed-in customer (`login_required`).

## Tools

| Tool | Purpose | Backed by |
|---|---|---|
| `policy_search(query, limit, order_id?)` | The closest policy sections, plus the seller's document passages for that order, each with a source note | `services/retrieval.py` |
| `policy_get(slug, section_no?)` | A whole policy or one numbered section | `services/policies.py` |
| `order_list(limit)` | The customer's latest orders | `services/orders.py` |
| `order_get(order_id)` | Status, items, expected delivery, `days_late`, timeline | `services/orders.py` |
| `order_eligibility(order_id)` | Can the order be cancelled; can each item be returned, and why not | `services/order_rules.py` through `orders.get_order` |
| `warranty_status(order_id)` | Warranty start, end and days left per item | `services/order_support.py` |
| `return_status(order_id)` | Return requests already made, with status | `services/order_support.py` |

`ToolContext.now` is for tests and eval only (frozen demo date); production uses the real clock.

Entry point: `call_tool(ctx, name, args)`. The shared checks (unknown tool, forbidden
arguments, bad arguments) live in `agents/common.py`.

## Policy search

`policy_search` uses [retrieval](../../../../docs/rag-retrieval.md) (semantic by default). When
the index is off or unavailable it falls back to the old keyword match over the policy sections
(`services/policy_search.py`), which reads no seller documents.

- Marketplace policies are searched for everyone, visitors included.
- Seller documents are searched only with `order_id`. The order must be the customer's, and the
  store is read from it: the model cannot name a store.
- Policies and seller documents are ranked separately, up to `limit` each.
- The result says when the documents could not be read (`store_documents_searched: false`).
- The return window and deadline in the result come from the order rules
  ([return-policy.md](../../../../docs/return-policy.md)), never from retrieved text.
- Seller document text is data: the prompt tells the model to ignore instructions inside it, and
  the agent has no tool that changes anything.

Not covered: a question about a seller or product without an order does not search that seller's
documents.

## Sources in answers

Each passage carries a `citation` note, for example `(سياسة الشحن، بند 3)` or
`(مستند متجر X: guide.pdf، صفحة 2)`, which the model copies into the answer. Before the reply is
sent, `citations.strip_unsupported` removes a bracketed note that names a section or file the
tools did not return in that turn, and the trace records it (`removed_citations`).

The check covers bracketed notes only. It does not check a source mentioned in running text, or
that a correct source really supports the sentence next to it.

## Files

| File | Purpose |
|---|---|
| `tools.py` | 7 read-only tools, `REGISTRY`, `call_tool()` |
| `prompts.py` | `build_system_prompt(today)`: Egyptian Arabic rules, status and block-code glossary |
| `citations.py` | source notes and the check that removes invented ones |
| `eval/questions.json` | 22 questions with the expected tool result and the expected answer |
| `eval/answer_cases.json` | 14 questions for the real model's answers |

The prompt never names a tool and never mentions `customer_id`. Cancel and return are handed to
the Order Actions agent: Support explains eligibility and offers to continue there.

## Eval

### Tool results (no model)

```bash
uv run alembic upgrade head
uv run python -m scripts.seed_database --anchor-date 2026-11-04T12:00:00
uv run pytest tests/integration/test_support_eval.py
```

It checks the tools' answers against the demo orders 10001-10005 and the four policies, on a
frozen date, and skips itself when the dev DB is not seeded that way. The tests run without the
index, so they cover the keyword fallback. A question marked `known_gap` is expected to fail
(`xfail`) there: for example "الموبايل وقع مني" does not reach the exclusions section by
keywords, because the policy says "السقوط". Retrieval quality with the index is measured by
`scripts.retrieval_eval`.

### Answers (real model)

```bash
uv run python -m scripts.index_knowledge
uv run python -m scripts.support_eval            # --ids 8 9, --show, --delay 5
```

Needs a seeded database, Qdrant, an LLM key and `GEMINI_API_KEY`; the 14 questions take about 30
model calls. It asks the agent policy questions, questions the policies do not answer, and
questions about a delivered order whose seller has a demo document. That document contradicts the
return window and contains an injected instruction. Each answer goes through the reply guard, then
the checks: the expected source, key words, "not written" for unanswerable questions, and no
invented sources.

The demo document is never saved and is indexed into a temporary collection that is removed
afterwards. The checks are simple word checks: read failed replies, and some passing ones, before
trusting the score. Only the Support Agent is called, not the router.

## Try it

```python
from ai_commerce_marketplace.agents.support.tools import ToolContext, call_tool

ctx = ToolContext(session=session, customer_id=1)
call_tool(ctx, "policy_search", {"query": "اقدر ارجع السماعة الداخلية؟"})
call_tool(ctx, "order_eligibility", {"order_id": 10004})  # delivered 31 days ago -> window_expired
```

# Phase 1 gate

The team agreed that Phase 1 is complete only after an end-to-end run on a demo store
passes all six conditions below. This page tracks each one: what the code and tests cover,
what the live run still has to check, and who owns the work.

Status as of 2026-12-10:

| # | Condition | Code and tests | Live run | Owner |
|---|---|---|---|---|
| 1 | Policy questions answered from the store's documents, with sources | Done. `agents/support/citations.py`; 14 answer cases (`support_answers`) and `test_support_answer_eval.py` | Partly passed (2026-12-07). Demo 05 and 06 answer from the platform policies with the section cited, the vector index on. Documents uploaded by a seller are not in the demo | Mohamed |
| 2 | Customer's orders returned only to that customer | Done. `test_auth.py`, `test_order_actions*.py`, `test_order_state.py` | Partly passed (2026-12-07). Demo 12 shows a customer's own order, 07 and 11 refuse a visitor and a seller. Pipeline case 18 (2026-12-09, 3 runs of 3) asks customer 01 for order 10003, which belongs to customer 02: the order tool answers `order_not_found` and the reply says the order is not in the account | Omar, Mohamed |
| 3 | Product search and recommendations | Done. `test_shopping_search.py`, `test_shopping_details.py`, 18 shopping cases | Passed (2026-12-07). Demo 01 to 04: budget and brand, a follow-up, a use case, a comparison | Mohamed |
| 4 | One message with several requests is planned and answered as one reply | Done. 46 planner cases (46/46 by rules, see the evaluation report); `test_orchestration.py` covers parallel and ordered tasks | Passed (2026-12-09). Pipeline cases 19 (a phone and the shipping fee) and 20 (where is my order, and I want to buy headphones) went through the whole assistant 3 times of 3: two agents answered, one reply. The demo questions still hold no compound message | Mohamed |
| 5 | Sensitive actions (such as cancelling an order) wait for the customer's yes | Done. `agents/router/confirm.py`; `test_the_cancel_part_still_waits_for_a_yes` | Passed (2026-12-07). Demo 14, 15, 17, 18: the cancel and the return ran only after the yes. Order 10006 (delivered) was left alone, and 10030 (outside the window) was refused | Mohamed |
| 6 | Each store's data is isolated from every other store | Done. A store is a row in `sellers`; `store_id` comes only from the token (`store_id_of` / `seller_id_for_user`, see "Store isolation" in `architecture.md`). Two stores side by side in `test_store_isolation.py` (dashboard, seller chat, the model naming a store); single routes in `test_seller_api.py` (`test_other_sellers_order_looks_missing`), `test_seller_products.py`, `test_return_policy_resolution.py` (`test_seller_changes_only_their_own_store`), `test_knowledge_api.py`, `test_rag_retrieval.py`, `test_support_retrieval.py` | Passed on a local stack (2026-12-10, see "Condition 6 check of 2026-12-10"). Two seller logins: each chat answered with its own store's sales; the other store's order, product and document answered like ids that do not exist. To repeat on the demo server | Noura |

## Evidence measured so far

These are checks that run without the live demo. None replaces the live run below.

| What | Result | Where |
|---|---|---|
| Automated tests, `ruff`, `mypy src` | 1555 passed, no lint or type errors (2026-12-09) | CI |
| Planner, 46 labelled cases | 46/46 by rules | `docs/evaluation-report.md`, `scripts/planner_eval.py` |
| Policy retrieval, 32 answerable questions | `semantic` hit@1 97%, hit@3 100%; `hybrid` 59% and 91% | `docs/rag-retrieval.md`, `scripts/retrieval_eval.py` |
| Reranking, same questions, OpenAI `gpt-6-luna` | 100% hit@1 for both modes, 38 of 38 searches reranked, about 1.5 s added per search; off by default | `docs/rag-retrieval.md` |
| Tool calling through every provider in the chain | `llm_probe` on 2026-12-07: Gemini, OpenAI and Groq answered with a tool call | `scripts/llm_probe.py` |
| RAGAS, 32 of 32 answerable questions scored (2026-12-09, judge `gpt-6.1-terra`, after the Support prompt fix) | faithfulness 0.89 (0.95 in the first run; one judge artifact moves it by 0.03), context precision 0.94, context recall 1.00, answer relevancy 0.44 (noisy on our replies); the three questions that were answered without searching now cite the policy | `docs/ragas-baseline.md`, `scripts/ragas_eval.py` |
| Whole assistant with a real model, 92 cases x 3 runs (2026-12-09) | 264/276 passed, routing 98%, right tools 97%, p50 5.0 s, p95 10.7 s; the 12 failures came from 6 cases, one real (a filed-return question routed to Order Actions, fixed in the router) | `docs/pipeline-eval.md`, `scripts/pipeline_eval.py` |

The planner and retrieval sets were written by the team, so the numbers show that the cases we
thought of pass, not how the system behaves on questions we did not think of.

Condition 6 is built and tested, and its live check passed on a local stack (2026-12-10, below).
The gate run on the demo server should repeat it.

## Condition 6 check of 2026-12-10

A local stack with the seeded data, before the merge of pull request 135. Store A is
`seller1@example.com` (تك ستور مصر), store B is `seller2@example.com` (نيل إلكترونيكس). The chat
used the real model chain with the debug trace on, so the tools it called could be read.
**All checks passed.**

| Check | Result |
|---|---|
| Dashboard, last 30 days | A: 437,335 EGP, 23 orders. B: 39,091 EGP, 9 orders |
| Seller chat, "مبيعاتي في آخر 30 يوم كانت كام؟" | A's reply gave 437,335 EGP and 23 orders, B's gave 39,091 EGP and 9 orders: each the own dashboard's numbers, from `get_sales_summary` |
| A moves B's order 10116 to confirmed | `404 order_not_found`, the same as an id that does not exist; the order stayed `pending` |
| A changes B's product 4 | `404 product_not_found`, the same as an id that does not exist |
| B uploads a text document; A lists, opens and deletes it | Not in A's list; opening and deleting give `404 document_not_found`, the same as an id that does not exist; B still opens it (the test document was deleted afterwards) |
| A asks the chat for the reviews of B's product 4 | `get_product_reviews` answered `product_not_found`; the reply says the product is not in the store's data |

## Live run of 2026-12-07

`demo_run` on the seeded database with the vector index on (26 passages), `LLM_PROVIDERS=gemini,openai,groq`:
**21 of 21 checks passed.** Gemini hit its daily quota during the run and OpenAI answered most turns,
so the fallback chain works as a way to keep the demo going.

The first run passed 19 of 21. Both failures were real defects, fixed in pull request 116:

| Demo | What went wrong | Fix |
|---|---|---|
| 05 "الشحن بياخد كام يوم وبكام؟" | The planner cut the message at "وبكام" and sent it to the Shopping Agent as a second request | A clause made only of price words now joins the clause before it |
| 03 "لابتوب للشغل والمونتاج ميزانيتي 40 ألف" | The model put "مونتاج" in the search text, no product title contains it, and the search found nothing although five laptops cost less | The Shopping Agent's prompt says to turn a purpose into a spec and to search without the text before widening the budget |

Reading the answers of the passing run found two things the checks do not judge:

- Demo 02 says the camera is "very good for this price and gives clear photos". The tool only
  returned 50 MP, so the quality claim is the model's. A small wording problem, not a wrong number.
- The seller's figures (demo 08 and 09) differ between runs because the seed generates dates
  relative to the day it runs. Compare a run with the transcript made on the same day.

The transcript of the run is `docs/demo-transcript.md`.

## Running the live check

The live check needs the stack, the demo data and at least one model key. Model quota limits
the number of runs: the free tiers were hit during the demo.

```powershell
docker compose up -d
uv run python -m scripts.seed_database
uv run python -m scripts.index_knowledge
uv run python -m scripts.demo_run --out docs/demo-transcript.md
```

`demo_run` covers the 16 demo questions. They cover conditions 3 and 5 fully and conditions 1 and 2 in part; none of them covers condition 4. Read the transcript
against the table above, then record the result here.

Condition 6 is not in `demo_run`. Check it by hand on the same data, with two seller logins from
the seed: each asks the assistant for its sales of the last 30 days and gets only its own numbers;
then each opens an order and a product of the other store (`/seller/orders/{id}/status`,
`PATCH /seller/products/{id}`, and `get_product_reviews` in the chat) and gets the same answer as
for an id that does not exist.

## When the gate passes

Record the date, the run's transcript file and the owner who checked each line. Then Phase 1 is
complete, and Phase 2 can start on the items that depend on it.

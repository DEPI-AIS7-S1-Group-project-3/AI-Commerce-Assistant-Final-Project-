# Phase 1 gate

The team agreed that Phase 1 is complete only after an end-to-end run on a demo store
passes all six conditions below. This page tracks each one: what the code and tests cover,
what the live run still has to check, and who owns the work.

Status as of the last update:

| # | Condition | Code and tests | Live run | Owner |
|---|---|---|---|---|
| 1 | Policy questions answered from the store's documents, with sources | Done. `agents/support/citations.py`; 14 answer cases (`support_answers`) and `test_support_answer_eval.py` | Pending. Needs the index (`QDRANT_URL` and `GEMINI_API_KEY`); without it the answers come from keyword search | Mohamed |
| 2 | Customer's orders returned only to that customer | Done. `test_auth.py`, `test_order_actions*.py`, `test_order_state.py` | Pending | Omar, Mohamed |
| 3 | Product search and recommendations | Done. `test_shopping_search.py`, `test_shopping_details.py`, 18 shopping cases | Pending | Mohamed |
| 4 | One message with several requests is planned and answered as one reply | Done. 46 planner cases (46/46 by rules, see the evaluation report); `test_orchestration.py` covers parallel and ordered tasks | Pending | Mohamed |
| 5 | Sensitive actions (such as cancelling an order) wait for the customer's yes | Done. `agents/router/confirm.py`; `test_the_cancel_part_still_waits_for_a_yes` | Pending | Mohamed |
| 6 | Each store's data is isolated from every other store | **Not started.** The only trace is the `tenant_id` field reserved in `adapters/models.py`. No tenant context, no filtering, no tests | Blocked until done | Karim |

Condition 6 blocks the gate. Until it is built, two stores on the same database can see each
other's products, orders and documents.

## Running the live check

The live check needs the stack, the demo data and at least one model key. Model quota limits
the number of runs: the free tiers were hit during the demo.

```powershell
docker compose up -d
uv run python -m scripts.seed_database
uv run python -m scripts.index_knowledge
uv run python -m scripts.demo_run --out demo-transcript.md
```

`demo_run` covers the 16 demo questions, which include conditions 1 to 5. Read the transcript
against the table above, then record the result here. Condition 6 needs its own check once it
exists.

## When the gate passes

Record the date, the run's transcript file and the owner who checked each line. Then Phase 1 is
complete, and Phase 2 can start on the items that depend on it.

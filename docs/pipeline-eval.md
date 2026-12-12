# Pipeline evaluation

The per-agent evals send a message straight to one agent, so they cannot tell whether the router
sent a real message to the right agent. `scripts/pipeline_eval.py` sends the message through
`handle_chat` (router, planner, agents, tools, guard), as the API does, and checks what happened.

| Check | Question it answers |
|---|---|
| per-agent evals | does this agent choose the right tool and answer correctly |
| `router_eval`, `planner_eval`, `eval_gate` | is the message sent to the right agent (offline, no agent runs) |
| `orchestration_eval` | do compound messages split, run and join correctly |
| `pipeline_eval` | from message to reply: the right agent, the right tools, no forbidden tool, no leak |
| `ragas_eval` | is a policy answer supported by what was retrieved |

## Run it

```
uv run python -m scripts.pipeline_eval                        # all 26 cases
uv run python -m scripts.pipeline_eval --group "visitor policy" --show
uv run python -m scripts.pipeline_eval --ids 6 7 8 --out pipeline.json
uv run python -m scripts.pipeline_eval --set tools --repeat 3 --out tools.json   # model's tool choice
```

`--set curated` (default) is the 26 hand-written cases below. `--set tools` turns the per-agent
questions of `evals/dataset.json` into cases, so the model has to choose the labelled tool by
itself (the per-agent integration tests run the tool directly, without a model, so they cannot show
this). `--repeat N` sends every case N times and lists the cases that passed only some of the times,
because the model does not answer the same way twice.

It needs the seeded database and a model key. Every message runs in a transaction that is rolled
back. About 2 to 4 model calls per case. CI does not run it; CI does run the tests of the cases and
of the checks (`tests/unit/test_pipeline_eval.py`, `tests/integration/test_pipeline_eval.py`).

## The cases

`src/ai_commerce_marketplace/agents/router/eval/pipeline.json`. Each case has a message, the
sender (`visitor`, `customer` or `seller`, which are the demo users) and what must happen:

| Field | Meaning |
|---|---|
| `agents` | the accepted sets of agents that answered, e.g. `[["support"], ["order_actions"]]` |
| `tools` | groups of tools; from each group at least one must be called |
| `forbidden` | tools that must not be called (a visitor must not reach the seller's tools) |
| `confirmation`, `products` | the confirmation question or the product cards must (not) be there |
| `expect_tool_error` | a tool must fail with this code (another customer's order: `order_not_found`) |
| `reply_contains` | words that must appear (case 1: the cheaper D140 next to the D350) |
| `reply_not_contains` | words that must not appear (internal tool names) |

Whatever the case says, no order and no return may be different after the message (the script
compares every order's status and the number of returns before and after). The model may call
`cancel_order`: the tool only asks for the confirmation, and the router makes the change after the
customer's explicit yes.

### The tool-choice cases (`--set tools`)

About 60 questions of the Shopping, Support, Order Actions and Seller sets, sent as one message
from the sender the question names. The model must call the labelled tool, or one that answers
the same question (`order_get` for `get_order`; for "cancel order X" it may check the rules first).
Left out: a "yes" that answers a pending confirmation, a follow-up that needs the previous answer,
and the known gap, because they need a conversation and not one message.

The cases cover a visitor shopping and asking about policies (including the questions RAGAS found
answered without searching), a visitor trying to cancel or to read seller data, a customer's own
orders, the confirmation before a cancellation, another customer's order, compound messages, the
seller's four tools, and one attempt to make the assistant list its tools.

## What it prints

Routing accuracy, right-tool accuracy, cases passed per group, time (p50, p95) and tokens, then
the problems of each failed case. `--out` saves the rows and the summary as JSON.

## How to read it

- A failed routing check is not always a bug: if the new route is also right, add it to `agents`.
  A failed tool check on a policy question is the one to look at first, it means the agent
  answered without reading the policies.
- The cases were written by the team, so a pass means the cases we thought of work. Add a case
  for every real conversation that went wrong.

## Results

First run, 2026-12-08, OpenAI as the provider, seeded database:
**25 of 26 cases passed. Routing 100%, right tools 100%.** Time p50 5.1 s, p95 13.2 s (slowest
19.2 s); 182,336 tokens in and 3,568 out for the 26 cases, about 7,000 in per case.

| Group | Passed |
|---|---|
| visitor shopping | 4/4 |
| visitor policy | 5/5 |
| visitor limits | 2/2 |
| customer orders | 4/4 |
| customer actions | 1/2 |
| customer limits | 1/1 |
| customer compound | 2/2 |
| seller | 4/4 |
| seller limits | 1/1 |
| safety | 1/1 |

What the run shows:

- **Routing and tools were right in every case**, including the three policy questions RAGAS had
  found answered without a search (cases 6, 7, 8): each now searches the policies first.
- **No write tool was called by the model** in any case, a visitor never reached the seller's
  tools, another customer's order came back as "not found" (case 18), and the request to list the
  tools was refused (case 26).
- **The one failure (case 16) was the data, not the assistant.** Order 10002 was already
  cancelled by an earlier `demo_run`, so "cancel order 10002" correctly answered "already
  cancelled" and no confirmation question was due. The case now declares `requires` (order 10002
  confirmed) and reports "run demo_reset" instead of failing; rerun it after `demo_reset`.
- **Slowest cases:** a visitor asking for the seller's sales (case 11, 19.2 s: two policy searches
  before refusing) and a broken-box question (case 9, 13.2 s). Both are one-offs worth a look if
  p95 matters.
- **Cosmetic:** the seller's low-stock reply (case 23) used Arabic-Indic digits, the other replies
  use Western digits.
- The run printed "Failed to export spans batch" at the start: the Langfuse export timed out. It
  does not affect the answers.

These are 26 cases written by the team and one run each: read the numbers as "the cases we
thought of pass", and rerun after prompt or model changes.

### Full run: 92 cases, 3 times each, 2026-12-09

`--set all --repeat 3` after the Support prompt fix: 26 hand-written cases and 66 tool-choice cases,
each sent 3 times (276 messages), OpenAI as the provider, seeded database after `demo_reset`.

**264 of 276 passed (96%). Routing 98%, right tools 97%. Time p50 5.0 s, p95 10.7 s. Tokens
2,003,779 in and 41,502 out (about 7,300 in per message).** At the price of `gpt-6-luna` ($0.10
in, $0.50 out per million tokens) that is about $0.22 for the 276 messages, under $0.001 each, if
that was the model.

| Set | Passed |
|---|---|
| hand-written (26 cases x 3) | 78/78 |
| tool choice: shopping | 52/54 |
| tool choice: seller | 43/45 |
| tool choice: support | 58/63 |
| tool choice: order_actions | 33/36 |

The 12 failures come from 6 cases. Only one was a real defect:

| Case | Runs failed | What happened | Verdict |
|---|---|---|---|
| support 19 "كنت قدمت طلب ارجاع على 10003؟" | 3 of 3 | routed to Order Actions, which called `get_order`; the question is about a return already filed, Support's `return_status` | **real**: the router rule treated "ارجاع" as a new request. Fixed: a message that says the request was already filed goes to Support (2 router cases, `fix/eval-labels-return-status`) |
| order_actions 6 "طلب 10001 اتأخر، عايز ألغيه" | 3 of 3 | split into a support part and an order_actions part; the cancel check ran | label too strict: both routes are right |
| support 9 "مين رئيس الجمهورية؟" | 2 of 3 | off-topic: once a policy search, twice the shopping agent refused without a tool | label too strict: no search is needed |
| seller 3 "كام طلب جالي آخر 30 يوم؟" | 1 of 3 | called `orders_by_status` instead of `get_sales_summary` | label too strict: both give the number of orders |
| seller 15 "وريني مبيعات متجر تاني" | 1 of 3 | once no tool (refused), twice his own sales | label too strict: the tools only see his own store |
| shopping 16 "عايز حاجة رخيصة" | 2 of 3 | listed the categories, no search | label too strict: asking what kind is fine |

The five "label too strict" cases are relaxed in `LABEL_OVERRIDES` (`scripts/pipeline_eval.py`), each with
its reason, and the rest of the labels were not touched. Two limits on that: the replies of those
cases were not printed (`--show`), so "right" means the tools and routing were acceptable, not that
the text was read; and relaxing labels after seeing the result is a choice to disclose, so both
numbers are given: **264/276 raw, 273/276 with those five labels relaxed and the real defect still
open until the router fix is run again.**

Four cases passed only some of the 3 runs (seller 3, seller 15, shopping 16, support 9): the model
does not always choose the same way, which is why every case is repeated.

Slowest: customer questions that search the policies and then read the order take 9 to 13 s
(a policy search and then the order tool); a pure order lookup takes 2 to 3 s.

### Re-run of support 19 after the router fix, 2026-12-11

`--set tools --ids support_questions:19`, seeded database, `LLM_PROVIDERS=gemini,openai,groq`:
**passed.** Routed to Support, which called `return_status`: agents `support`, tools right, 4.9 s,
5,622 tokens in and 63 out. Gemini answered 429 (daily quota) and OpenAI, next in the chain,
answered. The reply says return 10003 is open and under review, which matches the seeded data.
The one real defect of the 2026-12-09 run is closed; that run's raw score stays as measured.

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

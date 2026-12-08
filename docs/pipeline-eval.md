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
```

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

Whatever the case says, `cancel_order` and `request_return` are never allowed: the model only
asks, the router runs them after the customer's explicit yes.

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

Not run yet. After the first run with a real key, paste the summary here with the date and the
model chain (`LLM_PROVIDERS`), and note what each failed case turned out to be.

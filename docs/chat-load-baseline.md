# Chat load test and routing on OpenAI

Run on 2026-12-08 with OpenAI `gpt-6-luna` as the only model provider (`LLM_PROVIDERS=openai`),
on one laptop (8 CPU threads), with one app container next to the demo database and Qdrant.

## Chat route under load

`uv run python -m scripts.load_test --chat --base-url http://127.0.0.1:8001 --requests 50 --concurrency 5`

| Chats | OK | Errors | p50 | p95 | p99 | Chats/s | Status codes |
|---|---|---|---|---|---|---|---|
| 50 | 50 | 0 | 3.70 s | 6.13 s | 7.11 s | 1.21 | 200 x50 |

- The 10 questions it cycles through are in `CHAT_MESSAGES` (`scripts/load_test.py`): shopping,
  policies, a greeting, and two-part requests. Each chat is a new conversation.
- The app ran with `ASSISTANT_RATE_LIMIT_PER_MINUTE=0`: with the normal limit (20 per minute per
  user or IP) a load test from one address gets 429 after the 20th message.
- Tracing was off for the run, so the 50 chats are not in Langfuse. One chat used about 5.4k
  tokens in the traced runs, so the run used about 270k tokens: about $0.03 at $0.10 per million
  input and $0.50 per million output tokens.
- Compare: the read routes answer in 65 ms at p50 (`docs/load-baseline.md`). A chat takes about
  60 times longer, and almost all of it is waiting for the model. More app processes help only
  until the model provider's own rate limit is reached.
- Each chat is saved, so the run added 51 conversations (with the warm-up chat) to the demo
  database. `scripts.demo_reset` puts the demo data back.

## Routing with the model

The keyword rules decide most messages without a model. These runs score the model on the same
labelled messages.

| Run | Result | Model calls |
|---|---|---|
| Planner, `--mode hybrid` (the app's default) | 46/46 | 3 |
| Planner, `--mode llm` (model for every message) | 44/46 | 45 |
| Router (`scripts.router_eval`): 27 decided by rules, 6 by the model | 33/33 | 6 |

The two planner misses in `llm` mode:

- `عايز موبايل وكمان الغي طلب 10001` (a product and a cancellation): the model kept it as one
  request instead of two.
- `طلبي 10001 اتأخر وعايز اكنسله` (late order, then cancel): the model made the cancellation wait
  for the support answer; the label runs both at once.

Hybrid mode is what the app uses (`PLANNER_MODE=hybrid`), and it got every case right with 3
calls, so these misses do not reach customers today. They are the reason not to switch to `llm`.

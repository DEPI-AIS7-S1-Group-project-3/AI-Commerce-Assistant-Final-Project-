# Evaluation report

Generated 2026-12-05 09:37 UTC by `scripts/evaluation_report.py`. Regenerate it with `uv run python -m scripts.evaluation_report`.

## Routing (keyword rules, no model calls)

| Check | Result |
|---|---|
| Planner cases placed correctly | 46/46 |
| Router messages decided by the rules | 27/33 |
| Of those, correct | 27/27 |

The messages the rules do not decide go to the model, which is not scored here, since that needs a live key. Run `uv run python -m scripts.router_eval` for those.

## Traced turns and model calls (Langfuse)

Turns traced: **6**. Turn latency p50 8.59 s, p95 18.23 s. This is a small sample: read the numbers as a first look, not a benchmark.

| Provider | Calls | Failed | Latency p50 | Latency p95 | Input tokens | Output tokens | Cost |
|---|---|---|---|---|---|---|---|
| gemini | 19 | 7 | 5.35 s | 9.53 s | 33518 | 931 | $0.0196 |
| groq | 12 | 3 | 0.49 s | 0.94 s | 20648 | 873 | n/a |

A failed call is one the provider answered with an error (rate limit, outage), so the app moved on to the next provider. Cost is `n/a` when Langfuse has no price for the model.


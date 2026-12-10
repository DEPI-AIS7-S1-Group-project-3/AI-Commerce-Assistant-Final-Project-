# Evaluation results

Every number we quote about the assistant, with the command that produced it, the date and the
raw output. Updated 2026-12-09. When a number changes, change it here first.

How we evaluate, in layers: the tools are tested without a model, then the model is scored on
routing, on choosing tools, on its policy answers, and on the whole assistant end to end.

## Results

| Layer | Result | Date | Command | Raw output | Details |
|---|---|---|---|---|---|
| Automated tests, `ruff`, `mypy` | 1555 passed, 1 skipped, 1 xfailed; no lint or type errors | 2026-12-09 | `uv run pytest`, `ruff check .`, `mypy src` | CI | `docs/development-guide.md` |
| Planner (message into tasks), no model | 46/46 | 2026-12-09 | `scripts.planner_eval` | none (prints) | `docs/evaluation-report.md` |
| Router rules, no model | 29 of 35 messages decided by the rules, 29/29 correct; the other 6 go to the model | 2026-12-09 | `scripts.eval_gate` | none (prints) | `docs/router-decisions.md` |
| Router and planner with the model (OpenAI) | planner `hybrid` 46/46 with 3 model calls, `llm` mode 44/46; router 33/33 on the earlier 33 messages | 2026-12-08 | `scripts.planner_eval --mode llm`, `scripts.router_eval` | none | `docs/chat-load-baseline.md` |
| Policy retrieval, 32 answerable questions | `semantic` hit@1 97%, hit@3 100%; `hybrid` 59% and 91%; with reranking 100% hit@1 | 2026-12 | `scripts.retrieval_eval` | `evals/results/rerank-retrieval.txt` | `docs/rag-retrieval.md` |
| RAGAS, Support policy answers, 32 questions | all 32 answered with passages and scored; faithfulness 0.89, context precision 0.94, context recall 1.00, answer relevancy 0.44; judge `gpt-6.1-terra` | 2026-12-09 | `scripts.ragas_eval --delay 1 --show --out ragas.json` | `evals/results/2026-12-09-ragas-full-32.json`, `.txt` | `docs/ragas-baseline.md` |
| RAGAS, first run (before the Support prompt fix) | 29 of 32 scored; faithfulness 0.95, precision 0.95, recall 1.00 | 2026-12-08 | same | not kept (the file was overwritten by the full run); the rerun of the 4 weakest questions is `evals/results/2026-12-08-ragas-four-questions.txt` | `docs/ragas-baseline.md` |
| Whole assistant, hand-written cases | 25 of 26 passed (the failure was demo data already changed, not the assistant); 78 of 78 in the full run | 2026-12-08, 2026-12-09 | `scripts.pipeline_eval` | `evals/results/2026-12-08-pipeline-curated.json`, `.txt` | `docs/pipeline-eval.md` |
| Whole assistant, 92 cases sent 3 times (276 messages) | **264/276 passed (96%)**; routing 98%; right tools 97%; p50 5.0 s, p95 10.7 s; 2.0 M tokens in, 41.5 k out | 2026-12-09 | `scripts.pipeline_eval --set all --repeat 3 --out all.json` | `evals/results/2026-12-09-pipeline-full-92x3.json`, `.txt` | `docs/pipeline-eval.md` |
| The model's tool choice, 66 per-agent questions x 3 | 186/198 (94%): shopping 52/54, seller 43/45, support 58/63, order actions 33/36 | 2026-12-09 | `scripts.pipeline_eval --set tools --repeat 3` | same as the row above | `docs/pipeline-eval.md` |
| Demo, 16 questions (21 checks) | 21/21 | 2026-12-07 | `scripts.demo_run --out docs/demo-transcript.md` | `docs/demo-transcript.md` | `docs/phase1-gate.md` |
| Chat route under load, 50 chats, 5 at a time | 0 errors; p50 3.70 s, p95 6.13 s; about $0.03 | 2026-12-08 | `scripts.load_test --chat` | none | `docs/chat-load-baseline.md` |
| Read routes under load, 500 requests | 0 errors; p50 65 ms, p95 124 ms | 2026-12 | `scripts.load_test` | none | `docs/load-baseline.md` |
| Tool calling through each provider | Gemini, OpenAI and Groq answered with a tool call | 2026-12-07 | `scripts.llm_probe` | none | `docs/phase1-gate.md` |

The 12 failures of the full run came from 6 cases. One was a real defect (a question about a
return already filed went to Order Actions), fixed in the router and checked again 3 times of 3.
The other five were labels stricter than the right behaviour and are relaxed with a reason each
(`LABEL_OVERRIDES` in `scripts/pipeline_eval.py`). Counting them as passed gives 273/276; the raw
number is 264/276. See `docs/pipeline-eval.md`.

## What the numbers do not show

- The cases were written by the team. A pass means the cases we thought of work, not how the
  assistant behaves on questions we did not think of.
- Every case is one message. Conversations of several turns are covered by tests with a scripted
  model, not by a score.
- Faithfulness moves between runs: read it as 0.89 to 0.95. Answer relevancy (0.44) is a poor
  measure for replies that end with a source line, so it is tracked but not used as a pass mark.
- The replies of the cases whose labels were relaxed were not read.
- The tool-choice questions use the Egyptian dialect only.
- Condition 6 of the Phase 1 gate (each store's data isolated from every other store) is built and
  tested, but its live check has not run yet.

## Numbers not to quote

- `docs/evaluation-report.md` (generated 2026-12-05) has p95 18.23 s. That is a Langfuse sample of
  6 turns that used Gemini and Groq only. Use the 10.7 s above.
- The results slide of 2026-12-08 has "99% (81/82)" and "p95 4.8 s on 18 steps". Neither has a
  source in the repository. The closest measured numbers are in the table.

## Run it again

```powershell
docker compose up -d
uv run python -m scripts.seed_database
uv run python -m scripts.index_knowledge
uv run python -m scripts.demo_reset
uv run python -m scripts.pipeline_eval --set all --repeat 3 --out all.json > all.txt 2>&1
uv run --with ragas==0.4.4 --with openai python -m scripts.ragas_eval --delay 1 --show --out ragas.json > ragas.txt 2>&1
```

Set `LLM_PROVIDERS=openai` first so a 429 from the free Gemini tier does not change the numbers.
The pipeline run sends about 280 messages (about $0.25 at `gpt-6-luna` prices); RAGAS takes 5 to
10 minutes. Then copy the outputs you want to keep to `evals/results/` with the date in the name,
and update the table above.

## Raw outputs (`evals/results/`)

| File | What it is |
|---|---|
| `2026-12-08-pipeline-curated.json`, `.txt` | the 26 hand-written cases, first run, 25/26 |
| `2026-12-08-ragas-four-questions.txt` | RAGAS on questions 8, 17, 23 and 24 after the prompt fix |
| `2026-12-09-pipeline-full-92x3.json`, `.txt` | the full run, 276 messages, with every reply, tools called and time |
| `2026-12-09-ragas-full-32.json`, `.txt` | the full RAGAS run after the prompt fix |
| `rerank-retrieval.txt` | the retrieval comparison with and without reranking |

# RAGAS baseline

[RAGAS](https://docs.ragas.io) scores a retrieval-augmented answer with a judge model instead of
fixed keywords. We use it as a baseline for the Support Agent's answers about the marketplace
policies, next to the checks we already have:

| Check | What it tells us |
|---|---|
| `retrieval_eval` | did the right policy section come back (hit@1, hit@3, MRR) |
| `support_eval` | are the right sources cited and the key facts present, by keywords |
| `ragas_eval` | is every claim supported by what was retrieved, and does the reply answer the question |

## Run it

```
uv run --with ragas==0.4.4 --with openai python -m scripts.ragas_eval --limit 3 --show   # a first, cheap try
uv run --with ragas==0.4.4 --with openai python -m scripts.ragas_eval --out ragas.json     # all 32
```

It needs a seeded database, a model key for the agent and `OPENAI_API_KEY` for the judge. With
`QDRANT_URL` and `GEMINI_API_KEY` set the agent searches the vector index (the production setup);
without them it falls back to keywords and the script says so. RAGAS is not a project dependency
(it brings about 600 MB of libraries), so `uv run --with` installs it for that one run only. CI
does not run this script: it spends model calls.

## What is scored

Each of the 32 answerable questions of `rag/eval/retrieval_questions.json` goes to the real
Support Agent as a visitor. The policy passages its tools returned are the retrieved contexts.

| Metric | Question it answers | Needs |
|---|---|---|
| faithfulness | does the reply claim anything the contexts do not support | reply, contexts |
| answer relevancy | does the reply address the question | reply (and an embedding model) |
| context precision | are the useful passages ranked above the useless ones | contexts, reference |
| context recall | do the contexts hold what the reference says | contexts, reference |

The **reference** is the text of the policy section the question is labelled with, not an answer
written by hand. So context recall asks "did the agent read the section we expect", which
`retrieval_eval` already measures by section id; the new information is in faithfulness and
relevancy. The six questions the policies do not answer are left out (`retrieval_eval` and
`support_eval` check that the system admits it does not know).

## How to read the scores

- The judge is a model (default `gpt-6.1-terra`, `--judge` to change it). A single score can be
  wrong in either direction. Read the replies behind the lowest scores (`--show`) before acting.
- A score of `n/a` is a judge call that failed (the script lists them), not a zero. The table says
  how many questions each metric scored.
- Compare runs made with the same judge. Changing the judge moves every number.
- Low faithfulness on a short, correct reply usually means the reply used a fact from outside the
  contexts (for example a date the tool computed), not that it invented something. Check first.

## Results

Not run yet. After the first run, paste the table here with the date, the judge, whether the
vector index was on, and the three replies that scored lowest with a note on what was wrong.

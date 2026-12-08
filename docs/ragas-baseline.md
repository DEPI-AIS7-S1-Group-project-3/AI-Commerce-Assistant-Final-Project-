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

First recorded run, 2026-12-08. Judge `gpt-6.1-terra`, default retrieval settings (reranking off),
no keyword-fallback warning was printed, so the agent searched the vector index.

29 of the 32 questions were answered with retrieved passages and scored. One judge call timed out
(question 24, answer relevancy), so that metric scored 28.

| Metric | Mean | Min | Scored |
|---|---|---|---|
| faithfulness | 0.95 | 0.50 | 29/32 |
| answer relevancy | 0.44 | 0.08 | 28/32 |
| context precision | 0.95 | 0.81 | 29/32 |
| context recall | 1.00 | 1.00 | 29/32 |

How to read it:

- **Retrieval is fine.** Precision 0.95 and recall 1.00 agree with `retrieval_eval`: when the agent
  searches, the right section comes back near the top.
- **Faithfulness 0.95 is good, with three replies below 0.7** (below). None of them states a wrong
  policy; each adds a sentence of its own that the passages do not contain.
- **Answer relevancy 0.44 is not a quality score here.** RAGAS asks the judge to rebuild the
  question from the reply and compares embeddings. Our replies end with citation lines and often
  tell a visitor to log in, and the lowest scores fall on replies that do answer the question
  (question 16 scored 0.14 with a correct, cited answer). Track it from run to run, do not use
  it as a pass mark.
- **3 of 32 questions got no passage at all** (questions 8, 17 and 23: the courier is late, how
  long the warranty lasts, who to call when the device breaks). `retrieval_eval` finds the right
  section for the same questions, so the agent answered without calling the policy tool. The run
  did not print those replies. This is the one real finding of the baseline.

Lowest faithfulness, from the replies the script printed:

| Question | Score | What was wrong |
|---|---|---|
| 27 لغيت الأوردر وكنت دافع بالفيزا، فلوسي فين؟ | 0.60 | the reply adds that it cannot see the order and asks to log in; that is the agent's own sentence, not from the policy |
| 9 العلبة وصلتني مكسورة، أعمل ايه؟ | 0.67 | "the order must be delivered and the product returnable per its page" is a condition stitched from three cited sections |
| 7 أعرف منين الأوردر بتاعي وصل لفين؟ | 0.67 | same pattern as 27: the "log in first" sentence is not in the passages |

These readings come from the printed replies, not from the judge's per-claim verdicts.

Cause of the missing passages, from a second run of questions 8, 17, 23 and 24 (the script now
prints the tools called): for questions 8 and 17 a visitor asks about "my device" or "the courier
was late", the agent called the order tool first, got `login_required` and answered only "log in",
without searching the policies. Question 23 did search this time and scored (faithfulness 0.83),
so the behaviour is not stable from run to run: judge a fix over several runs, not one. The
Support prompt now says to search the policies first in these questions and to add the log-in
sentence after the answer (`fix/support-search-first`); rerun the 32 questions to record the effect.

After the prompt change, the same four questions (8, 17, 23, 24) were run again: **4 of 4 were
answered with retrieved passages**. Questions 8 and 17 now give the policy rule first and the
log-in sentence after it. The four-question means (faithfulness 0.68, context precision 0.77,
context recall 1.00, answer relevancy 0.36) are not comparable with the 32-question baseline above;
the full run has still to be repeated.

Question 24 scores faithfulness 0.40 in both runs, and the cancellation policy does say it (section
1: "من غير أي رسوم"). The sentences the judge cannot find in the passages are the reply's own
(the order assistant has to be asked to cancel). Treat that score as the judge, not the answer.

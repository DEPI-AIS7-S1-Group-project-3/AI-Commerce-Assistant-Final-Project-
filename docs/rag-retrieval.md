# RAG retrieval

How a question finds the passages that answer it. The Support Agent's `policy_search` tool uses
it ([agent README](../src/ai_commerce_marketplace/agents/support/README.md)).

## Use

```python
from ai_commerce_marketplace.services import retrieval

result = retrieval.search(session, "معايا كام يوم أرجع المنتج؟", store_ids=[3], limit=5)
for hit in result.hits:
    hit.content, hit.source, hit.section_title, hit.store_name
```

```bash
uv run python -m scripts.search_knowledge "الشحن بكام؟"
uv run python -m scripts.search_knowledge "warranty" --store 1 --mode semantic
```

There is no HTTP endpoint: retrieval is called by server code.

## Modes

| Mode | How it ranks |
|---|---|
| `semantic` (default) | closeness in meaning between the question and the passage (Gemini embeddings) |
| `keyword` | shared words, rarer words counting more (sparse vectors in Qdrant) |
| `hybrid` | both lists merged by reciprocal rank fusion: `1 / (60 + position)` summed |

Each side offers 20 candidates; at most 10 results are returned.

Keyword vectors use the same Arabic handling as the old keyword policy search (normalization,
stopwords, the article dropped, consonant skeletons, a few price and duration synonyms). They
match words and skeletons exactly; unlike that search they have no partial or fuzzy matching.

## Who sees what

- Without `store_ids` only the marketplace policies are searched.
- With `store_ids`, the documents of those stores are added.
- `store_ids` must come from the server (the order or product being discussed), never from the
  customer's text or from the model.
- The filter is applied in Qdrant and again when the matches are read from PostgreSQL.
- `per_scope=True` ranks the policies and the store documents separately, up to `limit` each, so
  one kind cannot push the other out. The Support Agent uses it.

## What a result contains

The index only says which passages match. Text and citation fields (`source`, `section_title`,
`section_no`, `version`, `store_name`, `page_start`, ...) are read from PostgreSQL, so deleted
text is never returned and edited text is returned as it is now. An edited passage is still
*ranked* by its old text until `index_knowledge` runs.

## When something is unavailable

| Problem | Result | `mode` | `degraded` |
|---|---|---|---|
| The question cannot be embedded (quota, network, key) | keyword search on the index | `keyword` | true |
| Qdrant is down, not indexed, or indexing is off | old keyword search, policies only | `policy_keywords` | true |

A question is retried once after a second; indexing waits much longer.

## Relevance limit

The meaning side always finds *something*, also for a question no policy answers.
`RAG_MIN_SIMILARITY` (default `0`, off) drops passages below a similarity. The evaluation prints
whether one value separates answerable questions from the others. It does not limit keyword
matches.

Because of this, an empty result cannot be relied on to mean "the policies do not say". The
Support Agent is told that results are only the closest texts and may not answer the question;
`support_eval` checks that it says so.

## Reranking

The first search ranks each passage alone, by closeness. With `RAG_RERANK=true` the Support
Agent's `policy_search` takes the best `RAG_RERANK_CANDIDATES` (default 8) and an LLM reads the
question next to them and puts the one that contains the answer first. A vector cannot do that:
"can I return it after 20 days?" is close to every returns passage, and only one gives the
number. The best `limit` are then returned as before.

| | |
|---|---|
| Where | `services/rerank.py`, passed to `retrieval.search(reranker=...)` |
| Default | off: it costs one LLM call per search, and two when the order's store documents are searched too (policies and documents are reranked apart) |
| What it can do | change the **order** of passages the search already found. It cannot add, drop or edit one, so the store filter and the database check still decide what may be quoted |
| If the model fails | quota, network or an unusable answer: the first order is kept and the search goes on (`SearchResult.reranked` is `False`) |
| Passage text | comes from sellers' documents, so it is sent as data inside tags with an instruction to ignore anything written in it. The worst a hostile passage can do is move up inside a list it was already in |
| Parallel tasks | the call is made inside the tool call, which holds the tool lock, so another agent's tool call waits for it |

It uses the normal LLM chain (`LLM_PROVIDERS`: Gemini, OpenAI, Groq, OpenRouter) and needs no
other key. Each rerank is one more call next to the agent's own 2 to 3.

**What it measured** (32 answerable and 6 unanswerable policy questions, written by the team).
Run on 2026-12-07 with OpenAI `gpt-6-luna` as the reranker (`LLM_PROVIDERS=openai`) and
`gemini-embedding-2` for the search:

| | hit@1 | hit@3 | MRR | really reranked |
|---|---|---|---|---|
| `semantic` | 97% | 100% | 0.98 | |
| `semantic+rerank` | 100% | 100% | 1.00 | 38 of 38 |
| `hybrid` | 59% | 91% | 0.76 | |
| `hybrid+rerank` | 100% | 100% | 1.00 | 38 of 38 |

All 76 asks gave a usable order, so the scores are the reranker's own, not partly the first
order. The earlier run on free-tier models gave the same scores with 73 of 76 usable (1 empty,
2 stopped after `{"order": [`); the first of those runs, with a 200-token limit and no retry,
reranked only 3 of 38.

**What it costs in time** (the first 10 questions, `semantic`, `limit=5`, same setup):

| | average | slowest |
|---|---|---|
| search only | 0.38 s | 0.64 s |
| search + rerank | 1.91 s | 2.48 s |
| added by the rerank | 1.5 s | 2.1 s |

- Reranking **works**: it lifts `hybrid` from 59% to 100% at hit@1, so the model's order is good.
- On `semantic` it gains one question out of 32 (97% to 100%: q23, "who do I call for repairs?",
  where the repairs section came third). That is within what a set this small can show by chance,
  and it costs a model call and about 1.5 s per search, so `RAG_RERANK` stays off for the policies.
- `hybrid+rerank` is as good as `semantic+rerank`, and `hybrid` is the mode that also finds exact
  words (model numbers, codes). It is the combination to try on store documents, which this set
  does not have: add questions with many similar passages there before turning it on.

An answer that is cut off in the middle of the list (`{"order": [1, 8, 2, 5, 6, `) is not thrown
away: what was ranked before the cut is kept, the rest follows in the first order.

To measure it again:

```bash
uv run python -m scripts.retrieval_eval --rerank > rerank.txt 2>&1           # paid key
uv run python -m scripts.retrieval_eval --rerank --delay 4 > rerank.txt 2>&1  # free tier: wait between calls
```

It adds `semantic+rerank` and `hybrid+rerank` and prints how many searches were really reranked.
If that count is below the number of questions, the model failed on some and the score is partly
the first order. The line `rerank answers:` says why: `empty` = the model sent nothing, even
after one more ask (free models often do; the extra ask costs one more call); `unusable` = text
that was not an order, with a sample that names the provider; `error:<code>` = a provider failure
such as `rate_limited`. Fix that first, then run it again.

## Evaluation

```bash
uv run python -m scripts.retrieval_eval --misses
```

It compares `current` (the old keyword policy search, now only the fallback), `keyword`,
`semantic` and `hybrid` on
`rag/eval/retrieval_questions.json`: 32 questions with the right section and 6 that no policy
answers, mostly Egyptian Arabic with a few in English.

Result on 2026-12-01 (`gemini-embedding-2`, 768 dimensions, seeded policies):

| Method | hit@1 | hit@3 | MRR | empty when no answer |
|---|---|---|---|---|
| `current` | 31% | 53% | 0.43 | 3/6 |
| `semantic` | 97% | 100% | 0.98 | 0/6 |
| `keyword` | 25% | 47% | 0.36 | 4/6 |
| `hybrid` | 59% | 91% | 0.76 | 0/6 |

So `semantic` is the default. Equal-weight fusion lets the weak keyword side move right answers
down. What this set does not test is exact text such as model numbers and product codes in store
documents, where keywords should help; add such questions before choosing `hybrid` or giving the
keyword side a weight.

For `semantic`, correctly answered questions had a top similarity of at least 0.708 and
unanswerable ones reached 0.726. The ranges overlap, so `RAG_MIN_SIMILARITY` stays `0`.

Limits of the set: it is small, covers marketplace policies only (no store documents) and was
written by one person who knew the policy texts. Changing the ranking to fit these questions
would make the numbers meaningless; add new questions before tuning.

This measures retrieval only. The answers built on it are checked by
`uv run python -m scripts.support_eval`.

## Testing

`make test` uses Qdrant's in-memory mode and a fake embedder. With a real server:

```bash
TEST_QDRANT_URL=http://localhost:6333 uv run pytest -q tests/integration/test_rag_retrieval.py
```

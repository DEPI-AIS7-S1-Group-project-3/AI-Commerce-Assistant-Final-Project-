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

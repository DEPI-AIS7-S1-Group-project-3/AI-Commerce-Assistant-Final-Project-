# RAG retrieval

How a question finds the passages that answer it. The Support Agent is **not** connected yet: it
still uses its own keyword search over the marketplace policies.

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
| `semantic` | closeness in meaning between the question and the passage (Gemini embeddings) |
| `keyword` | shared words, rarer words counting more (sparse vectors in Qdrant) |
| `hybrid` (default) | both lists merged by reciprocal rank fusion: `1 / (60 + position)` summed |

Each side offers 20 candidates; at most 10 results are returned.

Keyword vectors use the same Arabic handling as the Support Agent search (normalization,
stopwords, the article dropped, consonant skeletons, a few price and duration synonyms). They
match words and skeletons exactly; unlike that search they have no partial or fuzzy matching.

## Who sees what

- Without `store_ids` only the marketplace policies are searched.
- With `store_ids`, the documents of those stores are added.
- `store_ids` must come from the server (the order or product being discussed), never from the
  customer's text or from the model.
- The filter is applied in Qdrant and again when the matches are read from PostgreSQL.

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

Because of this, an empty result cannot yet be relied on to mean "the policies do not say".

## Evaluation

```bash
uv run python -m scripts.retrieval_eval --misses
```

It compares `current` (the Support Agent's search), `keyword`, `semantic` and `hybrid` on
`rag/eval/retrieval_questions.json`: 32 questions with the right section and 6 that no policy
answers, mostly Egyptian Arabic with a few in English.

Limits of the set: it is small, covers marketplace policies only (no store documents) and was
written by one person who knew the policy texts. Changing the ranking to fit these questions
would make the numbers meaningless; add new questions before tuning.

## Testing

`make test` uses Qdrant's in-memory mode and a fake embedder. With a real server:

```bash
TEST_QDRANT_URL=http://localhost:6333 uv run pytest -q tests/integration/test_rag_retrieval.py
```

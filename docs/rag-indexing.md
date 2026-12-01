# RAG indexing

How the text in PostgreSQL becomes vectors in Qdrant: embedding model, embeddings and storage.
Search and the Support Agent connection are **not** built yet: the assistant does not read the
index.

## What is indexed

| Source | One point per | `scope` |
|---|---|---|
| Current marketplace policies (`policies` table, no upload needed) | numbered section | `platform` |
| Documents sellers upload ([rag-ingestion.md](rag-ingestion.md)) | chunk | `store` |

PostgreSQL stays the source of truth. The index can be deleted and rebuilt at any time.

## Setup

1. In `.env` set `GEMINI_API_KEY` and `QDRANT_URL=http://localhost:6333`.
2. Start Qdrant: `docker compose up -d qdrant`
3. Fill the index: `uv run python -m scripts.index_knowledge` (or `make index`)
4. Check the model on your key: `uv run python -m scripts.embedding_check`

The Qdrant dashboard is at http://localhost:6333/dashboard.

Without `QDRANT_URL` or `GEMINI_API_KEY` indexing is off and everything else works as before.

## When the index changes

| Event | What happens |
|---|---|
| A seller uploads a document | indexed after the response is sent |
| A seller deletes a document | its points are removed after the response is sent |
| Policies are seeded or edited, or a seller is renamed or removed | run `index_knowledge` |
| Indexing failed (quota, network, Qdrant down) | logged; run `index_knowledge` |

An upload or delete never fails because of the index. `index_knowledge` compares the whole
index with the database: it embeds only new or changed text, refreshes changed metadata and
removes points that no longer have a source. If it stops halfway, the saved batches are kept.

## Embeddings

| Setting | Default |
|---|---|
| `EMBEDDING_MODEL` | `gemini-embedding-2` |
| `EMBEDDING_DIMENSIONS` | `768` |

- A passage is sent as `title: <section> | text: <content>`, a question as
  `task: search result | query: <question>`. The model has no task type parameter, so another
  model family needs its own format in `rag/embeddings.py`.
- Up to 100 texts per request. A rate limit or temporary error is retried after 5, 10, 20 and
  40 seconds.
- The collection is named `<QDRANT_COLLECTION>_<model>_<dimensions>`. Changing the model or
  size starts a new, empty collection: run `index_knowledge`. The old one is not deleted.

## Point metadata

| Field | Platform | Store |
|---|---|---|
| `scope`, `source`, `policy_type`, `language`, `section_title`, `section_no`, `content` | yes | yes |
| `version` | yes | |
| `store_id`, `store_name`, `document_id`, `chunk_id`, `chunk_index`, `file_type`, `page_start`, `page_end` | | yes |
| `embedding_hash` (hash of the embedded text) | yes | yes |

## Rules for the search step

- A search for a store must filter on `scope = platform` **or** (`scope = store` **and**
  `store_id = <that store>`). Without the filter, one store's text reaches another's answers.
- The index can lag behind the database (a failed delete). Confirm that a hit still exists in
  PostgreSQL before quoting it.
- Return eligibility never comes from retrieved text ([return-policy.md](return-policy.md)).

## Data sent to Google

Policy sections, document chunks and (later) customer questions are sent to the Gemini API.
Google's terms for unpaid usage differ from paid usage on how submitted data may be used, so
check them before indexing anything that is not demo data.

## Testing

`make test` needs neither Qdrant nor a key: the tests use Qdrant's in-memory mode and a fake
embedder. To run the indexing tests against a real server:

```bash
TEST_QDRANT_URL=http://localhost:6333 uv run pytest -q tests/integration/test_rag_indexing.py
```

These tests show that the right data is indexed. They say nothing about search quality.

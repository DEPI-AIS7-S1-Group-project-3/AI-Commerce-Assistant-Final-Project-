# Development Guide

## First-time setup

```bash
git clone https://github.com/DEPI-AIS7-S1-Group-project-3/AI-Commerce-Assistant-Final-Project-.git
cd AI-Commerce-Assistant-Final-Project-
cp .env.example .env        # Windows PowerShell: Copy-Item .env.example .env
make setup                  # install dependencies
uv run pre-commit install   # one time per machine
make up                     # start PostgreSQL and Qdrant
make migrate                # create all tables
make seed                   # load demo data
make test                   # runs tests (creates ai_commerce_test if missing)
```

## Daily commands

| Command | What it does |
|---|---|
| `make lint` | ruff check, ruff format --check, mypy |
| `make format` | auto-fix with ruff |
| `make test` | start db, create test db if needed, run pytest |
| `make up` / `make down` | start / stop the containers |
| `make index` | bring the vector index up to date ([rag-indexing.md](rag-indexing.md)) |

## Configuration

Settings are read from environment variables or `.env` (see `.env.example`):

| Variable | Purpose | Default |
|---|---|---|
| `DATABASE_URL` | PostgreSQL connection string | required |
| `JWT_SECRET` | signing key for auth tokens | `dev-only-change-me-not-for-production-use` (development only) |
| `CORS_ORIGINS` | allowed frontend origins (JSON list) | `["http://localhost:5173"]` |
| `ENV` | `development` or `production` | `development` |
| `RAG_MAX_FILE_MB` | largest document a seller may upload | `5` |
| `RAG_MAX_DOCUMENTS_PER_STORE` | documents kept per store | `50` |
| `RAG_CHUNK_SIZE` / `RAG_CHUNK_OVERLAP` | chunk length and overlap, in characters | `900` / `150` |
| `QDRANT_URL` / `QDRANT_API_KEY` | vector index; empty URL turns indexing off | empty |
| `QDRANT_COLLECTION` | collection name prefix | `knowledge` |
| `EMBEDDING_MODEL` / `EMBEDDING_DIMENSIONS` | Gemini embedding model and vector size | `gemini-embedding-2` / `768` |
| `RAG_MIN_SIMILARITY` | ignore passages less similar than this ([rag-retrieval.md](rag-retrieval.md)) | `0` |
| `RAG_RERANK` | the LLM reorders the best passages before the Support Agent reads them ([rag-retrieval.md](rag-retrieval.md#reranking)) | `false` |
| `RAG_RERANK_CANDIDATES` | how many passages it reorders | `8` |

Never commit a real `.env` or a real secret. All data in this project is synthetic.

## Resetting your data

Reset the development database (keeps the container):

```bash
make db-reset   # downgrade to base, then upgrade to head
make seed       # reload demo data
```

Full wipe, including the Docker volumes (database and vector index):

```bash
docker compose down -v
make up
make migrate
make seed
```

## Troubleshooting

- `failed to connect to the docker API`: Docker Desktop is not running. Start it and wait for "Engine running".
- `database "ai_commerce_test" does not exist`: run `make test`; the `test-db` target creates it.
- `missing separator` in the Makefile: indentation must be tabs, not spaces.

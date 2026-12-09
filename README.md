# AI Commerce Marketplace

An Egyptian electronics marketplace (mobiles, laptops, audio & accessories), built as the DEPI AIS7 final project (Group 3).

The store and the assistant are both complete and run together:

- **The store:** customers, sellers, catalog, cart, checkout, orders, cancellations and returns, behind a FastAPI backend and a React frontend (Arabic first, English too, light and dark).
- **The assistant (Dokkan Tech assistant):** one chat box backed by four AI agents (Shopping, Support, Order Actions, Seller) and a router. The agents call the same services as the API, and nothing that changes data runs before the customer confirms.

To see it working, follow the [demo runbook](docs/demo-runbook.md).

> All data in this project is synthetic and for demo purposes only.

## Tech stack

| Area | Tools |
|---|---|
| Language | Python 3.12+ |
| Database | PostgreSQL 16 (Docker Compose) |
| ORM / migrations | SQLAlchemy 2.0 (typed, sync) + psycopg 3, Alembic |
| Validation / config | Pydantic v2, pydantic-settings |
| API | FastAPI, Uvicorn |
| Auth | JWT (PyJWT), argon2 password hashing |
| AI | LangGraph (control flow only), our own provider-neutral LLM client with fallback: Gemini, Groq, OpenRouter |
| Frontend | React, Vite, TypeScript, Tailwind, react-query (Arabic RTL, i18n) |
| Tooling | uv, pytest, ruff, mypy, pre-commit, GitHub Actions |

## Getting started

### Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (running)
- [uv](https://docs.astral.sh/uv/) (`pip install uv`)
- Git
- `make` (Windows: `winget install ezwinports.make`)

### Setup

```bash
git clone https://github.com/DEPI-AIS7-S1-Group-project-3/AI-Commerce-Assistant-Final-Project-.git
cd AI-Commerce-Assistant-Final-Project-

cp .env.example .env             # Windows PowerShell: Copy-Item .env.example .env
make setup                       # install dependencies
uv run pre-commit install        # one time per machine
make up                          # start PostgreSQL 16 and Qdrant
make migrate                     # create all tables
make seed                        # load demo data (see docs/demo-data.md for logins)
```

Check that the tables exist:

```bash
docker compose exec db psql -U app -d ai_commerce -c "\dt"
```

You should see 19 tables plus `alembic_version` (15 store tables, two chat tables and two document tables).

### Running the tests

```bash
make test    # starts the db, creates the test database if needed, runs pytest
```

The tests run against a separate database (`ai_commerce_test`) so your development data is never touched.

### Useful migration commands

```bash
uv run alembic upgrade head                          # apply migrations
uv run alembic downgrade base                        # roll everything back
uv run alembic revision --autogenerate -m "message"  # new migration after changing models
uv run alembic check                                 # models and DB must match
```

## Running the API

```bash
uv run uvicorn ai_commerce_marketplace.api.main:app --reload
```

Interactive docs (OpenAPI): http://localhost:8000/docs
Full endpoint reference: [docs/api-contracts.md](docs/api-contracts.md)

## The AI assistant

One endpoint, `POST /assistant/chat`, one chat box in the frontend. Behind it:

```
message -> prepare -> confirm? -> route -> agent -> guard -> persist -> reply
```

| Agent | Who can use it | What it does (tools) |
|---|---|---|
| Shopping | visitor, customer | search, compare, reviews summary, product details (5 tools) |
| Support | visitor, customer | policies, order status, warranty, return status (7 tools) |
| Order Actions | customer | cancel and return with eligibility checks (6 tools) |
| Seller | seller | own sales, top products, stock, returns, reviews (7 tools) |

How it stays safe and predictable (details in [docs/router-decisions.md](docs/router-decisions.md)):

- **Role comes from the token.** A visitor gets Shopping and Support, a customer adds Order Actions, a seller gets only the Seller agent, and it reads only that seller's own data.
- **Rules first, model second.** Plain keyword rules route most messages; the model is asked for a one-word label only when the rules cannot decide.
- **Compound messages.** "A phone under 10000, and how much is shipping?" is planned into tasks, one per agent; independent tasks run together, dependent ones in order, and one reply comes back ([docs/orchestration.md](docs/orchestration.md)).
- **Nothing changes without a yes.** Order Actions only prepares an action; the server stores it for 10 minutes and the router runs it after the customer presses "yes" (a closed list of yes words). The model never executes a cancellation.
- **Reply guard.** Internal tool names, ids and codes never reach the customer; a false "I cancelled it" claim is replaced; policy sources that were not retrieved are removed; unsupported numbers are flagged.
- **Provider fallback.** `LLM_PROVIDERS` is an ordered list (for example `gemini,groq,openrouter=vendor/model:free`); a provider that is rate limited rests for 20 seconds. Check your models with `uv run python -m scripts.llm_probe`.
- **Limits and errors.** 20 messages per minute per user (`429 rate_limited`), `503 assistant_unavailable` when every model fails, and a conversation is reachable only by its owner.

### Checking the assistant

| Command | What it checks |
|---|---|
| `uv run python -m scripts.router_eval` | the router on labelled messages, with the real model |
| `uv run python -m scripts.load_test` | read routes under load (no model); add `--chat` to load-test the chat route, which calls the model on every request, see `docs/chat-load-baseline.md` |
| `uv run python -m scripts.support_eval` | the Support Agent's answers and sources, with the real model (needs Qdrant) |
| `uv run --with ragas==0.4.4 --with openai python -m scripts.ragas_eval` | RAGAS scores (faithfulness, relevancy, context precision and recall) of the Support Agent's policy answers; needs `OPENAI_API_KEY`, see `docs/ragas-baseline.md` |
| `uv run python -m scripts.planner_eval` | how a message is split into tasks (no model, no database); add `--mode hybrid` or `--mode llm` to test the model planner (`PLANNER_MODE`) |
| `uv run python -m scripts.orchestration_eval` | compound messages end to end, with the real model; nothing is saved |
| `uv run python -m scripts.pipeline_eval` | 26 messages from a visitor, a customer and a seller through the whole assistant: right agent, right tools, nothing changed, no leak; `--set tools --repeat 3` checks the model's tool choice on the per-agent questions; nothing is saved |
| `uv run python -m scripts.chat_smoke` | end to end: cancel with confirmation, visitor limits |
| `uv run python -m scripts.demo_run --out docs/demo-transcript.md` | the 16 demo questions, with a transcript to read |
| `uv run python -m scripts.demo_reset` | puts the demo data back to its starting state |
| `uv run python -m scripts.check_tool_schemas` | every tool schema is strict enough for the models |

Each agent also has an eval set in `tests/integration/` that runs without a model: it checks the tools and their answers, not which tool the model chooses (`pipeline_eval --set tools` checks that). Every result we quote, with the command, the date and the raw output, is in [docs/evaluation-results.md](docs/evaluation-results.md). The frontend contract for the chat response is in [docs/frontend-chat-contract.md](docs/frontend-chat-contract.md).

## Running the frontend

```bash
cd frontend
npm ci
cp .env.example .env     # set VITE_USE_MOCK=false and VITE_API_URL=http://localhost:8000
npm run dev
```

`VITE_USE_MOCK=true` shows fake data without a backend; use `false` for the real store and assistant. These two keys belong in `frontend/.env` only, not in the root `.env`.

## Backend core (M1)

The API is a thin layer over services:

```
routes  ->  services  ->  repositories / models
```

- **Routes** (`api/routes/`): HTTP only, no business logic.
- **Services** (`services/`): all business rules. The AI agents call these same services.
- Identity (`customer_id`) always comes from the JWT, never from the request body.
- Every error has the same shape `{code, message, details}` and every response carries an `X-Request-ID` header.

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/register`, `POST /auth/login`, `GET /auth/me` |
| Addresses | CRUD + set default, one default per customer |
| Cart | add / update / remove / clear, stock checked, subtotal computed on the server |
| Checkout | `POST /orders`: one transaction, row locking, stock deduction, one order per seller |
| Orders | list, detail with status timeline, cancel, return |

Key design decisions:

- **Checkout is atomic.** Product rows are locked (`SELECT ... FOR UPDATE`, ordered by id to avoid deadlocks); any failure rolls everything back. A real concurrency test proves two customers racing for the last unit cannot oversell.
- **Prices and addresses are snapshotted** on the order at purchase time.
- **One place changes order status.** `services/order_state.py` validates the transition and writes `order_status_history` (the future audit trail).
- **Eligibility rules are pure functions** (`services/order_rules.py`): cancel only before shipping; return within at least 14 days of delivery (day 14 accepted, day 15 rejected), longer if the seller offers it (`docs/return-policy.md`). The Order Actions agent call these instead of deciding by itself.
- **Role is read from the database,** not trusted from the token.

Shipping: 60 EGP per order, free from 5000 EGP. Payment: `cod` is pending, `wallet`/`card` are simulated as paid.

## Quality

```bash
make lint     # ruff check, ruff format --check, mypy
make test     # starts the db, creates the test database if needed, runs pytest
make format   # auto-fix
```

CI (`.github/workflows/backend.yml`) runs the same checks on every pull request against a PostgreSQL service container.
See [docs/development-guide.md](docs/development-guide.md) for setup, configuration and resetting data.

## Project structure

```
src/ai_commerce_marketplace/
  api/           main.py (app factory), dependencies.py, routes/
  core/          config.py, security.py, exceptions.py, enums.py
  database/      base.py, session.py, models/
  schemas/       request/response models (auth, address, cart, order, specs)
  services/      auth, addresses, cart, checkout, orders, order_state, order_rules, order_actions
  nlp/           Arabic text normalization for search
  rag/           documents, embeddings, Qdrant and hybrid search (docs/rag-*.md)
  agents/        runner, catalog, tool_specs, shopping/ support/ order_actions/ seller/, router/ (LangGraph)
  llm/           provider-neutral LLM client: Gemini, Groq, OpenRouter, fallback and cooldown
frontend/        React + Vite app (store and assistant)
scripts/         seed, demo_reset, demo_run, router_eval, chat_smoke, llm_probe, index_knowledge, retrieval_eval (`--rerank`), support_eval, ragas_eval, planner_eval, orchestration_eval, pipeline_eval
migrations/      Alembic environment and versions
tests/           pytest suite (real PostgreSQL)
docs/            architecture.md, api-contracts.md, development-guide.md, demo-data.md,
                 demo-runbook.md, router-decisions.md, seller-metrics.md, rag-ingestion.md,
                 rag-indexing.md, rag-retrieval.md, return-policy.md, orchestration.md,
                 evaluation-results.md (every result, with its source), pipeline-eval.md,
                 ragas-baseline.md, phase1-gate.md, demo-transcript.md
data/raw/        seed data (JSON); scripts/seed_generator/ regenerates part of it
static/products/ placeholder product images
.github/         CI workflow (ruff, mypy, pytest)
docker-compose.yml
```

## Database

19 tables (15 store tables, `conversations` and `chat_messages` for the assistant, and two for uploaded documents):

| Group | Tables |
|---|---|
| Identity | `users`, `addresses`, `sellers` |
| Catalog | `categories`, `brands`, `products`, `product_images` |
| Cart | `carts`, `cart_items` |
| Orders | `orders`, `order_items`, `order_status_history`, `returns` |
| Content | `reviews`, `policies` |
| Assistant | `conversations`, `chat_messages` |
| Knowledge | `knowledge_documents`, `knowledge_chunks` |

Key design decisions:

- Integer IDs (`GENERATED BY DEFAULT AS IDENTITY`); orders start at 10001.
- Money is `NUMERIC(12,2)` in EGP, columns are named `*_egp`.
- Timestamps are `timestamptz` (UTC).
- Enums are `text` + `CHECK` constraints, generated from a single source in `core/enums.py`.
- Product specs live in a `JSONB` column; Arabic search uses `pg_trgm`.
- One order belongs to one seller; a checkout with several sellers becomes several orders sharing a `checkout_group_id`.
- Purchase price and shipping address are snapshotted on the order.
- Products are soft-deleted (`is_active = false`).

## Git workflow

- Never commit directly to `main`. Branch from it and open a pull request.
- Branch names: `feat/...`, `fix/...`, `test/...`, `docs/...`, `chore/...`.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/), for example `feat(db): add product model`.
- After a migration is merged, never edit it. Add a new migration instead.
- Run `make lint` and `make test` before opening a PR; CI runs the same checks.

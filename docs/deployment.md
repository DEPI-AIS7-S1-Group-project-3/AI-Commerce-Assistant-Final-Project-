# Deployment

This covers running the backend on one server with Docker Compose: the API, PostgreSQL and
Qdrant. The frontend is deployed separately (see `frontend/README.md`). Local development
setup is in the README; this page is for a server that other people use.

Cloud hosting is not set up yet. The steps here are the ones a server needs now.

## What runs

| Service | Image | Port | Health check |
|---|---|---|---|
| `app` | built from `Dockerfile` | `8000` (all interfaces) | `GET /health` every 10 s (Dockerfile) |
| `db` | `postgres:16` | `5433` on the host, `5432` inside Compose (all interfaces, see below) | `pg_isready` every 5 s |
| `qdrant` | `qdrant/qdrant:v1.20.2` | `127.0.0.1:6333` only | TCP connect to port 6333 every 5 s |

The `app` container runs `alembic upgrade head` before it starts the server, so the database
schema is updated on every start.

## Configuration

Copy `.env.example` to `.env` on the server and fill it in. `.env` is never copied into the
image (`.dockerignore` excludes it), so the secrets stay on the host.

| Variable | Required | What it does |
|---|---|---|
| `POSTGRES_PASSWORD` | yes | Password of the `app` database user. Compose refuses to start without it. |
| `ENV` | yes | Set to `production` on a server. |
| `JWT_SECRET` | yes | Signs login tokens. With `ENV=production` the app refuses to start while it is still the development value. Use a long random string. |
| `CORS_ORIGINS` | yes | The frontend's URL(s), comma-separated, e.g. `https://shop.example.com`. The default allows only localhost. |
| `LLM_PROVIDERS` | yes | Order to try model providers, e.g. `gemini,groq`. |
| `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY` | at least one provider | Keys for the providers listed in `LLM_PROVIDERS`. |
| `GEMINI_API_KEY` + `QDRANT_URL` | for search over documents | Both are needed to index policy documents. See "Knowledge index" below. |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` | no | Traces. Tracing is off unless both keys are set. |
| `LANGFUSE_CAPTURE_CONTENT` | no | Leave `false`. `true` also sends customer prompts and replies to Langfuse. |

Inside Compose the `app` container finds the database and Qdrant by service name, so Compose
overrides `DATABASE_URL` and `QDRANT_URL` for it. You do not set those for the container.

Do not put API keys in the repository or in the image. Keep `.env` readable only by the
account that runs Compose.

## First deployment

Run these on the server, in the project folder:

```powershell
cp .env.example .env          # Windows PowerShell: Copy-Item .env.example .env
# edit .env: POSTGRES_PASSWORD, ENV=production, JWT_SECRET, CORS_ORIGINS, provider keys
docker compose up -d --build
docker compose ps             # all three services should show "healthy" after about 30 s
```

Check that the API answers:

```powershell
curl http://localhost:8000/health
```

It should return `{"status":"ok", ...}`.

### Demo data (optional)

Skip this on a server with real customers. The image does not contain `scripts/`, so run the
seed command from a machine with the repository and `uv`, with `DATABASE_URL` pointing at the
database:

```powershell
uv run python -m scripts.seed_database
```

### Knowledge index (optional)

Policy documents are answered by search when the index exists. Without it, the assistant
falls back to keyword search, which still works but is less accurate. The index needs
`QDRANT_URL` and `GEMINI_API_KEY` in `.env`. On the host, set:

```
QDRANT_URL=http://127.0.0.1:6333
```

Then run:

```powershell
uv run python -m scripts.index_knowledge
```

## Updating

```powershell
git pull
docker compose up -d --build
```

The app applies new migrations when it starts. A migration is not undone automatically. Take a
database backup first (below) before a release that changes the schema.

## Data and backups

Data lives in two Docker volumes: `pgdata` (PostgreSQL) and `qdrant_data` (the knowledge index).
`docker compose down` keeps them. `docker compose down -v` deletes them.

Back up the database:

```powershell
docker compose exec -T db pg_dump -U app ai_commerce > backup.sql
```

Restore it into an empty database:

```powershell
Get-Content backup.sql | docker compose exec -T db psql -U app -d ai_commerce
```

The restore has not been tested on a clean server yet. Test it before you rely on it.

## Logs and errors

```powershell
docker compose logs -f app
```

An unexpected error is logged with its traceback, the request ID, the method and the path. The
client gets a 500 with no details, and the `X-Request-ID` response header matches the log line.

## What happens when something fails

- **A model provider fails:** the app tries the next provider in `LLM_PROVIDERS`. A provider
  that is rate-limited or down is skipped for 20 seconds. If every provider fails, the chat
  returns `503` with code `assistant_unavailable`, and the client asks the user to try again.
- **Qdrant is down or not configured:** document search falls back to keyword search. The
  assistant keeps answering.
- **PostgreSQL is down:** the app cannot start (migrations fail), and `/health` does not answer.

## Known gaps before a public launch

- The Compose file publishes PostgreSQL on all network interfaces (`"5433:5432"`). On a server
  reachable from the internet, change it to `"127.0.0.1:5433:5432"` or remove the line, since
  the app reaches the database over the Compose network anyway.
- The API is published on port 8000 without TLS. Put a reverse proxy with HTTPS in front of it.
  No proxy is set up in this repository.
- Qdrant has no API key. It is reachable only from the server itself, because it is published
  on `127.0.0.1`.
- Cloud hosting, the backup restore test, and scaling are not done yet.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `docker compose up` stops with "set POSTGRES_PASSWORD in .env" | `.env` is missing or has no `POSTGRES_PASSWORD`. |
| `app` exits with "JWT_SECRET must be changed when ENV=production" | Set `JWT_SECRET` to a long random value in `.env`. |
| `app` stays "unhealthy" | Check `docker compose logs app`. Usually the database is not healthy yet, or a migration failed. |
| `make seed` or `index_knowledge` cannot connect | Run them with the stack up, and check `DATABASE_URL` and `QDRANT_URL` in `.env` point to `localhost` / `127.0.0.1`. |
| Chat answers "busy, try again" (503) | Every provider failed. Check the keys in `.env` and the provider quota. |

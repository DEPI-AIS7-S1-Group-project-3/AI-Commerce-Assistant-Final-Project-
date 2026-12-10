# Deployment

This covers running the backend on one server with Docker Compose: the API, PostgreSQL and
Qdrant. The frontend is deployed separately (see `frontend/README.md`). Local development
setup is in the README; this page is for a server that other people use.

Cloud hosting is not set up yet. The steps here are the ones a server needs now. For a server on
the internet, also follow "Production server" below: it adds HTTPS and closes the other ports.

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
| `CORS_ORIGINS` | yes | The frontend's URL(s) as a JSON list, e.g. `["https://shop.example.com"]` or `["https://a.example.com","https://b.example.com"]`. A plain or comma-separated URL stops the app from starting ("error parsing value for field cors_origins"). The default allows only localhost. |
| `LLM_PROVIDERS` | yes | Order to try model providers, e.g. `gemini,groq`. |
| `GEMINI_API_KEY`, `OPENAI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY` | at least one provider | Keys for the providers listed in `LLM_PROVIDERS`. A provider without a key is skipped. OpenAI is paid but cheap (see `src/ai_commerce_marketplace/llm/README.md`). |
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

## Production server

`docker-compose.prod.yml` is layered on top of `docker-compose.yml` for a server on the internet.
It changes four things:

| What | Development (`docker-compose.yml`) | Production (with `docker-compose.prod.yml`) |
|---|---|---|
| Who can reach the API | port `8000` on all interfaces, plain HTTP | only Caddy, on `80`/`443` with HTTPS; the app listens on `127.0.0.1:8000` |
| Database port | `5433` on all interfaces | `127.0.0.1:5433` only |
| After a crash or a reboot | stays stopped | `restart: unless-stopped` on every service |
| Visitor address for the chat rate limit | the client's own address | read from Caddy's `X-Forwarded-For` (`FORWARDED_ALLOW_IPS`) |

Caddy (`deploy/Caddyfile`) gets and renews the HTTPS certificate by itself. It needs a name that
already points at the server: a domain with a DNS A record, or a free `<ip-with-dashes>.sslip.io`
name (for the IP `203.0.113.7`, use `203-0-113-7.sslip.io`).

### Set up the server once

Any Linux server with Docker and about 2 GB of memory works, ARM (Oracle Always Free) or x86.
Open ports 22, 80 and 443 in the cloud provider's firewall, and nothing else.

```bash
git clone https://github.com/DEPI-AIS7-S1-Group-project-3/AI-Commerce-Assistant-Final-Project-.git app
cd app
cp .env.production.example .env
chmod 600 .env
# fill in every CHANGE in .env
sh deploy/update.sh
```

`.env.production.example` sets `COMPOSE_FILE`, so on the server a plain `docker compose ...`
always includes the production file. `deploy/update.sh` builds, starts the stack and waits until
`/health` answers. Then check from your own machine:

```bash
curl https://<DOMAIN>/health
```

Load the demo data and the index on the server as in "First deployment" above (the commands need
`uv` on the server), and set the frontend's API address to `https://<DOMAIN>`.

### Automatic deploys

`.github/workflows/deploy.yml` deploys `main` after the `backend` checks pass on it. It logs in
to the server over SSH, moves the server's copy forward to the commit that passed
(`git merge --ff-only`) and runs `deploy/update.sh`. "Run workflow" in the Actions tab deploys
the latest `main` by hand. While the `DEPLOY_HOST` secret is missing, the workflow only prints a
note.

To turn it on, make a key used only for deploys and add five repository secrets
(**Settings > Secrets and variables > Actions**):

```bash
ssh-keygen -t ed25519 -N "" -f deploy_key       # on your machine
# add deploy_key.pub to ~/.ssh/authorized_keys of the deploy user on the server
ssh-keyscan -t ed25519 <server-ip>              # the server's host key, for DEPLOY_KNOWN_HOSTS
```

| Secret | Value |
|---|---|
| `DEPLOY_HOST` | The server's IP address or name |
| `DEPLOY_USER` | The user that runs Docker on the server (in the `docker` group) |
| `DEPLOY_PATH` | The project folder on the server, e.g. `/home/ubuntu/app` |
| `DEPLOY_SSH_KEY` | The contents of `deploy_key` (the private key) |
| `DEPLOY_KNOWN_HOSTS` | The line `ssh-keyscan` printed |

Delete `deploy_key` from your machine once it is saved as a secret. A failed deploy leaves the
running containers as they were when the build fails, and shows the app's last logs when the new
app does not become healthy.

## Data and backups

Data lives in two Docker volumes: `pgdata` (PostgreSQL) and `qdrant_data` (the knowledge index).
`docker compose down` keeps them. `docker compose down -v` deletes them.

Back up the database:

```powershell
docker compose exec -T db pg_dump -U app ai_commerce > backup.sql
```

Restore it into a new, empty database, not on top of the live one. `pg_dump` writes plain SQL that
creates the tables, so loading it into `ai_commerce` would fail on the tables that already exist.

```powershell
docker compose exec -T db createdb -U app ai_commerce_restore
Get-Content backup.sql | docker compose exec -T db psql -U app -d ai_commerce_restore
docker compose exec -T db psql -U app -d ai_commerce_restore -c "SELECT count(*) FROM products;"
```

Compare the count with the live database (`SELECT count(*) FROM products;` on `ai_commerce`). When
they match, drop the test copy:

```powershell
docker compose exec -T db dropdb -U app ai_commerce_restore
```

To put a backup back on the live server, stop the app first (`docker compose stop app`), restore
into `ai_commerce` after dropping it (`dropdb` then `createdb`), then start the app again so it
checks the migrations.

The Qdrant index is not in the database backup. Rebuild it from the source documents with
`index_knowledge` (see the first deployment steps) rather than copying the volume.

**Restore test (2026-12-07).** A `pg_dump` of the demo database (250 KB) was restored into a
new, empty `postgres:16` container with no volume, standing in for a clean server:

- the restore ran with `ON_ERROR_STOP=1` and no errors;
- all 20 tables came back with the same row counts, and the same migration version;
- the rows of `users`, `products`, `orders`, `order_items`, `order_status_history`,
  `reviews`, `policies`, `returns` and `chat_messages` have the same checksum as the live ones;
- the app image started against the restored database: `alembic upgrade head` had nothing to
  do, and `/health`, `/products`, `/policies` and `/categories` returned 200 with the same
  results as the live app.

It was a local container, not a separate machine. Repeat it on the real server once there
is one, and after any release that changes the schema.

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

## Scaling

One app container with one database and one Qdrant is the setup this repository supports. The
app keeps some state in memory, per process:

| State | Where | What it means with more replicas or workers |
|---|---|---|
| Chat rate limit (`assistant_limiter`) | `api/rate_limit.py` | Each process counts on its own, so the real limit is a multiple of the setting. |
| Provider cooldown (20 s after a rate limit or outage) | `llm/fallback.py` | Each process learns about a bad provider separately. |
| Question embedding cache (512 entries) | `rag/embeddings.py` | Each process has its own cache. Losing it costs one embedding call. |

Before you run more than one app process behind a proxy, move the rate limit to a shared store
(for example Redis). Otherwise the limit grows with the number of processes.

Each process opens its own database connection pool (SQLAlchemy defaults: 5 connections, plus 10
overflow). Check PostgreSQL's `max_connections` (100 by default) before adding processes.

What to measure first: the read routes handled 108.7 requests per second on one instance (see
[load-baseline.md](load-baseline.md)). The chat route answered 50 chats at 5 at a time with p50
3.70 s and p95 6.13 s on OpenAI (see [chat-load-baseline.md](chat-load-baseline.md)). Almost all
of that is the model's response time, so more app processes help only until the model
provider's own rate limit is reached.

## Known gaps before a public launch

- Run a server only with `docker-compose.prod.yml` (see "Production server"). The plain Compose
  file publishes PostgreSQL and the API on all network interfaces, without HTTPS.
- Qdrant has no API key. It is reachable only from the server itself, because it is published
  on `127.0.0.1`.
- Cloud hosting is not set up yet: the production files and the deploy workflow are ready, but
  have not run on a real server. The backup restore was tested in a clean local container, not
  yet on a separate server.
- Backups are taken by hand. Nothing runs `pg_dump` on a schedule yet.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `docker compose up` stops with "set POSTGRES_PASSWORD in .env" | `.env` is missing or has no `POSTGRES_PASSWORD`. |
| `app` exits with "JWT_SECRET must be changed when ENV=production" | Set `JWT_SECRET` to a long random value in `.env`. |
| `app` stays "unhealthy" | Check `docker compose logs app`. Usually the database is not healthy yet, or a migration failed. |
| `make seed` or `index_knowledge` cannot connect | Run them with the stack up, and check `DATABASE_URL` and `QDRANT_URL` in `.env` point to `localhost` / `127.0.0.1`. |
| Chat answers "busy, try again" (503) | Every provider failed. Check the keys in `.env` and the provider quota. |

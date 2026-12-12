# Deployment

This covers running the backend on one server with Docker Compose: the API, PostgreSQL and
Qdrant. The frontend is deployed separately (see `frontend/README.md`). Local development
setup is in the README; this page is for a server that other people use.

The demo runs on Render's free plan instead (`render.yaml`): see "Render" below. The rest of
this page is for a server you run yourself.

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

## Render (the demo)

`render.yaml` is a Render Blueprint. It creates three things in Frankfurt, all on the free plan:

| Name | What | Notes |
|---|---|---|
| `dokkan-db` | PostgreSQL 16 | Deleted 30 days after it is created; no backups on the free plan |
| `dokkan-api` | the backend, built from `Dockerfile` | Sleeps after 15 minutes without traffic; the first request then takes about a minute |
| `dokkan-web` | the frontend, built to static files | `VITE_API_URL` is read at build time |

The API gets `DATABASE_URL` from the database (the app adds the `psycopg` driver to Render's
`postgresql://`), a generated `JWT_SECRET`, `PORT=8000` and `FORWARDED_ALLOW_IPS` (see step 6).
There is no Qdrant on Render: policy questions use the keyword search, which needs no index.

### First deploy

1. In the Render dashboard: **New > Blueprint**, pick this repository and the `main` branch.
2. Fill in the values marked `sync: false`: `LLM_PROVIDERS` and the provider keys. Leave
   `CORS_ORIGINS` and `VITE_API_URL` for step 4: the addresses exist only after the first deploy.
3. Wait for both services to go live, then open `https://<dokkan-api>.onrender.com/health`.
4. Set `CORS_ORIGINS` on `dokkan-api` to `["https://<dokkan-web>.onrender.com"]` and
   `VITE_API_URL` on `dokkan-web` to `https://<dokkan-api>.onrender.com`, then redeploy
   `dokkan-web` (its build reads the value).
5. Load the demo data from your laptop, against the database's **External Database URL**
   (dashboard > `dokkan-db` > Connections). The URL holds the password: paste it at the prompt,
   never into a file, a chat or a commit. Run `read` on its own, paste the URL, press Enter, and
   only then run the next command (pasted together, `read` swallows the next line as the URL):

   ```bash
   read -rs RENDER_DB_URL
   ```

   ```bash
   DATABASE_URL="$RENDER_DB_URL" uv run python -m scripts.seed_database
   ```

6. Check the client address the rate limit counts. A request reaches the app through
   Cloudflare, then Render's proxy inside the container (`127.0.0.1`); each adds to
   `X-Forwarded-For`. uvicorn reads that header from the right and skips the addresses in
   `FORWARDED_ALLOW_IPS`, so `render.yaml` lists `127.0.0.1`, `10.0.0.0/8` and Cloudflare's ranges
   ([cloudflare.com/ips](https://www.cloudflare.com/ips/)). Send three requests and read the
   `dokkan-api` log:

   ```bash
   curl -s -o /dev/null -H "X-Forwarded-For: 7.7.7.7" "https://<dokkan-api>.onrender.com/health?probe=spoof"
   curl -s -o /dev/null -H "X-Forwarded-For: 7.7.7.7, 8.8.8.8" "https://<dokkan-api>.onrender.com/health?probe=two"
   curl -s -o /dev/null "https://<dokkan-api>.onrender.com/health?probe=plain"
   ```

   All three `probe=` lines must show your own address. What the other results mean:

   | The log shows | Cause |
   |---|---|
   | `7.7.7.7` | `FORWARDED_ALLOW_IPS` is `*`: uvicorn takes the leftmost entry, which the visitor writes |
   | `127.0.0.1` for everyone | `127.0.0.1` is not trusted: all visitors share one limit |
   | a Cloudflare address (`162.158.x`, `172.64.x`, ...) | Cloudflare's ranges are missing or out of date |

   Checked on 2026-12-11: passed with the value in `render.yaml`. A change to an environment value
   in the dashboard needs **Save, rebuild, and deploy**; a Blueprint sync puts back the
   `render.yaml` value.

### Updates

Every merge to `main` redeploys `dokkan-api` and `dokkan-web`, and the API runs
`alembic upgrade head` when it starts. A migration is not undone automatically, and the free
database has no backups, so **take a backup before merging a pull request that adds a file to
`migrations/versions/`.** To roll back code, open `dokkan-api` > Events, pick the last good deploy
and choose Rollback; if a migration already ran, restore the backup as below.

### Backup, restore test and the 30-day reset

Back up from your laptop with the `postgres:16` image, so the `pg_dump` version matches. Set
`RENDER_DB_URL` with `read -rs` as in step 5. `pg_dump` needs the URL as Render shows it
(`postgresql://` or `postgres://`): with `postgresql+psycopg://` it ignores the address and fails
with "connection to server on socket". `${RENDER_DB_URL%%:*}` prints the scheme alone.

```bash
docker run --rm postgres:16 pg_dump "$RENDER_DB_URL" -Fc > backup-$(date +%F).dump
ls -lh backup-*.dump
```

A 0-byte file means the dump failed. `*.dump` is ignored by git; the file still holds the demo
users' data, so keep it on your laptop.

Restore test (plan step 10): load the dump into an empty local container and compare the counts.
Render's Postgres adds `ALTER TABLE ONLY ... SET (pg_attver=...)` lines that plain PostgreSQL
rejects, and with them every table, so the test turns the dump into SQL without them:

```bash
docker run -d --name restore-test -e POSTGRES_PASSWORD=test postgres:16
sleep 5
docker run --rm -i postgres:16 pg_restore -f - --no-owner --no-acl < backup-$(date +%F).dump | grep -v -E '^ALTER TABLE ONLY .* SET \(pg_attver=[0-9]+\);$' > restore.sql
docker exec -i restore-test psql -U postgres -q -v ON_ERROR_STOP=1 < restore.sql
echo "exit $?"
```

Then count the rows in the copy and in Render; the two rows must match:

```bash
Q="SELECT (SELECT count(*) FROM users) AS users, (SELECT count(*) FROM sellers) AS sellers, (SELECT count(*) FROM products) AS products, (SELECT count(*) FROM orders) AS orders, (SELECT version_num FROM alembic_version) AS migration;"
docker exec restore-test psql -U postgres -c "$Q"
docker run --rm postgres:16 psql "$RENDER_DB_URL" -c "$Q"
docker rm -f restore-test
rm restore.sql
```

Checked on 2026-12-11: passed (both had 16 users, 4 sellers, 45 products, 120 orders, migration
`e5b8d2a47c10`).

When the database reaches its 30 days (the dashboard shows the date): take a backup, delete
`dokkan-db`, and sync the Blueprint again (it creates a new one and gives its URL to the API).
Then restore the backup into the new database with
`docker run --rm -i postgres:16 pg_restore -d "$RENDER_DB_URL" --no-owner --no-acl < backup.dump`
(Render's Postgres accepts the `pg_attver` lines, so no filter is needed), or load fresh demo
data with `seed_database` as in step 5.

## Known gaps before a public launch

- The Compose file publishes PostgreSQL on all network interfaces (`"5433:5432"`). On a server
  reachable from the internet, change it to `"127.0.0.1:5433:5432"` or remove the line, since
  the app reaches the database over the Compose network anyway.
- The API is published on port 8000 without TLS. Put a reverse proxy with HTTPS in front of it.
  No proxy is set up in this repository.
- Qdrant has no API key. It is reachable only from the server itself, because it is published
  on `127.0.0.1`.
- The demo is on Render's free plan: the database is deleted after 30 days and has no
  backups, and the API sleeps when idle. Backups are taken by hand (see "Render").
- The visitor rate limit trusts Cloudflare's address ranges (step 6). Someone who sends requests
  through Cloudflare (for example a Cloudflare Worker) can still choose the address it counts,
  and the list in `render.yaml` must follow Cloudflare's if it changes.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `docker compose up` stops with "set POSTGRES_PASSWORD in .env" | `.env` is missing or has no `POSTGRES_PASSWORD`. |
| `app` exits with "JWT_SECRET must be changed when ENV=production" | Set `JWT_SECRET` to a long random value in `.env`. |
| `app` stays "unhealthy" | Check `docker compose logs app`. Usually the database is not healthy yet, or a migration failed. |
| `make seed` or `index_knowledge` cannot connect | Run them with the stack up, and check `DATABASE_URL` and `QDRANT_URL` in `.env` point to `localhost` / `127.0.0.1`. |
| Chat answers "busy, try again" (503) | Every provider failed. Check the keys in `.env` and the provider quota. |

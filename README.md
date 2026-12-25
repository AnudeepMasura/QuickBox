# RescueFlow AI

**Intelligent Last-Mile Delivery Recovery.** When a delivery attempt fails, RescueFlow AI
contacts the customer in a WhatsApp-style chat, understands the problem in their language,
fixes it (reschedule, address correction, prepaid conversion, return-to-origin, opt-out,
or hand-off to a human) and updates the Transport Management System (TMS). An
operations dashboard lets staff watch and take over.

> **Status:** Phase 0 (project foundation). See [PROGRESS.md](PROGRESS.md).
> Conventions and rules: [CLAUDE.md](CLAUDE.md).

## Stack

Next.js 16 · TypeScript · Tailwind v4 · shadcn/ui ┃ FastAPI · Pydantic v2 · SQLAlchemy 2 (async)
┃ PostgreSQL 16 · Redis 7 ┃ Docker Compose ┃ pytest · Vitest

## URLs (local)

| Service | URL |
|---|---|
| Frontend | http://localhost:3000 |
| Customer chat (needs a link, see below) | http://localhost:3000/chat#&lt;token&gt; |
| Ops desk (sign in with an ops user) | http://localhost:3000/login, then /desk |
| Ops head's numbers | http://localhost:3000/metrics |
| Backend liveness | http://localhost:8000/health |
| Backend readiness (checks Postgres + Redis) | http://localhost:8000/api/v1/health |
| API docs (non-production only) | http://localhost:8000/docs |

## Prerequisites

- Node.js 22+ and npm
- Python 3.11+ and [uv](https://docs.astral.sh/uv/)
- **Either** Docker (Docker Desktop on Windows/macOS) **or** a local PostgreSQL 16 + Redis 7

## Quick start: Docker

```bash
cp .env.example .env
# Edit .env: set POSTGRES_PASSWORD (and the same value inside DATABASE_URL),
# SECRET_KEY and PII_HASH_KEY (two different random values).
# Use URL-safe characters for the password, e.g.:
#   python -c "import secrets; print(secrets.token_urlsafe(24))"
docker compose up --build
```

Compose starts Postgres → Redis → `migrate` (runs `alembic upgrade head`, then exits) →
backend → frontend in dependency order, each gated on a health check or on the
migration succeeding. Postgres and Redis are published only on `127.0.0.1:5433` /
`127.0.0.1:6380` (for DB tools), so they don't clash with a native install.

## Quick start: native (no Docker)

**1. Environment**

```bash
cp .env.example .env                       # backend + shared settings
cp frontend/.env.example frontend/.env.local
```

Set `SECRET_KEY`, `PII_HASH_KEY` and the password in `DATABASE_URL` in `.env`.

**2. PostgreSQL and Redis.** On Windows, install both inside WSL Ubuntu:

```bash
# inside WSL
sudo apt install postgresql redis-server
sudo -u postgres psql   # or: psql -U postgres -h 127.0.0.1  (if postgres uses password auth)
```

```sql
CREATE ROLE rescueflow LOGIN PASSWORD '<same password as in DATABASE_URL>';
CREATE DATABASE rescueflow OWNER rescueflow;
```

WSL2 forwards `localhost:5432` and `localhost:6379` to Windows, **but shuts the VM
down when no WSL session is open**, which stops Postgres and Redis. Keep a terminal
running `wsl -d Ubuntu` open while you develop.

**3. Backend**

```bash
cd backend
uv sync
uv run alembic upgrade head        # create/upgrade the database tables
uv run uvicorn app.main:create_app --factory --reload --port 8000
uv run python -m app.workers       # second terminal: NDR polling, outreach, no-reply sweep
```

The worker needs `TMS_API_KEY`. On start it scans the whole open NDR feed (about 40
requests, a few minutes under the shared budget), then polls the tail every minute.
It writes cases and first messages to the database you point it at.

Ops users (the dashboard's sign-in) are created from the command line; there are no
default accounts. The password is prompted twice, or read from one stdin line, never
passed as an argument:

```bash
uv run python -m app.cli.create_ops_user --username asha --role desk       # or ops_head
uv run python -m app.cli.manage_ops_user deactivate --username asha        # ends every session
uv run python -m app.cli.manage_ops_user activate --username asha
uv run python -m app.cli.manage_ops_user reset-password --username asha    # ends every session
```

The desk signs in at http://localhost:3000/login. The session lives in an `httpOnly`
cookie; set `APP_ENV=staging` or `production` for the frontend too, so the cookie is
sent over HTTPS only (a production Next.js server refuses to start without `APP_ENV`). Details: [docs/10-ops-dashboard.md](docs/10-ops-dashboard.md).

The customer chat opens from a per-conversation link (there is no SMS or WhatsApp
channel in the pilot). Print the link for a shipment's conversations, then open it in
a browser. Treat it like a password: it opens that chat until it expires.

```bash
uv run python -m app.cli.chat_link --awb <AWB>
```

The API answers chat messages itself when `TMS_API_KEY` is set; without it, messages
are stored and wait for a process that has the key. Details: [docs/09-customer-chat.md](docs/09-customer-chat.md).

Schema changes: edit the models in `app/models/`, then
`uv run alembic revision --autogenerate -m "what changed"`, review the file in
`migrations/versions/`, and `uv run alembic upgrade head`. The test suite fails if a
model change has no matching migration.

**4. Frontend**

```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:3000. The status cards show whether the backend, database and
Redis are reachable.

**Port 8000 already taken?** (e.g. another service inside WSL binds it). Run the
backend on another port and point the frontend at it in your local, git-ignored
`frontend/.env.local`:

```bash
uv run uvicorn app.main:create_app --factory --reload --port 8001
# frontend/.env.local → BACKEND_URL=http://localhost:8001
```

For Docker, set `BACKEND_HOST_PORT=8001` in `.env`.

## Environment variables

Documented in [`.env.example`](.env.example) (root) and
[`frontend/.env.example`](frontend/.env.example).

| Variable | Required | Purpose |
|---|---|---|
| `APP_ENV` | no (`development`); **yes** for a production Next.js server | `development` / `test` / `staging` / `production`. Staging and production: API docs off, HSTS, JSON logs, `secure` desk cookie |
| `LOG_LEVEL` | no (`INFO`) | Backend log level |
| `SECRET_KEY` | **yes** | Signs customer chat links (rotating it ends every open link); ≥ 32 random chars enforced in staging/production |
| `PII_HASH_KEY` | **yes** | HMAC key for customer phone numbers (opt-out list); same strength rule. **Never rotate** without re-hashing, or opted-out customers stop being recognised |
| `DATABASE_URL` | **yes** | `postgresql+asyncpg://user:pass@host:5432/db` |
| `REDIS_URL` | **yes** | `redis://host:6379/0` |
| `FRONTEND_URL` | **yes** | Frontend origin; the only origin CORS allows |
| `BACKEND_URL` | **yes** (frontend) | Where the Next.js server calls the API |
| `TMS_BASE_URL` | **yes** | TMS sandbox base URL |
| `TMS_API_KEY` | for TMS calls | TMS sandbox key (`POST /v1/sandbox/tenants`) |
| `TMS_REQUESTS_PER_MINUTE` | no (`28`) | Shared request budget per TMS key, all processes together (max 30, the TMS limit) |
| `TMS_LOW_PRIORITY_REQUESTS_PER_MINUTE` | no (`20`) | Share background polling may use; the rest is kept for customer-facing calls |
| `TMS_MAX_ATTEMPTS` / `TMS_TIMEOUT_SECONDS` / `TMS_MAX_WAIT_SECONDS` | no (`3` / `10` / `15`) | Retries per call, per-request timeout, longest wait for a rate-limit slot |
| `NDR_POLL_INTERVAL_SECONDS` / `NDR_FULL_SCAN_INTERVAL_MINUTES` | no (`60` / `30`) | Worker: tail poll interval, full-feed reconciliation interval |
| `NO_REPLY_REMINDER_AFTER_MINUTES` / `NO_REPLY_HAND_OFF_AFTER_MINUTES` | no (`30` / `30`) | Worker: the one reminder, then the ops desk (R-04; Q2 defaults) |
| `LLM_PROVIDER` | no (`gemini`) | LLM provider behind the abstraction |
| `GEMINI_API_KEY` | no | Gemini API key; without it the agent runs on its rules alone. Use a billing-enabled project (unpaid-tier prompts may be used by Google) |
| `LLM_MODEL` | with a key | Gemini model id, e.g. `gemini-3.8-flash`; no default |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_ATTEMPTS` | no (10 / 2) | Per-call timeout and attempts (transient errors only) |
| `LLM_MAX_CALLS_PER_CONVERSATION` | no (`8`) | LLM calls one conversation may use (K8); past it the rules decide alone |
| `LLM_INR_PER_MILLION_INPUT_TOKENS` / `LLM_INR_PER_MILLION_OUTPUT_TOKENS` | no (unset) | LLM prices in rupees per million tokens, for cost per rescued shipment. Both or neither. Unset, the ops head sees the cost as unknown, not ₹0 |
| `OPS_CONTACT` | no (placeholder) | Support channel offered when the bot ends a chat politely (R-22); never a personal number |
| `OPS_SESSION_TTL_HOURS` | no (`12`) | Ops sign-in session length (max 168) |
| `LOGIN_MAX_FAILURES` / `LOGIN_LOCKOUT_MINUTES` | no (`5` / `15`) | Failed sign-ins per username before a lockout, and its length |
| `CHAT_LINK_TTL_DAYS` | no (`7`) | How long a customer chat link works after the conversation opens (max 30) |
| `CHAT_MAX_MESSAGES_PER_MINUTE` | no (`8`) | Customer messages per conversation per minute; more get a 429 |
| `PERSONAL_DATA_RETENTION_DAYS` | no (`90`) | Worker: how long after a case closes its name, remark and message text are kept. 90 is our default, not a stated requirement: set the brand's policy |
| `ENABLE_EVAL_ENDPOINTS` | no (`false`) | Exposes evaluator endpoints (Phase 10) |
| `POSTGRES_USER` / `POSTGRES_PASSWORD` / `POSTGRES_DB` | Docker only | Postgres container bootstrap |
| `POSTGRES_HOST_PORT` / `REDIS_HOST_PORT` / `BACKEND_HOST_PORT` | no (`5433` / `6380` / `8000`) | Docker host ports (127.0.0.1) |

## Tests

```bash
cd backend  && uv run pytest                 # unit + integration (needs Postgres/Redis)
cd backend  && uv run pytest -m "not integration"
cd backend  && uv run pytest --run-tms-live -m tms_live   # real TMS sandbox, opt-in (see below)
cd backend  && uv run pytest --run-llm-live -m llm_live   # real Gemini API, opt-in, 3 billed calls
cd backend  && uv run python -m evals.rules ../data/raw/dellivery_pack_v1.1/sample_conversations.jsonl
#              ^ scores the language rules against the 300 gold conversations (counts only)
cd backend  && uv run python -m evals.replay ../data/raw/dellivery_pack_v1.1/sample_conversations.jsonl
#              ^ replays them through the real pipeline (--llm oracle|gemini; docs/11)
cd backend  && uv run python -m evals.replay --heldout
#              ^ the same, on 62 synthetic held-out conversations (no pack needed)
cd backend  && uv run alembic check          # models and migrations agree
cd frontend && npm test && npm run lint && npm run typecheck
bash scripts/check-sensitive-files.sh       # from repo root
```

Integration tests never touch your development tables: each run migrates a
throwaway schema (`rf_test_<random>`) and drops it at the end.

The TMS smoke test (`tests/integration/test_tms_live.py`) calls the real sandbox over
the internet, so it is skipped unless you pass `--run-tms-live`. Each run creates a
throwaway sandbox tenant (about 8 requests), so your development tenant is never written to.

On Windows, run the frontend tests from PowerShell or cmd. Launched from Git Bash,
Vitest fails with "failed to find the current suite".

## Data and security

The Dellivery pilot pack contains customer PII. It lives in `data/raw/` and is
**never committed**: `.gitignore` excludes it and CI fails if any data, archive,
log or `.env` file is tracked. See [CLAUDE.md → Security requirements](CLAUDE.md#security-requirements).

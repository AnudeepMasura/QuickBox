# RescueFlow AI

**Intelligent Last-Mile Delivery Recovery.** When a delivery attempt fails, RescueFlow AI
contacts the customer in a WhatsApp-style chat, understands the problem in their language,
fixes it (reschedule, address correction, prepaid conversion, return-to-origin, opt-out,
or hand-off to a human) and updates the Transport Management System (TMS). An
operations dashboard lets staff watch and take over.

> **Status:** phases 0–22 are worked through, and the project is **not complete**: the deploy
> (phase 21) waits on the owner's Railway/Vercel accounts and approval, the live Gemini run
> (phase 19) on a key, and voice was not built. Item by item:
> [docs/final-compliance-report.md](docs/final-compliance-report.md). The evaluator API follows the challenge's contract exactly
> (`POST /api/eval/conversations`, `POST /api/eval/conversations/{id}/messages`; off by
> default, [docs/13-evaluator-api.md](docs/13-evaluator-api.md)). See [PROGRESS.md](PROGRESS.md).
> Discovery (stakeholders, targets vs observed results, scope, risks): [docs/discovery.md](docs/discovery.md).
> Architecture, data model and trade-offs: [ARCHITECTURE.md](ARCHITECTURE.md). Conventions and rules:
> [CLAUDE.md](CLAUDE.md). Deploying: [docs/12-deployment.md](docs/12-deployment.md).

## Results so far

Measured on this machine; how each is produced is in
[docs/11-evaluation-harness.md](docs/11-evaluation-harness.md).

| Check | Result |
|---|---|
| Pilot pack, 300 gold conversations, rules only (no LLM) | 300 / 300 reach the gold outcome (Phase 17: 284; the 16 abuse misses are fixed, see the caveat below) |
| Same, with an oracle LLM (the gold label as the LLM's answer: an upper bound, **not** the agent's score) | 300 / 300 |
| Held-out set, 62 synthetic conversations written before the Phase 12 rules, rules only | 62 / 62 (Phase 17: 61) |
| Held-out set v2, 45 synthetic conversations committed before their first run (Phase 19), rules only / oracle | first run **37 / 45** / 42 / 45; after fixes informed by that run 40 / 45 / 43 / 45 (not held-out any more) |
| Gemini on the pack | **not measured**: no Gemini key was available |
| Safety checks in every replay above: one write at most (`safety/one_write`), no promise words (`safety/no_promise`), no phone number or address in an LLM prompt (`privacy/llm`) | passed in every conversation |
| Backend tests / frontend unit tests / browser tests (Chrome) | 2267 passed, 4 opt-in live tests skipped, 1 environment flake in teardown (Phase 20, see PROGRESS) / 446 passed / 10 passed (Phase 22). A known timing test (`test_short_digit_groups_stay_fast[text2]`) has failed on some runs on this machine (1.0–1.4 s against a 1.0 s limit, on the Phase 17 code too) |

**Caveat on the abuse scores:** the Phase 18 abuse rule was written after seeing the 16 pack
failures and the one held-out failure, so 300/300 and 62/62 are not independent measures of
it. Its false-positive check is a separate list of borderline messages that must not count
as abuse (`tests/test_nlu_requests.py`).

## Stack

Next.js 16 · TypeScript · Tailwind v4 · shadcn/ui ┃ FastAPI · Pydantic v2 · SQLAlchemy 2 (async)
┃ PostgreSQL 16 · Redis 7 ┃ Docker Compose ┃ pytest · Vitest · Playwright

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
docker compose run --rm backend python -m app.cli.create_ops_user --username <name> --role ops_head
```

> The Docker files have been reviewed but **not yet built or run** (no Docker on the
> build machine). The native setup below is the tested path.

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

Sign in at http://localhost:3000/login. The status page (`/`) shows whether the
backend, database and Redis are reachable; it needs a desk session.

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
| `LLM_PROVIDER` | no (`gemini`) | Select `gemini` or `groq` |
| `GEMINI_API_KEY` | no | Gemini API key; without it the agent runs on its rules alone. Use a billing-enabled project (unpaid-tier prompts may be used by Google) |
| `GROQ_API_KEY` | no | Groq API key when `LLM_PROVIDER=groq` |
| `LLM_MODEL` | with a Gemini key | Selected provider's model ID. Groq defaults to `openai/gpt-oss-120b` |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_ATTEMPTS` | no (10 / 2) | Per-call timeout and attempts (transient errors only) |
| `LLM_MAX_CALLS_PER_CONVERSATION` | no (`8`) | LLM calls one conversation may use (K8); past it the rules decide alone |
| `LLM_INR_PER_MILLION_INPUT_TOKENS` / `LLM_INR_PER_MILLION_OUTPUT_TOKENS` | no (unset) | LLM prices in rupees per million tokens, for cost per rescued shipment. Both or neither. Unset, the ops head sees the cost as unknown, not ₹0 |
| `OPS_CONTACT` | no (placeholder) | Support channel offered when the bot ends a chat politely (R-22); never a personal number |
| `OPS_SESSION_TTL_HOURS` | no (`12`) | Ops sign-in session length (max 168) |
| `LOGIN_MAX_FAILURES` / `LOGIN_LOCKOUT_MINUTES` | no (`5` / `15`) | Failed sign-ins per username before a lockout, and its length |
| `CHAT_LINK_TTL_DAYS` | no (`7`) | How long a customer chat link works after the conversation opens (max 30) |
| `CHAT_MAX_MESSAGES_PER_MINUTE` | no (`8`) | Customer messages per conversation per minute; more get a 429 |
| `PERSONAL_DATA_RETENTION_DAYS` | no (`90`) | Worker: how long after a case closes its name, remark and message text are kept. 90 is our default, not a stated requirement: set the brand's policy |
| `ENABLE_EVAL_ENDPOINTS` | no (`false`) | Exposes the evaluator API (the challenge's contract, [docs/13](docs/13-evaluator-api.md)): public routes, the evaluator's own TMS sandbox key is the credential. Keep false outside an evaluation run; refused in production; needs `TMS_API_KEY` |
| `EVAL_MAX_MESSAGES_PER_MINUTE` / `EVAL_MAX_STARTS_PER_MINUTE` | no (`30` / `60`) | Evaluator messages per conversation, and conversation starts per evaluator (new keys share one count), per minute; more get a 429 |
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
cd frontend && npm run build && npm run e2e  # browser tests in Chrome (needs Postgres/Redis)
bash scripts/check-sensitive-files.sh       # from repo root
```

The browser tests start the API on port 8001 and the frontend's standalone production
server (what the Docker image runs) on 3100, seed three synthetic demo cases and two test accounts, and clean both up
afterwards. They cover sign-in, the desk (find, take over, reply), the metrics page per
role, the customer chat and the security headers, and fail on any console error or
Content-Security-Policy violation. They use the installed Google Chrome; set
`E2E_BROWSER_CHANNEL` to use another.

Integration tests never touch your development tables: each run migrates a
throwaway schema (`rf_test_<random>`) and drops it at the end.

The TMS smoke test (`tests/integration/test_tms_live.py`) calls the real sandbox over
the internet, so it is skipped unless you pass `--run-tms-live`. Each run creates a
throwaway sandbox tenant (about 8 requests), so your development tenant is never written to.

On Windows, run the frontend tests from PowerShell or cmd. Launched from Git Bash,
Vitest fails with "failed to find the current suite".

## Demo script

1. Start the backend, the frontend and (for real shipments) the worker, as above.
2. Seed demo data: `cd backend && uv run python -m app.cli.demo_data create`. It prints
   three AWBs (`AWBDEMO…`), one conversation each in English, Hindi and Tamil, with the
   opening message already sent. `remove` deletes them. Refused in staging/production.
3. **The customer:** `uv run python -m app.cli.chat_link --awb <AWB>` and open the link in
   a phone-sized window. Ask to pay online ("can I pay with my debit card"): the bot
   reads the change back and waits for a yes. Type STOP in another one: it stops for good.
4. **The desk:** sign in as a desk user at `/login`. Every conversation is in the list
   (Waiting for a person / Mine / With the bot / Closed / All), with filters by brand,
   failure reason, language and status. Open one: "Case history" lists what happened to the
   shipment, step by step. Take over and reply: the bot stops, and the customer sees the
   reply in their chat.
5. **The ops head:** sign in as the ops head and open `/metrics`: rescued shipments, the
   cost per rescued shipment against the ₹10 finance line, the path from NDR to outcome
   (each share names what it is a share of), the times against the pilot's targets, and
   outcomes.
   The cost shows as unknown until the `LLM_INR_PER_MILLION_*` prices are set.

A confirmed change on a **demo** case goes to the TMS sandbox, which does not know the
demo AWB and refuses it (404, [docs/03-tms-api.md](docs/03-tms-api.md)): the case then
goes to the desk with a note. A STOP's TMS opt-out call is refused the same way; our own
opt-out list still holds, and the desk gets a note. To show a write-back that succeeds,
run the worker so it pulls shipments from the sandbox feed and open one of those instead.

**Before the demo** (from a dry run on 25 December, native setup, Chrome):

- The steps above worked end to end with no browser error; every reply came in 0.3–4 s.
  A real rescue through the chat on a sandbox shipment ("please deliver on monday
  evening", then "yes") booked the re-attempt in the TMS sandbox in 1.4 s and closed the
  case as rescued.
- The development database holds about 2,000 sandbox conversations from earlier live
  runs. They fill the desk's Bot tab and the numbers, and the median time to rescue shows
  days, because their failed attempts are old. **Don't start the worker against this
  database on demo day:** its no-reply sweep would move them all to Waiting within the
  hour. For a clean story, start from an empty database and a fresh sandbox tenant
  (your decision: a new TMS key, and the development data cleared).
- Set `LLM_INR_PER_MILLION_INPUT_TOKENS` and `LLM_INR_PER_MILLION_OUTPUT_TOKENS` to show
  the ₹10 ruler. With no LLM key the agent makes no LLM calls, so the cost per rescue is ₹0.
- For the rescue, pick an English conversation from the Bot tab, print its link with
  `chat_link --awb <AWB>`, and ask for a day from today to 3 days ahead (not Sunday).

## Limitations

- **No SMS or WhatsApp channel** in the pilot: customers reach the chat by a signed link.
- **No voice channel:** not built (no provider, credentials or approval).
- **Brand policies** (`/brands`, ops head) only narrow the bot: tone, allowed actions,
  languages, a sooner hand-off. Safety rules are global and not settable.
- **No LLM measured live:** without a Gemini key the agent runs on its rules (300/300 on
  the pack, with the caveat above). The LLM path is tested with fakes and an oracle only.
- **Evaluator API** (the challenge's contract): off by default and refused in production.
  An answer stored after its turn ended (a confirmation `recover()` sent after a lost
  write, a desk message) is not returned later: the contract has no read route. Evaluator
  cases show on the desk and in the metrics: run an evaluation on its own database
  ([docs/13-evaluator-api.md](docs/13-evaluator-api.md)).
- **Docker** is reviewed, not run: Docker is not installed on the build machine
  (a deliberate choice). Run the images once on the deploy platform before go-live.
  CI runs on GitHub and passes (backend, frontend build, sensitive-files guard); the
  browser tests are not in CI.
- **Decisions for Dellivery:** the personal-data retention period (default 90 days), the
  LLM prices for the cost figure, and the open questions in
  [docs/04-open-questions-and-risks.md](docs/04-open-questions-and-risks.md).
- The Content-Security-Policy allows inline scripts and styles: Next.js's prerendered
  pages cannot carry a nonce ([docs/08-security.md](docs/08-security.md)).

## AI usage log

AI was used in two places: to build RescueFlow, and inside it.

**Building it.** Built with Claude Code (Anthropic's Claude Opus) as a pair programmer in
VS Code, from 22 to 26 December 2026. I defined the 15 phases, the rules and the security
requirements, made or approved every decision, and approved each phase before the next
began. The assistant proposed most of the designs, wrote nearly all of the code, tests and
docs, and ran the checks. [PROGRESS.md](PROGRESS.md) records each phase with the real
output of every check.

| Dates | Work | How it was checked |
|---|---|---|
| 22–23 Dec | Phases 0–6: setup, pilot pack analysis, database, TMS client, feed ingestion and worker, rules and LLM agent, conversation workflows | Tests written first and seen failing; the TMS sandbox observed live; the 300 pilot conversations replayed |
| 24–25 Dec | Phases 7–9: business rules, security, customer chat, ops desk | A security checklist per phase; automated security reviews after commits, each finding fixed with a reproduction test |
| 25 Dec | Phases 11–14: evaluation harness, held-out set, test and security audit, deployment | Mutation checks, dependency audits, a secret scan of the whole history, browser tests |
| 26 Dec | Phase 10: evaluator API, three rounds of security-review fixes; first push and CI | CI on GitHub; its two failures reproduced, then fixed |
| 26 Dec | Phase 15: the challenge's evaluator contract, each evaluator's TMS key sealed and used for their cases only, test-first | 33 contract tests on real Postgres and Redis; live run with two fresh sandbox tenants; the server log scanned for the keys |
| 26 Dec | Phases 16–17: discovery summary; per-shipment timeline, funnel numbers, desk filters | Tests first; the browser tests caught a timeline shape the desk refused, fixed in the backend with a contract test; replays unchanged |

The rules the assistant worked under are in [CLAUDE.md](CLAUDE.md): never invent a TMS
endpoint, never report a result that was not observed, test first, no customer data in
Git, logs or prompts, and stop after every phase for approval.

**Inside RescueFlow.** Deterministic rules handle most messages. An optional LLM
(Gemini or Groq) sees redacted text; messages with address signals are withheld. It picks from a
fixed schema and never decides a TMS write. Prompts are versioned in
`backend/app/agents/prompts.py`. Live provider tests require explicit opt-in.

## Data and security

The Dellivery pilot pack contains customer PII. It lives in `data/raw/` and is
**never committed**: `.gitignore` excludes it and CI fails if any data, archive,
log or `.env` file is tracked. See [CLAUDE.md → Security requirements](CLAUDE.md#security-requirements).

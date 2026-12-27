# 12. Deployment runbook

How to run RescueFlow AI somewhere other than a laptop: what runs, what to set,
the first deploy, the reverse proxy, the database budget, backups and day-to-day
operations. Security background: [08-security.md](08-security.md).

**Verification status.** Everything here was tested natively on the build machine
(backend suite, frontend tests and build, browser tests in Chrome against the standalone
production server, `.next/standalone/server.js`, the same artifact the image ships). **The Docker images and `docker-compose.yml` were not built or run**: Docker
is not installed on that machine. They were reviewed by reading only. Build and run
them once (section 9) before relying on them.

## 1. What runs

| Process | Command | How many | Public? |
|---|---|---|---|
| Postgres 16 | image `postgres:16-alpine` | 1 | **No** |
| Redis 7 | image `redis:7-alpine` (append-only file on) | 1 | **No** |
| `migrate` | `alembic upgrade head`, then exits | once per deploy, before the API | No |
| `backend` (API) | `uvicorn app.main:create_app --factory --no-access-log` | 1 or more | **No** |
| `worker` | `python -m app.workers` | **1** when using a separate worker | No |
| `frontend` | Next.js standalone server (`node server.js`) | 1 or more | **Yes, behind TLS** |

Only the frontend faces the internet. Customers' browsers call the frontend's Route
Handlers (`/api/chat/*`) and the desk uses Server Components and Server Actions, so
the browser never talks to the API directly; the Content-Security-Policy
(`connect-src 'self'`) enforces that. Keep the API, Postgres and Redis on a private
network. `docker-compose.yml` publishes every port on `127.0.0.1` only.

Every job run holds an advisory lock, so a second worker is safe, but it only adds
load. The worker finishes runs in progress on SIGTERM (compose gives it 30 s).

### Render Free embedded worker

For a single Render web service, set `ENABLE_EMBEDDED_WORKER=true` in the backend
service's environment and use `python -m app.render_start` as its start command.
Set `TMS_API_KEY`, `DATABASE_URL`, `REDIS_URL` and the other required backend
settings in Render's secret store. The existing API lifespan starts NDR polling,
outreach, no-reply reminders, conversation recovery and retention. These jobs
share the API's clients and use the same PostgreSQL locks, Redis rate limits,
TMS retries, pagination and write idempotency as the standalone worker.

Do not start a separate worker for this setup. The default is
`ENABLE_EMBEDDED_WORKER=false` for deployments with a dedicated worker. Enabling
it without a TMS key prevents API startup. On shutdown the API stops scheduling
jobs and waits for in-flight runs before closing clients. A forced platform
termination can still interrupt work, which the existing recovery and
idempotency mechanisms handle on a later run.

Render Free web services spin down after inactivity and may restart at any time.
Background jobs do not keep the service awake. Polling, reminders and retention
can be delayed until the next wake-up, so this setup cannot guarantee the
production timing targets. Use an always-on service when continuous processing
is required. See [Render's Free service limits](https://render.com/docs/free).

## 2. Settings

The backend reads environment variables through `Settings` (`backend/app/core/config.py`);
names are case-insensitive. `.env.example` documents the common ones. In a deployment,
put them in the platform's secret store, never in a committed file.

**Required everywhere**

| Variable | What it is |
|---|---|
| `APP_ENV` | `production` (or `staging`). Turns on JSON logs, the strong-key check, `Secure` session cookies (frontend too), and turns off the API docs. |
| `SECRET_KEY` | Signs the customer chat links. Random, 32+ characters in staging/production (the API refuses to start otherwise). Rotating it breaks every chat link already sent. |
| `PII_HASH_KEY` | HMAC key for phone numbers. Random, 32+ characters. **Never rotate it**: every stored hash, opt-outs included, would stop matching. |
| `DATABASE_URL` | `postgresql+asyncpg://…` (the async driver is required). |
| `REDIS_URL` | `redis://…`, holding rate limits and the login throttle. |
| `TMS_BASE_URL` | The TMS base URL. |
| `TMS_API_KEY` | The TMS key. Without it the API stores chat messages but cannot answer them, and the worker cannot run. |
| `FRONTEND_URL` | The public https address of the frontend. Chat links are built from it; it is also the only CORS origin. |

Generate a key: `python -c "import secrets; print(secrets.token_urlsafe(48))"`.

**Frontend** (the Next.js server): `BACKEND_URL` (the API's private address, e.g.
`http://backend:8000`) and `APP_ENV` (same value as the backend; a production server
refuses to start without it). Neither reaches the browser.

**Optional, with defaults**

| Variable | Default | Notes |
|---|---|---|
| `LLM_PROVIDER` | `gemini` | Select `gemini` or `groq` for API and worker processes. Without the selected provider's key the agent runs on rules alone. |
| `GEMINI_API_KEY` | none | Gemini key. Set `LLM_MODEL` when using Gemini with a key. Use a billing-enabled Google project and review its data handling terms. |
| `GROQ_API_KEY` | none | Groq key. `LLM_PROVIDER=groq` defaults to `openai/gpt-oss-120b`. Override with `LLM_MODEL` using a model supporting strict structured outputs. |
| `LLM_MODEL` | provider dependent | Required for keyed Gemini; optional for Groq. Set the model ID for the selected provider. |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_ATTEMPTS` | 10 / 2 | Per-request timeout and maximum attempts for transient failures. |
| `LLM_INR_PER_MILLION_INPUT_TOKENS` / `…_OUTPUT_TOKENS` | none | Set both or neither. Without them the metrics page shows the cost as unknown, never ₹0. |
| `PERSONAL_DATA_RETENTION_DAYS` | 90 | **Needs a decision by Dellivery.** Closed cases lose personal data after this many days. |
| `CHAT_LINK_TTL_DAYS` | 7 | Max 30. |
| `OPS_SESSION_TTL_HOURS` | 12 | Desk sign-in lifetime; max one week. |
| `LOGIN_MAX_FAILURES` / `LOGIN_LOCKOUT_MINUTES` | 5 / 15 | Per username. |
| `CHAT_MAX_MESSAGES_PER_MINUTE` | 8 | Per conversation. |
| `OPS_CONTACT` | "the Dellivery support team" | Named in the reply that ends an abusive chat. |
| `TMS_REQUESTS_PER_MINUTE` | 28 | Shared budget under the TMS's 30; every process shares it through Redis. |
| `ENABLE_EVAL_ENDPOINTS` | false | Keep false outside an evaluation run; refused in production (run the evaluation deployment as `APP_ENV=staging`). On, `POST /api/eval/conversations` and `.../{id}/messages` are public (the evaluator's sandbox key is the credential); needs `TMS_API_KEY`; best on its own database. `EVAL_MAX_MESSAGES_PER_MINUTE` (30) and `EVAL_MAX_STARTS_PER_MINUTE` (60) cap them ([13-evaluator-api.md](13-evaluator-api.md)). |
| `LOG_LEVEL` | INFO | |

Turning on LangSmith/LangChain tracing (`LANGSMITH_TRACING` and the like) makes the API
refuse to start: tracing would send customer messages to a third party.

For Groq, set `LLM_PROVIDER=groq` and put `GROQ_API_KEY` in the platform secret store.
Set the same configuration for the API and worker. Only redacted messages reach the
provider; messages that may contain addresses are withheld. Review Groq's data
handling terms before enabling it. The selected provider is used for unresolved
messages only. Failures leave the message unclear for the rule-based workflow.
When switching from Gemini, clear `LLM_MODEL` to use the Groq default or replace
it with a Groq model ID.
Set token prices for the selected model if cost reporting is needed. See
[Groq structured outputs](https://console.groq.com/docs/structured-outputs) for
supported strict-mode models. Live smoke tests and `--llm groq` evaluation send
messages to Groq and incur charges. Run them only with approval.

## 3. First deploy

1. Create Postgres 16 and Redis 7 on a private network, with backups (section 6).
2. Put the settings above in the secret store.
3. Build the images: `docker compose build` (or the platform's build from
   `backend/Dockerfile` and `frontend/Dockerfile`).
4. Run `migrate` and wait for it to succeed. Compose does this before starting the API
   and the worker.
5. Start `backend`, `worker` and `frontend`.
6. Check health:
   - `GET /health` on the API: liveness (the process answers).
   - `GET /api/v1/health` on the API: readiness (database and Redis reachable; 503 if not).
   - `GET /login` on the frontend: the compose healthcheck uses it.
7. Create the first accounts. There are no default users; the password is typed at
   the prompt, never passed as an argument:
   ```bash
   docker compose run --rm backend python -m app.cli.create_ops_user --username <name> --role ops_head
   docker compose run --rm backend python -m app.cli.create_ops_user --username <name> --role desk
   ```
8. Sign in at `https://<frontend>/login` and check the status page (`/`) shows the
   database and Redis as reachable.

### Render first admin

The Render start command `python -m app.render_start` runs migrations, then
checks for an optional first ops head before starting the API. In the backend
service's Environment settings, add these two secret variables together.

- `BOOTSTRAP_OPS_ADMIN_USERNAME` accepts 3–64 lowercase letters, digits, dots,
  underscores or hyphens. Input is trimmed and lowercased.
- `BOOTSTRAP_OPS_ADMIN_PASSWORD` must be 12–128 characters. Generate a unique
  password and store it in your password manager.

Start or restart the backend. The startup log reports
`Ops admin bootstrap: created.` after creation. Sign in through the frontend
to verify access. **Remove both variables from the Render backend service**
and save the environment settings. Restart if Render does not do so
automatically. Keep these secrets out of shared environment groups and Git.

The bootstrap records completion in PostgreSQL in the same transaction as the
account. Concurrent starts serialize during creation. Later starts report
`already_complete`, even if the account was deleted. If an ops head already
exists, including a disabled one, bootstrap records completion and reports
`existing_admin`. An existing username is never promoted or reset. A conflict,
partial configuration or invalid credentials for a new account stops startup with a message
that omits the credentials. Remove both variables to disable bootstrap, or
correct the configuration before retrying.

Use the existing ops-user CLI for subsequent accounts and password resets
through a trusted shell. There is no public registration endpoint.

## 4. Reverse proxy

Put a proxy (nginx, Caddy, a cloud load balancer) in front of the frontend only.

- **TLS** on, plain http redirected to https. The frontend already sends HSTS and the
  Content-Security-Policy.
- **Body size:** the API caps bodies at 16 KiB; cap requests at the proxy too (64 KiB
  is plenty for the desk and the chat).
- **Per-IP limits** on `POST /login` and `/api/chat/*`. The app limits sign-ins per
  username and messages per conversation, never per IP: that part is the proxy's job.
- **Timeouts:** about 30 s. A chat message is stored at once and answered in the
  background, so no request waits on the LLM.
- **Do not log query strings or bodies.** Chat tokens stay in the URL fragment, which
  browsers never send, but keep proxy logs to method, path and status anyway.

## 5. Database connection budget

Each API process and the worker open two pools (`backend/app/core/database.py`):

| Pool | Steady | Burst | Used for |
|---|---|---|---|
| Sessions | 5 | +10 | ordinary queries |
| Locks | 5 | +15 | advisory locks held during an answer, a desk action or a job run |

So one process can open up to **35** connections. One API process plus the worker
need 70, plus a few for `migrate` and admin tools: Postgres's default
`max_connections = 100` covers that. Each extra API replica adds 35. Each API process
answers at most 5 customer messages at once (`MAX_CONCURRENT_ANSWERS`); more wait
their turn instead of exhausting the pools (`tests/integration/test_conversation_load.py`).

## 6. Backups and personal data

- Back up Postgres daily (`pg_dump` or the provider's snapshots), encrypted, stored
  away from the database host. Test a restore once.
- **Backups hold personal data** (names, message text). Delete backups older than
  `PERSONAL_DATA_RETENTION_DAYS`, or the retention job's work is undone by the archive.
- Redis holds only counters (rate limits, the login throttle, the TMS budget). Losing
  it resets those limits; no customer data is lost.
- The retention job runs hourly in the worker: closed cases older than the retention
  period lose their name, remark, message text (desk notes kept), draft and TMS
  payloads. The opt-out list stays.

## 7. Day-to-day operations

All commands run in the backend image (`docker compose run --rm backend …`) or from
`backend/` with `uv run`:

| Task | Command |
|---|---|
| Add a desk user or ops head | `python -m app.cli.create_ops_user --username <name> --role desk\|ops_head` |
| Switch an account off / on | `python -m app.cli.manage_ops_user deactivate\|activate --username <name>` (ends its sessions) |
| Reset a password | `python -m app.cli.manage_ops_user reset-password --username <name>` |
| Print a customer's chat link | `python -m app.cli.chat_link --awb <AWB>` |
| Lift a sign-in lockout early | delete the Redis key `rf:login-failures:<sha256 of the username>` (it also expires on its own) |

Logs are JSON lines in staging/production with counts and ids only, never message
text, phone numbers, addresses, TMS URLs or tokens.

## 8. Demo data

`python -m app.cli.demo_data create` adds three synthetic cases (AWBs `AWBDEMO…`, one
each in English, Hindi and Tamil) and opens their conversations; `remove` deletes them
and everything attached. It refuses to run when `APP_ENV` is staging or production.
The browser tests use it (section 9).

## 9. Checks before going live

1. Backend: `uv run pytest`, `uv run ruff check .`, `uv run alembic check`.
2. Frontend: `npm test`, `npm run lint`, `npm run typecheck`, `npm run build`.
3. Browser tests (Chrome, the standalone production server the Docker image runs, the
   real API and database):
   `npm run build` then `npm run e2e` from `frontend/`. They start the API on port 8001
   and the frontend on 3100, seed demo data and two test accounts, and remove the data
   and switch the accounts off afterwards. They check sign-in, the desk (find, take
   over, reply), the metrics page per role, the customer chat (a read-back from the
   bot), the security headers, and that no page logs an error or a CSP violation.
4. **Not yet done:** `docker compose up --build` end to end, and the CI workflow on
   GitHub. Run both once Docker is available, then sign in and send a chat message
   through the containers.
5. `bash scripts/check-sensitive-files.sh` before every commit.

## 10. Hosting plan: Railway (API) + Vercel (frontend) — chosen, not deployed

The hosting the project owner picked (Phase 21). **Nothing is deployed yet**: it needs their
Railway and Vercel accounts and their approval for any paid plan. The images below have
never been built (no Docker on the build machine), so the first platform build is also
their first real build.

**Railway, one project, private network**

| Service | Source | Start | Public? |
|---|---|---|---|
| Postgres 16 | Railway database | managed | **No**: private network only |
| Redis 7 | Railway database | managed | **No**: private network only |
| `backend` | `backend/Dockerfile` | the image's API command; run `alembic upgrade head` once before it (a pre-deploy command or a one-off run) | Yes, https: Vercel's server calls it |
| `worker` | same image | `python -m app.workers` | No |

Settings: section 2. Two traps: Railway's connection string starts `postgresql://`, and the
API needs `postgresql+asyncpg://` (same host, user, password, database); `FRONTEND_URL` must
be the Vercel address, the only CORS origin and the base of every chat link.

**Vercel**: root directory `frontend`, settings `BACKEND_URL` (the Railway API's https
address) and `APP_ENV=production`. The browser never calls the API: the desk uses Server
Components and Server Actions, the customer chat its Route Handlers.

**The evaluator URL.** `ENABLE_EVAL_ENDPOINTS` is refused in production. Run the evaluation
as a second Railway environment with `APP_ENV=staging`, its own Postgres and Redis, and
`ENABLE_EVAL_ENDPOINTS=true` only while the evaluation runs
([13-evaluator-api.md](13-evaluator-api.md)).

**After the first deploy**: section 3 steps 6 to 8 (health, the first accounts, sign-in),
then section 9 against the deployed URLs, then a chat message end to end.

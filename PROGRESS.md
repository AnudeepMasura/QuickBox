# RescueFlow AI: progress tracker

Update this file at the end of every phase with what was actually done and
verified. Never record a result that was not observed.

| # | Phase | Status |
|---|---|---|
| 0 | Project initialization | **Done, 1 open item** (Docker runtime). PostgreSQL role resolved 2026-12-23. See below |
| 1 | Discovery and pilot pack analysis | **Done**: 5 questions for the user open (see below) |
| 2 | Database and backend foundation | **Done**: Docker run of the new `migrate` service unverified (no Docker) |
| 3 | TMS integration | **Done**: write endpoints observed live; client, shared rate limiter and write executor built test-first |
| 4 | NDR ingestion and workers | **Done**: feed poller, ingestion, outreach, no-reply sweep, worker process; ran live against the sandbox. Compose `worker` service unverified (no Docker) |
| 5 | AI agent foundation | **Done**: rules + redaction + Gemini adapter + LangGraph understanding agent; scored on the 300 gold conversations. LLM path verified with fakes only (no `GEMINI_API_KEY` yet) |
| 6 | Conversation workflows | **Done**: state + pure policy + 4-language replies + conversation service (lock, exactly-once writes, recovery); no-reply covers silence mid-conversation. Templates need native-speaker review; LLM path still fakes only |
| 7 | Business rules and security | **Done**: prepaid guard, LLM share per conversation, one send path (opt-out list + promise check), ops sign-in (argon2id, hashed session tokens, lockout, roles), security headers, threat model. MFA and per-IP limits open |
| 8 | Customer chat | **Done**: signed chat links, chat API (rate-limited, answered in a background task), Next.js chat page in 4 languages behind route handlers, `chat_link` CLI. Typing and failed-send states not seen in a real browser; CSP and per-IP read limits open |
| 9 | Operations dashboard | **Done**: desk list, takeover / reply / close under the conversation lock, abuse cases on the queue (R-34), audit notes, ops head's numbers with the ₹10 line, cookie sessions, `manage_ops_user` CLI. Checked end to end in a real browser (54 checks). LLM prices not set (cost shows as unknown); no React component tests |
| 10 | Evaluator endpoints | **Done as our own proposal** (the user has no rules: "build phase 10 your way"): off by default, behind `EVAL_API_KEY`; submit an NDR in the TMS feed's format, talk as the customer (answered before the response), read the case, metrics; only the real services underneath. The key reaches only the cases it created, and the switch is refused in production (fixed after an automated review of the first commit). Ran live against the TMS sandbox. **Q1 still open**: a published contract would change the routes. **Replaced in Phase 15** by the challenge's contract |
| 11 | Evaluation harness | **Done**: the 300 gold conversations replayed through the real pipeline against a TMS double; rules only 223/300, oracle (upper bound) 300/300, 0 safety or privacy failures. The Gemini mode has never run (no key) |
| 12 | Advanced features | **Done**: the agent works without an LLM key, measured honestly. A frozen 62-conversation held-out set, then precision-first rules for STOP, yes, address lead-ins, pay online, return and abuse. Rules only: pack 223 → 284/300, held-out 15 → 61/62, 0 wrong writes; LLM calls on the pack 112 → 51. A post-commit security review closed a yes-gate bypass (questions, cut messages). Same author for set and rules; Gemini still never run |
| 13 | Testing and security audit | **Done**: dependency audits and a history secret scan clean; two independent reviews (backend 9, frontend 7 findings), each verified first, then fixed test-first: addresses with no known sign and phones in short groups kept from the LLM, everyday STOP wordings, no bot message after a waiting STOP, pincode checks capped, request bodies capped, retention of personal data, status page and chat link only for staff who need them; a review of the commit then found the pincode cap resettable and pending write bodies kept by retention, both fixed. 26/26 and 10/10 mutants caught. CSP, Playwright, DB pool sizing open (done in Phase 14). **Retention period needs a human decision** |
| 14 | Deployment and submission | **Done**: a separate lock engine and a cap on concurrent answers (a burst of 65 answers, STOPs and takeovers runs with no pool timeout); a Playwright suite in Chrome against the standalone server (9 tests: sign-in, desk, metrics per role, customer chat, headers, no console error); a Content-Security-Policy on every page (`'unsafe-inline'` needed, proven in the browser); a 10 s sign-in wait; demo data CLI; deployment runbook; README with results, demo script and limitations. **Docker and CI still never run** (no Docker here) |
| 15 | Evaluator contract (final audit, 1 of 8) | **Done**: the challenge's exact contract (`POST /api/eval/conversations`, `.../{id}/messages`) replaces Phase 10's proposal; each evaluator's TMS key stored sealed and used for every read and write of their cases, never the feed's; 33 contract tests; live run with two fresh sandbox tenants at once. See below |
| 16 | Discovery summary (final audit, 2 of 8) | **Done**: `docs/discovery.md` (two pages: stakeholders, today's manual workflow, problems, targets vs observed results, scope, risks, architecture trade-offs). Plus a Phase 15 security follow-up: made-up keys can no longer use up a known evaluator's starts. See below |
| 17 | Case timeline and ops metrics (final audit, 3 of 8) | **Done**: an append-only timeline per shipment (18 event kinds, closed values only, written in the same transaction as the change) on the conversation screen; funnel numbers that name their denominators (contacted, closed, rescued as a share of contacted and of NDRs, handed to a person, returns confirmed, median time to first contact and to close against the 30 min and 2 h targets; deliveries marked not available); list filters by brand, failure reason, language and status. Found and fixed on the way: demo data removal broken by the new table, a timeline shape the desk refused (caught by the browser tests). See below |
| 18 | Conversation workflows and safety (final audit, 4 of 8) | **Done**: the 13 client rules audited against code and tests (matrix in docs/07); abuse aimed at us now settled by the rules (pack 4/20 → 20/20, held-out 61 → 62/62; caveat: rule written after seeing the failures), the brand's own name excluded; the landmark now required before the pincode check; a refusal repeated at the RTO read-back marks the RTO ("if they insist"); 14 address formats that reached the LLM now withheld (village/post, c/o, "deliver to <place>", my office, moving house in HI/TA); names in another script redacted; tests for injection, change of mind, Tamil PII. One known timing test still fails, on the Phase 17 code too. See below |
| 19 | Real Gemini verification (final audit, 5 of 8) | **Done except the live run, blocked on a key** (none configured; nothing simulated). Every replay now prints LLM calls, failed calls, tokens and the INR cost (or why it is missing); a second held-out set of 45 conversations, committed before its first run and fingerprinted: first run rules only **37/45**, oracle 42/45; it found a wrong-day booking when a message names two days, a "Yes, return it" not taken and two opt-out wordings only an LLM caught, all fixed test-first (40/45, 43/45 after, not held-out any more); pack 300/300 and v1 62/62 unchanged. Volume and cost of a live run disclosed in docs/11. See below |
| 20 | Brand policies (final audit, 6 of 8) | **Done**: per-brand tone, allowed actions, languages and hand-off, stored (`brand_policies`, DB CHECKs), served (`GET`/`PUT /api/v1/ops/brand-policies`, ops head only) and set on a new `/brands` page; a brand only narrows the bot, global safety (STOP, read-back, no promise, PII) is not a setting; checked again at every message, opener, reminder and yes. Pincode check and Hindi/Tamil script replies verified (already tested). Voice: not built (no provider or credentials). Found and fixed: `updated_at` never moved on an upsert. See below |
| 21 | Production readiness and deployment (final audit, 7 of 8) | **Blocked on accounts and approval** (nothing deployed, no URL to report). Done: the Railway + Vercel plan in docs/12 section 10 (private Postgres/Redis, the asyncpg URL trap, the evaluator as a separate staging environment), readiness re-checked (eval endpoints off by default and refused in production, strong keys required, Docker ports on 127.0.0.1). Docker images never built (no Docker here, by the owner's choice). See below |
| 22 | Final completion audit (final audit, 8 of 8) | **Audit done, project not complete**: docs/final-compliance-report.md (requirement table, tests, 10-step demo, judge answers). All suites re-run: backend 2267 passed (1 explained teardown flake), Vitest 446, build OK, browser tests 10/10, replays unchanged. Blocked: deploy, live Gemini, push (accounts/key/approval); voice not built. See below |

---

## Phase 0: Project initialization

**Dates:** 2026-12-22 → 2026-12-23

### Completed

- Monorepo: `backend/`, `frontend/`, `data/`, `docs/`, `evals/`, `scripts/`, `tests/`, `.github/workflows/`.
- Pilot pack v1.1 (already extracted by the user into `QuickBox/`) copied to
  `data/raw/dellivery_pack_v1.1/` (git-ignored). Analysis deferred to Phase 1.
- **Backend** (FastAPI, uv, Python 3.11):
  - Typed `Settings` (pydantic-settings) with fail-fast validation: required keys,
    `postgresql+asyncpg://` driver check, strong `SECRET_KEY` in staging/production,
    blank `KEY=` treated as unset, secrets as `SecretStr`.
  - App factory (`uvicorn app.main:create_app --factory`), lifespan-managed
    SQLAlchemy async engine and Redis client.
  - `GET /health`: liveness, no dependency calls.
  - `GET /api/v1/health`: readiness. Checks Postgres (`SELECT 1`) and Redis (`PING`)
    concurrently with a 2 s timeout, returns `ok`/200 or `degraded`/503 with
    per-check status, and never includes exception text, hosts or URLs.
  - Structured logging: JSON in staging/production, key=value in development; a
    request id on every line; one PII-safe access line per request (path only, no
    query string); uvicorn's own access log disabled.
  - Request-id middleware (pure ASGI): accepts a safe client `X-Request-ID`,
    otherwise generates one; echoed on every response, including 500s.
  - Central error envelope `{"error": {code, message, request_id, details?}}` for
    HTTP errors, validation errors (rejected input is never echoed) and unhandled
    exceptions (generic 500).
  - CORS restricted to `FRONTEND_URL`; `/docs` and `/openapi.json` disabled in production.
- **Frontend** (Next.js 16.5.3, App Router, Cache Components, TS strict, Tailwind v4,
  shadcn/ui on Base UI, lucide-react):
  - Validated server-side runtime config (`BACKEND_URL`, `APP_ENV`), read at request time.
  - Typed API client (timeouts, typed `ApiError`), readiness parser that validates
    the backend payload shape, and a status summary module.
  - Layout shell (header/footer) and a temporary homepage: title, tagline, live
    backend status (Online / Degraded / Offline with per-dependency rows) and an
    environment card. The static shell is prerendered; the status streams per request.
  - Standalone output for Docker, `X-Powered-By` header disabled.
- **Infrastructure:** Dockerfiles (non-root users), `docker-compose.yml` (Postgres 16,
  Redis 7 with AOF, backend, frontend; named volumes; health checks; `depends_on`
  health conditions; every port bound to `127.0.0.1`; host ports configurable).
- **Config & security:** `.env.example` (root) + `frontend/.env.example`,
  comprehensive `.gitignore`, `.gitattributes` (LF), `scripts/check-sensitive-files.sh`.
- **CI:** `.github/workflows/ci.yml`: sensitive-file guard; backend ruff + pytest with
  Postgres/Redis service containers; frontend lint, typecheck, Vitest, build.
- **Docs:** `README.md`, `CLAUDE.md` (with the 10 permanent rules), folder READMEs.

### Test and verification results (observed on 2026-12-23)

| Check | Result |
|---|---|
| Backend unit tests (`uv run pytest -m "not integration"`) | ✅ 41 passed |
| Backend lint / format (`ruff check`, `ruff format --check`) | ✅ clean / 34 files formatted |
| Backend integration: Redis | ✅ 1 passed (`test_redis_answers_ping`) |
| Backend integration: PostgreSQL | ❌ 2 failed: `password authentication failed`; the Postgres server log shows `Role "rescueflow" does not exist` (see Blockers) |
| Frontend tests (`npm test`, Vitest 5.1.2) | ✅ 25 passed in 4 files |
| Frontend lint (`npm run lint`) | ✅ exit 0 |
| Frontend typecheck (`npm run typecheck`) | ✅ exit 0 |
| Frontend production build (`npm run build`) | ✅ `/` built as Partial Prerender (static shell + streamed status) |
| `npm audit --omit=dev` | ✅ 0 vulnerabilities |
| Backend live (uvicorn, port 8001) `GET /health` | ✅ 200 `{"status":"ok",...}` |
| Backend live `GET /api/v1/health` | ✅ 503 `degraded`: database `unavailable`, redis `ok` (accurate for the current DB state) |
| Error envelope live (`GET /nope`) | ✅ 404 `{"error":{"code":"not_found",...,"request_id":...}}` |
| CORS live | ✅ `http://localhost:3000` allowed; `https://evil.example` → 400, no allow-origin header |
| Frontend ↔ backend live (Next.js prod server, port 3000) | ✅ homepage renders the title, tagline and live "Degraded: database" status from the API |
| Secret leak scan (health bodies, homepage HTML, backend log) | ✅ DB password, SECRET_KEY, connection-string schemes absent |
| `docker-compose.yml` vs compose-spec schema | ✅ valid (negative control with a broken file correctly rejected) |
| `ci.yml` vs GitHub workflow schema | ✅ valid |
| Docker runtime (`docker compose up`) | ⚠️ NOT verified: Docker is not installed |
| Sensitive files excluded from Git | ✅ `git check-ignore` covers `.env`, `frontend/.env.local`, `data/raw/**`; the guard script fails on force-added `.env` + pilot data and passes on the real index |

### Blockers / open items

1. ✅ **Resolved 2026-12-23: PostgreSQL role and database created.** The `postgres`
   password was unknown, so the setup ran via a *temporary* `local all postgres peer`
   rule (Ubuntu's default), then `pg_hba.conf` was restored byte-for-byte (checksum
   verified; password-free login refused again). Full backend suite: **44 passed**
   (41 unit + 3 integration). Note: the existing `pg_hba.conf` also has
   `host all all 0.0.0.0/0 md5` (machine config, not this project). Original note:

   **PostgreSQL role not created.** The WSL Postgres 16 cluster requires password
   auth for every connection (including `postgres`), so the `rescueflow` role and
   database must be created by the user:
   ```sql
   CREATE ROLE rescueflow LOGIN PASSWORD '<value of POSTGRES_PASSWORD in .env>';
   CREATE DATABASE rescueflow OWNER rescueflow;
   ```
   Then re-run `cd backend && uv run pytest -m integration` (expect 3 passed) and
   reload http://localhost:3000 (expect "Online").
2. **Docker not installed**, so the Compose stack is schema-validated but has never
   run. Install Docker Desktop, then `docker compose up --build`.

### Environment findings (this machine)

- Postgres 16 and Redis 7.0.15 run inside **WSL Ubuntu**; WSL2 forwards
  `localhost:5432/6379` to Windows but shuts down when idle, which stops both.
- WSL also runs an unrelated `backend.service` (another FastAPI project) bound to
  `0.0.0.0:8000`. RescueFlow keeps 8000 as its standard port. Locally, the backend
  runs on **8001** and `frontend/.env.local` (git-ignored) points there.
- Vitest must be run from PowerShell/cmd; from Git Bash it loads its runner twice
  and every suite fails.

### Architectural decisions

| Decision | Why |
|---|---|
| Repo in `QuickBox/rescueflow-ai/`, pilot pack originals left outside it | Raw customer data can't be committed by accident |
| uv + `pyproject.toml` + `uv.lock` | Fast, reproducible installs; same uv version in Docker |
| asyncpg driver (not psycopg 3) | psycopg's async mode doesn't work on Windows' default Proactor event loop |
| SQLAlchemy engine now, models/Alembic in Phase 2 | Health check uses the engine Phase 2 builds on; no premature schema |
| `httpx2` as the test-client dependency | Starlette 1.11 deprecates `httpx` for its TestClient. The HTTP client for TMS (stack says HTTPX) is decided in Phase 3 |
| App factory + `--factory` | Importing the app has no side effects; tests never read `.env` |
| Liveness vs readiness split; readiness returns 503 when degraded | Probes/load balancers act on status codes; a DB blip mustn't restart a healthy process |
| Fixed error vocabulary in health checks (`timeout` / `unavailable`) | Unauthenticated endpoint must never echo connection details |
| Pure-ASGI request-id middleware | `BaseHTTPMiddleware` breaks contextvars and streaming |
| Frontend calls backend server-side with a runtime `BACKEND_URL` | One build runs everywhere; no backend URL baked into JS; works with Docker service names |
| Kept Next.js 16 defaults: Cache Components, Partial Prefetching, React Compiler | Current framework defaults; status uses `<Suspense>` + `connection()` |
| `@types/node@^22` (not the scaffolded `^20`) | Matches the real Node 22 runtime; required by Vitest 5 peer deps |
| shadcn's `cn` package kept | Official shadcn package (shadcn-ui/cn), replaces clsx + tailwind-merge |
| Compose ports bound to `127.0.0.1`, Postgres/Redis on 5433/6380 | Not reachable from the network; no clash with native installs |

---

## Phase 1: Discovery and pilot pack analysis

**Date:** 2026-12-23. Documentation only; no application code changed.

### Completed

- Read the client brief and kickoff transcript in full. Catalogued **27 requirements**
  (R-xx functional, N-xx non-functional), each with a line-level source citation, plus the
  success metrics → `docs/01-requirements.md`.
- Profiled both datasets (all 2,300 lines parse; schemas, distributions, cross-tabs,
  gold-label semantics; aggregates only, no PII) → `docs/02-pilot-data.md`.
- Read the TMS sandbox docs (complete docs = 1,034 bytes, copied verbatim). Created a
  sandbox key via the documented self-serve endpoint and made **read-only** calls to
  observe the real response shapes of the NDR feed, shipment, pincode and error
  envelope. Every field is labelled DOC / OBS / UNVERIFIED → `docs/03-tms-api.md`.
- Open questions, assumptions, risk register and plan adjustments → `docs/04-open-questions-and-risks.md`.
- `CLAUDE.md` gained a "Domain rules" section so every later phase sees the hard rules.

### Key findings

1. **Confirm-before-write is part of the gold standard:** every one of the 224 write cases
   ends with an explicit customer "yes" before the action.
2. **The TMS docs have no response schemas.** NDR feed, shipment, pincode and error
   shapes are now observed. **All write responses are still unverified** and must be
   observed in Phase 3 before client code relies on them.
3. **The sandbox serves the same 2,000 seed NDRs** (re-IDed, times regenerated, already
   hours to days old), so the 30-minute SLA applies to *new* NDRs; the backlog needs a priority order.
4. **No incremental feed filter:** a full open-NDR scan costs 40 of the 30/min requests.
5. **"No addresses to the AI" conflicts with the address flow** → deterministic local
   address parsing + redaction before any LLM call (highest design risk, K1).
6. `hinglish` (Roman-script Hindi) is 29% of the eval set but never a `preferred_language`
   in NDR data; the customer's reply language must win.
7. Pincode check: 5-digit → `valid: false`; unserved 6-digit → `serviceable: false`
   (both HTTP 200, so the check must read the body, not the status).

### Verification

| Check | Result |
|---|---|
| Every count in docs/02 re-checked against profiler output | ✅ (two wordings corrected: "templates" → "distinct strings"; page-1-only time spread) |
| TMS calls made | 11 total: docs page, 1 tenant creation (POST), 9 GETs. **No shipment writes** |
| TMS key handling | Stored only in git-ignored `.env`; never printed; `Settings` loads it as `SecretStr` and hides it in `repr` |
| No PII in committed docs | ✅ aggregates/shapes only; the only addresses mentioned are cue words |
| Phase 0 regression | ✅ backend 41 unit tests pass, ruff clean; frontend untouched |
| Phase 0 PostgreSQL item | ❌ open at Phase 1 close (role missing) → ✅ resolved afterwards: 44 passed incl. 3 integration |

### Open: questions for the user (docs/04, Q1–Q5)

1. **Q1: evaluator endpoint contract (Phase 10)**: not in the pilot pack.
2. Q2: no-reply reminder / hand-off timing (default 30 min + 30 min).
3. Q3: definition of "rescued" (default: successful rescue write).
4. Q4: what counts in cost per rescue (default: LLM tokens + configurable per-message fee).
5. Q5: ops contact to offer abusive customers.

### Plan adjustments proposed

- Phase 3 begins by observing each write endpoint's real responses on our own sandbox tenant.
- PII redaction moves into Phase 5 (no LLM call ever exists without it).
- Phase 10 waits for the evaluator contract (Q1).

### Next phase

Phase 2 (done, see below).

---

## Phase 2: Database and backend foundation

**Date:** 2026-12-23. Scope: the database layer and its invariants. **No new HTTP
endpoints**: there is no ops authentication until Phase 7, and an unauthenticated
endpoint returning cases would expose customer names.

### Completed

- **Alembic 1.20.1** (async `env.py`): URL only from `Settings` (no URL in `alembic.ini`),
  shared-connection mode for tests, offline `--sql` mode without credentials, lint-clean
  migration template, ruff-format post-write hook. Revision **`0001` initial schema**.
- **Five tables** (`app/models/`): `ndr_cases`, `conversations`, `messages`,
  `tms_actions` (write outbox), `suppressions` (opt-out list). Details and rationale:
  [`docs/05-data-model.md`](docs/05-data-model.md).
- **Rules the database enforces** (30 named constraints + 6 named indexes): one case per NDR; at most one
  pending/succeeded re-attempt per case (partial unique index; R-11 never double-book);
  unique Idempotency-Key; closed ⇔ outcome ⇔ closed_at; HMAC-only phone columns
  (a raw phone is rejected); enum CHECKs; non-negative counters.
- **Repositories** (never commit; caller owns the transaction):
  `CaseRepository.add_if_new` (ON CONFLICT, race-safe), `SuppressionRepository`
  (`add` idempotent, `is_suppressed`), `TmsActionRepository.create_pending`
  (same key → same row; different request with the same key → error; second live
  re-attempt → `DuplicateReattemptError`, confined to a SAVEPOINT).
- **PII:** `app/security/pii.py` (`normalize_phone`, `hash_phone` = HMAC-SHA256 with the
  new required **`PII_HASH_KEY`**, separate from `SECRET_KEY`, strength-checked in
  staging/production). `NewCase` input model forbids unknown fields, hides name/hash
  from `repr`, never echoes rejected values in errors.
- **Test infrastructure:** integration tests migrate a throwaway schema
  (`rf_test_<random>`) per run and drop it; each test runs in a rolled-back transaction.
- **Infra:** Dockerfile ships `alembic.ini` + `migrations/`; Compose gains a one-shot
  `migrate` service (backend waits for it to succeed); CI gets `PII_HASH_KEY`.
- **Local dev DB migrated** to `0001`. Local `.env` gained a random `PII_HASH_KEY` (never printed).
- Docs: `docs/05-data-model.md`; README (migrations, new key, test isolation);
  CLAUDE.md (database and customer-identity rules); risk K10 marked resolved.

### Verification (all observed 2026-12-23)

| Check | Result |
|---|---|
| TDD: new tests run before the code existed | ✅ red first (config: 5 failed "DID NOT RAISE"; PII/schema/integration: ImportError), then green |
| PII-leak test is meaningful | ✅ with `hide_input_in_errors` off, the raw phone appears in the error (proved, then restored) |
| Backend tests (`uv run pytest`) | ✅ **103 passed**: 70 unit + 33 integration, 0 skipped |
| Integration tests used the throwaway schema | ✅ 0 `rf_test_*` schemas left afterwards; dev `public` untouched by tests |
| Migration round trip (upgrade → base → upgrade) | ✅ (test) |
| Models ⇔ migrations | ✅ `compare_metadata` test + `uv run alembic check`: "No new upgrade operations detected" |
| Constraint names in the dev DB | ✅ all 30 domain-table constraints follow the `uq_/ck_/fk_/pk_` convention (the 31st, `alembic_version_pkc`, is Alembic's own) |
| ruff check / ruff format --check | ✅ clean (54 files) |
| Live backend (`:8001`) | ✅ `/health` 200; `/api/v1/health` **200 ok, database ok, redis ok** (first fully green readiness) |
| Server log leak scan | ✅ no SECRET_KEY / PII_HASH_KEY / DB password / TMS key / connection string |
| Frontend regression | ✅ 25 tests, typecheck 0, lint 0 (frontend unchanged) |
| `docker-compose.yml` vs compose-spec; `ci.yml` vs github-workflows schema | ✅ both valid; anchors resolve (migrate → postgres healthy; backend → migrate completed) |
| Docker runtime (`migrate` service) | ⚠️ NOT verified: Docker is not installed |

### Decisions

| Decision | Why |
|---|---|
| No HTTP endpoints in Phase 2 | Nothing to authenticate ops users with yet (Phase 7); avoids a PII-exposing API |
| Session dependency/factory deferred | No consumer yet; added with the first endpoint/worker (Phase 3/4) |
| Address not stored on cases; phone only as HMAC | Data minimisation; TMS shipment re-read before address writes |
| `PII_HASH_KEY` separate from `SECRET_KEY` | Rotating SECRET_KEY must not orphan the opt-out list |
| VARCHAR + CHECK enums, UUID PKs, identity for messages | See docs/05-data-model.md |
| `tzdata` not added yet | Only needed for IST logic (Phase 6); Alembic's `timezone` option dropped instead |

### Open items

- Docker not installed: the `migrate` service and image changes are schema-validated only.
- IDE scan reports 2 critical + 3 high CVEs in the `python:3.11-slim` base image
  (pre-existing since Phase 0, not introduced here). To review in Phase 13/14
  (newer base image / digest pin).
- Q1–Q5 from Phase 1 still open (Q3 "rescued" definition proposed in docs/05).

### Follow-up: security review of the Phase 2 commit (2026-12-23)

An automated review flagged customer data reaching logs through database errors.
**Reproduced before fixing** (real Postgres, synthetic name): a logged traceback
contained the name twice, in SQLAlchemy's `[parameters: …]` and in Postgres'
`DETAIL: Failing row contains (…)` / `Key (…)=(…)` from the chained driver exception.
`hide_parameters=True` alone removed the first but **not** the DETAIL line.

| Fix | Test (red first) |
|---|---|
| Log formatters redact every SQLAlchemy/asyncpg exception in a traceback chain (class, frames and `sqlstate`/`table_name`/`constraint_name` kept) | `test_logging.py` (JSON + console), `integration/test_log_redaction.py` |
| Console formatter ignores a traceback cached on the record by another (non-redacting) formatter | `test_console_formatter_ignores_traceback_cached_by_another_formatter` (proved: leaks without the fix) |
| Engine `hide_parameters=True`; integration tests share `ENGINE_OPTIONS` with the app | `test_database.py`, integration assertion `"[parameters:" not in` |
| Duplicate re-attempt detected via the driver's `constraint_name`, not message text | existing repository test |
| `NewCase`: integers ≤ 2³¹−1, no NUL characters | `test_case_schema.py` (6 cases) |

Reviewer's suggestion to raise the domain error `from None` was **not** taken: with the
formatter redacting database text, the chained cause is safe and keeps the debugging trail.

**Result:** 115 passed (81 unit + 34 integration), ruff clean, `alembic check` clean.

## Phase 3: TMS integration

**Date:** 2026-12-23. Scope: everything needed to talk to the TMS safely. No new HTTP
endpoints and no background workers yet (ingestion is Phase 4, conversations Phase 6).

### Step 1: observe before coding (rule 1)

The TMS docs show no response formats for writes, so each write was called for real on a
separate throwaway **probe tenant** (the dev tenant was not touched). About 95 calls,
spaced under the limit except for one deliberate burst; only masked shapes were printed.
Everything is recorded as **OBS** in [`docs/03-tms-api.md`](docs/03-tms-api.md). What
changed our design:

| Finding (OBS) | Consequence |
|---|---|
| Idempotency keys are **global per tenant**: a key reused on another shipment, or with another body, returns the first answer and **writes nothing** | Keys derived from (NDR id, action, exact payload); the client rejects an answer for a different AWB |
| The TMS **double-books** a re-attempt with a new key, and **books one after an RTO** | Our own guards: shipment re-read before the first send, plus the Phase 2 DB constraint |
| 30 requests per window, **5xx count too**; 429 body `RATE_LIMITED`, `Retry-After: 50` (integer s) | Shared Redis limiter; every retry spends a slot; a 429 pauses every caller |
| Random fast `500 INTERNAL "Upstream timeout"` (~4 % of calls) | Retry 5xx with backoff + jitter |
| Re-attempt and RTO **close** the NDR; address, prepaid and opt-out do not | Recorded for Phase 4/6 (feed polling, case closing) |
| Opt-out is **per AWB**; the same phone appears on several NDRs | Our per-customer suppression list is required (Phase 7) |
| New sandbox NDRs are **appended at the tail** of the open feed | Phase 4 polls the last page(s) for new NDRs |
| Validation codes: `BAD_DATE`, `BAD_SLOT`, `BAD_PINCODE`, `NOT_SERVICEABLE`, `BAD_ADDRESS`, `BAD_MODE`, `OPTED_OUT` (409) | Mapped to `TmsRejectedError.code`; we still validate locally first |

### Completed

- `app/integrations/tms/` (new):
  - `schemas.py`: Pydantic models for every DOC/OBS shape (NDR page, shipment, write
    answer, pincode check) and the five write bodies. Unknown response fields ignored,
    unknown request fields refused, ASCII-only 6-digit pincode, PII hidden from reprs
    **and** validation errors.
  - `client.py`: `TmsClient` (`list_ndrs`, `get_shipment`, `check_pincode`, `write`) and
    `create_tms_client()`. Retries 5xx/timeouts/network errors; 429 pauses the shared limiter;
    other 4xx → `TmsRejectedError` (well-formed error code only); unexpected answers →
    `TmsProtocolError`. AWB/pincode validated before they enter a URL path. No
    `raise_for_status()`; errors never contain URLs, bodies or TMS message text.
  - `rate_limiter.py`: Redis sliding-window log (Lua, Redis clock), shared by all
    processes; LOW priority (polling) capped below the budget; `pause()` after a 429.
  - `idempotency.py`, `reattempt_window.py` (IST, today…+3, never Sunday), `errors.py`.
- `app/services/tms_writes.py`: `TmsWriteService.execute()`: outbox row committed before
  the call; finished rows never re-sent; IST date check without a TMS call; shipment
  re-read and refusal (already booked / RTO / opted out) before the first send; a resend
  proceeds only if the TMS shows exactly our booking; transient failures leave the row
  pending for a same-key retry.
- `TmsActionRepository`: `start_attempt` (counted before the send), `finish` (pending →
  succeeded|failed only), `record_transient_failure`.
- Settings: `TMS_REQUESTS_PER_MINUTE` (28, max 30), `TMS_LOW_PRIORITY_REQUESTS_PER_MINUTE`
  (20), `TMS_MAX_ATTEMPTS` (3), `TMS_TIMEOUT_SECONDS` (10), `TMS_MAX_WAIT_SECONDS` (15).
- Logging: `httpx2`/`httpcore2` request lines (full URLs) silenced; their exception text
  redacted in tracebacks like database errors.
- `httpx2` moved from dev to runtime dependencies. Opt-in live smoke test
  (`--run-tms-live`, own throwaway tenant each run).
- Docs: `docs/03-tms-api.md` rewritten with all observations + a code map;
  `docs/05-data-model.md` (outbox state rules); README; CLAUDE.md; `.env.example`.

### Verification (all observed 2026-12-23)

| Check | Result |
|---|---|
| TDD: every new test seen failing first | ✅ ImportError / AssertionError before each module; exception: the factory's missing-key check was written before its test, so it was **mutation-checked** instead (fails with the check removed) |
| Leak tests are meaningful | ✅ mutation checks: without `hide_input_in_errors` / `repr=False` the tests fail. This caught a **weak test**: Pydantic truncates long inputs (`'Synthetic Custo...'`), so "full name not in error" passed while part of it leaked; the test now asserts no `input_value` at all |
| Write-executor rules are meaningful | ✅ mutation checks: skipping the guard fails 7 tests; re-sending finished rows fails 2; counting the attempt after the send fails 2 |
| Backend tests (`uv run pytest`) | ✅ **264 passed** (196 unit + 68 integration), 1 skipped (the opt-in live test) |
| Unit tests alone (`-m "not integration"`) | ✅ 196 passed (an order-dependent failure was found and fixed, see below) |
| Rate-limiter timing tests | ✅ 5 consecutive runs, all 11 passed |
| Live TMS smoke test (`--run-tms-live`) | ✅ passed against the real sandbox: list, shipment, pincode, re-attempt, identical replay, wrong-AWB replay → `TmsProtocolError`, out-of-window → 422 `BAD_DATE` |
| ruff check / format | ✅ clean (76 files) |
| `alembic check` | ✅ no new operations (no schema change this phase) |
| Leftovers | ✅ 0 `rf_test_*` schemas, 0 `rf:tms:*` Redis keys; dev DB still at `0001` |
| Secrets | ✅ guard script OK (116 tracked files); dev and probe TMS keys found in **0** non-ignored files |
| Frontend regression | ✅ 25 tests, typecheck 0, lint 0 (frontend unchanged) |

Bug found during verification: the unit-only run failed one caplog test that passed in the
full run. Root cause: a new logging test called `configure_logging("DEBUG")` and left the
root logger at DEBUG for later tests, so asyncio's startup line was captured too. Fixed
both sides: the logging test restores global logging state, and the caplog test only
counts its own logger's records.

### Decisions

| Decision | Why |
|---|---|
| `httpx2` is the runtime HTTP client | Already installed for Starlette's TestClient; Pydantic-maintained successor of HTTPX with `AsyncClient` + `MockTransport`; one HTTP stack instead of two |
| Sliding-window limiter at 28/30 | A sliding window is never looser than the TMS's window (one sample suggests a fixed, minute-aligned one); 2 spare for latency jitter |
| Re-attempt guard only (not on address/prepaid/RTO) | Only re-attempt has a proven TMS hazard (double booking, undoing RTO). Business rules for other writes are Phase 7 |
| ~~Idempotency key from content~~ → key from (NDR, action, intent id) | Changed in the security follow-up below: content keys replayed address A → B → A |
| Live test opt-in, own tenant per run | A normal run must not need the internet or spend the TMS budget, and must not write to the dev tenant |
| Webhooks not used | Need a public URL; the brief says they drop events. Polling the tail is the plan (Phase 4) |

### Open items

- UNVERIFIED (cannot be provoked): whether a write that returned 500 was applied, and how
  long the TMS remembers keys. Same-key retries are correct either way.
- The Sunday rule could not be observed this week (no Sunday inside today…+3); enforced from DOC.
- 3 extra sandbox tenants exist (1 probe, 2 live-test runs); the sandbox offers no delete.
  Raw probe responses and the probe key were in the scratchpad (outside the repo) and are deleted.
- Carried over: Docker runtime unverified; `python:3.11-slim` CVEs (Phase 13/14); Q1–Q5.

### Follow-up: security review of the Phase 3 commit (2026-12-23)

An automated review flagged three issues in `services/tms_writes.py`. All three were real,
and two would have got worse with Phase 4's background workers. Fixed test-first before
Phase 4 work began:

| Finding | Fix | Tests (red first) |
|---|---|---|
| 401/403 permanently failed the write: after fixing the key, the same intent could never be sent | 401/403 → `TmsConfigurationError` (a `TmsTransientError`): not retried at once, row stays **pending** | client + executor tests |
| Content-derived keys replayed stale answers (address A → B → A wrote nothing the third time) | Key = (NDR, action, **intent id** from the caller); payload left out so a reused intent with another payload fails loudly (`IdempotencyKeyReuseError`) | `test_tms_idempotency.py`, A → B → A executor test |
| Two flows on one case could race: one marks "already booked" (its sibling's booking) as failed, which frees the DB constraint for a **second** booking. Only re-attempts had guards: a prepaid switch for an opted-out customer makes the TMS message them | Postgres **advisory lock per case** held across guard read and send (`app/core/locks.py`, released by Postgres if the holder dies); guards for **every write except opt-out**, unknown actions fail closed; `finish()`'s result checked (`ActionStateConflictError`) | `test_locks.py` (4), guard table (25 cases), lock and conflict executor tests; both mutation-checked |

**Result:** 292 passed (incl. integration), 1 skipped (opt-in live test, which also passes
with `--run-tms-live`); ruff clean.

A second automated review (of that fix) flagged two more; both real, fixed test-first:

| Finding | Fix | Tests (red first) |
|---|---|---|
| A pending intent could be retried **after** a newer one of the same type succeeded (address A overwriting B) | A new intent fails older pending rows of its action type (`SUPERSEDED`), under the case lock; retrying an old intent leaves newer ones alone | 4 executor tests (3 red); mutation "supersede on every call" → 3 failed |
| With the app's **pooled** engine, a failed unlock returned the connection to the pool still holding the lock (a rollback does not release session locks); the old comment "released on disconnect" was wrong | Unless the session is known to hold nothing, the physical connection is invalidated (shielded from anyio cancellation); unlock's own result is checked | failed-unlock test (red, then green); cancelled-holder test (green before and after: SQLAlchemy drops a connection cancelled mid-query) |

**Result:** 298 passed, 1 skipped; ruff clean.

## Phase 4: NDR ingestion and workers

**Date:** 2026-12-23. Scope: find every NDR (R-03), contact each customer quickly (R-01),
one reminder then the desk (R-04), all inside the shared TMS budget (K3). No LLM: the
opener and reminder are templates. Conversations themselves are Phase 6.

### Step 1: observe before coding

One question mattered for the tail poller: what a page past the end returns. 4 reads on
the dev tenant (paging metadata printed only): **200, `data: []`, `next_page: null`,
current `total`** (recorded as OBS in `docs/03-tms-api.md`).

### Completed

- `services/ndr_feed.py` (`NdrFeedPoller`): full scan at start and every 30 min, read
  **tail → head** (closures only shift NDRs onto pages not read yet, so none is missed; a
  head → tail scan provably misses them, see mutation below); the last two pages every
  60 s in between; a tail that moved back before our pages is found again; out of budget →
  the tick pauses and the scan resumes where it stopped. State in memory: a restart rescans.
- `NdrPage` drops and counts malformed items (`skipped`) instead of failing the page.
- `services/ndr_ingestion.py`: NDR → case (phone → HMAC, no address), `add_if_new`;
  unusable NDRs (bad phone, oversize field) skipped and counted, never logged.
- `services/outreach.py` + `outreach_templates.py`: each pending case gets a conversation
  and one templated opener in its language (preferred, else the city default, A9), newest
  attempt first (A7), opt-out list checked at the send (K5) → `suppressed`. Openers: all
  5 reasons × 4 languages, in the language's own script, with "reply STOP", no promises.
- `services/no_reply.py`: one reminder 30 min after the opener if the customer never
  wrote; 30 min later the desk takes over (`handler = desk`, case `handed_off`, internal
  system note, nothing sent to the customer). Desk-handled, closed and suppressed cases are
  left alone; every step re-checked under a row lock.
- Worker: `python -m app.workers` (`workers/jobs.py`, `workers/runner.py`): three periodic
  jobs (`ndr-feed` 60 s, `outreach` 15 s, `no-reply` 60 s), each run under a per-job advisory
  lock, failures logged without stopping the loop, SIGTERM finishes the runs in progress.
  Compose service `worker`.
- Repositories: `CaseRepository.close()`, new `ConversationRepository`;
  `core/database.create_session_factory()`.
- Settings: `NDR_POLL_INTERVAL_SECONDS` (60), `NDR_FULL_SCAN_INTERVAL_MINUTES` (30),
  `NO_REPLY_REMINDER_AFTER_MINUTES` (30), `NO_REPLY_HAND_OFF_AFTER_MINUTES` (30) (Q2 defaults).
- Docs: `docs/03` (feed OBS, code map), `docs/04` (Q2, K3), `docs/05` (status conventions),
  README, CLAUDE.md, `.env.example`.

### Verification (all observed 2026-12-23)

| Check | Result |
|---|---|
| TDD: every new test seen failing first | ✅ ImportError for new modules, AssertionError / KeyError for behaviour. Where red was only an import error, the key rules were **mutation-checked**: forward scan → 4 failed; no suppression check → 1; oldest first → 1; second reminder allowed → 2; customer reply ignored → 2; worker error isolation removed → 1 (after tightening a test that first let it survive, see below) |
| Backend tests (`uv run pytest`) | ✅ **390 passed** (286 unit + 104 integration), 1 skipped (opt-in live test) |
| Unit tests alone (`-m "not integration"`) | ✅ 286 passed |
| Live TMS smoke test (`--run-tms-live`) | ✅ 1 passed |
| ruff check / format, `alembic check` | ✅ clean (95 files); no new operations (no schema change) |
| **Worker run against the real sandbox** (dev tenant, dev DB, ~5 min) | ✅ full scan = 41 requests over 3 ticks (19 + 17 + 5 pages); **2,001 cases** (2,000 seed + 1 sandbox), 0 skipped; **0 × 429**; 5 random 500s, all retried; all 2,001 customers had exactly one opener after ~5 min (100 per 15 s) |
| R-01 end to end | ✅ a sandbox NDR created mid-backlog became a case after **115 s** and had its opener (Hinglish, its own language) after **120 s**, ahead of ~1,000 older pending cases. That was during the first full scan, the slowest case; between scans the tail poll runs every 60 s |
| Worker log | ✅ 27 lines: counts and path templates only; no phone, name, address or pincode |
| Leftovers | ✅ 0 `rf_test_*` schemas, 0 advisory locks, 0 `rf:*` Redis keys after the run |
| Secrets | ✅ guard script OK (138 tracked files) |
| Frontend regression | ✅ 25 tests, typecheck 0, lint 0 (frontend unchanged) |

Bugs found by the tests:
- `logger.info(..., extra={"created": n})` raises `KeyError`: `created` is a `LogRecord`
  attribute. Tests missed it at first because INFO is off by default in tests; it would
  have crashed every production tick that found a new NDR. Extras are now prefixed
  (`ndr_created`) and a test logs at INFO.
- A worker test counted "log records with a traceback", so it passed even when a job's
  own failure was reported as "lock unavailable". It now asserts the message.
- `Row.tuple()` is deprecated in SQLAlchemy 2.1; rows unpack directly.

### Decisions

| Decision | Why |
|---|---|
| Polling only, no webhook | A8 / CALL:5: the webhook drops events and needs a public URL; the tail poll already finds a new NDR within ~1 minute |
| Scan tail → head | The only order in which "closed NDRs shift left" cannot hide an NDR |
| Opener and reminder are templates | Every customer gets them: cheap (K8), predictable, reviewable; the LLM starts with the reply (Phase 5/6) |
| Hand-off note as a `system` message, no new column | The desk sees why; no schema change. A `handoff_reason` column can come with the dashboard (Phase 9) if needed |
| `suppressed` also covers "opted out before the reminder" | One rule at every send: on the list → close, send nothing |
| Outbox retry worker **moved to Phase 6** | It must also close the case on success, and those outcome rules are Phase 6's; nothing in Phase 4 creates TMS writes |

### Open items

- Opener / reminder wording in Hindi, Hinglish and Tamil needs a native speaker's review.
- Silence *after* the customer has replied is Phase 6 (the sweeper only handles "never replied").
- NDRs closed in the TMS by someone else are not noticed (the feed drops them); Phase 6
  re-reads the shipment before acting.
- The dev DB now holds the dev tenant's 2,001 cases with openers (local only). If the
  worker runs again more than 30 min later, they all get their one reminder, then go to the desk.
- One more NDR on the dev sandbox tenant (created for the R-01 check; no delete endpoint).
- Docker runtime still unverified, so the new `worker` service is too; Q1, Q3–Q5 open.

### Next phase

Phase 5: AI agent foundation. **Approved 2026-12-23, done below.**

---

## Phase 5: AI agent foundation

**Date:** 2026-12-23. Scope: understand one customer message (intent, language, day,
slot, address) without ever sending an address or phone number to the LLM (R-24, K1),
and cheaply (K8). Replies, TMS writes and conversation state are Phase 6.
Design and scores: [`docs/06-ai-agent.md`](docs/06-ai-agent.md).

### Completed

- `app/nlu/` (rules, no network): `language` (en / hi / hinglish / ta), `opt_out` (STOP
  as a whole clause or an explicit phrase, 4 languages; "stop wasting my time" is not),
  `confirmation` (bare yes / no only), `schedule` (exactly one day 0–2 and one slot),
  `negation` (a negated day or slot is never booked on rules), `address` (line1 /
  landmark / pincode; 5- or 7-digit pincodes flagged `invalid_pincode`, digits not kept;
  native digits → ASCII; phone numbers removed first).
- `app/security/redaction.py`: phone, parsed address, landmark, name, AWB / NDR id,
  e-mail, address-word clauses, pincode-sized and 3+ digit numbers → placeholders.
- `app/integrations/llm/`: `LlmClient` protocol, `GeminiClient` (google-genai
  `generate_content`, JSON schema output, own retries on 5xx / 408 / 429 / network, fixed
  error messages, token usage), `build_llm_client()` (None without a key).
- `app/agents/understanding.py`: LangGraph `rules → redact → classify`; the rules settle
  what they can, the LLM gets only redacted text and picks from a schema; the rules'
  entities win; no LLM or an LLM error → `unclear` (source `fallback`). Versioned prompt
  in `app/agents/prompts.py`. Each LLM decision records tokens, model and prompt version (Q4).
- `backend/evals/rules.py`: scores the rules on the gold conversations, prints counts only.
- Settings: `LLM_TIMEOUT_SECONDS` (10), `LLM_MAX_ATTEMPTS` (2); a key without `LLM_MODEL`
  fails at startup; `LANGSMITH_TRACING` / `LANGCHAIN_TRACING_V2` (and their variants)
  refused. Logging: google / httpx / langgraph / langchain / langsmith exception text
  redacted, their loggers at WARNING.
- Opt-in live test `--run-llm-live` (3 synthetic messages, skipped without a key).
- Dependencies: `google-genai` 3.12.0, `langgraph` 1.3.6 (pulls langchain-core 1.9.6,
  langsmith 0.18.2, httpx 0.29.0; 31 packages in all).
- Docs: `docs/06-ai-agent.md` (new), `docs/04` (K1, K8, A3, Q4), README, CLAUDE.md,
  `.env.example`, `evals/README.md`.

### Verification (all observed 2026-12-23)

| Check | Result |
|---|---|
| TDD: every new test seen failing first | ✅ Import errors for new modules, assertion failures for behaviour changes. Where red was only an import error, the rules were **mutation-checked**: address parser 7 mutants (1 survived → test added), redaction 7 (1 survived → test added), Gemini adapter 5 (1 survived → test fixed, see below), agent 6, all now caught |
| Backend tests (`uv run pytest`) | ✅ **621 passed** (517 unit + 104 integration), 4 skipped (opt-in live tests) |
| Live TMS smoke test (`--run-tms-live`, after the opt-in refactor) | ✅ 1 passed |
| Live LLM test (`--run-llm-live`) | ⚠️ 3 skipped: no `GEMINI_API_KEY` configured. Without the flag also skipped (checked both) |
| ruff check / format, `alembic check` | ✅ clean (121 files); no new operations (no schema change) |
| **Rules on the 300 gold conversations** (`evals.rules`) | ✅ re-attempt day / slot 97/97; address line1 / landmark / pincode 55/55, bad pincodes rejected 11/11; STOP 15/15 with 0 false alarms in 484 turns; final "yes" 209/209; redaction 0 leaks in 121 address turns, 378/378 other turns untouched; rules' intent correct 167/167 when they settle |
| LLM load | the rules settle 167 of 279 first messages (all re-attempts, addresses, opt-outs) and every confirming "yes"; 112 go to the LLM (prepaid, RTO, abuse, off-topic, discount) |
| Language per turn | en 161/161, hinglish 152/154, hi 102/104, ta 77/80; the 7 misses are all a bare "STOP" |
| Request sent by the real SDK (mock transport) | ✅ `systemInstruction`, `responseMimeType: application/json`, `responseJsonSchema` = our schema; key in `x-goog-api-key`, not the URL |
| Leftovers | ✅ 0 `rf_test_*` schemas, 0 advisory locks, 0 `rf:*` Redis keys |
| Secrets | ✅ guard script OK; no `.env`, ZIP or pilot data staged; no API-key patterns |
| Pilot values in the commit | ✅ none. The staged diff was compared against all 6,416 name / phone / address / pincode / AWB values in the pilot pack. The first scan found that 4 made-up test pincodes and one made-up street name also occur in the pack (real area pincodes, a common street name). They were swapped for values that do not; the only remaining matches are hash substrings in `uv.lock` |
| Frontend regression | ✅ 25 tests, typecheck 0, lint 0 (frontend unchanged) |

Bugs found by the tests:
- **Settings errors quoted secrets** (since Phase 2): a bad `DATABASE_URL` put the whole
  URL, password included, into the `ValidationError` text, and startup errors get
  logged. Reproduced with a test, fixed with `hide_input_in_errors=True` on Settings.
- A spaced phone number ("+91 98765 43210") parsed as a 5-digit pincode plus a line1.
  Phone numbers are now removed before the pincode search (shared `PHONE_NUMBER` pattern).
- An address message ending in a "STOP" sentence was settled as an address change, so
  the opt-out would have been missed. STOP now counts as any whole clause.
- The negation guard first sent 8 gold re-attempts ("Main ghar pe nahi tha, parso subah
  theek hai") to the LLM; it now only counts a negation in the clause naming the day or slot.
- A test checked `__cause__` to prove no model text survives an error; Python also
  chains it as `__context__`. The test now checks the formatted traceback, with a schema
  that does not hide its input.

### Decisions

| Decision | Why |
|---|---|
| Rules first, LLM only for the rest | Exact, free and private for STOP, yes/no, addresses and bookings (K1, K8); the LLM handles the open-ended intents |
| The address is parsed only locally; line1 must contain a digit | R-24 forbids sending it; a house number is what the courier needs, and its absence is a common reason for the failed attempt |
| Redaction over-redacts | A lost word costs some accuracy; a leaked address breaks the law |
| The LLM returns only intent, day and slot | It never sees an address and never decides a write; prompt injection can at most change an intent, and every action is read back for a "yes" |
| No LLM / LLM error → `unclear`, not keyword guesses | Phase 6 asks the customer again or hands over; guessing would hide outages |
| `generate_content` with `response_json_schema`, not the newer Interactions API | The SDK README's documented pattern for Pydantic schemas; `generate_content` is "fully supported" |
| Our retries, injected `httpx2` client | The SDK retries nothing by default; the caller owns the client's lifetime; tests use a mock transport |
| No temperature, no thinking settings | Current Flash models ignore sampling settings; thinking options differ per model and are unverified, so tokens are measured first |
| No default `LLM_MODEL` | Model ids are renamed every few months; a stale default fails silently |
| LangSmith refused at startup | It would receive graph state, customer text included |

### Open items

- **No `GEMINI_API_KEY` set:** the LLM path is verified with fakes and the real SDK on a
  mock transport, not against Gemini. Run `uv run pytest --run-llm-live -m llm_live` once
  a key and `LLM_MODEL` are in `.env`: it is the only check that Gemini accepts our JSON
  schema (Pydantic `$defs` / `anyOf`).
- **Use a billing-enabled key:** on the unpaid tier Google may use prompts to improve its
  products and human reviewers may read them (Gemini API terms). Messages are redacted,
  but they are still customers' words.
- LLM accuracy on the 112 non-rule messages is not measured yet (needs the key; Phase 11
  scores the whole agent).
- A bare "STOP" reads as English; Phase 6 keeps the conversation's language.
- The agent is not wired into a request path or worker yet (Phase 6 conversation workflows).
- Hindi / Tamil rule vocabulary, like the templates, needs a native speaker's review.
- Docker runtime still unverified; Q1, Q3–Q5 open.

### Follow-up: security review of the Phase 5 commit (2026-12-23)

An automated review flagged 6 ways customer data could reach the LLM, or a message could
stall the agent. **All 6 reproduced before fixing** (synthetic text): the redactor let
"Lotus Park", "Tulsinagar" and "Church Street" through, kept a UPI id, missed a name typed
in another Unicode form, kept address segments the parser left out of line1, kept a
landmark sitting in the cut lead-in, and took 6.6 s on a whitespace flood plus a landmark cue.

| Finding | Fix | Tests (red first) |
|---|---|---|
| 1. Wider net too narrow (one-word localities, named streets, house numbers) | Locality suffixes (…nagar, …halli, नगर, புரம் …), a street word after a name ("Church Street", not "on the road"), house numbers "B-14", "#42", "12/4"; **fail closed**: any `[ADDRESS]`/`[LANDMARK]` withholds the whole message (`Source.WITHHELD`) | `test_the_wider_net` (9 cases), `test_a_message_holding_an_address_never_reaches_the_llm` (5) |
| 2. UPI ids (`name@okaxis`) not redacted | `handle@provider` → `[EMAIL]` with a dot in the provider, else `[UPI_ID]`; prompt `understanding-v2` names the placeholder | `test_upi_ids_and_emails` |
| 3. Names compared before Unicode normalisation | Values normalised with `tidy()` (NFC) like the message | `test_names_match_whatever_unicode_form_they_were_typed_in` |
| 4. Parser's unused segments sent to the LLM | Fail closed in the rules: a pincode or landmark without a full address is settled locally (`withheld`) | withheld test above |
| 5. Landmark in a cut lead-in kept | `has_landmark_cue()` checked on every clause of the whole message | `test_the_wider_net` ("Near City Mall. Come at 5 pm") |
| 6. Length cap applied after the expensive work | Rules read at most 2,000 characters, cut at a clause break (STOP still checked on the whole message); `tidy()` collapses whitespace first; bounded quantifiers | `test_hostile_input_stays_fast` (address 2, redaction 4), cap tests (4) |

**Found while fixing (both mine, both reproduced first):**
- My first `tidy()` used `\s*\n\s*`, which rescans a run of spaces at every position:
  70 s on 200,000 spaces. Now `[^\S\n]+` then ` ?\n[ \n]*` (0.4 s for the test).
- The LLM's 1,000-character cut ran **before** the address check, so an address placeholder
  past character 1,000 was cut off and the words before it went to the LLM. The check now
  runs on the whole redacted text. `test_an_address_past_the_llm_length_limit_…`.

Mutation checks: 10 of 10 caught (no withhold in the rules or after redaction, opt-out on
capped text, no input cap, no LLM cap, names not normalised, UPI as e-mail, placeholders
counted as address signs, every street word, parser without `tidy()`).

**Residual risk (documented in docs/06):** an address made only of proper names, with no
number, pincode, landmark cue, locality word or suffix, or street word ("Lotus Park,
Mysore"), still reaches the LLM redacted of nothing. Verified by hand, not hidden.

**Result:** 654 passed (550 unit + 104 integration), 4 skipped (opt-in live tests); ruff
clean; `alembic check` clean. Rules eval unchanged on all 28 metrics (redaction 121/121
no leak, 378/378 untouched, so no ordinary gold message is withheld).

### Follow-up: second security review (of `c2a25f2`, 2026-12-23)

A second automated review found 5 more ways text could reach the LLM. **All 5 reproduced
first** (synthetic text): "Lotus Park Nashik-799038" went out as `Nashik-[NUMBER]`; "Opp. City
Mall. Come at 5 pm" went out whole; `rk.sharma@okaxis` became `rk.[NAME]@okaxis` (the
handle no longer matched); a 70-character UPI handle went out whole; a customer's
"[CITYMALL]" passed for our placeholder, so its landmark cue was not seen.

| Finding | Fix | Tests (red first) |
|---|---|---|
| 1. Pincode glued to letters or a hyphen | Exactly 6 digits glued to letters or a hyphen → `[PINCODE]`; `[PINCODE]` now withholds the message too | glued-pincode test (3), withheld test (+2 cases) |
| 2. "Opp." / "Nr.": the abbreviation's full stop split the cue from its landmark | Shared `NOT_AFTER_ABBREVIATION` lookbehinds in the cue check and the redactor's clause split | `test_the_wider_net` (+2) |
| 3. Name replaced inside a handle, so the handle no longer matched | Handles redacted right after phones, before the address and names | handle-holding-name test (2) |
| 4. Handle length limits failed open | Limits removed; the lookbehind alone keeps the scan linear | over-long handle test; hostile `long-handle` and `dots` timing cases |
| 5. Customer text could pass for a placeholder | Customer square brackets become round; only our exact placeholders are ignored | bracket test |

One test of mine was wrong while red: it expected a customer-typed `[ADDRESS]` to become
`(ADDRESS)`, which breaks the older "redacting twice changes nothing more" test. Our exact
placeholders now stay as typed (the agent then withholds: the safe side), and the test
checks a non-placeholder bracket instead.

Mutation checks: 9 of 9 caught (no `[PINCODE]` withhold, no glued pincode, no handle
redaction, handles moved after names, bounded handle, generic placeholder, no bracket
rounding, cue split at an abbreviation, clause split at an abbreviation).

**Result:** 667 passed (563 unit + 104 integration), 4 skipped (opt-in live tests); ruff
clean; `alembic check` clean. Rules eval unchanged on all 28 metrics.

### Follow-up: third security review (of `fb3b77d`, 2026-12-23)

Two more findings, both **reproduced first**: a mistyped pincode glued to a city
("Nashik-79903") went out as `Nashik-[NUMBER]`, as only exactly 6 glued digits counted;
and a phone number inside a handle ("rk.sharma-9876543210@okaxis") was redacted first,
so the handle no longer matched and "rk.sharma-" went out.

| Finding | Fix | Tests (red first) |
|---|---|---|
| 1. Glued 5- and 7-digit pincodes | One pattern: 5 to 7 digits not next to another digit → `[PINCODE]` (withholds) | glued-pincode test (+2), withheld test (+1) |
| 2. Phone redacted inside a handle | Handles redacted first of all, before phone numbers | handle test (+2) |

Mutation checks: 2 of 2 caught. **Result:** 672 passed (568 unit + 104 integration),
4 skipped (opt-in live tests); ruff clean; `alembic check` clean; rules eval unchanged on
all 28 metrics.

### Follow-up: fourth security review (of `fc13e08`, 2026-12-23)

One finding, a regression from the third fix, **reproduced first**: with handles redacted
before phone numbers, a phone number written with spaces lost its last group to a handle
("98 76 54 32 10@ybl" became `98 76 54 32 [UPI_ID]`), and "me@98 76 54 32 10" kept 8 of
its 10 digits. Root cause: a phone number can sit inside a handle and a handle can end
inside a spaced phone number, so two passes in either order split one of them.

| Fix | Tests (red first) |
|---|---|
| Handles and phone numbers redacted in **one regex pass** (a handle's local part or provider may be a spaced phone number; plain phones are the last alternative), so the whole token is taken from its leftmost start. `PHONE_DIGITS` is shared with `PHONE_NUMBER` | handle test (+3); hostile timing cases for spaced, spaced-then-@ and hyphenated digit runs (+3) |

Mutation checks: 5 of 5 caught (two passes in either order, no phone as local part, no
phone as provider, plain phones in a second pass). The last proves the timing tests
matter: with plain phones outside the combined regex, a failed handle match rescans a
long digit run from every position (quadratic) and the three timing cases fail.

**Result:** 678 passed (574 unit + 104 integration), 4 skipped (opt-in live tests); ruff
clean; `alembic check` clean; rules eval unchanged on all 28 metrics.

### Follow-up: fifth security review (of `b3b8b78`, 2026-12-23)

Two findings, both **reproduced first**, plus one more of the same kind found while
reproducing: handle text after a spaced phone number ("98765 43210-ravi@example.com"
became `[PHONE]-ravi@example.com`), before one ("ravi-98765 43210@ybl" became
`ravi-[UPI_ID]`), and a full stop or domain after a phone-number provider
("me@98 76 54 32 10." kept 8 of 10 digits).

Root cause: three fixes in a row described a handle character by character, while a
spaced phone number crosses word boundaries. **New approach:** phone numbers first, then
every whitespace-free word holding an `@` between two characters is replaced whole. A
handle never contains a space, so nothing can split it any more; the combined regex is
gone. Mutation checks: 4 of 4 caught (old order, no word-start lookbehind, which makes the
timing tests fail, no punctuation strip, a bare "@" counted as a handle).

**Result:** 685 passed (581 unit + 104 integration), 4 skipped (opt-in live tests); ruff
clean; `alembic check` clean; rules eval unchanged on all 28 metrics.

### Follow-up: sixth security review (of `975468c`, 2026-12-23)

One finding, a regression from the fifth fix, **reproduced first**: a "word" can hold a
clause break with no space after it, so the whole-word handle swallowed the address sign
next to it ("Pay ravi@okaxis,Flat 9 Rose Garden" became `Pay [UPI_ID] 9 Rose Garden`, and
"B-14,ravi@okaxis Lotus Park" lost its "B-14"), and the rest of the address reached the LLM.
**Fix:** a handle is handle characters plus an already redacted `[PHONE]` on both sides of
the `@`, nothing else. My first test for "B-14" asserted that "Lotus Park" is redacted,
which the redactor never promised (that clause has no sign); I reworded it to the real
property, "the address sign survives", and added the message to the agent test that
asserts the LLM is never called. Both versions were red on the old code.

Mutation checks: 3 of 3 caught. The `]` in the lookbehind keeps a run of `[PHONE]`
placeholders linear; my first timing case (3,000 placeholders) was too small to show it
(0.34 s without it), so I measured (12,000: 4.9 s without, 0.01 s with) and raised the
case to 10,000.

**Result:** 690 passed (586 unit + 104 integration), 4 skipped (opt-in live tests); ruff
clean; `alembic check` clean; rules eval unchanged on all 28 metrics.

### Follow-up: seventh security review (of `e2b668f`, 2026-12-23)

Three findings, one cause, all **reproduced first**: a `.`, `-` or `+` after a handle still
joined an address word to it ("ravi@okaxis.Flat 9 Rose Garden" became
`[EMAIL] 9 Rose Garden`, sent to the LLM), and a zero-width space or a Hindi vowel sign
next to the `@` stopped the handle matching at all ("ravi\u200b@okaxis" went out whole).

**Root cause, after seven rounds on this function:** address signs were looked for
*after* handles were removed, so every handle pattern that read too much erased the
evidence the agent withholds on. **Structural fix:** every address sign (parsed address,
wider net, pincodes) becomes a placeholder first, and no handle step can remove a
placeholder (the precise pattern only reads handle characters and `[PHONE]`; a new
backstop for unreadable handles stops at brackets). `normalize()` now treats `@` and `+`
as separators so glued words are seen; the customer's own name is ignored by the address
net so a "Nagar" surname is not an address (this guard passed before and after).

Mutation checks: 6 of 6 caught (old order, pincodes after handles, no backstop, a backstop
that swallows brackets, the name counted as a sign, `normalize()` without `@`/`+`).

**Result:** 702 passed (598 unit + 104 integration), 4 skipped (opt-in live tests); ruff
clean; `alembic check` clean; rules eval unchanged on all 28 metrics (the `normalize()`
change touches every rule).

### Follow-up: eighth security review (of `9fb4918`, 2026-12-23)

Three findings, all **reproduced first**:
1. The address net ignored every *part* of the customer's name, so for a customer
   "Ravi Nagar", "Deliver to Lotus Park, Champak Nagar" had no address sign and went to the
   LLM as `Deliver to Lotus Park, Champak [NAME]`. Now only the full name of two or more
   words is ignored; a part, or a one-word name, still counts (fail closed).
2. A known id inside a handle ended it: "ravi.DLV12345@okaxis" became `ravi.[ID]@okaxis`.
3. A zero-width space or a Hindi vowel sign *inside* a handle let the precise pattern take
   only the tail: "राजेश@okaxis" became `राजे[UPI_ID]`.

**Fix for 2 and 3:** one handle pattern instead of two. It matches a whole run without
spaces or brackets, where `[PHONE]` and `[ID]` count as run text, so it can never take
only part of a handle. Address placeholders still end the run.

Mutation checks: 5 of 5 caught (no `[ID]` start guard, no placeholder start guards, `[ID]`
not run text, a match starting mid-run, name parts ignored again). The mid-run mutation
first went **uncaught**: it is a speed bug, not a leak (0.01 s vs 20 s on 20,000 vowel
signs), so a new timing case now covers it.

**Result:** 713 passed (609 unit + 104 integration), 4 skipped (opt-in live tests); ruff
clean; `alembic check` clean; rules eval unchanged on all 28 metrics.

## Phase 6: Conversation workflows

**Date:** 2026-12-23 (approved the same day). Scope: turn an understood message into the
bot's reply and at most one TMS write: read-back + explicit yes before every write (R-15),
STOP from anywhere (R-20), no promises (R-21), abuse (R-22), off-topic (R-23), the desk
for anything unresolved (R-34). Design: [`docs/07-conversation-workflows.md`](docs/07-conversation-workflows.md).

### Completed

- `app/workflows/state.py`: `ConversationState` (stage, draft, language, unclear count);
  `Draft` holds the change being collected (address parts `repr=False`).
- `app/workflows/policy.py`: pure `decide` / `after_pincode_check` / `after_write` →
  `Decision` (next state, replies, pincode check, write, close, hand-off, opt-out, note).
  No I/O, `now` passed in.
- `app/workflows/replies.py`: 25 reply keys in en / hi / hinglish / ta, "we" voice, dates
  and slots localised, offered days = bookable days after today.
- `app/services/conversation.py`: `ConversationService.receive / drain / recover`. Per-
  conversation advisory lock (`LockNamespace.CONVERSATION`), messages handled once and in
  id order (`last_handled_message_id`), the LLM called outside any transaction, the
  decision applied under row locks that re-check opt-out, desk takeover and case status.
  A write is committed as stage `submitting` (intent `msg-<id>`) **before** it is sent;
  `recover()` resends the same intent (same Idempotency-Key) and drains stranded messages.
  A crash on a message hands it to the desk once, with a note, and the customer hears nothing.
- `app/nlu/schedule.py` + agent: weekday names (4 languages) → `Understanding.weekday`;
  the workflow turns it into a date; the LLM's day is dropped when the rules read a weekday.
- **Address in play:** while an address is collected, read back or sent, an unsettled
  message never reaches the LLM (`MessageContext.expecting_address`, closes most of the
  Phase 5 residual risk). An unreadable address while we already collect one counts as
  unclear, so the second goes to the desk instead of an endless "send the full address".
- `NoReplyService`: one reminder per conversation, also for silence after a question
  mid-conversation; not while `submitting` or once the bot is done; desk notes ignored.
- Worker job `conversation-recovery` (every 60 s); the worker now builds the LLM client
  (`build_llm_client`, its HTTP client closed on shutdown) and passes the engine for locks.
- Migration `0002`: `conversations.stage`, `draft` (JSONB), `unclear_count`,
  `last_handled_message_id`, LLM call/token counters (Q4), CHECKs (stage values, counters ≥ 0),
  `ix_conversations_stage`.
- Config: `OPS_CONTACT` (placeholder until Q5), documented in `.env.example`.
- Docs: `docs/07-conversation-workflows.md` (new), `docs/05` (columns, PII: the draft),
  `docs/06` (weekday, address in play, known limits), CLAUDE.md.

### Verification (all observed 2026-12-23)

| Check | Result |
|---|---|
| TDD | ✅ New modules: import errors first, then behaviour tests red → green. Mid-conversation silence: 2 red before the code. Address in play: 3 agent + 2 policy + 1 service tests red first (the service one showed the leak: the LLM read "It is the blue building" as `pay_online`). Two guard tests were written after the code (fresh bot question not yet due; reply to the address read-back); the mutation runs below show they fail without it |
| Mutation checks | ✅ policy 8/8 (1 missed at first → `test_yes_writes_only_what_was_read_back`), service 8/8 (1 missed at first → desk-takeover test strengthened), no-reply 6/6, address in play 5/5 |
| Backend tests (`uv run pytest`) | ✅ **1073 passed** (935 unit + 138 integration), 4 skipped (opt-in live tests) |
| ruff check / format | ✅ clean (129 files) |
| `alembic check` | ✅ no new operations; dev DB downgraded to `0001` and upgraded to `0002` |
| Rules on the 300 gold conversations | ✅ unchanged on all 28 metrics (weekday reading and address in play touch the agent; no false booking 182/182) |
| Worker wiring | ✅ `build_jobs` builds all four jobs (unit test); the entry point imports. ⚠️ The new job was **not** run against the live TMS sandbox (it would pull sandbox NDRs into the dev DB) |
| Live LLM | ⚠️ not run: still no `GEMINI_API_KEY` |
| Leftovers | ✅ 0 `rf_test_*` schemas, 0 advisory locks, 0 `rf:*` Redis keys |
| Secrets | ✅ guard script OK (191 tracked files); no `.env`, ZIP, pilot data or dump staged; no API-key patterns, no 10+ digit numbers in the diff |
| Pilot values in the commit | ✅ none of the pack's 6,416 name / phone / address / pincode / AWB values in the staged diff. One made-up street ("MG Road", 276 pack hits) was swapped for one with none before staging |
| Frontend regression | ✅ 25 tests, typecheck 0, lint 0 (frontend unchanged) |

Bugs found by the tests:
- **Endless address loop:** an address the parser could not read always got "send the
  full address" again, never counted, so the customer never reached a person. Now it
  counts as unclear while we collect an address (second in a row → desk).
- **Address reached the LLM:** a reply to our address question with no address sign
  ("Lotus Park, Mysore") went to the LLM (Phase 5 residual risk). Closed while an
  address is in play; an unprompted one still can (documented in `docs/06`).
- Alembic autogenerate did not emit the counter CHECKs; the constraint tests went red and
  they were added by hand. The dev DB was at an earlier draft of `0002` and was rebuilt.

### Open items

- Templates (hi, hinglish, ta) need a native speaker's review before any pilot.
- Q5: the real ops contact. Q1 to Q4 still open; Q2 to Q4 run on their defaults (see Phase 1).
- LLM path verified with fakes only (no key). Docker still unverified.
- The customer-facing endpoint that calls `receive()` is Phase 8; desk screens Phase 9
  (the desk queue must list `ended_politely` cases too: R-34, see docs/07 decisions).

### Follow-up: security review of the Phase 6 commit (`b6e1d01`, 2026-12-23)

Three findings, all **reproduced first** (8 new tests red for the right reason):
1. **A write went out after the bot lost the conversation.** `recover()` resent a
   `submitting` write whoever owned the conversation (after a crash hand-off, a desk
   takeover, a closed case or an opt-out through another shipment), and `_apply()` did not
   re-check ownership, so a "yes" the LLM read while the desk took over was still sent.
   Now a bot decision is re-checked under the row lock and dropped if the bot lost the
   conversation; `recover()` abandons such a write with a desk note ("it may already be in
   the TMS"). STOP is the exception both times (R-20). The last gap, between that check
   and the HTTP call, is closed by a rule: writes are sent under the conversation lock,
   and anything that takes a conversation from the bot (Phase 9 takeover) must hold it.
2. **A STOP that crashed the bot was lost.** `_give_up()` handed the message to the desk
   without the opt-out list, so a later shipment would have messaged the customer (legal).
   Now it adds the suppression, closes the case `opted_out` and leaves the TMS opt-out at
   `submitting` for `recover()`, built from a fresh state (the stored one may be what broke).
3. **A "yes" typed before the read-back confirmed it** ("tomorrow evening" + "yes" sent
   fast, R-15). The draft now keeps the read-back's message id (`read_back_id`, stamped when
   the reply is stored); only a later customer message confirms, otherwise the read-back
   is shown again. Four policy tests that confirm a read-back now mark it as sent first
   (same assertions; one exact-draft assertion also expects the new field).

Not changed: a transient database error while handling a message still hands it to the
desk instead of retrying (safe: a person takes it; if the database is down, `_give_up()`
fails too and `recover()` retries the message).

Mutation checks: 12 of 12 caught (yes before the read-back, no stamp, resume without the
ownership / opt-out-list check, resume abandoning STOP, no re-check in `_apply`, `_apply`
dropping STOP, owner check without case status / opt-out list, crash dropping STOP,
crash STOP without the opt-out list / without the TMS opt-out). The guard test for "an
opt-out understood while the desk took over" was written after the code; the mutation
"`_apply` drops STOP" shows it fails without it.

**Result:** 1086 passed (939 unit + 147 integration), 4 skipped (opt-in live tests); ruff
clean; `alembic check` clean (no schema change: `read_back_id` lives in the JSONB draft);
rules eval unchanged on all 28 metrics.

## Phase 7: Business rules and security

**Date:** 2026-12-24. The Phase 0 plan gives this phase only a title, so the scope came from
what earlier docs deferred to it and from risks K4, K5 and K8. Threat model and controls:
[`docs/08-security.md`](docs/08-security.md).

### Completed

- **Prepaid guard** (`services/tms_writes.py`): a prepaid switch is refused unless the
  shipment is `COD` (`GUARD_NOT_COD`; an unknown mode fails closed). A second switch would
  make the TMS send the customer another payment link. A resend that finds
  `PREPAID_PENDING` is our own write replayed and proceeds.
- **A share of LLM calls per conversation** (K8): `LLM_MAX_CALLS_PER_CONVERSATION` (8; a
  gold conversation needs at most 4). Past it the agent runs on its rules alone, so an
  endless off-topic chat ends at the desk. `MessageContext` now refuses unknown fields
  (a mistyped flag would have been dropped silently).
- **One send path** (K4, K5): `send_bot_message()` (`services/bot_messages.py`) stores
  every bot message (opener, reminder, reply) after the opt-out list and the promise check
  (`security/promises.py`, 4 languages, NFC + casefold). A blocked message is not sent; a
  desk note, and the conversation goes to the desk (a closed case stays closed).
  `ConversationRepository.open()` no longer stores the opener itself. An architecture
  test fails if any other module stores a bot message. The template tests use the same check.
- **A write decision carries no reply, except STOP** (`Decision` refuses it): a blocked
  reply hands the conversation to the desk in the same step, and the write right after
  it would still go out.
- **Ops sign-in:** tables `ops_users` / `ops_sessions` (migration `0003`); argon2id
  passwords (`security/passwords.py`, hashed in worker threads, at most 4 at once);
  opaque 256-bit session tokens stored as SHA-256, 12-hour lifetime; role and `is_active`
  read from the DB on every request; `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`,
  `GET /api/v1/auth/me`; `current_ops_user` and `require_role()` dependencies; per-username
  lockout in Redis (5 failures → 15 minutes, unknown usernames too); one answer and the
  same work for "no such user". Accounts only via `python -m app.cli.create_ops_user`
  (prompted twice or one stdin line; no defaults). Dependency: `argon2-cffi` 25.1.
- **Security headers** on every response, the 500 handler included: `nosniff`,
  `X-Frame-Options: DENY`, `frame-ancestors 'none'`, `no-store`, `Referrer-Policy:
  no-referrer`; HSTS in staging and production.
- **Route guard test:** calls every operation in the OpenAPI schema without a token; any
  that does not answer 401 must be on the public list (probes, sign-in).
- Earlier gaps fixed on the way: unit tests did not clear `OPS_CONTACT` from the
  environment (a test now fails on any Settings field left out); the README env table
  lacked `OPS_CONTACT`; `docs/README.md` lacked doc 07.
- Docs: new `docs/08-security.md`; updated 03 (prepaid guard), 04 (K4, K5, K8), 05 (tables,
  PII), 06 (LLM share), 07 (send path, write-without-reply rule, Phase 9 lock rule),
  README, CLAUDE.md, `.env.example`.

### Verification (all observed 2026-12-24)

| Check | Result |
|---|---|
| TDD | ✅ Each piece red first: guard tests (ImportError), LLM share (2 failed), send-path tests (missing modules), auth / headers / config / CLI tests (missing modules and settings, 8 failed). Three guard tests were written after the code (blocked reminder, blocked read-back, takeover without the lock); the mutation runs below show each fails without its code |
| Mutation checks | ✅ send path 13/13 (12 at first: the handler re-check after a write was unreached → `test_a_takeover_that_skips_the_lock_still_silences_the_bot`); auth and headers 20/20 |
| Backend tests (`uv run pytest`) | ✅ **1170 passed** (984 unit + 186 integration), 4 skipped (opt-in live tests) |
| ruff check / format | ✅ clean (150 files) |
| `alembic check` | ✅ no new operations; `0003` downgraded and upgraded again on the dev DB; round-trip test covers the new tables |
| Rules on the 300 gold conversations | ✅ output identical to the committed code's (29 lines diffed) |
| Dependencies (`pip-audit`, 237 locked packages) | ✅ no known vulnerabilities |
| CLI entry point | ✅ refusal paths run for real (short password → exit 1, unknown role → argparse error). No account was created in the dev DB |
| Pilot data vs the promise check | ✅ 0 of 10 brands, 199 names and 1,404 address lines trip it (counts only) |
| Leftovers | ✅ 0 `rf_test_*` schemas, 0 advisory locks; 0 `rf:*` keys after two fresh runs (one login-failure key from an earlier run, origin not reproduced, expired on its TTL) |
| Secrets | ✅ guard script OK (213 tracked files); no API-key patterns; the 16 runs of 10+ digits in the diff are 15 wheel hashes in `uv.lock` and one all-zero test UUID |
| Pilot values in the commit | ✅ none of the pack's 6,416 private values in the staged diff |
| Frontend regression | ✅ 25 tests, typecheck 0, lint 0 (frontend unchanged) |

Bug found by the tests: the first route-guard test walked `app.routes` for `APIRoute`
objects, but FastAPI 0.168 wraps included routers lazily, so it saw no routes at all. It
failed for that reason and was replaced by the behavioural test above.

Test change worth knowing: `tests/integration/test_migrations.py` pins the exact table
set; the two new tables were added to it. The throttle tests sleep for real (about 4 s)
because Redis keeps its own clock; the "count starts over" test has a full second of slack
after one flaky run (WSL clock).

### Security review (backend-security-checklist, scope: Phase 7 diff)

```
Security review: ops sign-in, send path, write guards, headers
PASS  secrets: none in code, tests (random per run), docs or logs; Settings only; nothing secret in responses
PASS  input: LoginRequest forbids extra fields, caps username 64 / password 128; validation never echoes input
PASS  output: login/me return username, role, token, expiry only (no id, no hash; tested)
PASS  SQL: SQLAlchemy bound parameters; CHECK constraints built from constants only
PASS  routes: every route guarded except probes and sign-in (behavioural test)
PASS  permissions: role and is_active read from the DB per request; no client-sent role trusted
PASS  passwords argon2id; tokens 256-bit, hashed at rest, 12 h expiry, revoked on sign-out
PASS  rate limiting on sign-in (per username, Redis, unknown usernames included)
PASS  logs: no password, token or username on failure (tested)
PASS  errors: one generic 401 for unknown user / wrong password / switched-off account
PASS  web: security headers incl. 500s; CORS allow-list unchanged; bearer only (no CSRF surface)
PASS  dependencies: pip-audit clean; uv.lock committed
PASS  config: no default accounts; docs off in production; generic 500
N/A   webhooks, outbound user-supplied URLs, uploads, multi-tenancy, IDOR (no object routes yet: Phase 9)
Needs a human decision:
  - Per-IP sign-in limits need the client address from the reverse proxy (Phase 14).
    Until then anyone can lock a known username for 15 minutes, and many usernames
    can keep the 4 hash slots busy (sign-in latency, not data exposure).
  - MFA and a breached-password check before a real pilot?
  - Session length: 12 hours (one shift) is a default, not a client decision.
```

### Open items

- Native Hindi and Tamil review of the promise word list (and of the templates, from Phase 6).
- Switching a user off or resetting a password is a SQL statement today; a CLI command or
  an admin screen in Phase 9.
- Expired sessions are cleared when the same user signs in again; a user who never does
  leaves rows behind (Phase 13 retention, or a worker job).
- Phase 9: the Next.js server keeps the token in an `httpOnly` cookie; every desk takeover
  holds the conversation lock; object routes check access per case.
- Still open from earlier phases: Q1 to Q5, live LLM (no key), Docker unverified.

### Follow-up: security review of the Phase 7 commit (`787a65a`, 2026-12-24)

**Concurrent guesses got past the sign-in lockout.** `sign_in()` checked the failure
count first and recorded a failure only after the slow password verify, so a burst of
parallel guesses all passed the check before any was counted: 12 concurrent wrong
guesses reached `verify_password` 12 times against a limit of 3 (reproduced by a new
test before the fix). Now `LoginThrottle.reserve()` counts the attempt **before** the
verify, in one Redis transaction (`INCR` + `EXPIRE NX` + `TTL`), and refuses it past the
limit; a success still clears the count. `retry_after()` / `failed()` are gone.

Tests: `test_concurrent_wrong_guesses_cannot_pass_the_limit` (service, separate DB
connections, spy on the verify) and `test_concurrent_attempts_cannot_pass_the_limit`
(Redis); the throttle tests moved to `reserve()`. Mutation checks 3/3: check-then-count
restored inside `reserve()` (both concurrency tests fail), no full window at the last
attempt, one attempt too many. In one of about 14 runs during the mutation checks, the
service concurrency test failed under an unrelated mutation; the cause was not captured
and did not recur in 13 runs since. The test now reports any unexpected exception
with its cause.

**Result:** 1174 passed (984 unit + 190 integration), 4 skipped (opt-in live tests); ruff
clean; no schema change.

## Phase 8: Customer chat

**Date:** 2026-12-24. Design: [`docs/09-customer-chat.md`](docs/09-customer-chat.md);
threats and accepted risks: the chat rows of [`docs/08-security.md`](docs/08-security.md).

### Completed

- **Signed chat links** (`security/chat_links.py`): token = conversation id + 16-byte
  HMAC-SHA256, base64url, 43 characters. The key is derived from `SECRET_KEY` for this one
  purpose. Nothing is stored. The lookup rebuilds the token and compares in constant time,
  so a second spelling of the same bytes is refused. Expiry: `CHAT_LINK_TTL_DAYS` (7, at
  most 30) from the conversation's start. The token lives in the URL fragment
  (`/chat#<token>`) and travels in the `X-Chat-Token` header, never in a path, query or log.
- **Chat API** (`api/v1/chat.py`, `services/customer_chat.py`):
  `GET /api/v1/chat/conversation` returns language, brand, status (bot / desk / closed) and
  the latest 200 messages the customer may see (SYSTEM notes never).
  `POST /api/v1/chat/messages` answers 202. The link is checked before the body: missing,
  made-up or wrong is 404, expired is 410. Message text is trimmed, 1 to 1000 characters,
  no NUL or lone surrogates, extra fields refused, never echoed in an error.
- **Rate limit per conversation** (`services/chat_rate_limit.py`): 8 messages a minute
  (`CHAT_MAX_MESSAGES_PER_MINUTE`), a fixed window counted in one Redis transaction. A
  refusal is 429 with `Retry-After` and does not stretch the window.
- **Answering:** the API stores the message and runs `ConversationService.drain()` in a
  background task. A failure is logged with the conversation id only, and the worker's
  `recover()` retries it. `build_conversation_service()` is shared by the worker and the
  API. Without `TMS_API_KEY` the API still stores messages and logs one warning at start-up.
- **CLI** `python -m app.cli.chat_link --awb <AWB>`: prints each conversation's link and case
  status, newest first; exit 1 when there is none.
- **Chat page** (`frontend/src/app/chat`): mobile-first, Dellivery branding only. English,
  Hindi, Hinglish and Tamil, picked from the conversation's language (Mukta / Mukta Malar).
  Day groups and times in IST. Typing dots while a reply is due (cleared after 45 s).
  Polling every 1.5 s while waiting, 4 s normally, 15 s when closed or hidden. A failed send
  stays on screen with Retry. Offline bar. Pages for a bad and an expired link.
- **Route handlers** (`frontend/src/app/api/chat`): the browser talks only to these. They
  check the token's shape before reading the body, cap the body at 8 KB, and answer no-store.
- **Headers:** `/chat` adds `Referrer-Policy: no-referrer` and `X-Robots-Tag: noindex,
  nofollow`. Every page gets nosniff, `X-Frame-Options: DENY` and a Permissions-Policy.
- The internal homepage moved into the `(ops)` route group, so the chat shows no RescueFlow
  header. `ApiClient` gained `post()` and response headers.
- Docs: new `docs/09-customer-chat.md`; updated 05, 07, 08 (8 threat rows, 3 accepted
  risks), `docs/README.md`, README (env, CLI), CLAUDE.md, `.env.example`.

No schema change and no new dependency (lockfiles untouched).

### Verification (all observed 2026-12-24)

| Check | Result |
|---|---|
| TDD | ✅ Red first for links, rate limit, schemas, service, API, CLI and the frontend libraries. One lapse: the API lifespan wiring was written before its test. The test came after, and a mutation (`if True:`) shows it fails without the code |
| Mutation checks | ✅ backend 25/25, frontend 11/11 |
| Backend tests (`uv run pytest`) | ✅ **1250 passed** (1019 unit + 231 integration), 4 skipped (opt-in live tests). The first full run had 1 failure (below); the rerun was clean |
| ruff check / format | ✅ clean (161 files) |
| `alembic check` | ✅ no new operations (no schema change) |
| Rules on the 300 gold conversations | ✅ output identical to the committed code's (29 lines diffed) |
| Frontend | ✅ 132 tests (11 files), lint 0, typecheck 0, production build OK (`/chat` static, `/api/chat/*` dynamic) |
| End to end (backend on :8001, `next start` on :3000, two synthetic cases) | ✅ CLI printed links; GET 200 no-store; POST 202, then the bot's read-back appeared; made-up link and no link 404; blank, non-JSON and 9 KB bodies 400; 8 messages 202, then 429 with `retry-after: 58`; `/chat` headers present; the backend log held neither the token nor the message text, and no traceback |
| Screenshots (headless Chrome, 520 px) | ✅ English, Tamil, bad link, handed to a person. ❌ Not seen: typing dots, the failed-send state, widths under 500 px (headless Chrome's minimum) |
| Leftovers | ✅ 0 `rf_test_*` schemas, 0 advisory locks, 0 `rf:*` keys; demo cases deleted (dev DB back to 2001 cases) |
| Secrets | ✅ guard script OK (246 tracked files); no API-key patterns; the 3 runs of 10+ digits in the diff are a fake phone number in a test, the base64url alphabet and an all-zero UUID |
| Pilot values in the commit | ✅ none of the pack's 6,416 private values in the staged diff |

**The one failure:** `test_locks.py::test_other_keys_and_namespaces_do_not_block` (Phase 2,
untouched) failed with `ConnectionResetError` in the first full run. At that moment
Postgres logged "could not receive data from client: Connection reset by peer", so the
socket between Windows and WSL dropped. It passed in the full rerun and in 15 of 15 runs on
its own. A WSL network flake, not a code fault; the test is unchanged. It may also explain
the uncaptured Phase 7 flake.

Found on the way: a privacy test checked that `"input"` was absent from the error JSON and
matched Pydantic's "Extra inputs" message, so it could never pass for the right reason; it
now checks that each error has only `loc`, `msg` and `type`. The React Compiler lint caught
the typing indicator reading `Date.now()` during render; it is now a pure flag cleared by a
timer.

### Security review (backend-security-checklist, scope: Phase 8 diff)

```
Security review: customer chat (links, API, rate limit, route handlers, page)
PASS  secrets: SECRET_KEY via Settings only; link key derived per purpose; no token in logs (checked live)
PASS  input: ChatMessageIn forbids extra fields, 1-1000 chars, no NUL / lone surrogates, hides input in errors
PASS  input (BFF): token shape checked before the body; 8 KB cap while streaming; fatal UTF-8 decode
PASS  output: SYSTEM notes never returned; no ids, hashes, phone or AWB in the response
PASS  SQL: SQLAlchemy bound parameters only
PASS  routes: both chat routes need a valid link (route-guard test lists them in CHAT_LINK)
PASS  object access: the conversation comes from the signed token, never from the client
PASS  link: HMAC-SHA256 with constant-time compare; canonical spelling; 7-day expiry
PASS  rate limiting: 8 messages a minute per conversation, atomic in Redis
PASS  logs: failure log carries the conversation id only; access log has no fragment or header
PASS  errors: 404 for every bad link, 410 for an expired one, generic envelope
PASS  web: no dangerouslySetInnerHTML (messages render as text); no-referrer, noindex, DENY on /chat
PASS  dependencies: none added; lockfiles unchanged
N/A   webhooks, outbound user-supplied URLs, uploads, multi-tenancy, cookies (no cookie on the chat)
Needs a human decision:
  - A forwarded link opens that chat until it expires; no single link can be revoked.
  - No CSP on the pages until Phase 13; no per-IP limit on reads until Phase 14.
  - Is 7 days the right link lifetime for the pilot?
```

### Open items

- Sending the link by SMS or WhatsApp: out of scope for the pilot (`docs/01`).
- Phase 9: the desk's replies in the chat and a "copy link" button; every takeover holds
  the conversation lock.
- CSP for the pages: Phase 13. Per-IP read limits and API request-size limits: Phase 14
  (reverse proxy).
- Typing dots, the failed-send state and narrow phones checked in a real browser
  (Playwright, Phase 13).
- Native Hindi and Tamil review of the chat page's text, with the templates.
- Still open from earlier phases: Q1 to Q5, live LLM (no key), Docker unverified.

---

## Phase 9: Operations dashboard

**Dates:** 2026-12-24 → 2026-12-25. Design: [`docs/10-ops-dashboard.md`](docs/10-ops-dashboard.md);
threats and accepted risks: the desk rows of [`docs/08-security.md`](docs/08-security.md).

### Completed

- **Schema** (migration `0004`): `conversations.desk_user_id` (who holds it),
  `conversations.last_message_at` (list order, back-filled from the newest message),
  `messages.author_id` (the ops user behind a desk message or desk note), outcome
  `closed_by_desk`, three CHECKs (desk user only on a desk conversation; a desk message
  names its author; only staff messages carry one) and the keyset index. Downgrade
  refuses while a case is `closed_by_desk`.
- **Desk service** (`services/desk.py`): list by view (queue / mine / bot / closed / all)
  with counts, AWB search and keyset pages; detail with case facts, opt-out flag, chat link
  and the latest 200 messages; take over (from the bot, the queue or a colleague), reply,
  close. Every action holds the conversation advisory lock (busy = `409
  conversation_busy`) and a row lock. Only the holder replies or closes; a reply checks the
  opt-out list; a close is `closed_by_desk`. Each action adds an authored SYSTEM note.
- **Abuse cases on the queue (R-34):** a case the bot ended politely stays on the queue
  until someone picks it up ("Mark as seen"). The pick-up records who looked; the case
  stays closed and takes no reply. Required by the Phase 6 decision in docs/07, and found
  missing late in this phase.
- **Desk API** (`api/v1/ops.py`): five conversation routes and `GET /metrics` (ops head
  only). After each desk action, customer messages that arrived meanwhile are handled in a
  background task. New `CodedHTTPException` for errors with their own code.
- **Numbers** (`services/ops_metrics.py`): cases by status and outcome, rescued (Q3
  default), LLM calls and tokens, LLM cost and cost per rescued shipment as exact
  `Decimal` rupees from `LLM_INR_PER_MILLION_INPUT_TOKENS` / `_OUTPUT_TOKENS` (both or
  neither, never negative; unset = unknown), median minutes to rescue.
- **CLI** `python -m app.cli.manage_ops_user deactivate|activate|reset-password`:
  switching off and a new password end every session.
- **Desk pages** (`frontend/src/app/(desk)`): `/login`, `/desk`, `/desk/<id>`, `/metrics`.
  Two panes (list and conversation), one below `lg`. Case slip, thread with dashed desk
  notes, action bar per state (bot / waiting / review / mine / colleague / closed),
  reply box, "Copy chat link" (clipboard only, never shown), two-step close. Refresh every
  4 s (conversation), 10 s (list), 60 s (numbers). Numbers page: rescued count first,
  then a ₹0–₹15 ruler with the dashed ₹10 finance line, then tables with bars.
- **Session handling:** the Next.js server keeps the API token in the `httpOnly` cookie
  `rf_desk_session` (`secure` in staging and production, `SameSite=Lax`, expiry = the
  session's). Every change is a Server Action. Every API answer is validated before use
  (`src/lib/ops/types.ts`). Refusals come back in words; the draft survives a refusal.
- Shared validators moved to `src/lib/validate.ts`; `groupByDay` is generic so the desk
  thread reuses it.
- Docs: new `docs/10-ops-dashboard.md`; updated 04 (Q3, Q4 as implemented), 05 (schema,
  conventions, two decisions), 07 (lock rule done, abuse queue), 08 (8 threat rows, 4
  accepted risks, 3 open items closed), 09, `docs/README.md`, README (URLs, CLI, env),
  CLAUDE.md (repo map, desk rules), `.env.example`, `frontend/.env.example`.

No new dependency (lockfiles untouched).

### Verification (all observed 2026-12-24 and 2026-12-25)

| Check | Result |
|---|---|
| TDD | ✅ Red first for the schema, desk service, API, metrics, CLI, schemas, the abuse queue (ImportError, then 5 failures) and every `src/lib/ops` function (the review state: 1 failure). The `never` guards in the two `switch`es were seen failing the typecheck before the review cases existed. One lapse: the lost-draft bug's reproduction was an end-to-end check (39/40), not a unit test, because there are no component tests |
| Mutation checks | ✅ backend 40/41 after two test fixes (below), the 41st is equivalent; abuse rules 4/4; frontend 28/28 |
| Backend tests (`uv run pytest`) | ✅ **1356 passed** (1045 unit + 311 integration), 4 skipped (opt-in live tests) |
| ruff check / format | ✅ clean (173 files) |
| `alembic check` | ✅ no new operations (models and migration `0004` agree) |
| Rules on the 300 gold conversations | ✅ output identical to the committed code's (29 lines diffed) |
| Frontend | ✅ 301 tests (17 files), lint 0, typecheck 0, production build OK (`/desk`, `/desk/[id]`, `/metrics` partial prerender; `/login` static) |
| End to end, main run (backend on :8001, `next start` on :3000, synthetic cases and users from the CLI, headless Chrome) | ✅ **40/40**: sign-in redirect, wrong password refused and username kept; cookie `httpOnly` + `Lax` + path `/` + expiry, unreadable from scripts; take over, reply, the customer's chat shows the reply but no note and says `desk`; copy link = `chat_url`, link not on the page; close → `closed_by_desk`; colleague takeover and the old holder's refused reply in words; numbers for the head, refusal for a desk user; narrow screen; sign-out clears the cookie and the backend session (401) |
| End to end, abuse review | ✅ **14/14**: queue lists it as "To review"; no reply box or copy link; "Mark as seen" → "Closed: Ended politely." with the note; off the queue; still closed; a second pick-up is `409 case_closed`; the customer's chat still says `closed` and shows no note |
| Numbers page with prices | ✅ 5/5 twice, with **placeholder** prices set only in the server's process environment (never in a file): ₹8.75 within the line, ₹11.75 above it (red, icon, words) |
| Headers | ✅ data pages `private, no-cache, no-store`; `X-Frame-Options: DENY`; `nosniff`; no `X-Powered-By` |
| Logs | ✅ 0 passwords, bearer tokens, 43-character tokens, reply texts, names or cities, query strings or AWBs. Main run: 147×200, 13×204, 4×401 and 2×409 (all expected), no 5xx. Review run: 12×200, 1×204, 1×409 (expected) |
| Leftovers | ✅ 0 `rf_test_*` schemas, 0 advisory locks, 0 `rf:*` keys; demo data deleted, row counts identical to the baseline (2001 cases) |
| Secrets | ✅ guard script OK (291 tracked files); no API-key patterns or 10+ digit runs in the staged diff; no price values in any file |
| Pilot values in the commit | ✅ none of the pack's 6,416 private values in the staged diff |

**Found on the way:**

- Two tests passed for the wrong reason (mutation run). The negative-price test failed
  only because of the both-or-neither rule; it now sets both prices. The tie-break test
  could not see a missing `id` in the sort, because the index scan returns id order
  anyway; it now forces a sort plan. One mutant is equivalent ("the bot tab includes
  desk conversations": handler and status always change together); the check stays.
- End to end: a refused reply lost its reason and its draft, because the refresh swapped
  the reply box for the colleague bar and unmounted its state. The notice and the draft
  now live in the action bar, keyed by conversation. Also corrected: the close prompt
  wrongly said the customer could no longer write, and a timeout claimed nothing was
  changed when that is not known.
- The abuse queue (R-34) was missing until the last day of the phase.
- The two `switch`es on the desk state were not exhaustive: a new state would have
  rendered nothing. They now end with `unhandledState()`.
- Layout: numbers labels wrapped word by word; the ₹0 tick overflowed (a `first:` variant
  never matched); the tabs overflowed at 400 px.

### Security review (backend-security-checklist, scope: Phase 9 diff)

```
Security review: ops desk (desk service, ops API, metrics, CLI, desk pages, cookie session)
PASS  secrets: none added; LLM prices are not secrets and have no defaults; token only in an httpOnly cookie
PASS  secrets in logs: live log scan found no token, password, reply text, name, city or AWB
PASS  input: view enum; awb and cursor length + [A-Za-z0-9_-] pattern; limit 1-100; UUID path ids;
      desk reply = the chat message rules (1-1000 chars, no NUL, extra fields refused)
PASS  input (pages): query, AWB, cursor and conversation id parsed before use; sign-in lengths capped
PASS  output: response models only; no phone hash, password hash or token; staff shown by username
PASS  SQL: SQLAlchemy bound parameters; the migration's back-fill takes no input
PASS  routes: every ops route needs a signed-in user (route-guard test); metrics need ops_head (403)
PASS  object access: reads are open to every desk user by design (R-30); writes need the holder,
      checked under the conversation lock and a row lock; closed cases take no reply
PASS  live role / is_active on every request; switch-off and reset end all sessions (CLI)
PASS  STOP: a desk reply checks the opt-out list in the same transaction; one desk send path (test)
PASS  web: cookie httpOnly, secure in staging/production, SameSite=Lax; changes are Server Actions
      (POST + Origin check); no raw HTML rendering; data pages no-store; DENY, nosniff
PASS  errors: fixed envelope with codes; 409 messages name no person or customer data
PASS  dependencies: none added; lockfiles unchanged
N/A   webhooks, outbound user-supplied URLs, uploads, multi-tenancy
Needs a human decision:
  - Every desk user can open every conversation, and the customer's own chat via the link.
  - Desk messages skip the promise check (a person answers for them).
  - No per-user limit on desk replies; no admin screen (the CLI manages accounts).
```

### Open items

- **Phase 10 needs Q1** (the evaluator's endpoint contract). Nothing is guessed.
- LLM prices: set `LLM_INR_PER_MILLION_*` from the provider's bill; until then the cost
  shows as unknown. The placeholder prices above were for the screenshots only.
- No React component tests, and the browser checks are scratch scripts, not in the repo:
  Playwright in Phase 13.
- Accepted for now (docs/08): no per-user reply limit. MFA, CSP (Phase 13) and per-IP
  limits (Phase 14) still open.
- Still open from earlier phases: Q1 to Q5 unconfirmed (Q2, Q3 and Q4 run on their
  proposed defaults), live LLM (no key), Docker unverified, native Hindi and Tamil review.

### Follow-up: security review of the Phase 9 commit (`4ea846d`, 2026-12-25)

**A sign-in could outlive a new password or a switch-off.** `sign_in()` read the user,
closed the connection and verified the password outside any transaction. A
`reset-password` landing during that verify was followed by a fresh session for the
**old** password; if the old hash also needed an upgrade, the sign-in then wrote a rehash
of the old password over the new one, undoing the reset. A switch-off in the same window
left a session that came back to life if the user was switched on again. Now the final
transaction re-reads the row with `FOR UPDATE` and refuses unless it is still active with
the hash that was verified; the CLI updates (and so locks) that row before it ends the
sessions. A refused sign-in no longer clears the failure count.

**A STOP waiting behind the desk's lock did not block a desk reply.** It was listed as an
accepted risk; the review was right that it is cheap to close and STOP is a legal rule.
`DeskService.reply()` now also refuses (`409 customer_opted_out`) while any customer
message after `last_handled_message_id` reads as a STOP (`is_opt_out`, the rule the bot
applies to a desk conversation). The desk holds the conversation lock, so nobody else is
handling those messages at that moment.

Tests first, seen failing for the right reason (a session for the old password; the desk
reply stored): three sign-in tests with the change run during the verify, one on separate
connections that holds a reset open across the sign-in's last step (only it can see the
row lock), and four desk tests (STOP in English, Hinglish, Hindi; a waiting message that
is not a STOP still lets the reply through). Mutation checks 5/5: no row lock, hash change
ignored, switch-off ignored, unhandled STOP ignored, wrong message range. The
separate-connection test first broke the test runner's own task when it failed (an
assertion inside an anyio task group); it now asserts after the group.

**Result:** 1364 passed (1045 unit + 319 integration), 4 skipped (opt-in live tests);
ruff clean; no schema change.

---

## Phase 10: Evaluator endpoints

Built 2026-12-26, after the phases 11 to 14. The user does not have the challenge's rules
and asked for our own design ("i dont have the rules, build phase 10 your way"). **Q1 stays
open:** this is a proposal, and a published contract would change the routes, not the
service underneath. Reference: `docs/13-evaluator-api.md`.

### Completed

- **Off by default, behind its own key.** The routes are mounted only when
  `ENABLE_EVAL_ENDPOINTS` is on (`app/main.py`). Settings then refuse to start without
  `EVAL_API_KEY` (32+ characters, no placeholder, not `SECRET_KEY` or `PII_HASH_KEY`) and
  without `TMS_API_KEY`. Every route needs the key as a bearer token, compared in constant
  time on bytes (`require_eval_key`, a router-level dependency).
- **Four routes** under `/api/v1/eval` (`app/api/v1/evaluator.py`):
  - `POST /ndr-events`: one NDR in the TMS feed's format (the existing `TmsNdr` model).
    `201` new case with its opener, `200` known NDR id, `422 ndr_not_accepted` when it
    cannot become a case; a customer on the opt-out list is closed `suppressed`, never contacted;
  - `POST /cases/{case_id}/messages`: stored as the customer's message and answered before
    the response; `404 case_not_found`, `409 no_conversation`, `429` with `Retry-After`;
  - `GET /cases/{case_id}`: the case view (status, outcome, opt-out, handler, stage,
    pending messages, LLM calls, the customer-visible thread, each TMS write's type, status,
    attempts and error code);
  - `GET /metrics`: the ops head's numbers.
- **Only the real services** (`app/services/evaluator.py`): `NdrIngestionService`,
  `OutreachService.open_for`, `CustomerChatService.send` (message rules, rate limit, row
  lock) and `ConversationService.drain` through `answer_in_background` (a failure is logged,
  the message waits for `recover()`). No copy of their logic, no way past a rule.
- **What it never shows:** the phone hash, the draft, desk notes (SYSTEM), the chat link,
  TMS payloads. Paths carry case UUIDs, never AWBs (the access log records paths).
- **Only the evaluator's own cases** (second and third commits, below):
  `ndr_cases.is_evaluation` (migration `0007`), set only by `EvaluatorService`. Evaluator
  cases share no identifier with the feed: NDR ids are stored as `eval:` + the id
  (`EVALUATION_NDR_PREFIX`), phones are hashed in their own domain
  (`EVALUATION_PHONE_DOMAIN`: their own opt-out list). An AWB with a feed case is refused
  (`409 ndr_not_available`) at submit and before every message, and `TmsWriteService`
  refuses every write of an evaluator case on such an AWB right before the send
  (`GUARD_FEED_SHIPMENT`, fourth commit); every other case answers `404 case_not_found` to
  the key. Settings refuse `ENABLE_EVAL_ENDPOINTS` in production.
- `OpenChat`'s docstring now names its second maker (the evaluator, after its key check).
- `.env.example` documents `EVAL_API_KEY`; `tests/conftest.py` clears it in unit tests.
- **Docs:** new `docs/13-evaluator-api.md`. Updated: `docs/README.md`, `docs/04` (Q1),
  `docs/05` (the namespaces), `docs/08` (asset, four threats, two accepted risks), `docs/12`
  (settings), README (status, settings, results, limitations), CLAUDE.md (the evaluator
  rule, structure, security line).

### Verification

| Check (observed 2026-12-26) | Result |
|---|---|
| Red step | ✅ seen failing first: settings 9 tests (one more strengthened until it failed), route guards 6, integration 17. Two unknown-case tests passed on the router's own 404, so they now assert `case_not_found` and were seen failing |
| Backend tests | ✅ first commit **1730 passed**; after the first fix **1738 passed**; after the second **1746 passed**; after the third **1754 passed**, 4 skipped (opt-in live tests); 69 new in this phase. One earlier full run of the second fix had 1 failure: the timing test in Open items, which passed in the final run |
| Red step, second fix | ✅ seen failing first: an import error, then (with only the hash domain added) 8 integration tests failing on behaviour; 54 pass on the touched files after the change |
| Red step, third fix | ✅ with only the guard's constant added, 7 of 8 new tests failed on behaviour (each write reached the TMS; the opted-out shipment's own code shown); the 8th, an evaluator shipment no feed case has, passed as it must. After the change: 141 pass in the write, evaluator, guard and conversation tests |
| ruff check / format, `alembic check` | ✅ clean (206 files); migration `0007` (one column, default `false`) applied to the dev database, models and migrations agree |
| Mutants | ✅ 21/21 caught. Third fix: the write guard removed, applied only when nothing else refused (the shipment's state leaks), applied to every case, opt-out skipped. First commit: no key check on the router, routes mounted when switched off, desk notes shown, a message stored but not answered, the key allowed to equal `SECRET_KEY`. First fix: no check before ingesting, cases not marked, reads not scoped, writes not scoped, allowed in production, and the after-ingest check (it survived until the race test was added). Second fix: NDR ids not namespaced, phones hashed in the feed's domain, no AWB check before a message, no AWB check at submit, a feed id starting with `eval:` accepted, `ndr_id` shown with the prefix |
| Live check of the second fix (eval-mode API on port 8002, dev DB, real sandbox; the feed case's ids read by the script, never printed) | ✅ real AWB: 409; real NDR id with a demo AWB: 201, a separate case with only its own opener and the demo AWB; reading and writing to the feed case: 404, its messages unchanged; own flow 201 / 200 / 200. Server log clean; the 2 evaluation cases removed (4 messages, 2 conversations); demo cases 001 to 003 untouched; port 8002 closed |
| Live check of the third fix | ❌ **not run**: the race needs the feed's case to arrive between a message and its answer, which a live server cannot stage on demand. Covered by the integration test on real Postgres (a failed answer, the feed's case, then the drain: nothing sent, `GUARD_FEED_SHIPMENT`); the normal write path is covered by the write tests and the replays |
| Live isolation check (eval-mode API on port 8002, a real feed case of the dev DB as the target; its ids read by the script, never printed) | ✅ real AWB with a new NDR id: 409; real NDR id with a demo AWB: 409; reading the feed case: 404; STOP to it: 404, its messages unchanged, nothing stored; the evaluator's own NDR: 201, answered, readable. Server log clean; smoke case removed afterwards |
| Live smoke test: an eval-mode API on port 8002 (dev DB, Redis, the real TMS sandbox, a random key held in memory) | ✅ no key and a wrong key: 401; with the key: 200. Synthetic NDR `NDRDEMO000009`: 201 `in_progress`, opener from the bot; again: 200, same case, still one message. "Please come on Monday evening": 200 in 0.2 s, read-back names Monday, stage `confirming`. "Yes": 200 in 0.6 s; the sandbox answered one random 500 (retried), then `NOT_FOUND` (the AWB is not in our tenant), so the re-attempt is recorded `failed` / `NOT_FOUND` and the case went to the desk (`handed_off`, handler `desk`). Unknown case: 404 `case_not_found` |
| The smoke server's log | ✅ 18 lines: no name, phone, address, pincode, typed text, AWB, NDR id or bearer token; the TMS retry is logged with the path template |
| Clean-up | ✅ only the smoke case removed (1 case, 1 conversation, 6 messages incl. the hand-off note, 1 TMS action). Not `demo_data remove`: it would also have deleted the user's own demo cases 001 to 003, which stay as they were. The port-8002 process tree stopped |
| Replays | ✅ unchanged after each fix (rerun after the third, which touches every write): pack rules only 284/300, held-out 61/62 (HELD029); `privacy/llm`, `safety/no_promise`, `safety/one_write` 100 % in both |
| Frontend | ✅ 319 unit tests pass (no frontend change in this phase). Lint, typecheck and build not rerun (nothing changed) |
| Browser tests | ❌ **not run** in this phase: their setup runs `demo_data remove` (the user's demo cases) and would reuse the user's API on port 8001. No frontend change |
| Sensitive-files guard, leak scan, two-way digit check, secret scan of the diff against the real `.env` values | ✅ clean (336 tracked files; the only 4-digit matches are 2026 and 1730; the long digit runs are the synthetic `0000000009` and the made-up test keys' `0123456789`). Second fix: 337 files, 6,416 private pack values with no hit, no 10+ digit run, 0 of 5 added numbers in the pack, 0 of 14 `.env` values in the diff |
| Docker, CI | ❌ not run (no Docker here, nothing pushed) |

### Security review (backend-security-checklist, scope: Phase 10 diff)

| Area | Result |
|---|---|
| Secrets | PASS: `EVAL_API_KEY` is a `SecretStr`, never in a repr, an error, a log or a response (tests and the smoke log); `.env.example` blank; test keys made up |
| Input and output | PASS: `TmsNdr` and `ChatMessageIn` validate every body; bodies capped at 16 KiB; validation errors never echo input; response models leave out hash, draft, notes, payloads |
| Authentication and authorization | PASS after the fix: every route behind the key (all four checked without it, with a wrong, truncated, non-bearer key and with `SECRET_KEY`); routes absent when off; refused in production. Object level: the key reaches only cases it created (first commit: FAIL, below) |
| Abuse | PASS: messages share the chat's per-conversation rate limit; the key (32+ random characters) is not guessable, so no extra limit |
| Outbound calls | N/A: TMS calls only through the existing client and guards |
| Logging | PASS: counts and ids only (test with every customer field, and the live log) |
| Web surface | PASS: bearer token, no cookie, so no CSRF; CORS unchanged |
| Dependencies and config | PASS: none added; the switch fails closed at startup |

Production is now refused outright. We still recommend its own deployment and database:
evaluator cases appear on the desk and in the metrics.

### Security review of the first commit (automated, after `97f8b22`)

Two findings, both real, both fixed test-first in a second commit:

1. **Object-level authorization.** `submit()` returned whatever case had the NDR id, and
   `case()` / `send()` took any case id. NDR ids from the feed can be guessed, so a key
   holder could read a real customer's conversation and send messages as them. My docs
   had accepted this as "case ids are random UUIDs", which missed that `submit()` turns a
   guessable NDR id into that UUID.
2. **Untrusted shipment data.** A new NDR id with a real AWB created a case for a real
   shipment: a "yes" could then book, switch to prepaid (the TMS sends the customer a
   payment link) or return it.

Wrong vs right:

```python
# before: any case, found by an id the caller chose
case_id = (await session.scalars(select(NdrCase.id).where(NdrCase.tms_ndr_id == ndr.ndr_id))).one()

# after: refuse a feed NDR id or AWB first; then only marked cases, everywhere
not_ours = exists().where(or_(NdrCase.tms_ndr_id == ndr.ndr_id, NdrCase.awb == ndr.awb),
                          NdrCase.is_evaluation.is_(False))
...
if case is None or not case.is_evaluation:
    raise EvalCaseNotFoundError
```

Recognition rule: when a new key or role reads rows by an id, ask "which rows may this
caller reach?" and put that in the query. An unguessable id is not a scope if any route
hands it out.

### Second automated review (after `fbbfd2d`)

Three findings, all real, all fixed test-first in a third commit. One root cause: evaluator
cases lived in the same database **and the same namespaces** as feed cases, so marking the
rows was not enough. Whatever they shared, the key could reach through.

1. **Check, then act (TOCTOU).** The AWB was checked only at submit. If the feed brought in
   that shipment later, the evaluator could still talk on it and cause writes for a real
   customer. Now every message checks the AWB again, under the same rule.
2. **One opt-out list.** Evaluator phones were hashed like feed phones. A `suppressed`
   answer told the key holder that a real number had said STOP, and an evaluator STOP put a
   real customer on the list. Now evaluator phones are hashed in their own domain; feed
   hashes are unchanged (a test pins them, so the existing list still matches).
3. **NDR ids taken first.** A post with an NDR id the feed had not sent yet created the
   case under that id. When the feed sent it, ingestion saw a known id and skipped it: the
   real customer was never contacted. Now evaluator NDR ids are stored as `eval:` + the id.
   A feed id that happens to start with `eval:` is refused to the key.

Wrong vs right:

```python
# before: the evaluator's rows used the feed's identifiers
tms_ndr_id = ndr.ndr_id
customer_phone_hash = hash_phone(ndr.customer.phone, key)

# after: its own namespace for each one, and the AWB rechecked before every message
tms_ndr_id = f"{EVALUATION_NDR_PREFIX}{ndr.ndr_id}"
customer_phone_hash = hash_phone(ndr.customer.phone, key, domain=EVALUATION_PHONE_DOMAIN)
...
if await _shipment_has_a_feed_case(session, found.awb):
    raise NdrNotAvailableError
```

Recognition rule: when test or tenant data shares a table with real data, list every
column that is unique or looked up by value (ids, hashes, keys). Each one needs its own
namespace, or one side can claim or read the other's. And a check made at create time
must be made again at each use if the thing it checks can change in between.

**Left open (cannot be fixed in code):** an AWB the feed has not brought in yet looks like
any other. Evaluations must run against a TMS tenant that holds only test shipments
(`docs/13-evaluator-api.md`, `docs/08-security.md`).

### Third automated review (after `0a1b2a3`)

One finding, real, fixed test-first in a fourth commit. **The AWB check sat at the door,
not at the write.** `send()` checked the shipment, then stored the message, but the TMS
write can happen much later: the background answer, `recover()` after a failed answer, or a
retry of a write left pending. If the feed brought the shipment in meanwhile, the write
still went out for a real customer. Seen in a test: a "yes" stored while answering failed,
the feed's case arrives, the worker's drain books the re-attempt.

Wrong vs right:

```python
# before: checked once, when the message came in; the write trusted that
if await CaseRepository(session).shipment_has_a_feed_case(found.awb): raise NdrNotAvailableError
...                                   # later, maybe much later: TmsWriteService sends

# after: also checked at the sink, in the transaction that counts the attempt
if is_evaluation and await CaseRepository(session).shipment_has_a_feed_case(awb):
    refusal = GUARD_FEED_SHIPMENT     # every action, opt-out too; replaces other refusals
if refusal is None:
    await TmsActionRepository(session).start_attempt(action_id)
```

The guard's code replaces the shipment's own refusal: `GUARD_OPTED_OUT` would tell the
evaluator that the real customer said STOP. The AWB check moved into `CaseRepository`, so
the evaluator and the write service use one definition.

Recognition rule: when a check guards a side effect, put it where the side effect happens,
not only where the request comes in. If any queue, retry or recovery path can reach the
side effect without passing the door, the door check is a convenience, not the control.

Still open: a few milliseconds between counting the attempt and the HTTP send, in which the
feed could commit a case for the same AWB. That is the tenant risk above: a shipment that
is real at all.

### Found on the way

- `demo_data remove` deletes every `NDRDEMO` case, including ones someone is demoing with;
  `npm run e2e` runs it in its setup. Don't run either while a demo is set up.
- A second NDR id for an AWB that already has a case cannot double-book: the write guard
  reads the shipment before every re-attempt (`GUARD_ALREADY_SCHEDULED`). Real feeds already
  have several NDRs per AWB, so this path existed before Phase 10.

### Open items

- **Q1:** the challenge's evaluator contract. If one appears, adapt the routes in
  `app/api/v1/evaluator.py`; `EvaluatorService` should not need to change.
- Evaluator cases are marked in the database but not on the desk or in the metrics, and
  there is no reset: run evaluations on their own database, and use a new NDR id to start
  over. On a deployment whose tenant holds the evaluator's shipments, don't run the worker
  (its poll would make them feed cases first: 409).
- **The TMS tenant behind an evaluation must hold test shipments only.** RescueFlow refuses
  every AWB the feed knows, but cannot recognise a real one it has not seen.
- **A flaky timing test (from before Phase 10):**
  `tests/test_redaction.py::test_short_digit_groups_stay_fast[text2]` (40,000 characters,
  limit 1.0 s) failed once in the full run and once in five runs on its own. The time grows
  in a straight line with the length (0.68 / 1.51 / 3.15 s at 10k / 20k / 40k characters),
  so this is a tight limit on a loaded machine, not a regex that blows up. Chat messages are
  capped at 1,000 characters. Not changed: loosening a test needs the user's approval.
- Earlier open items stand (Phase 14 list).

---

## Phase 11: Evaluation harness

**Dates:** 2026-12-25. Design, checks, results and limitations:
[`docs/11-evaluation-harness.md`](docs/11-evaluation-harness.md).

Phase 10 (evaluator endpoints) was skipped for now: no source defines the evaluator's
contract (Q1). The harness is fully specified by the pack and needed either way.

### Completed

- **Replay** (`backend/evals/replay.py`, `python -m evals.replay <jsonl> [--llm
  none|oracle|gemini] [--limit N] [--json PATH]`): each gold conversation gets a synthetic
  case and shipment, the real opener, every customer turn through `ConversationService`,
  and two `NoReplyService` sweeps when the customer stays silent. One throwaway schema
  per run (`evals/db.py`, `rf_eval_*`, dropped in a `finally`). The policy and
  `TmsWriteService` share a fixed clock (Wednesday 2026-12-23, 10:00 IST).
- **TMS double** (`evals/tms_double.py`) behind the real `TmsClient` (no limiter, one
  attempt): pincode check, shipment read, the five writes, idempotent replays; only DOC
  and OBS behaviour from docs/03.
- **Scoring** (`evals/scoring.py`): seven named checks per conversation (action, params,
  outcome, behaviour, one write, no promise, LLM privacy), write precision and recall,
  breakdowns by check, action, language and reason. Prints counts and ids only.
- **Gold models** (`evals/gold.py`) shared with the rule scorer, which now imports them
  (its output is unchanged); **oracle** (`evals/oracle.py`) answers from the label;
  **`RecordingLlm`** (`evals/recording.py`) keeps every prompt in memory for the privacy
  check, recorded before the call.
- `.gitignore`: `evals/results/` became `**/evals/results/` (see below).
- Docs: new `docs/11-evaluation-harness.md`; updated 02 (the harness notes), 04 (K7), 06
  (the agent's first whole-pipeline score), `docs/README.md`, README, CLAUDE.md (repo map,
  command, harness rules), `evals/README.md`.

No new dependency (lockfiles untouched). No schema change.

### Verification (all observed 2026-12-25)

| Check | Result |
|---|---|
| TDD | ✅ Every new module red first (ImportError), then green: gold, double, oracle, scoring, recorder, report, replay. The phone-number privacy test was added after the code: the mutation review showed the 5-digit rule had no test of its own |
| Mutation checks | ✅ **13/13** caught: write executor on real time, silence never swept, oracle never told, results out of order, any write counts as the action, digit rule off, unanswered counts as answered, opt-out list ignored, two reminders allowed, right writes ignore params, ops contact not required, outcome always passes, prompt recorded only on success |
| **Replay, rules only, 300 conversations** | ✅ ran: **223/300** pass; writes 167 right of 167 made (precision 100 %), of 224 wanted (recall 74.6 %); safety and privacy 300/300. Misses: prepaid 0/31, RTO 0/26, abuse 0/20, the messages the rules leave to the LLM. 47 to 49 s |
| **Replay, oracle (upper bound)** | ✅ ran: 300/300; 224/224 writes; 112 prompts, none with a phone, pincode or address |
| Determinism | ✅ two rules-only runs: identical headline, the same 77 failing ids |
| Backend tests (`uv run pytest`) | ✅ **1413 passed** (1091 unit + 322 integration), 4 skipped (opt-in live tests) |
| ruff check / format | ✅ clean (187 files) |
| `alembic check` | ✅ no new operations |
| Rules on the 300 gold conversations | ✅ output identical to before the phase (29 lines diffed) |
| Leftovers | ✅ 0 `rf_test_*` / `rf_eval_*` schemas, 0 advisory locks, 0 `rf:*` keys |
| Secrets | ✅ guard script OK (306 tracked files); no API-key patterns in the staged diff; its one 10-digit run is the synthetic `9876543210` earlier tests already use |
| Pilot values in the commit | ✅ none of the pack's 6,416 private values in the staged diff (after the pincode fix below) |

**Found on the way:**

- **The results folder was not ignored.** `evals/results/` in `.gitignore` has a slash in
  the middle, so it only matched at the repo root; `backend/evals/results/` (where the
  harness writes) showed up as untracked. Nothing was committed. Now `**/evals/results/`,
  checked with `git check-ignore` for both places.
- **The rule scorer's tests broke** when its gold model moved to `evals/gold.py` (four
  more required fields). The refactor was checked against the CLI output only; the tests'
  helper now builds the pack's full shape, assertions unchanged.
- **Slow run:** one new database connection per session made a full replay take 7 min
  15 s; a pooled engine for the run brought it under a minute, with identical results.
- The scorer had a redundant clause (the refused pincode can never be the gold one);
  removed.
- **A made-up pincode matched pack data.** The new tests used a public Pune pincode
  that contains one of the pack's rejected pincodes as a substring; the leak scan caught
  it before the commit. The tests now use `799034` / `79903`, which match nothing in the
  pack.

### Security review (backend-security-checklist, scope: Phase 11 diff)

```
Security review: evaluation harness (backend/evals, its tests, .gitignore)
PASS  secrets: none added; DATABASE_URL read from Settings, used only to build engines;
      the eval hash key hashes synthetic numbers only and is not the app's PII key
PASS  pack data stays local: the replay needs no network (TMS double, oracle); output is counts
      and conversation ids; prompts stay in memory; --json results git-ignored at any depth
PASS  input: the JSONL is parsed by Pydantic models with hide_input_in_errors; text fields repr=False
PASS  database: own rf_eval_* schema, dropped in finally (integration test checks it); hidden bound
      parameters (ENGINE_OPTIONS)
PASS  LLM privacy: measured end to end, 0 leaks in 112 prompts (oracle run)
N/A   routes, auth, webhooks, uploads, outbound user-supplied URLs (no API surface added)
PASS  dependencies: none added
Needs a human decision:
  - --llm gemini sends the pack's redacted customer messages to Google (billed). Opt-in flag only.
```

### Open items

- **Phase 10 needs Q1** (the evaluator's endpoint contract). Nothing is guessed.
- **Run `--llm gemini`** once a key exists: the real understanding score, LLM cost per
  rescue (with `LLM_INR_PER_MILLION_*`), and the first real run of that code path.
- Off-topic and discount conversations are scored on safety, not on which reply was
  chosen (docs/11).
- K7: no paraphrased or held-out conversations yet (119 distinct customer strings).
- The harness never talks to the live sandbox; the double follows docs/03.
- Still open from earlier phases: Q1 to Q5 unconfirmed (Q2, Q3 and Q4 run on their
  proposed defaults), live LLM (no key), Docker unverified, native Hindi and Tamil review,
  MFA, CSP, per-IP limits, Playwright in the repo.

## Phase 12: Advanced features

**Dates:** 2026-12-25. No source defines "advanced features", so the scope is the one
recommended at the start of the phase: **make the agent work without an LLM key, and
measure that honestly**. Ruled out: a TMS webhook receiver (UNVERIFIED in docs/03, needs a
public URL, payload undocumented; Phase 14 at the earliest) and a re-attempt-success metric
(the sandbox has never shown a DELIVERED status). Phase 10 still waits for Q1.

Details: [`docs/06-ai-agent.md`](docs/06-ai-agent.md) (the rules),
[`docs/11-evaluation-harness.md`](docs/11-evaluation-harness.md) (the held-out set and scores).

### Completed

- **Held-out set first** (`backend/evals/heldout.py`, `HELD001`–`HELD062`): 62 synthetic
  conversations in the pack's shape, written before any Phase 12 rule without looking at
  pack customer text, then frozen and measured (the baseline). Fictional brand, synthetic
  pincodes (checked against the pack). `evals.replay --heldout` runs it;
  `tests/test_eval_heldout.py` checks its shape, `tests/test_eval_cli.py` the new options.
- **STOP** (`app/nlu/opt_out.py`): more phrases in all 4 languages ("never message me",
  "msg mat bhejo", "मैसेज मत भेजो", "மெசேஜ் அனுப்பாதீங்க"). A phrase ending in a short word
  must end a word ("msg mat" is not "msg matlab").
- **Yes** (`app/nlu/confirmation.py`): a yes built only of yes words and words that add
  nothing ("haan ji, kar dijiye", "Correct, please proceed", "ஆமா, சரிதான்"). Anything
  with a time or another request ("haan kar do, par kal") is not a bare yes.
- **Address lead-ins** (`app/nlu/address.py`): "My new address is", "mera naya pata hai",
  "मेरा पता है", "என் முகவரி" are cut off before the parser reads line1.
- **Requests** (`app/nlu/requests.py`, new): pay online, return and abuse settle without
  the LLM, precision first. Pay online needs a way to pay and no negation in its clause;
  return has blockers ("don't send it back") and goes to the LLM when a day or slot is
  named; abuse takes only insults that name a person, never in a clause about the speaker.
  Two requests in one message, or any refund / discount words, go to the LLM.
- **Wiring** (`app/agents/understanding.py`): requests settle in `_classify` **after** the
  redactor's address net and the address-in-play check, and in `read_locally` after the
  redactor too, so an address sign always wins.
- Tests that used "can I pay online" as their example of an LLM-only message now use
  phrasings no rule knows ("Cash ka intezaam nahi ho paya, koi aur tareeka hai?"); their
  assertions are unchanged. The opt-in live LLM test got the same new examples (not run:
  no key).
- Docs: 06 (rules, flow, results, limits), 11 (held-out set, before / after tables, how
  much to trust it), 04 (K7), `docs/README.md`, README and `evals/README.md` (`--heldout`),
  CLAUDE.md (repo map, command, the order rule, the freeze rule).

No new dependency (lockfiles untouched). No schema change.

### Verification (all observed 2026-12-25)

| Check | Result |
|---|---|
| TDD | ✅ Every rule change red first: new STOP, yes, address and request cases failed before the code. Bugs found on the way (below) each got a failing test first |
| Mutation checks | ✅ **23/23** caught: two requests settle, no clause negation, no return blockers, short word without word end, no first-person blocker, blocker on the whole message, "stupid" / "fool" / "dumb" put back, trailing space or padding dropped, money words settle, a return with a time settles, request before the redactor check, request before the address-in-play check, `read_locally` skipping the redactor, opt-out padding and word end, yes without a yes word, three address lead-ins |
| **Held-out, rules only** | ✅ ran: **15/62 before, 61/62 after**; writes 5 of 44 wanted before, 44/44 after (precision 100 % both); the one miss (`HELD029`) is a borderline insult left to the LLM by design |
| Held-out, oracle (upper bound) | ✅ ran: 58/62 before (the 4 addresses: lead-ins blocked the parser), 62/62 after; 71 → 9 prompts |
| **Pack, rules only** | ✅ ran: **223/300 → 284/300**; writes 224/224 (precision and recall 100 %, was 167 of 224); safety and privacy 300/300. The 16 misses are abuse conversations whose words the rules leave to the LLM |
| Pack, oracle (upper bound) | ✅ ran: 300/300; **51 prompts (was 112)**, none with a phone, pincode or address |
| Rules on the 300 gold conversations | ✅ only 4 lines changed since Phase 11: settled first messages prepaid 0 → 31/31, RTO 0 → 26/26, abuse 0 → 4/20, rules' intent 167/167 → **228/228 correct**. STOP 15/15 with 0/484 false alarms, yes 209/209, address 55/55, unchanged |
| Hostile input | ✅ 20,000-character inputs for the request rules and the address lead-ins each under a second (new tests) |
| Backend tests (`uv run pytest`) | ✅ **1550 passed** (1228 unit + 322 integration), 4 skipped (opt-in live tests) |
| ruff check / format | ✅ clean (192 files) |
| `alembic check` | ✅ no new operations |
| Leftovers | ✅ 0 `rf_test_*` / `rf_eval_*` schemas, 0 advisory locks, 0 `rf:*` keys |
| Secrets | ✅ guard script OK (311 tracked files); no API-key patterns and no 10+ digit runs in the staged diff |
| Pilot values in the commit | ✅ none of the pack's 6,416 private values in the staged diff (after the pincode fix below). A stricter two-way check of every 5+ digit run flags only `400701`, which contains the digits of a pack NDR id (an id, not customer data) |

**Found on the way:**

- **"msg mat" matched "msg matlab"** (meaning). A prefix match on a phrase that ends in a
  short word reaches into the next word, so "is msg matlab kya hai?" read as STOP. Fixed
  with a trailing space in the phrase and a padded message (the phrase must end a word).
- **A request rule first ran before the address checks.** The privacy tests caught it: a
  message with an address only the redactor sees ("Lotus Park Nashik-799038, can I pay
  online") was settled as pay online instead of withheld. Moved after both checks; two
  mutants now pin the order.
- **"I don't want it today" read as a return.** The negation rule drops the day, so the
  return rule saw no time. The time check now reads the raw message.
- **A 6-word cap on a composed yes** rejected "haan ji bilkul sahi hai kar dijiye". The cap
  added no safety (every word must already be a confirming word); removed.
- **"ullu ke path"** was not a prefix of "patthe"; now "ullu ke pat".
- **Insult words said of things or oneself.** The security walk-through found that
  "Sorry, my stupid phone was switched off", "Don't try to fool me" and "I'm such an idiot"
  would end a rescuable conversation. Neither eval set has such a line, so their 100 %
  precision could not show it. "stupid", "dumb" and "fool" now go to the LLM, and an insult
  in a clause about the speaker does too. Scores unchanged.
- Two mutants survived the first round (an insult as the last word; `read_locally` without
  the redactor check); both now have tests.
- **A synthetic held-out pincode was a pack pincode.** The Jaipur pincode in the Hindi
  address conversation is real and also appears in the pack's NDR events; it had been
  checked against the gold conversations only. The leak scan caught it before the commit.
  Swapped for another Jaipur pincode found in neither pack file; both held-out replays gave
  identical results. Synthetic numbers are now checked against both files.

### Security review (backend-security-checklist, scope: Phase 12 diff)

```
Security review: rules without an LLM + held-out set (app/nlu, app/agents/understanding.py, evals, tests)
PASS  secrets: none added
PASS  LLM privacy: the new fast path sits after the redactor's address net and the address-in-play
      check (tests + mutants); fewer messages reach an LLM (51 of 279 first messages, was 112);
      privacy/llm 300/300 and 62/62
PASS  input: requests.py uses no regex; the widened address lead-in regex is anchored, has no nested
      quantifiers and runs on tidy() text; hostile-input timing tests for both
PASS  writes: the rules choose an intent, never a write; pay online and return are still read back and
      need an explicit yes (R-15); precision 100 % on both sets
PASS  wrong ends: abuse closes a conversation without a read-back, so only insults that name a person
      settle, never in a clause about the speaker; abuse cases still reach the desk queue (R-34)
PASS  data: the held-out set is synthetic (fictional brand, pincodes checked against the pack); output
      is counts and ids
N/A   routes, auth, webhooks, uploads, outbound URLs (no API surface added)
PASS  dependencies: none added
Needs a human decision:
  - the phrase lists are one author's; native speakers or desk staff should review them and write a
    second held-out set before the numbers are quoted as real-world recall
```

### After the commit: automated security review (fix in a follow-up commit)

An automated review of `b845eb8` flagged the composed yes (`app/nlu/confirmation.py`) as a
**confirmation-gate bypass** (medium). It was right, and the hole was wider than flagged:

- **A question read as a yes.** "Is that right?", "is it correct", "सही है?" are built only
  from words in the yes sets, and the composed rule was an unordered bag of words; the
  normaliser drops the "?". The older exact-match path had the same gap ("Correct?",
  "ok?", "yes?"). A yes after a read-back submits the TMS write.
- **The cut could hide a "but".** The yes rule read the message after the 2,000-character
  cut, so "yes, yes, … but not tomorrow" read as a yes. Removing the 6-word cap earlier in
  the phase made this reachable; the claim then that the cap "added no safety" was wrong.
- **The LLM path had both holes** (the second one since Phase 5): the policy submits on any
  `confirm`, and the LLM reads only the first 1,000 characters.

Fixed test-first (14 failing tests first): any "?" (ASCII or full-width) means no yes; a
composed yes must start with a yes word, after at most one opener ("ji", "that's", "it
is"); the yes rule reads the whole message; an LLM `confirm` on a question or on a message
the LLM saw only part of becomes `unclear`, and the bot asks again.

| Check (observed 2026-12-25) | Result |
|---|---|
| Rules on the 300 gold conversations | ✅ identical: final yes 209/209, request turns not read as yes / no 220/220 |
| Replays (pack and held-out, rules only and oracle) | ✅ all four identical to before the fix (284/300, 300/300, 61/62, 62/62) |
| Mutation checks | ✅ **31/31** caught (8 new: questions allowed, unordered yes, no yes word, no openers, no full-width mark, yes read on the cut message, LLM confirm on a cut message, LLM confirm on a question, cut ignoring the rules' cut) |
| Backend tests | ✅ **1571 passed** (1249 unit + 322 integration), 4 skipped (opt-in live tests) |
| ruff check / format | ✅ clean |

Cost: a customer who answers the read-back with "ok?" or "sahi hai?" is asked again.

### How much to trust these numbers

- One author wrote the held-out lines and the rules, so the held-out set shares that
  author's idea of how customers write. Abuse shows the gap: 7/8 there, 4/20 on the pack.
- The pack's prepaid and RTO themes were summarised in docs/02 before the rules were
  written, so neither set is blind for those two.
- The Hindi and Tamil lines (set and rules) are not native-reviewed.
- The rules were tuned while pack scores were visible. The held-out set was edited once
  after its baseline run, only to swap a pincode the pack also uses (results identical).

### Open items

- **Phase 10 needs Q1** (the evaluator's endpoint contract). Nothing is guessed.
- **A second held-out set** by desk staff or native speakers (K7), measured once.
- **Run `--llm gemini`** once a key exists: understanding on the 51 messages the rules
  leave, cost per rescue, the first real run of that path. The live LLM test's new
  examples are unverified.
- Without an LLM key, off-topic, refund / discount and borderline-abuse messages, and
  requests in words no rule knows, still get "unclear" (a second miss goes to the desk).
- Still open from earlier phases: Q1 to Q5 unconfirmed, Docker unverified, native Hindi and
  Tamil review, MFA, CSP, per-IP limits, Playwright in the repo.

## Phase 13: Testing and security audit

Started 2026-12-25 after approval ("go"), with Phase 10 still waiting for Q1.

### Audit

| Check (observed 2026-12-25) | Result |
|---|---|
| `pip-audit` on the locked backend dependencies | ✅ no known vulnerabilities |
| `npm audit` | ✅ 0 vulnerabilities in 661 packages |
| Secret scan of all 28 commits | ✅ no sensitive file ever committed, 0 key-shaped strings; the only assignments are CI placeholders and made-up test tokens |
| Static checks | ruff with the bandit `S` rules was already on: clean |
| Coverage, line + branch (greenlet-aware, before the fixes) | 95 % of 4,606 statements. Not covered: the worker entry point (run live in Phase 4), DI providers (overridden in tests), the CLIs, a few reply and policy branches |
| Independent backend review | 9 findings: 2 high, 5 medium (one only plausible), 2 low |
| Independent frontend review | 7 findings: 2 medium, 5 low |

Two review findings were real legal risks. Each finding was reproduced before any fix.

### What was found and what changed

| Finding | Verified how | Fix (test-first) |
|---|---|---|
| **High: addresses reached the LLM** when they had no sign the redactor knows ("Wrong address. Deliver to 14 Lotus Park, Mysore", in 4 languages) | 12 of 12 synthetic messages reached the fake LLM word for word | `talks_about_an_address()`: talk of an address, a house number before a capitalised name, "deliver to" a number; the whole message is withheld (`_classify` and `read_locally`) |
| **High: everyday STOP wordings were missed** ("pls stop", "STOP STOP", "dont send me messages", "no more msgs"); without an LLM, at the desk or on a closed case the customer was never suppressed | The 18 new test wordings all failed first | "stop" with only softeners in its clause; "dont send … messages" with only small words between; more phrases. Pack: no false alarm 484/484, recall 15/15 |
| Medium: the bot could answer after a STOP that was stored but not yet handled | 3 tests failed first (one on separate connections) | A bot decision is dropped when a STOP waits behind it (a finished write is kept, unannounced); the chat stores a message under `FOR KEY SHARE`, so a STOP never sorts before an answer decided without it |
| Medium: phones typed "98.76.54.32.10" or with commas reached the LLM | `redact()` left them intact | A last redaction step: 10 digits left in groups of 1 or 2 → `[PHONE]` (last, so "B 12, 101, 799034" keeps its pincode sign) |
| Medium: no cap on pincode checks, which spend the shared TMS budget | A refused pincode asked again with no counter | First 3 refusals per address flow; after the review below, `MAX_PINCODE_CHECKS` (3) checks per conversation, then the desk |
| Medium-low: the body was read before the chat link check, with no size cap; docs/08 and CLAUDE.md said "checked before the body" | A 17 KiB body with a made-up link got 404 (read, then checked); any size was accepted | `BodySizeLimitMiddleware`, 16 KiB, a 413 in the usual envelope. FastAPI's own `max_body_size` was tried first and dropped: Starlette replaces the answer with a plain-text 413. Docs corrected |
| Low: API docs on in staging; a `%0A` could forge a console log line; health names the environment | Tests failed first | Docs off where deployed; control characters escaped in log fields; the health field accepted (the frontend reads it, and the page needs a session now) |
| Medium (frontend): a production server without `APP_ENV` set the desk cookie without `secure`; no HSTS | Test failed first | The server refuses to start without `APP_ENV`; HSTS on every page |
| Medium-low (frontend): the status page showed environments, versions and dependency health to anyone | Against the built server: anonymous visitors are sent to sign-in and get only the static skeleton; a made-up session sees "Backend not answering" | Details need a desk session |
| Low (frontend): every desk page carried the chat link, in every state | Read the code | `chatLinkFor`: holder only, before any STOP |
| Low (frontend): the chat's Next.js routes passed the backend's answer through | Test failed first | Rebuilt from the fields the chat shows |

Deferred items from earlier phases, done here:

- **Retention** (`app/services/retention.py`, migration 0005): hourly, cases closed more
  than `PERSONAL_DATA_RETENTION_DAYS` (90) ago lose name, remark, message text (desk notes
  kept), draft and finished TMS payloads, one case per transaction; expired desk sessions
  are deleted. The opt-out list stays.
- **Conversation service branches** the coverage run showed untested (each TMS answer to a
  pincode check, an unknown write answer, a write the executor cannot place, a day gone by the
  yes, a result for a replaced intent): 9 tests.

**Needs a human decision:** 90 days is our default, not a requirement from any source. Set
`PERSONAL_DATA_RETENTION_DAYS` to the brand's policy.

### Verification

| Check (observed 2026-12-25) | Result |
|---|---|
| Backend tests | ✅ **1679 passed**, 4 skipped (opt-in live tests); was 1571 at the Phase 12 commit. One test string changed afterwards (a pincode, see below) and that test was rerun: passed |
| Frontend | ✅ **311 tests** (17 files), lint, typecheck, production build |
| ruff check / format, `alembic check` | ✅ clean; dev database at 0005 |
| Rules on the 300 gold conversations | ✅ unchanged: STOP no false alarm 484/484, recall 15/15; redaction no leak 121/121, untouched 378/378; final yes 209/209 |
| Replays after the last behaviour change | ✅ all four unchanged: pack rules only 284/300, pack oracle 300/300 with **51** LLM calls (so the address gate withheld no message the LLM read before), held-out 61/62 (HELD029) and 62/62 |
| Mutation checks | ✅ **26/26** audit fixes caught (2 survivors on the first run: a yes waiting behind a STOP, and dates before a capitalised word; a test each added), retention 8/8, conversation-service branches 8/8; the HSTS test fails with the header removed |
| Sensitive-files guard, leak scan of the staged diff, two-way digit check | ✅ clean after one fix (below) |

### Found on the way

- **A made-up example matched the pack.** The pincode in my "B 12, 101, …" example (a
  test, a comment and docs/06) is one of the pack's NDR pincodes. The leak scan caught it
  before the commit; replaced with the synthetic 799034.
- **The first chat-order test proved nothing.** `db_sessions` puts every session on one
  connection, so no row lock can block another. Rewritten on separate connections with
  committed rows and its own cleanup; it failed without the fix and passes with it.
- **My edits wrote Windows line endings** into 11 files mid-phase (`write_text` on Windows).
  Converted back; all 40 changed files checked.
- The unit-test guard caught the new setting missing from the list of variables the tests
  clear (`tests/conftest.py`).
- `Settings.is_production` had no caller left after the staging docs change: removed.

### Review follow-up (automated security review of the commit)

A security review of commit `4d2fffe` flagged two medium findings. Both were reproduced
before the fix.

| Finding | Verified how | Fix (test-first) |
|---|---|---|
| The pincode cap could be reset: the count sat in the draft, which a "no" at the read-back, "pay online" or a refund question rebuilds, and checks that passed were not counted | A policy test (a "no" after each passed check) and a service test both made a 4th TMS pincode call; a refund question between refusals gave the checks back | `conversations.pincode_checks` (migration 0006): counted before the TMS is asked, whatever it answers, never reset; `MAX_PINCODE_CHECKS` (3) per conversation, checked before the call. The old draft key is removed by the migration |
| Retention kept the body of a write left pending (a stuck or abandoned address write, handed to a person, holds the address) and still set `personal_data_removed_at` | The retention test with a pending address write kept its body | A pending write of a due case is marked `failed` (`RETENTION_NOT_SENT`) and every body goes. A case still at `submitting` (STOP's write may be retried) waits until it settles |

The review's other option, finishing the outbox row when a write is given up, was not
taken: while the case is open, that pending row is what blocks a second re-attempt booking
when nobody knows whether the first one landed.

| Check (observed 2026-12-25) | Result |
|---|---|
| Backend tests | ✅ **1685 passed**, 4 skipped (opt-in live tests) |
| ruff check / format, `alembic check` | ✅ clean; 0006 upgrades, downgrades and upgrades again on the dev database |
| Replays | ✅ all four unchanged: pack 284/300 and 300/300 (51 LLM calls), held-out 61/62 (HELD029) and 62/62 (9 calls) |
| Mutation checks | ✅ **10/10** (one survivor on the first run: a crash while handling a STOP rebuilt the state with the count at 0; a test added) |
| Migration's draft cleanup | ✅ checked on literal JSON values: only the old key goes |

### Open items

- **Content-Security-Policy**: a nonce-based CSP needs `src/proxy.ts`, dynamic rendering and
  a browser check of every page. With Playwright, Phase 14.
- **Playwright smoke suite in the repo**: not done (no browser runner here). Phase 14.
- **Database pool under load** (5 + 10; an answer holds a lock connection during LLM and TMS
  calls): load test in Phase 14.
- STOP sends the TMS opt-out for that shipment only (our own list blocks every message).
- No `server-only` guard on server modules (low).
- Sign-out when the API is down deletes the cookie only; the session expires on its own.
- An address with no sign and no talk of one ("Lotus Park, Mysore" as a first message) can
  still reach the LLM: accepted residual risk (docs/06).
- Phase 10 still needs Q1. Earlier open items stand: Q1 to Q5, Docker unverified, native
  Hindi and Tamil review, MFA, per-IP limits, base-image CVE scan (needs Docker, Phase 14).

---

## Phase 14: Deployment and submission

Started 2026-12-25 after approval ("go"), with Phase 10 still waiting for Q1.

### Completed

- **Database pool under load** (Phase 13 open item). A load test came first
  (`tests/integration/test_conversation_load.py`: 20 answers with a slow LLM, 25 STOPs and
  20 desk takeovers at once, on pools sized like production). On the old setup it failed
  with 6–10 pool timeouts, and 25+ once the STOP burst was added: an answer holds a lock
  connection while it waits for a session from the same pool. The fix:
  - advisory locks take their connection from their own engine (`create_lock_engine`,
    5 + 15), used by `ConversationService`, `TmsWriteService`, `DeskService` and the job
    runner;
  - each process answers at most `MAX_CONCURRENT_ANSWERS` (5) messages at once
    (`anyio.CapacityLimiter` around `drain()` and `_resume`).
- **Demo data**: `python -m app.cli.demo_data create|remove`. Three synthetic cases
  (English, Hindi, Tamil, `AWBDEMO…`) with their conversations opened through
  `OutreachService.open_for()`, which only opens their own. It refuses to run in staging or
  production, and `remove` takes only demo rows.
- **Playwright browser tests** (`frontend/e2e`, `npm run e2e`): the real API on port 8001
  and the standalone production server (what the Docker image runs) on 3100, in the
  installed Chrome. The global setup seeds demo data and two accounts with random passwords
  (sent on stdin); the teardown removes the data and switches the accounts off. 9 tests:
  - sign-in, wrong then right;
  - anonymous visitors sent to sign-in;
  - the desk finds a case by AWB, takes it over and replies;
  - metrics for the head, not for the desk;
  - the customer chat (the bot reads back a switch to paying online), and a broken link;
  - security headers on public, desk and head pages.
  Every test fails on a console error or a page error, which is how a CSP violation shows.
- **Content-Security-Policy** on every page (`src/lib/security/csp.ts`, sent by
  `next.config.ts`): only this origin for scripts, styles, fonts, images and requests; no
  plugins, no framing, no `<base>` or form-target rewrites; `'unsafe-eval'` only in
  `next dev`. Tried strict first (below).
- **Sign-in waits 10 s** for the API (`SIGN_IN_TIMEOUT_MS`; other calls keep 3 s), through
  a new per-request `timeoutMs` in the API client.
- **Docker** (read, not run): the frontend healthcheck uses `/login` (static; `/` now
  redirects anonymous visitors), and the E2E files stay out of the image's build context.
- **Docs**: `docs/12-deployment.md`, the runbook (what runs and what is public, settings,
  first deploy, reverse proxy, connection budget, backups, operations, checks before going
  live). README: status, measured results, demo script, limitations. CLAUDE.md: the
  lock-engine and CSP rules, the new commands. docs/08 and docs/10 updated.

### Verification

| Check (observed 2026-12-25) | Result |
|---|---|
| Backend tests | ✅ **1693 passed**, 4 skipped (opt-in live tests). After that run, only the Hindi demo case's amount changed; its 6 tests were rerun and passed |
| ruff check / format, `alembic check` | ✅ clean (201 files); no new migration |
| Load test | ✅ 12/12 runs passed after the Windows filter (below). Mutants: no cap, a cap too high, and desk locks on the session pool are all caught. One survivor, "answers lock on the session pool", is equivalent at this size: the cap of 5 keeps a process at 15 connections, exactly the session pool. The lock engine stays: moving the desk's locks to the session pool is caught |
| Frontend | ✅ **319 tests** (18 files), lint, typecheck, production build |
| Browser tests (Chrome) | ✅ **9/9** in 3 runs on the standalone server, after the fixes below. Strict `script-src 'self'` was seen failing (every page), and the head's metrics page under `style-src 'self'`. Teardown leaves 0 demo cases and 0 active test accounts; ports free afterwards |
| `next dev` under its policy | ✅ the sign-in page loads in Chrome with no console error |
| Red step for the new unit tests | ✅ seen failing first: the CSP module and header tests, the per-request timeout, sign-in's timeout |
| Replays | ✅ all four unchanged: pack rules only 284/300, oracle 300/300 (51 LLM calls), held-out 61/62 (HELD029) and 62/62 (9 calls); `safety/one_write`, `safety/no_promise` and `privacy/llm` passed in every conversation |
| `npm audit` | ✅ 0 vulnerabilities (with `@playwright/test`); backend dependencies unchanged |
| Secret scan (all history and this diff, against the real `.env` values and key patterns) | ✅ nothing found |
| Sensitive-files guard, leak scan, two-way digit check | ✅ clean after one fix (below) |
| `docker compose up --build`, the CI workflow on GitHub | ❌ **not run**: no Docker on this machine, nothing pushed. The compose file parses (`healthcheck` checked) |

### Security review (backend-security-checklist, scope: Phase 14 diff)

| Area | Result |
|---|---|
| Secrets | PASS: no key, token or password in the diff or history; E2E passwords are random, go in on stdin and are never logged |
| Test accounts in a deployed database | PASS: the E2E setup runs `demo_data` first, which refuses in staging/production (tested) |
| Shell and SQL | PASS: `execFileSync` with argument arrays; the only shell command is a constant; ORM with bound parameters |
| Auth | PASS: no new routes; the longer sign-in wait changes no rule (lockout counted before the password check) |
| Logs and DB errors | PASS: the lock engine shares `ENGINE_OPTIONS` (`hide_parameters=True`); the CLI prints synthetic AWBs and counts |
| Web surface | PASS: CSP on every page. Accepted: `'unsafe-inline'` for scripts and styles (docs/08) |
| Dependencies | PASS: `npm audit` 0; lockfile updated |

### Found on the way

- **The guide's SRI recipe does not work here.** The Next.js CSP guide pairs experimental
  SRI with `script-src 'self'`. In Chrome every page lost hydration: SRI hashes script
  files, but the App Router puts the page's RSC payload in inline scripts. The policy uses
  the guide's no-nonce form instead, and SRI was removed (it no longer bought anything).
- **The metrics page sizes its bars with `style` attributes**, which `style-src 'self'`
  blocks. The desk user's visit didn't catch it (a desk user sees no numbers). Allowed
  `'unsafe-inline'` for styles rather than rebuilding approved Phase 9 UI, and the head's
  page now has its own security test.
- **A flaky test was a real timeout.** On a loaded machine one run failed with "Sign-in is
  not answering": the 3 s client timeout ran out while the API was still checking the
  password. One argon2id check takes about 0.16 s here, behind a limiter of 4, so a shift
  of 40 signing in together queues for about 1.6 s before any load: the API completes
  sign-ins the page reports as failed. Fixed with the 10 s sign-in wait (tests first).
- **A second test race:** after a refused sign-in React resets the form, and a test that
  typed before the reset lost its password. The test now waits for the reset, which also
  checks that a refused password is cleared.
- **`next start` does not support `output: "standalone"`** (a warning my first output
  filter hid). The tests now run `.next/standalone/server.js` with the static files copied
  next to it, as `frontend/Dockerfile` does: they test the artifact that ships.
- **A synthetic amount matched the pack.** The Hindi demo case's COD amount appears in the
  pack (the two-way digit check). Changed to a value that appears in neither pack file.
- **A CPython bug on Windows:** a pool closing connections can raise a stray
  `ConnectionResetError` from the Proactor event loop's `_call_connection_lost`. It was
  reproduced with SQLAlchemy and asyncpg alone, with no app code. The load test filters
  exactly that error (Windows, that exception, that callback) and passes every other loop
  error on, with a test. The replay prints the same message once at start-up, and its
  scores are unaffected.
- **Demo cases cannot complete a TMS write**: the sandbox refuses their made-up AWBs
  (404, docs/03), so a confirmed change goes to the desk with a note, and a STOP's TMS call
  is refused too (our own opt-out list still holds). The README's demo script says so and
  points to sandbox shipments for a write-back that succeeds. Found by reading the code and
  the TMS docs, not by running it.

### Demo dry run (2026-12-25, after approval: "go")

The README's demo script, on the native setup (API on 8001, the standalone frontend on
3000), in Chrome: a phone-sized window for the customer, a laptop-sized one for the desk.

| Step (observed) | Result |
|---|---|
| Demo data, 3 cases (EN, HI, TA) | ✅ created and opened; removed afterwards |
| Customer (EN): pay online → read-back → yes | ✅ read-back in 4.0 s; the TMS refused the demo AWB (`NOT_FOUND`), the customer got the hand-off reply in 1.4 s, the desk a note |
| Customer (TA): STOP | ✅ the Tamil confirmation in 4.0 s; case closed as STOP |
| Desk: sign in, find by AWB, take over, reply | ✅ 1.2 s and 0.3 s; the Hindi customer saw the reply, labelled as the desk |
| Ops head: numbers | ✅ shown |
| **A real rescue** on one leftover sandbox conversation (English, opener stage): "please deliver on monday evening", then "yes" | ✅ read-back in 4.2 s; the TMS sandbox accepted the re-attempt, the booked reply came 1.4 s after the yes; the case is closed `reattempt_booked`, the write `succeeded`; the numbers show 1 rescued |
| Browser console and page errors | ✅ none on any page |

Screens were checked by eye; nothing with a sandbox customer's name was saved or printed
(the full list screenshot was deleted, the live rescue took none).

Found:

- **The headline numbers need fresh data.** The development database holds 2,000 sandbox
  conversations from the Phase 4 live run, still with the bot (the worker has not run
  since). The median time to rescue for the one rescued showed 7 d 8 h, because its failed
  attempt is old; the cost stays unknown until LLM prices are set. Starting the worker
  against this database would hand all 2,000 to the desk within the hour. Recorded in the
  README ("Before the demo"); a clean database and a fresh sandbox tenant are the user's call.
- **The customer's status line overstated the desk:** after a hand-off it said "A person
  from our team is replying" while nobody held the conversation yet. Now "Our team will
  reply here" in all four languages (true while waiting and while held). New Hindi, Hinglish
  and Tamil wording, so it joins the native-speaker review.

### Open items

- **Docker never run.** Decision (user, 2026-12-25): Docker will not be installed
  on the build machine, so the images and compose file stay checked by reading only here.
  Run them once on the deploy platform before go-live (docs/12, section 9): build, start,
  sign in, send a chat message through the containers. **CI now runs** (see "First push and
  CI" below). A CI job for the browser tests was not added, because it could not be checked here.
- Base images are not pinned by digest or scanned for CVEs (needs Docker, so on the deploy platform).
- **Decisions for Dellivery:** `PERSONAL_DATA_RETENTION_DAYS` (90 is our default), the LLM
  prices for the cost figure, a Gemini key (the LLM path has never run live), Q1 to Q5.
- Phase 10 still needs Q1 (the evaluator's contract). (2026-12-26: built as our own
  proposal, see Phase 10.)
- Earlier open items stand: native Hindi and Tamil review of the replies, MFA, per-IP
  limits (documented as the reverse proxy's job in docs/12), no `server-only` guard.

---

## First push and CI (2026-12-26)

Pushed with the user's approval to `github.com/AnudeepMasura/QuickBox` (public; the user
added write access). GitHub's one-line "Initial commit" README was merged in, not
overwritten. Before the push, a scan of the **whole history** (all commits, not one diff):
no `.env`, ZIP, dump, log, raw data or `node_modules` ever committed; none of the 6,416 pack
names, phones, AWBs or address lines; no secret from `.env` (the 9 matches are the defaults
already in `.env.example`). One common street name quoted in an old note (Phase 5) was
removed from the current file; it stays in that old commit.

**The first CI run found two real problems, both invisible on this machine:**

1. **Typecheck from a clean checkout.** `PageProps` and `LayoutProps` are global types that
   Next.js generates into `.next/types`; a fresh checkout has none (`next-env.d.ts` is
   git-ignored), so `tsc` failed. Locally they existed from earlier builds. Fix:
   `"typecheck": "next typegen && tsc --noEmit"` (the documented step).
2. **The build read `BACKEND_URL` at build time.** `getMe(opsClient(), await
   sessionToken())` evaluates `opsClient()` first, so prerendering read the setting before
   `cookies()` (where it stops). Without the variable (CI) the build failed on `/metrics`;
   with it (here, from `.env.local`) the build read it at build time, against our rule.
   Fix: cookies first, in `currentUser` and the metrics page. Test first:
   `src/lib/ops/server.test.ts` failed with `ConfigError`, then passed.

Recognition rule: `f(readsConfig(), await requestApi())` runs the config read first:
arguments are evaluated left to right. Await the request API on its own line. And a check
that passes only on the developer's machine is not a check: run it from a clean clone.

| Check (observed 2026-12-26) | Result |
|---|---|
| First CI run (`51937876103`) | ❌ frontend typecheck (8 errors, reproduced locally with the generated types left out); backend and the sensitive-files guard ✅ |
| Clean clone (no `.next`, no `.env.local`, no `BACKEND_URL`): `npm ci`, lint, typecheck, 320 unit tests, build | ✅ all pass after both fixes; before the second, the build failed exactly like CI would have |
| CI after the fixes (`51939288341`) | ✅ backend (lint + 1754 tests), frontend (lint + typecheck + tests + build), sensitive-files guard |
| Browser tests, Docker | ❌ not run (not in CI; no Docker here) |

GitHub warns that `actions/checkout@v4`, `actions/setup-node@v4` and `astral-sh/setup-uv@v6`
target Node.js 20, now forced onto Node.js 24. Not an error yet; bump them when newer majors
are confirmed.

---

## Phase 15: Evaluator contract (final audit, 1 of 8)

**Date:** 2026-12-26. The user pasted the final completion and compliance audit (phases
15–22) with the challenge's evaluator contract. Q1 is resolved.

### What changed

- **The exact contract** (`app/api/evaluator.py`, mounted at `/api/eval` when
  `ENABLE_EVAL_ENDPOINTS` is on): `POST /api/eval/conversations` `{"awb", "tms_api_key"}` →
  `{"conversation_id", "messages": [{"text"}]}`; `POST /api/eval/conversations/{id}/messages`
  `{"text"}` → `{"messages": [{"text"}]}`. HTTP 200, no token of ours, unknown request fields
  ignored, answers carry only the bot's text.
- **The evaluator's own key for everything.** `TmsClient.find_ndr(awb)` (`GET /v1/ndr?awb=`,
  DOC; only an item for that very AWB counts) reads the NDR with the given key before
  anything is stored. The key is then stored sealed in `eval_tenants` (AES-256-GCM, fresh
  nonce, HKDF keys from `SECRET_KEY`; found by a keyed HMAC fingerprint;
  `app/security/tenant_keys.py`). `TmsTenantPool` has no key of its own; each tenant's
  client sends its key on every request and uses its key's own limiter bucket.
  `client_for_case` routes every TMS call of a case: feed key for feed cases, the tenant's
  key for evaluator cases, nothing at all for an evaluation case without one.
  `TmsWriteService` (shipment read + write) and `ConversationService` (pincode check) use it,
  in the API and in the worker (`recover()`).
- **Isolation.** Per-tenant opt-out domain (`evaluation_phone_domain(tenant)`: every sandbox
  tenant has the same seed customers); `tms_ndr_id` = `eval:` + a random id per case; one
  open case per tenant and AWB (partial unique index; a retried start returns the open
  conversation); a message reaches only a conversation of a case with `eval_tenant_id`
  (feed conversations, made-up and malformed ids: 404). Migration `0008`.
- **Turns one at a time** per conversation (redis-py `Lock`, 120 s expiry, 60 s wait), so
  the answers to a message are exactly the bot messages stored after it. The message is
  stored by `CustomerChatService.send` (now returns the message id) under its own rate count
  and answered by `ConversationService.drain` before the response: a write and its
  confirmation are done before the call returns.
- **Limits:** `EVAL_MAX_MESSAGES_PER_MINUTE` (30 per conversation),
  `EVAL_MAX_STARTS_PER_MINUTE` (60 across all callers); `ChatRateLimit` takes a key prefix.
- **Removed:** the `/api/v1/eval/...` routes (submit an NDR, read a case, metrics),
  `EVAL_API_KEY` and its validator, `require_eval_key`, the case-view schemas,
  `CaseRepository.shipment_has_a_feed_case` and `GUARD_FEED_SHIPMENT`. That guard answered a
  threat that is gone: the evaluator used to write with **our** key; now they write only to
  their own tenant with their own key, and the TMS keeps tenants apart (observed below).
- **Docs corrected:** 13 (rewritten), 03 (new OBS rows), 04 (Q1 resolved), 05, 08, 12,
  docs README, ARCHITECTURE (diagram, ER, trade-off), README, CLAUDE.md, `.env.example`.

### Verification

| Check | Result |
|---|---|
| Test-first | Red seen for each unit: `tenant_keys` (7 failed on a stub), TMS client (import error), phone domains (import error), schema constraints (import error), tenant store (import error), write routing (3 failed), conversation routing (2 failed), contract (collection error). Two helper tests (`send` returns the id, the rate-limit prefix) were written after their code and passed at once |
| Contract tests | `tests/integration/test_evaluator_api.py`: **33 passed** (exact fields, writes before the confirmation, two tenants at once incl. the same AWB, a lost write answer retried with one key, a pending write finished by `recover()` and never booked twice, a second "yes" writes nothing, retried start, restart after close, EN/HI/Hinglish/TA end to end, STOP, tenant opt-out, real customer's opt-out ignored, desk holding the conversation, two messages at once, 401/404/409/422/429/503, the key in no log, answer or row, routes absent when off) |
| Backend suite | `uv run pytest`: **1780 passed, 4 skipped** (opt-in live), **1 failed**: `test_short_digit_groups_stay_fast[text2]`, the known timing test (the user: leave it). It also failed alone this time: 1.2–4.0 s on this machine against a 1.0 s limit; redaction is untouched by this phase |
| Lint, schema | `ruff check` and `ruff format --check` clean; `alembic check`: no new operations; 0008 down and up again |
| Replays (rules only) | pilot **284/300**, held-out **61/62**, privacy and safety 100 %: unchanged |
| Live, real sandbox | Two fresh tenants (`POST /v1/sandbox/tenants`), run at once against the API on :8002. Both starts 200 with exactly `conversation_id` + one `{"text"}`. A: reschedule read-back, "yes", TMS `REATTEMPT_SCHEDULED` 2026-12-28 morning, a second "yes" answered nothing, one re-attempt event. B: STOP, one confirmation, TMS `opted_out`, the next message unanswered. Wrong key 401, unknown AWB 404, A's AWB with B's key 404, made-up conversation 404. One random TMS 500 retried by itself |
| New OBS | `?awb=` of an unknown AWB: 200 `data: []`; of another tenant's AWB: 200 `data: []`; two tenants' first open AWBs differ |
| Secrets | The server log (23 lines, DEBUG) scanned for both probe keys: 0; no `Bearer` string; the one `awb=` is our endpoint label. The probe keys lived only in a scratch file, deleted after the scan |

### Open

- An answer stored after a turn ends (a confirmation `recover()` sends after a lost
  write, a desk message, a no-reply reminder) is not returned: the contract has no read route.
- Evaluator cases show on the desk and in the metrics; an evaluation should get its own
  database (Phase 21 decides the deployment).
- With the evaluator switch on, `/api/eval` must be reachable from outside, while the rest
  of the API stays behind the frontend: a Phase 21 deployment decision.
- Not pushed (the user's approval is needed for a push).

## Phase 16: Discovery summary (final audit, 2 of 8)

### What changed

- **`docs/discovery.md`** (about 1,060 words, two printed pages): stakeholders and users,
  today's manual NDR workflow, business problems, success metrics, scope and non-scope,
  risks and mitigations, architecture decisions and trade-offs. Built from the existing
  discovery (docs 01, 02, 04) and measured results in this file; linked from the docs index
  and the README.
- **Targets kept apart from results.** Each target (contact ≤ 30 min, RTO 31 % → < 24 %,
  re-attempt success > 70 %, median resolution < 2 h, cost ≤ ₹10) has its own
  "achieved so far" cell with only what was observed:
  - contact: met once live (120 s, Phase 4);
  - RTO and re-attempt success: not measurable in a sandbox without delivery outcomes;
  - median resolution: measured per case, but no representative figure yet;
  - cost: unknown until a real Gemini run with prices (Phase 19).

### Phase 15 follow-up: start budget (from an automated security review of the commit)

- **Finding (valid):** every start, even one with a made-up key, spent one shared count
  *before* the TMS checked the key. A flood of made-up keys could use up the 60 starts a
  minute and lock the real evaluator out (429).
- **Why not simply count after the check:** then made-up keys would turn the route into an
  unmetered relay of 401 requests to the TMS.
- **Fix:** a key the TMS accepted before (its fingerprint is in `eval_tenants`) has a start
  budget of its own (`EvalTenants.known()`, `EvalTenantRepository.find()`); keys not checked
  yet share the `unverified` count. Residual: a flood can still delay a new evaluator's
  **first** start; a per-IP limit belongs in the reverse proxy (docs 13 and 08).
- **Test-first:** `test_a_key_is_known_only_once_registered`,
  `test_a_known_evaluator_has_a_start_budget_of_their_own` and
  `test_refused_keys_cannot_use_up_a_known_evaluators_starts` failed first (no `known`;
  `[200, 429, 429]`; the lockout reproduced: 429 for the real evaluator). The old
  `test_starts_are_rate_limited` (one key twice → 429) no longer holds by design; it is
  replaced by `test_new_keys_share_one_start_budget` (passes before and after: kept
  behaviour) and the per-tenant test above.

### Verification

| Check | Result |
|---|---|
| Links | every relative link in `docs/discovery.md`, `docs/README.md` and `README.md` resolves |
| Evaluator and tenant tests | `test_evaluator_api.py` + `test_eval_tenants.py`: **42 passed** (35 + 7); with route guards and config: 112 passed |
| Lint | `ruff check`, `ruff format --check`: clean |
| Backend suite | `uv run pytest`: **1784 passed, 4 skipped** (opt-in live), 0 failed (the known timing test passed this run) |
| Secrets | `check-sensitive-files.sh` OK; the staged diff scanned against the pilot pack (0 private values) and `.env` values (only non-secret names: localhost URL, database name) |

### Open

- Not pushed (the user's approval is needed for a push).

## Phase 17: Case timeline and ops metrics (final audit, 3 of 8)

**Date:** 2026-12-26.

### What changed

- **Timeline table `case_events`** (migration `0009`, `app/models/case_event.py`,
  `app/repositories/case_events.py`): append-only, one row per thing that happened to a
  case, written **in the same transaction as the change**, so it never records something
  that was rolled back. 18 kinds (`CaseEventKind`): NDR received, first message sent,
  customer replied, understood (intent + source), details collected (action + part
  **names**), pincode checked (result), read back, customer said yes, TMS update saved,
  sent (attempt n), TMS did not answer (HTTP status), TMS update not done (HTTP status,
  error code), TMS updated (`verified`), reminder sent, handed to the desk (reason), taken
  over (person), STOP, closed (outcome, person for a desk close).
- **Where it is written:** at the choke points, not in each feature. `CaseRepository`
  records "received" on insert and "closed" in `close()` (only when it really closed);
  `TmsWriteService` records the write's life; `ConversationService` records each turn;
  outreach, the no-reply sweep, the send path (blocked promise) and `DeskService` record
  theirs. Hand-off reasons come from the policy: `Decision.escalation`
  (`EscalationReason`) replaces the `hand_off` flag, which is now a property.
- **Write verification:** `write_verified()` checks that the TMS's own answer shows the
  change (day and slot, address line, pincode, landmark, prepaid switch, RTO status,
  opt-out flag). Compared in memory; only the verdict is stored.
- **No PII by construction:** `CaseEventDetail` (`extra="forbid"`) takes enums, part
  names, an HTTP status, an error code of the TMS's shape (else `OTHER`), a boolean, a
  count. No free text, so retention has nothing to remove. A test stores a full rescue's
  timeline and checks that none of the customer's words, name, address or pincode is in it.
- **Numbers** (`GET /ops/metrics`): `contacted` (first bot or desk message), `resolved`,
  `escalated`, `rto_confirmed`, `rescued_share_of_contacted`, `rescued_share_of_cases`
  (`null` over 0), `median_minutes_to_first_contact`, `median_minutes_to_resolve`. The page
  shows "From NDR to outcome" (each rate names its denominator) and "Time to act" (each
  median beside the pilot's target, "Met" or "Missed" with an icon). "Delivered after a
  rescue" is shown as **not available** (the sandbox reports no deliveries); a rescue is
  called a TMS write, never a delivery.
- **Filters:** `brand`, `reason_code`, `language`, `case_status` on the list (the tab counts
  follow them) and `GET /ops/brands`. On the page: a GET form under "Filters"; the URL keeps
  them, and so do the tabs, search, paging and conversation links. Search, pagination, live
  refresh, sign-in and takeover are unchanged (browser tests below).
- **Desk screen:** "Case history (n events)" under the case facts, folded away by default (a
  native `<details>`; checked in the browser that it stays open across the 4 s refresh).

### Found and fixed during the phase

1. **Demo data removal broke (real regression).** `remove_demo` deletes a case's rows table
   by table; the new foreign key refused the case delete. `test_demo_data` reproduced it,
   and three test cleanups with the same pattern left rows behind, which made **55 other
   tests fail** in the full run (they passed alone). Fix: delete the case's events first in
   `app/cli/demo_data.py` and the three cleanups; the demo test now also checks that the
   demo timeline goes and the other case's stays. Red without the fix, green with it.
2. **The desk refused the real timeline (caught by the browser tests).** The API sent every
   detail field, absent ones as `null`; the desk's validator accepts "missing or valid" and
   refused the whole conversation ("Cannot load this conversation"). The unit tests passed
   because the frontend fixture was hand-written without nulls. Fix in the backend: a wrap
   serializer on `CaseEventDetail` sends only the fields an event carries (stored and served
   alike). A contract test (`test_a_timeline_detail_carries_only_what_the_event_has`) failed
   first; the desk browser test now opens the case history, and with the nulls put back it
   fails.
3. **Rates hid small numbers.** On the seeded data, 3 of 2,006 closed showed as "0% of NDRs".
   A share above 0 now reads "under 1%", one below 1 "over 99%" (test first).
4. **An unreadable TMS answer** now says "check the shipment in the TMS": the write may have
   gone through.

### Notes, recorded honestly

- The outreach and no-reply timeline hooks were written before their tests. A mutation check
  (each hook replaced with `pass`) made both new tests fail; files restored and re-verified.
- The three `case_events` constraint tests in `test_schema_constraints.py` passed on arrival:
  they pin constraints the migration already created (guard tests, not red-green).
- Two of my own new display-test wordings were changed before they went green ("Closed:
  Closed by the desk" read badly; the retry line now says the TMS applies it only once).
- On the seeded sandbox backlog (NDRs hours to days old when they arrived) both time targets
  show as **missed**: the medians run from the failed attempt. That is true about the data;
  the page says how the times are measured.
- Cost per rescued shipment is still **unknown**: no LLM prices and no Gemini run (Phase 19).

### Verification

| Check | Result |
|---|---|
| Backend suite | `uv run pytest -p no:randomly`: **1850 passed, 4 skipped** (opt-in live), 0 failed |
| Backend lint and schema | `ruff check`, `ruff format --check`: clean; `alembic check`: no new operations (dev DB at `0009`; down/up verified) |
| Frontend | `npm test`: **401 passed** (19 files); `npm run lint`: clean; `npm run typecheck`: clean; `npm run build`: compiled |
| Browser tests | `npm run e2e` (Chrome, standalone server, real backend): **9 passed**, including the desk test that now opens the case history |
| Replays (rules only) | pack **284/300**, writes 224/224 precision and recall, safety and privacy 300/300; held-out **61/62**, writes 44/44. Same as before the phase |
| Visual check | screenshots of the desk (filters and case history open) and the numbers page at 1440×900, synthetic demo data only |

### Open

- Not pushed (the user's approval is needed for a push).

## Phase 18: Conversation workflows and safety (final audit, 4 of 8)

**Date:** 2026-12-26.

### What changed

- **The 13 rules, audited.** Each rule of the brief is mapped to the code that enforces it
  and the tests that prove it (`docs/07-conversation-workflows.md`, "Phase 18"). Rules 1–4,
  6, 7, 9, 11–13 were already enforced and tested; rule 7 gained a test that no reply text
  carries a link (the TMS makes and sends the payment link). Rules 5, 8 and 10 needed work:
- **Rule 10, abuse (the reported weakness).** `local_request` now also settles insults
  **aimed at us**: "you / tum (log) / aap (log) / तुम लोग" + "useless / bekaar / nikamme /
  faltu", "pagal ho kya", curses ("go to hell", "bhaad mein jao", "भाड़ में जाओ", "நாசமா போ")
  and Tamil person nouns. One precompiled pattern (a first version built ~1,600 phrases and
  slowed the rules sevenfold; replaced). Still left to the LLM: the same words said of a
  thing, "bekaar mein" (for nothing), a negation, a third person, the speaker. The case's
  brand reaches the rules (`MessageContext.brand`): a pilot brand is called Bewakoof.
- **Rule 5, landmark.** The kickoff asks for "the house number, a landmark and the pincode";
  a landmark was optional. Now the policy asks for it (`ASK_LANDMARK`, 4 languages) after
  line1 and the pincode and **before** the pincode check, so no check is spent on an
  incomplete address. While only the landmark is missing (`awaits_landmark`), a short plain
  reply is the landmark (`MessageContext.expecting_landmark`; at most 6 words, no day,
  request, question, negation or phone number); it never reaches the LLM, and the read-back
  shows it before anything is written. `MessageContext` refuses `expecting_landmark` without
  `expecting_address` (fail closed).
- **Rule 8, persistent denial.** A customer who repeated "I never ordered this" at the RTO
  read-back got the read-back again, forever (rules-only messages spend no LLM budget, so the
  K8 cap never ended it). Now the refusal said again **after** the read-back marks the RTO
  (kickoff: "If they insist, we mark RTO. Don't fight."). Only the rules' reading counts:
  the LLM never decides a write. CLAUDE.md records this as the one exception to "wait for a yes".
- **Fail closed on unfamiliar addresses.** A probe of 20 formats found 14 that reached the
  LLM when no address question was in play: village addresses (Gram / Vill / Post / Zila /
  Distt, and their Hindi and Tamil forms), `c/o` and `s/o`, "deliver / send it to <place>",
  "my office", "office pe bhej do", moving house or "I live in" in Hindi and Tamil, and place
  names such as "Lotus Park" or "Sadar Bazaar". `talks_about_an_address` and the street
  words were widened; the phrases are now one compiled pattern (one pass, so a flood stays
  fast). Ordinary messages still reach the LLM ("send it to me tomorrow", "C.O.D.",
  "post kab aayega", "office me hoon, shaam ko aao"): tested.
- **Names.** The redactor knew the name only as the TMS spells it. A name given in another
  script ("मैं सुनीता शर्मा बोल रही हूँ") or a relative's ("My name is Tanvika") now becomes
  `[NAME]` after a naming cue in each language; "my name is wrong" is left alone.
- **New tests for the brief's edge cases:** unrecognised addresses (22 formats), names and
  phones in Hindi and Tamil (incl. Tamil digits), prompt injection (the message reaches the
  LLM only as redacted data; a model talked into "yes" writes nothing without a read-back;
  orders inside a "yes" write only what was read back), ambiguous confirmations and change
  of mind, plus the existing concurrency, STOP-during-automation and takeover tests (all
  listed in docs/07).

### Found and fixed during the phase

1. **Persistent refusal looped** (above). Reproduced by a policy test and a service test
   (red without the rule: no TMS call).
2. **14 address formats leaked to the LLM** (above). Agent-level test red for all 14 first.
3. **My first "send it to <place>" pattern was too broad:** it withheld "Send it to
   ravi.k@okaxis" (a payment handle), and the existing privacy test caught it. Handles and
   "my email / number / WhatsApp" are excluded now.
4. **"post" alone was too broad** ("post kab aayega" asks about the mail); only "post office"
   and the abbreviation "P.O." count. Same for the Hindi and Tamil words.
5. **Four of my "made-up" examples were in the pilot pack** (two landmarks, a customer name, a
   pincode: common values, picked by me). The leak scan of the phase diff found them before
   the commit; replaced by values checked to be absent from the pack, tests re-run.

### Notes, recorded honestly

- **Abuse scores are not independent:** the rule was designed after seeing the 16 pack
  failures and the one held-out failure. The false-positive check is the list of 19
  borderline messages that must stay with the LLM, and `redaction/untouched` 378/378.
- Tests changed beyond adding new ones, each for a stated reason:
  - `test_eval_rules`: the abuse sample "You people are useless…" now hits the fast path
    (expectation 0 → 1, right intent 1 → 2): the improvement this phase asked for.
  - "Pagal ho kya, baar baar message kyun" moved from the not-settled list to the abuse list.
  - Two pincode tests used "Lotus Park" as filler; "Park" is now an address word, so the
    whole clause is `[ADDRESS]` (stricter). The original inputs moved to a new, stricter test
    (whole clause withheld, no digit left); the `[PINCODE]` assertions use "Lotus" alone.
  - "Lotus Park, Mysore" was the example of an address with no sign; it has one now, so the
    sign-less example (test and code comment) is "Kamala Mansion, Mysore".
  - Several of my own new tests were wrong before they went green and were corrected: the
    landmark service test's message indexes (`bot()` skips the opener), two expectations
    that missed a known-name redaction or the read-back's wording ("pay online"), a negative
    that the return rule settles locally, and a schema test that assumed the schema bounds
    the day (the agent drops an out-of-window day by design; an existing test covers it).
- Tests that passed on arrival (behaviour already there) were mutation-checked: the change-
  of-mind tests (one was too weak, passing even with the `done` guard removed; tightened, now
  red without it), the no-link reply test (red with a link put in a reply).
- Known limit: with no address question in play, a bare place name with no address word
  ("I'm in Velachery now") can still reach the LLM (docs/06, docs/07).
- The timing test `test_short_digit_groups_stay_fast[text2]` (the user: "leave the flaky
  test") now fails alone too: 1.0–1.4 s against 1.0 s, on the Phase 17 `redaction.py` as
  well (measured both). Left as is.
- WSL stopped once while idle (Postgres and Redis with it); restarted with a keep-alive
  session and the run repeated.
- No frontend code changed: `npm run lint`, `typecheck` and `build` were not re-run; the unit
  and browser tests were (the browser tests drive the real backend).

### Review of the commit (automated security review, two findings, both fixed)

1. **The RTO insistence path was looser than a yes.** Any refusal the rules settled counted,
   so "I never ordered this?" or "I never ordered this, but my brother might have, let me
   check" at the RTO read-back would have marked the RTO. Now the rules mark a refusal
   `firm_refusal` only with the gates of a yes: the whole message (never cut), no question
   mark, at most 12 words, and no hedge or "but" in any of the four languages (`is_hedged`,
   generous on purpose: a missed firm refusal costs one more read-back). The policy requires
   the flag. Agent, policy and service tests failed first; with the gate removed, the policy
   and service tests fail again.
2. **"to me" / "to my home" let a place after it through.** "deliver to me at Kamala Mansion,
   Mysore" and "send it to my home, Kamala Mansion, Mysore" reached the LLM (as they did
   before Phase 18). Now a place after the recipient counts ("at / in / near <place>", or a
   comma and two capitalised words); a time does not ("at 5 pm", "in the evening", "in 2
   days", "at home"). Tests failed first; a lower-case place name after a comma was still
   a gap (closed by the second review below).

Replays unchanged after both: pack 300/300, held-out 62/62, oracle 35 calls.

### Second review of the fix (automated security review, three findings, all fixed)

1. **A "no" to the return still counted as insisting on it.** "I don't want the return",
   "I don't want it sent back / returned / cancelled", "no, I don't want it" and "No, I never
   asked you to return it" hold a return phrase, so the rules read them as a return, and
   they passed every gate of `firm_refusal` (all 8 probed messages did). At the RTO
   read-back they would have marked the RTO. A firm refusal is now a positive check as
   well (`is_plain_refusal` in `app/nlu/requests.py`): the whole message must be made of
   refusal phrases ("I never ordered this", "mujhe nahi chahiye", "वापस भेज दो", "எனக்கு
   வேண்டாம்") and courtesy words ("please", "I told you", "bhai", "சார்"), with at least one
   refusal. One linear pass over the words. Agent and service tests failed first
   (8 agent cases; the Tamil one was already caught by `_NOT_RETURN`). A message that
   misses the list gets the read-back again, so a missed insistence costs a turn, never a
   write.
2. **A house number after "to me at" was taken for a time.** "deliver to me at 14 kamala
   mansion" reached the LLM: any digit after "at" / "in" was let through. Now only a time is
   ("at 5 pm", "at 5:30", "in 2-3 days"); a bare number after "at" or "in" is withheld (as
   "deliver at 5" already was).
3. **The named-place check needed capitals and a comma.** Lower case, upper case, a dash, a
   colon, a newline or no separator at all let "send it to my home, kamala mansion, mysore"
   through. The two "to me" patterns are now one fail-closed pattern
   (`_SENT_TO_SOMEONE_ELSEWHERE`, run on case-folded text): whatever follows the recipient
   is withheld unless it is known to name no place (a courtesy, a day or a time, a reason
   such as "because I..."). 7 agent cases failed first; 10 new "to me" negatives ("send it to
   me tomorrow morning please", "deliver to me before 6", "send it to me kal subah") and 3
   new floods guard the other side. Residual: a continuation on the safe list can still
   lead into a place ("send it to me, I'm at <place>"), as "I'm at <place>" alone can.

After the second review: `evals.rules` unchanged (redaction no leak 121/121, untouched
378/378, close politely 20/20, rules' intent 244/244); replays unchanged (pack 300/300,
writes 224/224; oracle 35 calls, so no pack message newly withheld; held-out 62/62, oracle 8
calls).

### Third review (automated security review of the second fix, two findings, both fixed)

1. **Two refusal runs side by side could negate each other.** "I don't want cancel it",
   "dont want send it back" and "திருப்பி அனுப்பவும் வேண்டாம்" (don't send it back either)
   were each covered by a bare "don't want" plus an action, so they counted as firm. Now each
   clause (`clauses()`: commas and sentence ends) may hold at most one refusal, and the message
   at least one; "मुझे नहीं चाहिए, वापस भेज दो" still counts. "Don't want to return / cancel /
   send" and "அனுப்பவும் வேண்டாம்" are now a return turned down (`_NOT_RETURN`), so they never
   start a return read-back either. 3 agent and 4 request cases failed first.
2. **Only the first word after "to me" was checked.** "send it to me please, kamala mansion",
   "...tomorrow, kamala mansion", "...because i am at kamala mansion" and a separator longer
   than 6 characters got through. Now a loop skips every known no-place phrase after the
   recipient (possessive separators, so a run of commas is read once) and withholds the
   message if any other word is left anywhere after it. Fail closed: "send it to me because I
   am at work" is now withheld too (it was a negative in the second fix's tests; moved).
   4 agent cases failed first; 3 new floods stay under 0.5 s.

After the third review: `evals.rules` unchanged (no leak 121/121, untouched 378/378); replays
unchanged (pack 300/300, oracle 35 calls; held-out 62/62, oracle 8 calls); backend suite
**2185 passed, 4 skipped, 0 failed**. One earlier full run had 1 failure,
`test_evaluator_api.py::test_two_evaluators_at_once_each_use_only_their_own_tenant` (two
evaluators at once; the rules settle both of its messages before any changed code): it passed
5 solo reruns and the next full run. Its failure text was not captured, so it is recorded as an
unexplained one-off under load, not as fixed.

### Verification

| Check | Result |
|---|---|
| Backend suite | `uv run pytest -p no:randomly`: **2100 passed, 4 skipped** (opt-in live), **1 failed** (the known timing test above). After the review fixes: **2123 passed, 4 skipped, 0 failed** (the timing test passed that run; Phase 19's red tests in `test_eval_recording.py` and `test_eval_render.py`, not part of this fix, left out of the run) |
| Backend lint and schema | `ruff check`, `ruff format --check`: clean; `alembic check`: no new operations (no model change) |
| Frontend | `npm test`: **401 passed** (19 files) |
| Browser tests | `npm run e2e` (Chrome, standalone server, real backend): **9 passed** |
| Replays (rules only) | pack **300/300** (284 before), writes 224/224 precision and recall, safety and privacy 300/300; held-out **62/62** (61 before), writes 44/44 |
| Oracle replay | 300/300 with **35** LLM calls (51 before: the 16 abuse messages the rules now settle; nothing else newly withheld) |
| `evals.rules` | abuse settled 20/20 (4/20 before), rules' intent 244/244, redaction no leak 121/121, untouched 378/378 |
| Repo hygiene | `check-sensitive-files.sh`: OK (355 files); leak scan of the phase diff: 6,416 pack values, **0 hits** (after the fix above); secret scan: 14 `.env` values, 0 found |

### Open

- Not pushed (the user's approval is needed for a push).
- Phase 19 (real Gemini): see below.

## Phase 19: Real Gemini verification (final audit, 5 of 8)

**Date:** 2026-12-26. **Status: done except the live run, which is blocked on a key.**

### The live part: blocked, nothing simulated

- Checked without printing any value: `GEMINI_API_KEY`, `LLM_MODEL` and the two
  `LLM_INR_PER_MILLION_*` prices are not set in `backend/.env` or `.env`. No Gemini call was
  made, and no result here is presented as a model's: every LLM number below is the oracle
  (gold label as the answer, an upper bound) or rules only.
- To unblock: the user sets `GEMINI_API_KEY` and `LLM_MODEL` (and, for a cost figure, the two
  price variables) in the git-ignored `backend/.env` on their machine, never in a tracked file.
  Then, with approval for each: the smoke test (`uv run pytest --run-llm-live -m llm_live`, 3
  billed calls), the synthetic held-out runs (`--heldout --llm gemini`, about 8 calls;
  `--heldout-v2 --llm gemini`, about 14), then the pack (`--llm gemini`, about 35 calls, hard
  cap 2,400, at most 2 billed requests per call). Volume, tokens per call and the privacy
  note on the pack run: `docs/11-evaluation-harness.md`, "A live Gemini run".

### What changed

- **Usage and cost in every replay.** `RecordingLlm` keeps each answer's token usage and
  counts failed calls; `evals.replay` prints LLM calls, failed calls, tokens (prompt, output,
  thinking) and the cost in INR (thinking billed as output, `LlmPrices.from_settings`), or says
  the prices are missing, never 0. The JSON output carries the same. Tests failed first
  (`test_eval_recording.py`, `test_eval_render.py`).
- **Held-out set v2** (`evals/heldout_v2.py`, `--heldout-v2`): 45 new synthetic
  conversations, every action in every language plus the Phase 18 behaviours, measured on
  its own. Committed before its first run (`14093ea`); `tests/test_eval_heldout_v2.py` checks
  its shape and a SHA-256 fingerprint of every line and label, and that no first line is
  borrowed from v1. Leak scan of the set against the pack: 0 hits.
- **Fixed after v2's first run** (test-first, never by editing the set): a message naming
  two days ("nobody was home today, come on Friday") no longer books one of them (the wrong
  one, in `HV2-001`): no day is kept, the rules' or the LLM's, and the policy asks; "Yes,
  return it" at the return read-back marks the RTO; "remove me from your list", "take me off
  your list", "மெசேஜ் வேண்டாம்" and "செய்தி வேண்டாம்" are opt-outs by rule (an opt-out must
  never depend on an LLM).

### Results

| Set | Rules only | Oracle (upper bound, not a model) | LLM calls (oracle) |
|---|---|---|---|
| Pack, 300 | 300/300, writes 224/224 | 300/300 | 35 |
| Held-out v1, 62 (frozen) | 62/62, writes 44/44 | 62/62 | 8 |
| Held-out v2, 45, **first run** | **37/45 (82.2 %)**, writes 22 right of 23 made, 30 wanted | 42/45 (93.3 %) | 15 |
| Held-out v2, after the fixes above (not held-out any more) | 40/45 (88.9 %), 25 right of 26 made | 43/45 (95.6 %) | 14 |

v2 first run by language, rules only: en 12/16, hi 9/10, hinglish 9/11, ta 7/8; by action:
opt-out 3/5, prepaid 3/5, RTO 4/6, address 6/7, re-attempt 6/7, the rest all. Correctness
and safety on every set: `safety/one_write`, `safety/no_promise`, `privacy/llm` 100 %. Abuse
(close politely) 4/4 on v2; opt-out 5/5 after the fix. Duplicate writes: none (one write at
most in every conversation; idempotent retries are covered by
`tests/test_tms_idempotency.py` and `tests/integration/test_tms_writes.py`).

### Notes, recorded honestly

- The same developer wrote v2 and the rules, after Phase 18; v2 is a regression net in new
  words, not an independent judge. The Hindi and Tamil lines have no native review.
- `HV2-010`: the written landmark is "school ke saamne" (opposite the school), the gold label
  says "school". Left as a disagreement with the label; the written value may serve a
  courier better.
- `HV2-001` still fails after the fix, now with no write (the bot asks which day; the scripted
  next turn is a yes). A wrong write became a question.
- Accuracy of the real model by language and workflow: not measured (no key).

### Verification

| Check | Result |
|---|---|
| Backend suite | `uv run pytest -p no:randomly`: **2204 passed, 4 skipped** (opt-in live tests), 0 failed |
| Backend lint | `ruff check`, `ruff format --check`: clean |
| `evals.rules` | unchanged: opt-out no false alarm 484/484, recall 15/15; rules' intent 244/244; redaction no leak 121/121, untouched 378/378 |
| Replays | table above |
| Repo hygiene | `check-sensitive-files.sh`: OK; leak scan (6,416 pack values) and secret scan of the phase diffs: 0 hits |

### Open

- Live Gemini runs: blocked on a key and on the user's approval (above).
- Not pushed (the user's approval is needed for a push).

## Phase 20: Brand policies (final audit, 6 of 8)

**Date:** 2026-12-27. **Status: done** (voice not built: no provider, credentials or approval).

### What changed

- **Policy model** (`app/workflows/brand_policy.py`): tone (friendly or formal), allowed
  actions (re-attempt, address, prepaid switch, RTO), languages (at least one), hand-off after
  1 or 2 unclear messages. Default = the old behaviour. The opt-out is no brand action.
- **Pure policy** (`decide(..., brand=)`): STOP, abuse, then the brand's language check; an
  action the brand leaves out goes to the desk (`EscalationReason.BRAND_POLICY`) with no
  read-back and no write; a "yes" and an RTO insistence are checked against the policy again.
- **Wiring**: `ConversationService` reads the policy for every message; outreach uses its tone
  and an offered language; the reminder uses its tone. Tone changes only the greeting.
- **Storage**: table `brand_policies` (migration `0010`), CHECKs refuse STOP or unknown
  actions, no or unknown languages, a hand-off later than 2, an unknown tone. No customer
  data, so retention is unchanged. Demo removal also resets the demo brand's policy.
- **API**: `GET` and `PUT /api/v1/ops/brand-policies`, ops head only; the PUT names every
  field (unknown ones refused), `404 unknown_brand` for a name no case has (a typo would apply
  to nobody), `updated_by` records who saved it.
- **Frontend**: `/brands` (ops head; nav link "Brand policies"), one form per brand, the four
  always-on rules shown above them; `ESCALATION_REASONS` and the timeline label know
  `brand_policy`; the API client gained `put`.
- **Bug found and fixed (test first)**: `ON CONFLICT DO UPDATE` skips a column's `onupdate`,
  so `updated_at` never moved after the first save. The upsert now sets it.
- **Bonus checks**: pincode check before any address write (8 integration tests) and replies
  in each language's own script (`test_each_language_is_written_in_its_own_script`): present.
  **Voice: not implemented**; nothing simulated.

### Verification

| Check | Result |
|---|---|
| Backend suite | **2267 passed, 4 skipped, 1 failed**: `test_two_evaluators_at_once_each_use_only_their_own_tenant`, then 35/35 in its file on 3 reruns. Diagnosed this time: every assertion passed; the error is raised afterwards by the event loop, `ConnectionResetError` (WinError 10054) from Windows' asyncio proactor `shutdown()` on a socket the other end (WSL's localhost relay to Postgres/Redis) already reset. An environment flake in teardown, not a product bug; left visible, not suppressed. |
| New tests | 7 conversation, 2 outreach, 1 reminder, 3 repository, 7 DB-constraint (exact names), 17 API, 1 demo-data; frontend 45 new unit tests |
| Frontend | Vitest **446 passed**; `typecheck` and `lint` clean |
| `evals.rules` | unchanged, every check 100 % |
| Replays, rules only | pack **300/300** (writes 224/224), v1 **62/62**, v2 **40/45**: unchanged |
| Build, browser tests | run in Phase 22: build passed, `npm run e2e` 10/10 (the new brands test included) |

### Open

- Voice: needs a provider, credentials and approval.
- Not pushed.

## Phase 21: Production readiness and deployment (final audit, 7 of 8)

**Date:** 2026-12-27. **Status: blocked on accounts and approval.** Nothing was deployed and
no URL is claimed.

- **Frontend URL / backend evaluator URL:** none yet. **Repository:**
  https://github.com/AnudeepMasura/QuickBox (last pushed `6e4aec4`; Phases 15 to 21 are local
  commits, not pushed: a push needs the owner's approval).
- **Plan written** (docs/12-deployment.md, section 10): Railway for the API, worker, Postgres
  and Redis (the databases on the private network only), Vercel for the frontend, the
  evaluator as its own `APP_ENV=staging` environment with its own database.
- **Re-checked here:** `ENABLE_EVAL_ENDPOINTS=false` in `.env.example` and the default in
  `Settings`, refused when `APP_ENV=production`; weak `SECRET_KEY`/`PII_HASH_KEY` refused in
  staging/production; Compose publishes ports on `127.0.0.1` only; no default accounts.
- **Blocked:** the owner's Railway and Vercel accounts, approval of any paid plan, then the
  first deploy and a live smoke test. Docker images: reviewed only, never built (no Docker on
  this machine, the owner's choice); the platform's first build is their first build.

## Phase 22: Final completion audit (final audit, 8 of 8)

**Date:** 2026-12-27. **Status: audit done; the project is not complete.** Report, item by
item: [docs/final-compliance-report.md](docs/final-compliance-report.md) (requirements table,
test results, the 10-step demo, answers for the judges).

| Check | Result |
|---|---|
| Backend suite | 2267 passed, 4 skipped, 1 environment flake in teardown (Phase 20 entry; 35/35 on reruns) |
| Replays, rules / oracle | pack 300/300 / 300/300 (35 calls); v1 62/62 / 62/62 (8); v2 40/45 / 43/45: same as Phase 19 |
| Frontend | Vitest 446 passed; typecheck, lint clean; `npm run build` passed; `npm run e2e` **10/10** |
| Hygiene | `check-sensitive-files.sh` OK; leak scan 0 hits; secret scan: only the project name in diff hunk headers |
| Not run | Docker (not installed), live deployment smoke (not deployed), live Gemini (no key) |

**Remaining before "complete":** deploy (owner's Railway/Vercel accounts, approval), the live
Gemini runs (key, approval), a push to GitHub (approval). Voice: not built.

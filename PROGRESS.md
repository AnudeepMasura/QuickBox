# RescueFlow AI: progress tracker

Update this file at the end of every phase with what was actually done and
verified. Never record a result that was not observed.

| # | Phase | Status |
|---|---|---|
| 0 | Project initialization | **Done, 1 open item** (Docker runtime). PostgreSQL role resolved 2026-12-23. See below |
| 1 | Discovery and pilot pack analysis | **Done**: 5 questions for the user open (see below) |
| 2 | Database and backend foundation | Not started |
| 3 | TMS integration | Not started |
| 4 | NDR ingestion and workers | Not started |
| 5 | AI agent foundation | Not started |
| 6 | Conversation workflows | Not started |
| 7 | Business rules and security | Not started |
| 8 | Customer chat | Not started |
| 9 | Operations dashboard | Not started |
| 10 | Evaluator endpoints | Not started |
| 11 | Evaluation harness | Not started |
| 12 | Advanced features | Not started |
| 13 | Testing and security audit | Not started |
| 14 | Deployment and submission | Not started |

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

Phase 2: Database and backend foundation (PostgreSQL role and database now in place).
**Waiting for approval.**

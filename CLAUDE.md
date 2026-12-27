# RescueFlow AI: project instructions

## Project overview

RescueFlow AI rescues failed last-mile deliveries (NDR: Non-Delivery Reports) for
Dellivery. After a failed attempt it contacts the customer through a WhatsApp-style
web chat, understands the problem with a multilingual AI agent (English, Hindi,
Hinglish, Tamil), resolves it (reschedule, address correction, prepaid conversion,
return-to-origin, opt-out, human takeover), writes the outcome back to the
external Transport Management System (TMS), and gives operations staff a dashboard.

Built for the Dellivery NDR Rescue challenge (India AI Open, Round 2, FDE build).
Requirements come from the pilot pack in `data/raw/dellivery_pack_v1.1/`
(git-ignored) and the TMS sandbox docs at `TMS_BASE_URL/`.

## Technology stack

| Layer | Choice |
|---|---|
| Frontend | Next.js 16 (App Router, Cache Components), TypeScript strict, Tailwind CSS v4, shadcn/ui (Base UI), lucide-react |
| Backend | Python 3.11, FastAPI, Pydantic v2 + pydantic-settings, SQLAlchemy 2 (async, asyncpg), Alembic, redis-py (asyncio), httpx2 (HTTP client for the TMS) |
| AI (Phase 5+) | LangGraph, Gemini Flash, behind a provider abstraction (`LLM_PROVIDER`) |
| Data | PostgreSQL 16, Redis 7 |
| Tooling | uv (Python deps), npm (Node deps), ruff, ESLint, Docker Compose, GitHub Actions |
| Tests | pytest, Vitest; Playwright browser tests in `frontend/e2e` (Chrome) |

## Repository structure

```text
rescueflow-ai/
├── backend/                 FastAPI service (uv project)
│   ├── app/
│   │   ├── main.py          create_app() factory (run with --factory)
│   │   ├── api/             routers + dependencies (auth.py: current_ops_user,
│   │   │                    require_role); api/v1/ is the versioned API; evaluator.py
│   │   │                    the evaluator contract (/api/eval)
│   │   ├── core/            config, logging, errors, middleware, DB/Redis clients
│   │   ├── schemas/         Pydantic request/response models
│   │   ├── services/        business logic: tms_writes (TMS write executor), ndr_feed +
│   │   │                    ndr_ingestion (polling), outreach (+ templates), no_reply,
│   │   │                    conversation (customer message → reply + write),
│   │   │                    bot_messages (the one send path), ops_auth + login_throttle,
│   │   │                    customer_chat + chat_rate_limit (the customer chat),
│   │   │                    desk (ops desk actions), ops_metrics (the ops head's numbers),
│   │   │                    brand_policies (the ops head's brand settings),
│   │   │                    retention (removes personal data of long-closed cases),
│   │   │                    evaluator (the evaluator API's way in: composes the others),
│   │   │                    eval_tenants (evaluator TMS keys, sealed; client_for_case)
│   │   ├── models/          SQLAlchemy models + enums (schema: docs/05-data-model.md)
│   │   ├── repositories/    data access; never commit (caller owns the transaction)
│   │   ├── integrations/    tms/ (client, rate limiter, schemas, keys, IST window);
│   │   │                    llm/ (LlmClient protocol, GeminiClient, factory)
│   │   ├── nlu/             deterministic rules: language, STOP, yes/no, day/slot, address,
│   │   │                    requests.py (pay online / return / abuse, precision first)
│   │   ├── agents/          LangGraph: understanding (rules → redact → LLM), prompts
│   │   ├── workflows/       state, pure policy, replies, brand_policy (what a brand allows)
│   │   │                    (docs/07-conversation-workflows.md)
│   │   ├── security/        pii.py (phone HMAC), redaction.py (before any LLM call),
│   │   │                    promises.py (K4 check), passwords.py (argon2id),
│   │   │                    chat_links.py (signed customer chat links),
│   │   │                    tenant_keys.py (evaluator TMS keys: AES-256-GCM + fingerprint)
│   │   ├── cli/             operator commands: create_ops_user, manage_ops_user, chat_link,
│   │   │                    demo_data (synthetic demo cases; refused in staging/production)
│   │   └── workers/         `python -m app.workers`: periodic jobs (jobs.py), runner.py
│   ├── evals/               evaluation: replay.py (gold conversations through the real
│   │                        pipeline, scoring.py judges), rules.py (the rules alone),
│   │                        tms_double.py, oracle.py, recording.py, db.py (rf_eval_* schema),
│   │                        heldout.py (62 synthetic conversations, frozen), heldout_v2.py
│   │                        (45 more, frozen, measured on its own)
│   ├── migrations/          Alembic (env.py + versions/); alembic.ini in backend/
│   └── tests/               pytest (unit) + tests/integration (live Postgres/Redis)
├── frontend/                Next.js app: src/app/(ops) internal status page, src/app/(desk)
│                            the ops desk (/login, /desk, /metrics, /brands; lib/ops), src/app/chat the
│                            customer chat, src/app/api/chat its route handlers; e2e/ the
│                            Playwright browser tests (playwright.config.ts)
├── data/                    local-only datasets (raw/ is git-ignored)
├── docs/                    long-lived documentation (12-deployment.md: the runbook;
│                            13-evaluator-api.md: the evaluator API)
├── evals/                   README pointing to backend/evals; results/ (git-ignored)
├── scripts/                 helper scripts (check-sensitive-files.sh)
├── tests/                   README pointing to frontend/e2e
├── .github/workflows/ci.yml
├── docker-compose.yml
├── .env.example             documented env template (root, shared with Compose)
├── ARCHITECTURE.md          diagram, data model, trade-offs (the submission's map)
├── PROGRESS.md              phase tracker: update after every phase
└── README.md                setup, test logins, feature status, AI usage log
```

## Development commands

```bash
# Backend (from backend/)
uv sync                                                    # install deps
uv run alembic upgrade head                                # apply migrations
uv run alembic revision --autogenerate -m "what changed"   # after a model change; review it!
uv run uvicorn app.main:create_app --factory --reload --port 8000
uv run python -m app.workers                               # background worker (needs TMS_API_KEY)
uv run python -m app.cli.create_ops_user --username <name> --role desk   # or ops_head; prompts
uv run python -m app.cli.manage_ops_user deactivate|activate|reset-password --username <name>
uv run python -m app.cli.chat_link --awb <AWB>                            # a customer chat link
uv run python -m app.cli.demo_data create|remove                          # synthetic demo cases (dev/test only)

# Frontend (from frontend/)
npm install
npm run dev                                                # http://localhost:3000

# Full stack in Docker (from repo root)
docker compose up --build
```

Native Postgres/Redis on this machine run inside **WSL Ubuntu**, and WSL2 shuts down
when idle, taking them with it. Keep a WSL session open (`wsl -d Ubuntu`) while developing.

## Testing commands

```bash
# Backend (from backend/)
uv run pytest -m "not integration"     # fast unit tests, no services needed
uv run pytest                          # + integration tests (needs Postgres + Redis from .env)
uv run ruff check . && uv run ruff format --check .
uv run alembic check                   # models and migrations agree (dev DB at head)
uv run pytest --run-tms-live -m tms_live   # real TMS sandbox smoke test (opt-in, ~8 requests)
uv run pytest --run-llm-live -m llm_live   # real Gemini smoke test (opt-in, 3 billed calls)
uv run python -m evals.rules ../data/raw/dellivery_pack_v1.1/sample_conversations.jsonl
uv run python -m evals.replay ../data/raw/dellivery_pack_v1.1/sample_conversations.jsonl  # --llm none|oracle|gemini
uv run python -m evals.replay --heldout                   # the frozen held-out set
uv run python -m evals.replay --heldout-v2                # the second frozen set, on its own

# Frontend (from frontend/), run from PowerShell/cmd on Windows, NOT Git Bash
npm test                               # Vitest
npm run lint
npm run typecheck
npm run build
npm run e2e                            # Playwright in Chrome, after `npm run build` (needs Postgres + Redis)

# Repo hygiene (from repo root)
bash scripts/check-sensitive-files.sh
```

## Coding standards

**General**
- Test-first (red → green → refactor) for anything with a branch or edge case.
  Watch the test fail before writing the code. Bugfix = failing reproduction test first.
- Comments explain *why*, not *what*. Named constants instead of magic numbers.
- No `any`, no `@ts-ignore`, no `# type: ignore`, no lint disables, no weakened or
  skipped tests to get green. If a check is wrong, raise it, don't silence it.

**Backend**
- Layering: `api` (HTTP only) → `services` (logic) → `repositories` (data) → `models`.
- Config only via `Settings` (`app/core/config.py`). Never `os.getenv` in app code.
  Secrets are `SecretStr`; call `.get_secret_value()` only where the value is used.
- Pydantic models for everything that crosses a boundary (HTTP, TMS, LLM output, files).
  Pydantic v2 APIs (`model_validate`, `model_dump`).
- Errors: raise `HTTPException` (or domain exceptions mapped in `core/errors.py`).
  The API always answers with the envelope `{"error": {"code", "message", "request_id"}}`.
- Shared clients (DB engine, Redis) are created in the lifespan and injected with
  `Depends`. Never construct them inside a request handler.
- Async all the way; no blocking I/O in request handlers.
- **Database:** every model change ships with a reviewed Alembic migration in the same
  commit (`tests/integration/test_migrations.py` fails otherwise). Repositories never
  commit; the service/worker that owns the unit of work does. Business invariants
  (one case per NDR, one live re-attempt per case, closed ⇔ outcome) live in DB
  constraints, not only in Python. Name constraints via the naming convention.
- **Customer identity:** phone numbers are stored only as `hash_phone()` HMACs
  (`PII_HASH_KEY`, never rotated); addresses are not stored on cases. Pydantic
  models that carry PII use `hide_input_in_errors=True` and `repr=False` fields.
- Integration tests run in a throwaway schema (`tests/integration/conftest.py`):
  use the `db_session` fixture (or `db_sessions` for code that commits several
  times), never the dev tables.
- **Advisory locks** (conversation, per-case write, job runs) take their connection from
  the **lock engine** (`create_lock_engine()` in `app/core/database.py`, its own pool),
  never from the session pool: a lock holder also waits for a session, so one shared pool
  deadlocks under load. `ConversationService` answers at most `MAX_CONCURRENT_ANSWERS`
  messages per process; a new lock holder must fit `LOCK_POOL_OPTIONS`
  (`tests/integration/test_conversation_load.py` is the load test).
- **TMS calls** go only through `TmsClient` (`app/integrations/tms/client.py`): it
  owns the shared Redis rate limiter, retries and error mapping. **Writes** go only
  through `TmsWriteService.execute()` (per-case advisory lock, outbox row first,
  guards, same key on retry; `app/core/locks.py` for the lock);
  never call `TmsClient.write()` directly from a feature. Never `raise_for_status()`
  and never log a TMS URL, body or error message: URLs carry AWBs and pincodes.
  Test against the fake TMS in `tests/tms_fakes.py` with synthetic bodies from
  `tests/tms_payloads.py`; never paste a real TMS response into a test.
- **Workers:** a job is an async callable registered in `app/workers/jobs.py`; the
  runner holds a per-job advisory lock for each run and logs failures without dying.
  Jobs do their work in short per-item transactions (one bad item never blocks the
  rest) and log counts only. Log `extra` keys need a prefix: names like `created`
  are LogRecord attributes and raise.
- **Retention** (`app/services/retention.py`, hourly): cases closed more than
  `PERSONAL_DATA_RETENTION_DAYS` ago lose their name, remark, message text (desk notes
  kept), draft and every TMS payload (a write left pending is marked failed; a case still
  `submitting` waits); the opt-out list stays. **A new column or field that can hold
  personal data must be added to the retention job and its test.**
- **LLM:** calls go only through an `LlmClient` (`app/integrations/llm/`), built by
  `build_llm_client()`; features call `UnderstandingAgent`, never the SDK. Rules
  (`app/nlu/`) run first; text reaches the LLM only through `redact()`. **Fail closed:**
  any address sign (from the rules, an `[ADDRESS]`/`[LANDMARK]`/`[PINCODE]` placeholder, or
  talk about an address: `talks_about_an_address()`) keeps the whole message away from the
  LLM (`Source.WITHHELD`); widen the net, never weaken it.
  While an address is in play (`MessageContext.expecting_address`), nothing unsettled
  goes to the LLM either. Clear requests (`app/nlu/requests.py`) settle only **after** both
  address checks, in `_classify` and `read_locally`; a new fast path goes after them too.
  A rule that ends a conversation without a read-back (abuse) takes only unmistakable words,
  aimed at us, never the case's own brand name (`MessageContext.brand`).
  Every regex runs on `tidy()` text with bounded quantifiers (linear time, tested). The LLM picks
  from a schema (intent, day, slot); it never decides a write, and its `confirm` counts
  only on a whole message with no question mark (rules: a question is never a yes). Prompts are versioned
  constants in `app/agents/prompts.py`: change the text, bump the version. Test with
  `tests/llm_fakes.py` (records every prompt: assert no PII in it); never log a prompt,
  an answer or an SDK error message. LangSmith tracing stays off (Settings refuses it).
- **Conversations:** customer messages are stored by the chat and handled only by
  `ConversationService` (per-conversation advisory lock, `LockNamespace.CONVERSATION`;
  handled once, in id order). The policy (`app/workflows/policy.py`) stays pure: no I/O,
  `now` passed in, so every rule is a unit test. A write is recorded (stage `submitting`, intent
  `msg-<id>`) and committed **before** it is sent; `recover()` resends the same intent.
  Every reply checks the opt-out list and the handler first; the desk's conversations
  and closed cases only honour STOP. A bot decision is re-checked under the row lock
  and dropped if the bot lost the conversation meanwhile (STOP excepted), or if a STOP
  is waiting behind the message it answers (a write result is then kept, unannounced);
  the chat stores a customer message under `FOR KEY SHARE` on the conversation row, so it
  sorts after any answer being stored. A "yes" confirms only a read-back it came after
  (`read_back_id`). At most `MAX_PINCODE_CHECKS` pincode checks per conversation
  (`pincode_checks`, kept outside the draft so nothing resets it; capped before the TMS call).
  **Anything that takes a conversation from the bot must hold the conversation lock**
  (writes are sent under it). Reply text lives in `app/workflows/replies.py` (all 4 languages, no promise
  words, tested). **Every bot message is stored only by `send_bot_message()`**
  (`app/services/bot_messages.py`: opt-out list + promise check; `tests/test_promises.py`
  fails on any other path). A `Decision` that writes carries no reply, except STOP.
- **Brand policies** (Phase 20, docs/10-ops-dashboard.md): a brand only **narrows** the bot
  (tone of the greeting, which actions it may take on its own, its languages, a sooner
  hand-off). Global safety is never a brand setting: STOP, abuse and the language check run
  before the brand's actions in `decide`, the opt-out is no `BrandAction` (the DB refuses it),
  and the read-back, the no-promise check and the PII rules apply to every brand. The policy
  is read for every message, opener and reminder (`BrandPolicyRepository.policy_for`), and a
  "yes" is checked against it again before the write. `decide` takes it as an argument: keep
  the policy pure. A new brand setting needs a DB CHECK, a `decide` unit test, an API limit
  and a form field; anything held out goes to the desk (`EscalationReason.BRAND_POLICY`,
  also in the frontend's `ESCALATION_REASONS`).
- **Ops auth:** every route depends on `current_ops_user` (or `Depends(require_role(...))`)
  unless it is on the public, chat-link or evaluator list in `tests/test_route_guards.py`. Session
  tokens are opaque and stored only as SHA-256; passwords are argon2id (`app/security/passwords.py`),
  hashed in a worker thread behind the app's hash limiter. Role and `is_active` are read
  from the DB on every request. Accounts come only from `app.cli.create_ops_user`: no
  default users, never a password as a command-line argument. `sign_in` re-reads the user
  row `FOR UPDATE` before adding a session (a reset or switch-off in the meantime wins);
  anything that changes a password or `is_active` must update that row before it ends
  sessions, in one transaction. Threat model: `docs/08-security.md`.
- **Customer chat** (`docs/09-customer-chat.md`): routes under `/api/v1/chat` depend on
  `open_chat` (the signed link in `X-Chat-Token`, checked before the body is validated;
  anything wrong is a 404). FastAPI **reads** a JSON body before any dependency runs, so
  `BodySizeLimitMiddleware` caps every body at `MAX_REQUEST_BODY_BYTES` (16 KiB, 413).
  Chat routes are listed in `CHAT_LINK` in `tests/test_route_guards.py`. The token never
  goes in a path, a query or a log. The customer sees CUSTOMER, BOT and DESK messages only,
  never SYSTEM notes. Messages are rate-limited per conversation (`ChatRateLimit`); the API
  answers them in a background task, and `recover()` is the safety net.
- **Ops desk** (`docs/10-ops-dashboard.md`): desk actions live in `DeskService` and each one
  holds the conversation lock (try-lock; busy = `409 conversation_busy`) plus a row lock.
  Only the holder replies or closes; a reply checks the opt-out list and any STOP not yet
  handled (`unhandled_customer_texts` + `is_opt_out`); **desk messages are
  stored only by `DeskService.reply()`** (`tests/test_desk_send_path.py`). Every desk action
  adds a SYSTEM note with `author_id` (the audit trail). A desk close is `closed_by_desk`,
  never a rescue. Abuse cases (`ended_politely`) sit on the queue until picked up and stay
  closed. After a desk action the route drains waiting customer messages
  (`answer_in_background`). Rescued = `RESCUE_OUTCOMES` in `ops_metrics.py`; with no LLM
  prices the cost is `None`, never 0. Every rate names its denominator and is `None` over 0;
  a rescue is a TMS write, never reported as a delivery.
- **Case timeline** (`case_events`, docs/10): a change records its `CaseEvent` with
  `CaseEventRepository.add()` **in the same transaction**. The detail is a `CaseEventDetail`
  (closed values only: enums, part names, HTTP status, error-code shape, counts); never a
  free-text field, so the timeline holds no PII and needs no retention. The API serves only
  the fields an event carries. Code that deletes cases (demo data, test cleanups) deletes
  their events first.
- **Evaluation harness** (`docs/11-evaluation-harness.md`): `evals.replay` drives the real
  services (never a copy of their logic) in a throwaway `rf_eval_*` schema against the TMS
  double; the policy and `TmsWriteService` share one fixed clock. It prints counts and
  conversation ids only, never a message or a gold value; prompts stay in memory. The oracle
  score is an upper bound, never reported as the agent's. A new check starts as a failing
  case in `tests/test_eval_scoring.py`. The held-out sets (`evals/heldout.py`,
  `evals/heldout_v2.py`, fingerprinted) are frozen: never edit one to make a rule pass; new
  cases go into a new, separately measured set, committed before its first run.
- **Evaluator API** (`docs/13-evaluator-api.md`, the challenge's contract: keep paths, fields
  and answer shapes exactly): `POST /api/eval/conversations` and
  `POST /api/eval/conversations/{id}/messages` (`app/api/evaluator.py`), mounted only when
  `ENABLE_EVAL_ENDPOINTS` is on (refused in production; needs `TMS_API_KEY`). Public by the
  contract (`EVAL` in `tests/test_route_guards.py`): the evaluator's TMS sandbox key is the
  credential. **Every TMS call of an evaluator case uses its tenant's key, never the feed's**:
  the key is stored sealed (`eval_tenants`, `app/security/tenant_keys.py`), clients come from
  `TmsTenantPool` (no key of its own), and `client_for_case` picks the client (an evaluation
  case without a tenant key sends nothing). A new TMS call on a case goes through
  `client_for_case`. Evaluator cases share no identifier with the feed or another tenant:
  `tms_ndr_id` is `eval:` + a random id, phones are hashed in `evaluation_phone_domain(tenant)`;
  one open case per tenant and AWB (DB index). A message reaches only a conversation of a
  case with `eval_tenant_id` (anything else 404); turns of one conversation are serialised
  by a Redis lock, so the answers are the BOT messages after the customer's message.
  `EvaluatorService` only composes the real services (`find_ndr`, `new_case_from_ndr`,
  outreach, `CustomerChatService.send`, `ConversationService.drain`): never a copy of their
  logic, never a way past a rate limit, the opt-out list or a write rule. Answers carry only
  the bot's text; paths carry conversation ids, never AWBs or keys; the key is a `SecretStr`
  never logged, echoed or stored unsealed.

**Frontend**
- Server Components by default; `"use client"` only for interactivity.
- Cache Components is on: uncached/request-time data must sit under `<Suspense>`;
  call `await connection()` (or a request API such as `cookies()`) before reading runtime
  env vars, on its own line: `f(opsClient(), await sessionToken())` reads the config
  first, at build time (`src/lib/ops/server.test.ts`). `export const dynamic` is not
  available. `npm run typecheck` runs `next typegen` first: a clean checkout has no
  `.next/types`.
- Server-only config via `src/lib/config.ts`. Only `NEXT_PUBLIC_*` reaches the
  browser, so never prefix a secret with it.
- All backend calls go through `src/lib/api/client.ts`; validate response shapes
  before trusting them.
- Internal pages live in the `src/app/(ops)` route group (RescueFlow header and footer).
  The ops desk is the `src/app/(desk)` route group: Server Components read the session from
  the `httpOnly` cookie (`src/lib/ops/server.ts`) and call the API with a bearer token
  (`src/lib/ops/backend.ts`, answers validated in `types.ts`); every change is a Server
  Action in `(desk)/actions.ts`. The token never reaches client code. Decision logic stays
  in tested functions in `src/lib/ops/` (`deskState`, `actionResult`, `chatLinkFor`, metrics
  rows), and a `switch` on `DeskState` ends with `unhandledState()` (on a timeline event kind,
  `unhandledKind()` in `timelineText`) so a new value fails the typecheck. The list's filters
  live in the URL (`brand`, `reason`, `language`, `status`; `search.ts`). Data reaches a
  client component only where it is shown (the chat link: holder only, `chatLinkFor`). The status page (`/`) needs a desk session.
  The customer chat (`src/app/chat`) shows Dellivery only, never internal branding.
  The customer's browser reaches the backend only through Route Handlers
  (`src/app/api/chat`); its link token stays in the URL fragment and the `X-Chat-Token` header.
  They rebuild every backend answer from the fields the chat shows, never pass it through.
  A production server (`NODE_ENV=production`) refuses to start without `APP_ENV`.
- Every page gets the Content-Security-Policy built in `src/lib/security/csp.ts` (sent by
  `next.config.ts`). A new outside source (CDN, analytics, image host) goes there on purpose;
  `npm run e2e` fails on any CSP violation or console error. No nonce: Partial Prerendering
  cannot carry one, so inline scripts and styles need `'unsafe-inline'` (docs/08-security.md).
- Next.js 16 differs from older versions: check `frontend/node_modules/next/dist/docs/`
  before using an API you're unsure about.

## Domain rules (from Phase 1 discovery)

Full detail and sources: `docs/01-requirements.md`, TMS facts: `docs/03-tms-api.md`.

- **TMS:** 30 requests per window per key, 5xx included, shared by every caller
  (429 + `Retry-After`); 5xx are random (~4 %), so retry them.
  Every write carries a deterministic `Idempotency-Key`. Keys are **global per tenant**
  and a reused key silently replays the old answer, so keys come from
  `derive_idempotency_key()` only: (NDR, action, **intent id**). An intent is one
  decision to write (Phase 6: the confirming message); retries of it reuse its id.
  **Never double-book a re-attempt**: the TMS itself double-books, reverses RTOs and
  messages opted-out customers (OBS), so the guards in `TmsWriteService` are ours.
  Re-attempt and RTO close the NDR; address, prepaid and opt-out do not.
  Only use fields marked DOC or OBS in `docs/03-tms-api.md`; observe UNVERIFIED ones first.
- **Re-attempts:** today to +3 days in **IST**, never Sunday, slots `morning|afternoon|evening`.
- **Confirm before any TMS write**: read the change back, wait for an explicit yes. One
  exception (R-14, kickoff "if they insist, we mark RTO"): a refusal said again in answer to
  the RTO read-back marks the RTO, read by the rules only, after the read-back, and only a
  firm one (`firm_refusal`: whole message, no question, no hedge or "but", and nothing but a
  refusal: `is_plain_refusal`, a list of what counts, never of exceptions).
- **Prepaid switch only for a COD order** (`GUARD_NOT_COD`): a second switch makes the
  TMS send the customer another payment link.
- **Address:** house number (line1 needs a digit), landmark and pincode, all three before the
  pincode check (`awaits_landmark`: a short plain reply then is the landmark).
- **Pincode:** check `GET /v1/pincodes/{pin}` (`valid` and `serviceable`) before an address write.
- **STOP / opt-out:** TMS opt-out call + our own per-customer suppression; never message again.
- **Never promise** refunds, discounts or free delivery. Abuse → end politely, no write-back.
- **No reply:** exactly one reminder per conversation (after the opener or a question
  mid-conversation), then hand off to the ops desk (`NoReplyService`).
- **Every send checks the opt-out list first** (opener, reminder, every conversation reply).
- **No phone numbers or addresses (incl. pincode/landmark) are ever sent to the LLM.**
- Languages: English, Hindi (Devanagari), Hinglish (Roman script), Tamil; reply in the customer's language and script.

## Security requirements

- Secrets live only in `.env` / `frontend/.env.local` (git-ignored) or the deploy
  platform's secret store. `.env.example` holds placeholders only.
- Customer PII (names, phones, addresses, AWBs tied to people) never goes into Git,
  logs, error responses, test fixtures or LLM prompts beyond what the task needs.
  Use synthetic data in tests.
- Logs: never log request bodies, query strings, secrets or PII. The access log
  records method, path, status and duration only.
- Database errors quote row values (Postgres DETAIL, SQLAlchemy parameters). Our
  log formatters redact them in tracebacks and the engine hides bound parameters,
  so log them **only** via `logger.exception(...)` / `exc_info=True`. Never put
  `str(error)` of a database exception into a log message or an API response.
- Health and error responses carry no hostnames, connection strings or exception text.
- CORS allows only `FRONTEND_URL`. API docs are disabled in staging and production.
- `ENABLE_EVAL_ENDPOINTS` stays `false` unless an evaluation is running (refused in
  production), ideally on its own database: evaluator cases show on the desk and in metrics.
- Docker publishes ports on `127.0.0.1` only; containers run as non-root users.
- `scripts/check-sensitive-files.sh` must pass before every commit (CI enforces it).

## Phase-based development rules

Work proceeds in the phases listed in `PROGRESS.md`. Each phase ends with a
verification report (commands run + real output) and a PROGRESS.md update, then
stops for approval.

### Permanent rules

1. Never invent TMS endpoints or schemas.
2. Treat verified source materials as the primary requirements.
3. Never expose API keys or customer PII.
4. Never fabricate test results.
5. Never replace working implementations with mock data silently.
6. Run relevant tests after every change.
7. Preserve functionality from completed phases.
8. Update PROGRESS.md after every phase.
9. Keep implementation simple and maintainable.
10. Do not proceed to another phase without approval.

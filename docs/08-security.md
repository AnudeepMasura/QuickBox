# 08. Security (Phase 7)

What we protect, from whom, and where each control is enforced and tested. Requirements
come from the brief (legal: no customer numbers or addresses in third-party AI logs; STOP
means never message again; no promises the brand would have to honour) and from
`docs/01-requirements.md`. Day-to-day rules for code are in `CLAUDE.md`.

## Assets

| Asset | Why it matters |
|---|---|
| Customer phone, name, address, message text | Personal data. The pilot pack and every chat hold it. |
| The opt-out list | A STOP that is forgotten is a legal breach (R-20). |
| The TMS write capability (`TMS_API_KEY`) | It books couriers, changes addresses, starts returns, and makes the TMS message customers (payment links). |
| `GEMINI_API_KEY` | Billed per call. |
| `PII_HASH_KEY` | Rotating it orphans every stored phone hash: opted-out customers would be messaged again. |
| Ops accounts and sessions | They open the dashboard: every conversation and case. |

## Trust boundaries

```mermaid
flowchart LR
    C[Customer<br/>untrusted text] -->|chat, Phase 8| API
    O[Ops staff<br/>signed in] -->|bearer token| API
    API[FastAPI] --> DB[(Postgres)]
    API --> R[(Redis)]
    W[Worker] --> DB
    W --> R
    API & W -->|redacted text only| LLM[Gemini<br/>third party]
    API & W -->|key, guarded writes| TMS[TMS<br/>external]
```

- **Customer text** is untrusted: it may be abusive, hold an address or try prompt injection.
- **The LLM** is a third party: it gets redacted text only, and only picks from a schema.
- **The TMS** is external and has its own bugs (double-books, reverses RTOs, messages
  opted-out customers): our guards sit in front of it (`docs/03-tms-api.md`).
- **Ops staff** sign in; the role and `is_active` are read from the database on every request.

## Threats and controls

| Threat | Control | Tested in |
|---|---|---|
| A phone number or address reaches the LLM | Rules first; `redact()` before any call; **fail closed**: any address sign, or an address in play, keeps the whole message away (`Source.WITHHELD`) | `test_redaction.py`, `test_understanding.py`, `test_conversation_service.py` (LLM fakes record every prompt) |
| An opted-out customer is messaged | One send path, `send_bot_message()`, checks the list on **every** bot message; STOP is deterministic, honoured even at the desk or after close | `test_promises.py` (architecture), `test_bot_messages.py`, `test_outreach.py`, `test_no_reply.py`, `test_conversation_service.py` |
| The bot promises a refund, discount or free delivery | The send path blocks a message with a promise word (4 languages) and hands the conversation to the desk; templates tested with the same check | `test_promises.py`, `test_workflow_replies.py`, `test_outreach_templates.py` |
| A double booking, a reversed RTO, a second payment link | Guards before every write except opt-out (opted out, RTO confirmed, already scheduled, **not COD** for prepaid); one write flow per case (advisory lock); outbox row first; same `Idempotency-Key` on every retry | `test_tms_write_guards.py`, `test_tms_writes.py` |
| A write without the customer's consent | Read-back, then an explicit yes **after** the read-back (`read_back_id`); the LLM never decides a write | `test_workflow_policy.py`, `test_conversation_service.py` |
| Prompt injection | The model returns only an intent (+ day, slot) from a schema; every write needs the customer's yes to a read-back | `test_understanding.py` |
| An endless chat runs up the LLM bill | `LLM_MAX_CALLS_PER_CONVERSATION` (8); past it the rules decide alone and the desk takes over | `test_understanding.py`, `test_conversation_service.py` |
| The bot keeps talking after the desk took over | Bot decisions re-checked under the row lock; takeovers must hold the conversation lock; the reply after a write re-checks the handler | `test_conversation_service.py` |
| Someone opens the dashboard without signing in | Every route depends on `current_ops_user` unless it is on a short public list (probes, sign-in) | `test_route_guards.py` (calls every OpenAPI operation without a token) |
| Password guessing | argon2id (RFC 9106 low-memory profile); 5 failures lock a username for 15 minutes (Redis, shared by all processes), unknown usernames too. Each attempt is counted **before** its verify, in one atomic Redis transaction, so a burst of concurrent guesses gets no more tries than a slow one. One answer and the same work for "no such user" | `test_passwords.py`, `test_ops_auth.py`, `test_login_throttle.py` |
| A stolen database dump | Only argon2id hashes and token SHA-256s; phones as HMACs; no addresses on cases | `test_ops_auth.py`, `test_pii.py`, `test_schema_constraints.py` |
| A stolen session token | Opaque 256-bit token, 12-hour lifetime, sign-out deletes it, switching a user off ends all their sessions at once, `Cache-Control: no-store` | `test_ops_auth.py`, `test_security_headers.py` |
| A sign-in flood exhausts memory or the event loop | Hashing runs in worker threads, at most 4 at once (64 MiB each); the user lookup closes its DB connection before the slow verify | (design; `PASSWORD_HASH_CONCURRENCY` in `app/main.py`) |
| Secrets or PII in logs or error responses | Fixed error envelope; validation errors never echo input; DB error text redacted by the log formatter; no URL, body or prompt logged; failed sign-ins logged without the username | `test_api.py`, `test_logging.py`, `test_log_redaction.py`, `test_ops_auth.py` |
| Clickjacking, MIME sniffing, cached answers | `X-Frame-Options: DENY`, `frame-ancestors 'none'`, `nosniff`, `no-store`, `Referrer-Policy: no-referrer`; HSTS in staging and production; CORS allows only `FRONTEND_URL` | `test_security_headers.py`, `test_api.py` |
| SQL injection | SQLAlchemy bound parameters only; no SQL built from input | (code review; ruff `S` rules) |
| Default or leaked credentials | No default accounts: users only via `python -m app.cli.create_ops_user` (password prompted or read from stdin, never an argument); deployed environments refuse placeholder or short keys | `test_cli_create_ops_user.py`, `test_config.py` |

## Ops sign-in

`POST /api/v1/auth/login` → `{token, expires_at, user}`; then `Authorization: Bearer <token>`
on every call. `POST /api/v1/auth/logout` deletes the session; `GET /api/v1/auth/me` answers
with the username and role. Roles: `desk` (works the hand-off queue) and `ops_head` (also
the whole operation: KPIs, every case); routes pick with `Depends(require_role(...))`.

The browser never stores the token where scripts can read it: in Phase 9 the Next.js
server keeps it in an `httpOnly`, `secure`, `sameSite` cookie and calls the API itself.
The API takes bearer tokens only, so it needs no CSRF protection of its own.

## Accepted risks and open items

| Item | Status |
|---|---|
| Anyone can lock a known username for 15 minutes by failing on purpose | Accepted for an internal tool. A per-IP limit needs the client address from the reverse proxy: Phase 14. |
| No MFA, no breached-password check | Open; worth adding before a real pilot. |
| Switching a user off or resetting a password is a SQL statement | Open; a CLI command or an admin screen in Phase 9. |
| No audit trail of desk actions | Phase 9 (case event timeline). |
| Retention and deletion of names and messages | Phase 13. |
| Request size limits | Uvicorn defaults; the reverse proxy sets a cap in Phase 14. |
| Promise check false alarms (a street or brand named "Free…") | Accepted: it fails closed to a person. 0 of the pilot's 1,404 address lines, 10 brands and 199 names trip it. |
| The promise word list and the templates need native Hindi and Tamil review | Open (before a pilot). |
| A desk takeover that skips the conversation lock would not stop a write already decided | Rule for Phase 9: every takeover holds the lock (`docs/07-conversation-workflows.md`). |

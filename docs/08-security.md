# 08. Security (Phases 7 to 9)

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
| Customer chat links | Each one reads and writes one conversation (the customer's name, what they typed, the bot's read-backs) until it expires. |

## Trust boundaries

```mermaid
flowchart LR
    C[Customer<br/>untrusted text] -->|chat link| N[Next.js server<br/>/api/chat]
    N -->|X-Chat-Token| API
    O[Ops staff<br/>signed in] -->|httpOnly cookie| D[Next.js server<br/>desk pages]
    D -->|bearer token| API
    API[FastAPI] --> DB[(Postgres)]
    API --> R[(Redis)]
    W[Worker] --> DB
    W --> R
    API & W -->|redacted text only| LLM[Gemini<br/>third party]
    API & W -->|key, guarded writes| TMS[TMS<br/>external]
```

- **Customer text** is untrusted: it may be abusive, hold an address or try prompt injection.
- **The customer's browser** holds one chat link and talks only to the Next.js server,
  never to the API (`docs/09-customer-chat.md`).
- **The LLM** is a third party: it gets redacted text only, and only picks from a schema.
- **The TMS** is external and has its own bugs (double-books, reverses RTOs, messages
  opted-out customers): our guards sit in front of it (`docs/03-tms-api.md`).
- **Ops staff** sign in; the role and `is_active` are read from the database on every request.
  Their browser holds the session in an `httpOnly` cookie; only the Next.js server sends
  it on, as a bearer token (`docs/10-ops-dashboard.md`).

## Threats and controls

| Threat | Control | Tested in |
|---|---|---|
| A phone number or address reaches the LLM | Rules first; `redact()` before any call; **fail closed**: any address sign, or an address in play, keeps the whole message away (`Source.WITHHELD`) | `test_redaction.py`, `test_understanding.py`, `test_conversation_service.py` (LLM fakes record every prompt) |
| An opted-out customer is messaged | One send path, `send_bot_message()`, checks the list on **every** bot message; STOP is deterministic, honoured even at the desk or after close | `test_promises.py` (architecture), `test_bot_messages.py`, `test_outreach.py`, `test_no_reply.py`, `test_conversation_service.py` |
| The bot promises a refund, discount or free delivery | The send path blocks a message with a promise word (4 languages) and hands the conversation to the desk; templates tested with the same check | `test_promises.py`, `test_workflow_replies.py`, `test_outreach_templates.py` |
| A double booking, a reversed RTO, a second payment link | Guards before every write except opt-out (opted out, RTO confirmed, already scheduled, **not COD** for prepaid); one write flow per case (advisory lock); outbox row first; same `Idempotency-Key` on every retry | `test_tms_write_guards.py`, `test_tms_writes.py` |
| A write without the customer's consent | Read-back, then an explicit yes **after** the read-back (`read_back_id`); the LLM never decides a write. A question ("Is that right?") or a message read only in part is never a yes, from the rules or the LLM (Phase 12) | `test_workflow_policy.py`, `test_conversation_service.py`, `test_nlu_basics.py`, `test_understanding.py` |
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
| Someone guesses or alters a chat link | 128-bit HMAC, compared in constant time, with a key derived for links only; one spelling per token; anything else is a 404, checked before the database and before the body | `test_chat_links.py`, `test_customer_chat.py`, `test_route_guards.py` |
| A chat link leaks through a log or a `Referer` | The token sits in the URL fragment (never sent to a server) and travels in the `X-Chat-Token` header, never a path; `Referrer-Policy: no-referrer` | `test_chat_links.py`, `test_customer_chat.py` (logs), `next-config.test.ts` |
| An old or forwarded link | Links expire `CHAT_LINK_TTL_DAYS` (7) after the conversation opened: 410 | `test_customer_chat.py` |
| A message flood spends the shared TMS budget or the LLM | `CHAT_MAX_MESSAGES_PER_MINUTE` (8) per conversation, counted atomically in Redis; refused messages never stretch the window; the per-conversation LLM cap on top | `test_chat_rate_limit.py`, `test_customer_chat.py` |
| Desk notes reach the customer | The chat reads customer, bot and desk messages only; the page refuses any other sender | `test_customer_chat.py`, `types.test.ts` |
| A malformed or huge message breaks or bloats storage | 1,000 characters at most; NUL and lone surrogates refused (Postgres cannot store them); unknown fields refused; the Next.js server reads at most 8 KiB of body | `test_customer_chat.py`, `bff.test.ts`, `types.test.ts` |
| Customer text rendered as HTML (XSS) | React escapes all text; the chat and the desk never render raw HTML | (code review) |
| Page scripts read the desk session (XSS, extensions) | The token lives in an `httpOnly` cookie set by the Next.js server, `secure` in staging and production, `SameSite=Lax`, with the session's own expiry; no token in any client bundle | `session.test.ts`; Phase 9 end-to-end check (cookie flags, `document.cookie`) |
| Cross-site requests use the desk cookie (CSRF) | Every desk change is a Next.js Server Action: POST only, and Next.js refuses one whose `Origin` is not the app's host; `SameSite=Lax` keeps the cookie off cross-site POSTs as well. The API itself takes bearer tokens only | (framework; `session.test.ts` for the cookie) |
| A desk user replies in a conversation a colleague holds, or after it closed | Only the holder may reply or close, checked under the conversation lock and a row lock; a closed case takes no desk message | `test_desk.py`, `test_ops_api.py` |
| A takeover lands between the bot's last check and its TMS write | Every desk action holds the conversation advisory lock the bot writes under; busy = `409 conversation_busy` | `test_desk.py` |
| A person messages an opted-out customer | The desk reply checks the opt-out list in the same transaction, **and** refuses while a STOP the bot has not handled yet is waiting (it arrived while the desk held the lock); desk messages are stored only by `DeskService.reply()` | `test_desk.py`, `test_desk_send_path.py` (architecture) |
| A sign-in overlaps a new password or a switch-off | The sign-in re-reads the user row under `FOR UPDATE` before it adds a session and refuses if the hash or `is_active` changed; the CLI locks the same row before it ends the sessions, so neither undoes the other (no session for the old password, no reset hash overwritten by a rehash) | `test_ops_auth.py` (one test on separate connections holds a reset open) |
| Cost figures shown to the wrong person | `GET /api/v1/ops/metrics` needs `ops_head`; the page asks the API and shows a refusal to a desk user | `test_ops_api.py`, `backend.test.ts` |
| A desk action leaves no trace | Takeover, hand-over between colleagues, close and abuse pick-up each add a `system` note with the person as author (DB CHECK: desk messages must name one) | `test_desk.py`, `test_schema_constraints.py` |
| A malformed backend answer breaks a desk page | The Next.js server validates every answer's shape before rendering it | `types.test.ts`, `backend.test.ts` |
| The chat page indexed by search engines or framed | `X-Robots-Tag: noindex, nofollow` on `/chat`; `X-Frame-Options: DENY` on every page | `next-config.test.ts` |
| Default or leaked credentials | No default accounts: users only via `python -m app.cli.create_ops_user` (password prompted or read from stdin, never an argument); deployed environments refuse placeholder or short keys | `test_cli_create_ops_user.py`, `test_config.py` |

## Ops sign-in

`POST /api/v1/auth/login` → `{token, expires_at, user}`; then `Authorization: Bearer <token>`
on every call. `POST /api/v1/auth/logout` deletes the session; `GET /api/v1/auth/me` answers
with the username and role. Roles: `desk` (works the hand-off queue) and `ops_head` (also
the whole operation: KPIs, every case); routes pick with `Depends(require_role(...))`.

The browser never stores the token where scripts can read it: the Next.js server keeps
it in an `httpOnly` cookie (`rf_desk_session`; `secure` in staging and production,
`SameSite=Lax`) and calls the API itself (Phase 9). The API takes bearer tokens only, so it
needs no CSRF protection of its own; the desk pages get theirs from Server Actions.

Switching a user off, back on, or giving them a new password:
`python -m app.cli.manage_ops_user deactivate|activate|reset-password --username <name>`.
Switching off and a new password end every session of that user at once.

## Accepted risks and open items

| Item | Status |
|---|---|
| Anyone can lock a known username for 15 minutes by failing on purpose | Accepted for an internal tool. A per-IP limit needs the client address from the reverse proxy: Phase 14. |
| No MFA, no breached-password check | Open; worth adding before a real pilot. |
| Switching a user off or resetting a password | Done (Phase 9): `app.cli.manage_ops_user`. No admin screen. |
| Audit trail of desk actions | Done (Phase 9): authored `system` notes in the thread. Not a tamper-proof log: someone with database access can still change rows. |
| Retention and deletion of names and messages | Phase 13. |
| Request size limits | Uvicorn defaults; the reverse proxy sets a cap in Phase 14. |
| Promise check false alarms (a street or brand named "Free…") | Accepted: it fails closed to a person. 0 of the pilot's 1,404 address lines, 10 brands and 199 names trip it. |
| The promise word list and the templates need native Hindi and Tamil review | Open (before a pilot). |
| A forwarded chat link opens that chat for anyone until it expires | Accepted for the pilot: a link shows the customer's name and what was typed or read back. No single link can be revoked; rotating `SECRET_KEY` ends all of them. |
| No Content-Security-Policy on the pages | Phase 13 (nonces need dynamic rendering). |
| Polling: every open chat asks every 1.5 to 15 s; no per-IP limit on reads | Phase 14 (reverse proxy). A made-up link costs one HMAC, no database query. |
| A desk takeover that skips the conversation lock would not stop a write already decided | Done (Phase 9): every desk action holds the lock. The rule stays for any new path (`docs/07-conversation-workflows.md`). |
| Any desk user can open every conversation, and with "Copy chat link" the customer's own chat | Accepted: the desk must see every conversation (R-30). The link is in the desk page's data, never shown as text. Needs the trust of a 40-person desk; per-team scoping is not asked for. |
| Desk messages skip the promise check | Accepted: a person writes them and answers for them. The bot's messages are still checked. |
| No per-user rate limit on desk replies | Accepted for signed-in staff. |

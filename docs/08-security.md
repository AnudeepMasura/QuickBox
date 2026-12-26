# 08. Security (Phases 7 to 9, audited in Phase 13)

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
| An evaluator's TMS sandbox key (only while the evaluator API is on, never in production) | Given to `POST /api/eval/conversations`: it reads that tenant's NDRs and writes to that tenant's shipments, nothing else (Phase 15). Stored only sealed (AES-256-GCM, from `SECRET_KEY` via HKDF), found by a keyed fingerprint; never logged, answered or shown in a repr. |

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
| A phone number or address reaches the LLM | Rules first; `redact()` before any call; **fail closed**: any address sign, or an address in play, keeps the whole message away (`Source.WITHHELD`). Since Phase 13 also talk about an address ("my new address is…", "mera pata", "मेरा पता", "முகவரி", "we moved"), a house number before a name ("14 Lotus Park") and "deliver to" a number; a phone typed in short groups ("98.76.54.32.10") becomes `[PHONE]` | `test_redaction.py`, `test_understanding.py`, `test_conversation_service.py` (LLM fakes record every prompt) |
| An opted-out customer is messaged | One send path, `send_bot_message()`, checks the list on **every** bot message; STOP is deterministic, honoured even at the desk or after close, in everyday wordings too ("pls stop", "STOP STOP", "dont send me messages", Phase 13). A bot answer decided while a STOP was waiting is dropped (a write result is kept, unannounced), and a customer message waits for an answer being stored, so a STOP always sorts after it (Phase 13) | `test_promises.py` (architecture), `test_bot_messages.py`, `test_outreach.py`, `test_no_reply.py`, `test_conversation_service.py`, `test_nlu_basics.py`, `test_customer_chat.py` (separate connections) |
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
| Someone guesses or alters a chat link | 128-bit HMAC, compared in constant time, with a key derived for links only; one spelling per token; anything else is a 404, checked before the database. FastAPI reads a JSON body **before** dependencies such as `open_chat` run (until Phase 13 this row said "before the body", which was wrong), so every request body is capped at 16 KiB first (`BodySizeLimitMiddleware`: 413 in the usual envelope) | `test_chat_links.py`, `test_customer_chat.py`, `test_route_guards.py`, `test_api.py`, `test_body_limit.py` |
| A chat link leaks through a log or a `Referer` | The token sits in the URL fragment (never sent to a server) and travels in the `X-Chat-Token` header, never a path; `Referrer-Policy: no-referrer` | `test_chat_links.py`, `test_customer_chat.py` (logs), `next-config.test.ts` |
| An old or forwarded link | Links expire `CHAT_LINK_TTL_DAYS` (7) after the conversation opened: 410 | `test_customer_chat.py` |
| A message flood spends the shared TMS budget or the LLM | `CHAT_MAX_MESSAGES_PER_MINUTE` (8) per conversation, counted atomically in Redis; refused messages never stretch the window; the per-conversation LLM cap on top; at most 3 pincode checks per conversation, counted before the TMS is asked and never reset, then the desk (Phase 13) | `test_chat_rate_limit.py`, `test_customer_chat.py`, `test_workflow_policy.py`, `test_conversation_service.py` |
| Desk notes reach the customer | The chat reads customer, bot and desk messages only; the page refuses any other sender; the Next.js server rebuilds the conversation from the fields the chat shows, so a field the backend adds later never reaches the customer (Phase 13) | `test_customer_chat.py`, `types.test.ts`, `bff.test.ts` |
| A malformed or huge message breaks or bloats storage | 1,000 characters at most; NUL and lone surrogates refused (Postgres cannot store them); unknown fields refused; the Next.js server reads at most 8 KiB of body, the API at most 16 KiB | `test_customer_chat.py`, `test_api.py`, `bff.test.ts`, `types.test.ts` |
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
| A page loading code or data from another host, or being framed | Content-Security-Policy on every page: `default-src 'self'`, `connect-src 'self'`, `object-src 'none'`, `frame-ancestors 'none'`, `base-uri` and `form-action 'self'` | `csp.test.ts`, `next-config.test.ts`, `e2e/security.spec.ts` (header present, no CSP violation or error on any page in Chrome) |
| Default or leaked credentials | No default accounts: users only via `python -m app.cli.create_ops_user` (password prompted or read from stdin, never an argument); deployed environments refuse placeholder or short keys | `test_cli_create_ops_user.py`, `test_config.py` |
| Personal data kept forever | The worker's `retention` job (hourly) removes the name, courier remark, message text (desk notes kept), draft and every TMS payload (a write left pending is marked failed first; a case whose write may still be sent waits for it) of cases closed more than `PERSONAL_DATA_RETENTION_DAYS` (90) ago, one case per transaction; the opt-out list keeps only phone HMACs and stays. Expired desk sessions are deleted (Phase 13) | `test_retention.py`, `test_worker_jobs.py` |
| The internal status page tells anyone the environments, version and dependency health | Shown only with a desk session; no session goes to sign-in (the chat shares the origin) (Phase 13) | Phase 13 check against the built server |
| A production Next.js server starts without `APP_ENV`, and the desk cookie loses `secure` | The server refuses to start; HSTS on every page (Phase 13) | `config.test.ts`, `next-config.test.ts` |
| A `%0A` in a URL forges a line in the console log | Control characters in log fields are escaped (deployed environments log JSON, which escapes them too) (Phase 13) | `test_logging.py` |
| The API map is public in staging | `/docs` and `/openapi.json` are off in staging and production (Phase 13) | `test_api.py` |
| Someone uses the evaluator routes | Off by default: with `ENABLE_EVAL_ENDPOINTS` false they do not exist (404, not in OpenAPI). On, the API refuses to start in production. The routes are public by the challenge's contract: a start needs a sandbox key the TMS accepts (checked before anything is stored), a message needs an evaluator conversation's random id; starts are capped (`EVAL_MAX_STARTS_PER_MINUTE`: per evaluator once their key is known, one shared count for keys not checked yet, so made-up keys cannot lock out a known evaluator) and messages per conversation (Phase 15) | `test_config.py`, `test_route_guards.py`, `test_evaluator_api.py` |
| An evaluator reaches a real customer's conversation, or writes to a real shipment | Phase 10 refused feed AWBs (`GUARD_FEED_SHIPMENT`) because the evaluator wrote with our key. Since Phase 15 every TMS call of an evaluator case uses that tenant's own key, through a pool with no key of its own, and never the feed's (`client_for_case`: no tenant key, nothing sent); the TMS keeps tenants apart (OBS: another tenant's AWB is not found). A message reaches only a conversation of an evaluator tenant's case: any other id is 404 (Phase 15) | `test_evaluator_api.py`, `test_tms_writes.py`, `test_conversation_service.py`; live check with two sandbox tenants |
| An evaluator takes a feed NDR id first, so the feed's case is never stored | Evaluator NDR ids are `eval:` + a random id, new for every case: the two never share a row (Phase 10, 15) | `test_ndr_ingestion.py` |
| An evaluator reads a real customer's opt-out, an evaluator STOP opts out a real customer, or one evaluator's STOP silences the same seed customer for another | Evaluator phones are hashed per tenant (`evaluation_phone_domain`): no opt-out entry is shared with the feed or another tenant. Feed hashes stay the plain HMAC, pinned by a test (Phase 10, 15) | `test_pii.py`, `test_evaluator_api.py` |
| The evaluator routes bypass a rule the customer chat keeps | They call the same services: outreach (opt-out list at the send), `CustomerChatService.send` (message rules, row lock, rate count of their own), `ConversationService` (every write rule, read-back and confirmation), `TmsWriteService` (outbox, guards, same idempotency key on retry). Answers carry only the bot's text; paths carry conversation ids, not AWBs or keys (Phase 15) | `test_evaluator_api.py` |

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
| Retention and deletion of names and messages | Done (Phase 13): the `retention` job (see the threat table). **Needs a decision:** 90 days is our default, not a stated requirement; set `PERSONAL_DATA_RETENTION_DAYS` to the brand's policy. |
| Request size limits | Done (Phase 13): 16 KiB in the API, 8 KiB in the chat's Next.js routes. The reverse proxy adds its own in Phase 14. |
| Promise check false alarms (a street or brand named "Free…") | Accepted: it fails closed to a person. 0 of the pilot's 1,404 address lines, 10 brands and 199 names trip it. |
| The promise word list and the templates need native Hindi and Tamil review | Open (before a pilot). |
| A forwarded chat link opens that chat for anyone until it expires | Accepted for the pilot: a link shows the customer's name and what was typed or read back. No single link can be revoked; rotating `SECRET_KEY` ends all of them. |
| Content-Security-Policy allows inline scripts and styles | Accepted (Phase 14). Every page now sends a CSP (`src/lib/security/csp.ts`): only this origin for scripts, styles, fonts, images and requests; no plugins, no framing, no `<base>` or form-target rewrites; no `eval` in production. A nonce would need every page rendered per request, which Partial Prerendering cannot do, and the browser tests showed `script-src 'self'` alone (build-time SRI hashes included) blocks the App Router's inline scripts on every page. So `script-src` and `style-src` allow `'unsafe-inline'`. In place against injection: React escapes all text and the app renders no raw HTML. |
| Polling: every open chat asks every 1.5 to 15 s; no per-IP limit on reads | Phase 14 (reverse proxy). A made-up link costs one HMAC, no database query. |
| A desk takeover that skips the conversation lock would not stop a write already decided | Done (Phase 9): every desk action holds the lock. The rule stays for any new path (`docs/07-conversation-workflows.md`). |
| Any desk user can open every conversation, and with "Copy chat link" the customer's own chat | Accepted: the desk must see every conversation (R-30). Since Phase 13 the link reaches the browser only for the holder, before any STOP (`chatLinkFor`), never as text; any desk user can still take over first. Needs the trust of a 40-person desk; per-team scoping is not asked for. |
| An address with no sign at all, as a first message ("Lotus Park, Mysore") | Accepted residual risk: nothing marks it as an address, so it can reach the LLM. Every wording that names an address, a house number before a name, or a reply to our address question is withheld. |
| Sign-out when the API does not answer | Accepted: the cookie is deleted, the session lives until it expires (12 hours) or the user is switched off. Blocking sign-out on a down API would be worse. |
| Evaluator cases sit beside real ones on the ops desk and in the metrics | Accepted for an evaluation run: an evaluator reaches only their tenant's cases, and evaluations are refused in production. Give an evaluation its own database and turn the switch off afterwards ([13-evaluator-api.md](13-evaluator-api.md)). |
| Anyone can mint a free sandbox key and start evaluator conversations while the switch is on | Accepted for an evaluation run (Phase 15): the contract has no token of ours. Starts are capped (`EVAL_MAX_STARTS_PER_MINUTE`); a flood of made-up keys can delay a new evaluator's first start, never a known one's; a wrong key stores nothing, and the cases land only in this (evaluation) database. Turn the switch off afterwards. |
| The health answer names the environment and version | Accepted: no hostnames, keys or error text; the status page that shows them needs a session. |
| STOP sends the TMS opt-out for this shipment only | Open: our own opt-out list blocks every message to that customer for every shipment; the TMS may still notify them about another one. |
| Database pool under load (a message being answered holds a lock connection during LLM and TMS calls) | Done (Phase 14): advisory locks use their own engine (`create_lock_engine`, 5 + 15), each process answers at most `MAX_CONCURRENT_ANSWERS` (5) messages at once, and a load test (20 answers, 25 STOPs and 20 desk takeovers at once) passes with no timeout. Connection budget: [12-deployment.md](12-deployment.md). |
| Server modules have no `server-only` guard | Open (low): the token is read only in `src/lib/ops/server.ts`; a guard needs a new dependency and moving shared constants. |
| Desk messages skip the promise check | Accepted: a person writes them and answers for them. The bot's messages are still checked. |
| No per-user rate limit on desk replies | Accepted for signed-in staff. |

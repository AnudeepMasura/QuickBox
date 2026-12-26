# 13. Evaluator API (Phase 15)

**Status: the challenge's contract**, as the user provided it on 2026-12-26. Paths, fields
and answer shapes follow it exactly. It replaces Phase 10's own proposal (`/api/v1/eval/…`,
`EVAL_API_KEY`), which was built while no contract was known (Q1, now resolved).

## The contract

| Route | Body | Answer (`200`) |
|---|---|---|
| `POST /api/eval/conversations` | `{"awb": "…", "tms_api_key": "…"}` | `{"conversation_id": "…", "messages": [{"text": "Agent opening message"}]}` |
| `POST /api/eval/conversations/{id}/messages` | `{"text": "…"}` | `{"messages": [{"text": "Agent reply"}]}` |

- No token of ours. The evaluator's own TMS sandbox key is the credential. The conversation
  id is ours: random (UUID v4), and it reaches only that evaluator's conversation.
- `messages` holds only the agent's (bot's) messages: on start, the opener; on a message,
  the answers to it. Never the customer's text, desk messages or internal notes.
- Unknown fields in a request are ignored.
- Every answer to a message comes **after** any TMS write it made. A confirmation means the
  TMS accepted the write.

```bash
API=https://<backend>/api/eval/conversations
curl -s -X POST "$API" -H "Content-Type: application/json" \
     -d '{"awb": "<AWB>", "tms_api_key": "<sandbox key>"}'          # → id and the opener
curl -s -X POST "$API/<conversation_id>/messages" -H "Content-Type: application/json" \
     -d '{"text": "Please deliver day after tomorrow morning"}'      # → the read-back
curl -s -X POST "$API/<conversation_id>/messages" -H "Content-Type: application/json" \
     -d '{"text": "yes"}'                                            # → written, then confirmed
```

## Turning it on

| Setting | Value |
|---|---|
| `ENABLE_EVAL_ENDPOINTS` | `true` (default `false`). Off: the routes do not exist (404, not in OpenAPI) |
| `TMS_API_KEY` | Required (the API answers messages itself). Evaluator cases never use it |
| `EVAL_MAX_MESSAGES_PER_MINUTE` | Per conversation, default 30 |
| `EVAL_MAX_STARTS_PER_MINUTE` | Default 60. Per evaluator once the TMS has accepted their key; keys not accepted yet share one count, so made-up keys cannot use up a known evaluator's starts |
| `SECRET_KEY` | Seals stored evaluator keys (below). Changing it makes them unreadable |

The API refuses to start with the switch on and `APP_ENV=production`: run evaluations as
`APP_ENV=staging` (production settings otherwise: strong keys, HSTS, JSON logs, no API
docs), ideally on a database of their own. The worker may run beside it: the feed uses
`TMS_API_KEY`, a different tenant, and the worker's `recover()` finishes a write whose
answer was lost. Its no-reply job also reminds an evaluator conversation left idle and later
hands it to the desk.

## How a conversation runs

**Start** (`EvaluatorService.start`):

1. Read the shipment's NDR from the evaluator's tenant with their key:
   `GET /v1/ndr?awb=<AWB>` (DOC; one item, open or closed). Only an item for this very AWB
   counts. Nothing is stored before this succeeds: a wrong key leaves no trace.
2. Store the key **sealed** (`eval_tenants`). Every later read and write of the case uses
   it, never the feed's key. The same key is always the same tenant.
3. Store the case like a feed NDR (`new_case_from_ndr`): the phone only as an HMAC, no
   address, the name kept for the greeting. Its NDR id is `eval:` + a new random id, so it
   never takes a feed NDR's id.
4. Send the opener through `OutreachService` (the opt-out list is checked at the send).

If the tenant already has an **open** conversation about this AWB, the same conversation
comes back with its opener (a retried start is harmless, and two live conversations can
never each confirm a booking). Once it is closed, a new start opens a new one.

**A message** (`EvaluatorService.reply`):

1. Only a conversation of an evaluator tenant: anything else (a feed customer's
   conversation, a made-up or malformed id) is `404 conversation_not_found`.
2. Take the conversation's **turn lock** (Redis, `redis-py`'s `Lock`, 120 s expiry).
   A second message to the same conversation waits up to 60 s for the first to be
   answered, then `409 conversation_busy`. Turns one at a time make "the answers to this
   message" exact: every bot message stored after it, until the turn ends.
3. Store it with `CustomerChatService.send` (the chat's message rules and row lock, under
   the evaluator's own rate count), then `ConversationService.drain`: the same
   understanding, policy, guards, read-back and confirmation as the customer chat. A
   write goes through `TmsWriteService` (outbox row first, guards, same idempotency key on
   every retry) with the tenant's key.
4. If another process holds the conversation (the worker's recovery, a desk action), it
   answers the message too; wait up to 30 s for that, else `503 answer_pending`.

The bot's clock is real: "tomorrow" is tomorrow in IST, and Sundays are refused.

## Tenants and keys

| Concern | How |
|---|---|
| Storing the key | AES-256-GCM, a fresh 96-bit nonce per seal; found by a keyed HMAC-SHA256 fingerprint. Both keys are derived from `SECRET_KEY` with HKDF under separate labels (`app/security/tenant_keys.py`). A database dump alone gives no key |
| Using it | `TmsTenantPool`: one connection pool with **no key of its own** (fail closed); each tenant's client sends its key on every request, retries included |
| Rate limits | The TMS limits each key (30 a minute): each tenant's client uses its own limiter bucket in Redis, so one evaluator's burst never slows another, or the feed |
| Opt-out | Phones are hashed per tenant (`evaluation_phone_domain(tenant)`). Every sandbox tenant has a copy of the same seed customers, so one evaluator's STOP must not silence them for another, and a real customer's opt-out never shows |
| No key for a case | An evaluation case without a tenant (Phase 10's) or a process without tenant clients raises `TmsConfigurationError`: nothing is sent, writes stay pending (`client_for_case`) |
| `SECRET_KEY` rotated | Stored keys cannot be opened: their cases' TMS calls stop (fail closed) until the evaluator starts again |

Phase 10 refused any AWB with a case from the feed (`GUARD_FEED_SHIPMENT`), because the
evaluator then wrote with **our** key. Now an evaluator writes only into their own tenant
with their own key, and the TMS keeps tenants apart (OBS 2026-12-26: another tenant's AWB
answers `?awb=` with no item, and a start with it is `404`). The guard was removed with
that threat.

## Answers and errors

| Status, code | When |
|---|---|
| `200` | Both routes, on success |
| `401 tms_key_rejected` | The TMS refused `tms_api_key` |
| `404 shipment_not_found` | The tenant has no NDR for this AWB |
| `404 conversation_not_found` | No evaluator conversation has this id |
| `409 customer_opted_out` | The customer said STOP earlier (in this tenant): never messaged again |
| `409 conversation_busy` | Another message to this conversation is still being answered (after 60 s) |
| `422 validation_error` | Malformed body; an AWB that is not 1–64 letters and digits (never sent to the TMS); text empty or over 1,000 characters |
| `422 ndr_not_accepted` | The NDR cannot become a case (the phone is not a 10-digit Indian number) |
| `429` | Over a rate limit; `Retry-After` in seconds |
| `502 tms_bad_response` | The TMS answered in a shape we do not know |
| `503 tms_unavailable` | The TMS stayed down or rate-limited through every retry; `Retry-After` |
| `503 answer_pending` | The message is stored and will be answered, but not within 30 s |

Errors use the usual envelope `{"error": {"code", "message", "request_id"}}` and never
quote the input. Inside a conversation the TMS's own failures are not errors: a pincode
check that fails is "could not check the pincode", a write that does not go through is
not confirmed (it stays pending for `recover()`, or a person takes over).

## Timing and budget

Rules-only answers take well under a second; an LLM call or TMS retries can stretch one
to about 30 s, so give the client a 60 s timeout. The evaluator's own key pays the TMS
calls, at 30 a minute: a start costs 1, a reschedule or RTO 2 (read the shipment, write),
an address change 3 (pincode, shipment, write), a prepaid switch 2, STOP 1. Past the
budget our limiter waits up to `TMS_MAX_WAIT_SECONDS`, then the start is `503` or the write
stays pending.

## Security

- **Public routes**, on purpose (the contract). A caller needs a sandbox key the TMS
  accepts to start, and a conversation id to talk. Starts are capped across all callers.
- **The key** is a `SecretStr`, never in a log, an answer, an error or a repr; stored only
  sealed. The access log records method, path (conversation ids only), status and duration.
  Live check: two probe keys, 23 log lines at DEBUG, no key.
- **Isolation**: an evaluator reaches only conversations of their tenant's cases, and their
  writes reach only their tenant. A feed customer's conversation is a `404`.
- **Still on the desk and in the metrics**: evaluator cases show there beside real ones.
  Give an evaluation its own database and turn the switch off afterwards. Threats and
  controls: [08-security.md](08-security.md).

## Tests

| What | Where |
|---|---|
| The exact contract (fields, `200`, opener, answers only), writes before the confirmation, two tenants at once, the same AWB in two tenants, a lost write answer retried with the same key, a pending write finished once and never booked twice, a retried start, a restart after close, all four languages end to end, STOP, a tenant's opt-out, the desk holding the conversation, two messages at once, every refusal, rate limits (made-up keys cannot lock out a known evaluator), the key in no log, answer or row, routes absent when off | `backend/tests/integration/test_evaluator_api.py` (35 tests; real Postgres and Redis, fake TMS per tenant, fake LLM) |
| Sealing, fingerprints, rotation | `backend/tests/test_tenant_keys.py`, `backend/tests/integration/test_eval_tenants.py` |
| `find_ndr`, a key per request, the keyless pool, a bucket per key | `backend/tests/test_tms_client.py` |
| Writes and pincode checks with the tenant's key, never the feed's | `backend/tests/integration/test_tms_writes.py`, `test_conversation_service.py` |
| One open case per tenant and AWB, tenant ⇒ evaluation | `backend/tests/integration/test_schema_constraints.py` |
| Routes public only when on, the old routes gone | `backend/tests/test_route_guards.py` |

**Live check against the real sandbox (2026-12-26):** two fresh tenants, run at once.
Both starts `200` with exactly `conversation_id` and one `{"text"}` opener. Tenant A
rescheduled to "day after tomorrow morning": read-back, "yes", the TMS showed
`REATTEMPT_SCHEDULED` 2026-12-28 morning; a second "yes" returned nothing and the
timeline still held one re-attempt. Tenant B said STOP: one confirmation, the TMS showed
`opted_out`, the next message got no answer. A wrong key `401`, an unknown AWB `404`,
tenant A's AWB with tenant B's key `404`, a made-up conversation `404`. One random TMS
500 was retried on its own. The server log held no key.

## Limits

- Answers stored after a turn ends are not returned later: a confirmation sent by
  `recover()` after a lost write, a desk message, a no-reply reminder. The contract has no
  read route.
- A start for a shipment with an open conversation returns that conversation, not a new one.
- Stored keys stay (sealed) until the evaluation database is dropped.
- Anyone can mint a free sandbox key, so anyone can start conversations while the switch is
  on: capped by `EVAL_MAX_STARTS_PER_MINUTE`, and the cases land in this database. A flood
  of made-up keys can delay an evaluator's **first** start (they share the unverified count),
  never a later one; a per-IP limit belongs in the reverse proxy.

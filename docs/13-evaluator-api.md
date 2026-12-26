# 13. Evaluator API (Phase 10)

**Status: our own proposal.** No source we have defines the challenge's evaluator
contract (Q1 in [04-open-questions-and-risks.md](04-open-questions-and-risks.md)). If one
is published, the routes change, not the logic: they are a thin layer over
`EvaluatorService` (`backend/app/services/evaluator.py`).

## What it is for

An automated evaluator can run a shipment through the real pipeline over HTTP. It needs
no customer chat link and no desk sign-in. It submits an NDR, talks as the customer, and
reads what happened.

Nothing is simulated. The routes call the same services as production:

| Step | Service |
|---|---|
| Store the NDR, one case per NDR id | `NdrIngestionService` (the poller's) |
| Contact the customer, opt-out list checked at the send | `OutreachService.open_for` (the worker's) |
| Store a customer message, rate limit included | `CustomerChatService.send` (the chat's) |
| Understand it, reply, write to the TMS | `ConversationService.drain` (the chat's and the worker's) |
| Count the results | `OpsMetricsService` (the ops head's page) |

## Turning it on

| Setting | Value |
|---|---|
| `ENABLE_EVAL_ENDPOINTS` | `true` (default `false`) |
| `EVAL_API_KEY` | A random value of at least 32 characters, used for nothing else: `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `TMS_API_KEY` | Required: messages are answered while the evaluator waits |

The API refuses to start with the switch on and:

- `APP_ENV=production` (run evaluations on a staging deployment: it keeps the production
  settings, such as strong keys, HSTS, JSON logs and no API docs);
- a missing, short or placeholder key, or a key equal to `SECRET_KEY` or `PII_HASH_KEY`
  (they sign chat links and hash phones);
- no TMS key.

With the switch off the routes do not exist: they answer 404 and are not in the OpenAPI
schema. Turn the switch off when the run ends, and replace the key before the next run.

## Only the evaluator's own cases

A case created through `POST /ndr-events` is marked (`ndr_cases.is_evaluation`) and
shares no identifier with the feed's customers:

- **its own NDR ids:** the case is stored under `eval:` + the NDR id, so an evaluator NDR
  id never takes, or blocks, the id of an NDR the feed brings in. Answers show the NDR id
  as it was sent;
- **its own opt-out list:** phones are hashed in a separate domain, so a real customer's
  STOP neither shows in, nor applies to, an evaluator case, and an evaluator STOP never
  opts out a real customer;
- **no real shipment:** an NDR whose AWB has a case from the TMS feed is refused (`409
  ndr_not_available`) before anything is stored or sent, and every message checks it again
  (the feed may bring that shipment in later). The TMS write checks it a last time, right
  before the send, for every action: an answer can come later than its message (after a
  failed answer, `recover()` gives it). Such a write fails with `GUARD_FEED_SHIPMENT`;
- reading or writing to any other case answers `404 case_not_found`, as if it did not exist.

So the key can never read a real customer's conversation, confirm a write on a shipment the
feed knows, or touch a real customer's opt-out. **One thing RescueFlow cannot check:** that
the TMS tenant behind `TMS_API_KEY` holds only test shipments. A real shipment the feed has
not brought in yet looks like any other AWB. Run evaluations against a test tenant.

The metrics still count every case in the database, and evaluator cases appear on the ops
desk: give an evaluation its own database.

## Authentication

Every route needs `Authorization: Bearer <EVAL_API_KEY>`. The key is compared in
constant time. A missing, wrong or non-bearer key gets `401` in the usual envelope:

```json
{"error": {"code": "unauthorized", "message": "A valid evaluator key is required", "request_id": "…"}}
```

## Endpoints

| Method and path | Body | Answer |
|---|---|---|
| `POST /api/v1/eval/ndr-events` | One NDR, as the TMS feed sends it | `201` new case, `200` known NDR id: the case view |
| `POST /api/v1/eval/cases/{case_id}/messages` | `{"text": "…"}` | `200`: the case view after the answer |
| `GET /api/v1/eval/cases/{case_id}` | | `200`: the case view |
| `GET /api/v1/eval/metrics` | | `200`: the ops head's numbers |

Paths carry our case ids (UUIDs), never an AWB: the access log records paths.

### Submit an NDR

The body is one item of the TMS feed (`GET /v1/ndrs`), with the fields in
[03-tms-api.md](03-tms-api.md). Unknown fields are ignored. Example (synthetic):

```json
{
  "ndr_id": "NDRDEMO000009",
  "awb": "AWBDEMO00000009",
  "brand": "Demo Brand",
  "reason_code": "CUSTOMER_NOT_REACHABLE",
  "courier_remark": "Phone switched off, no answer at door",
  "attempt_no": 1,
  "attempted_at": "2026-12-25T10:00:00+05:30",
  "payment_mode": "COD",
  "cod_amount": 899,
  "customer": {"name": "Demo Customer", "phone": "0000000009", "preferred_language": "en"},
  "address": {"line1": "Demo line", "city": "Pune", "pincode": "799034"},
  "items": [{"sku": "SKU0001", "name": "Demo Item", "qty": 1}]
}
```

- **New NDR id:** the case is stored, and the customer gets the opener at once. `201`.
- **Known NDR id:** the same case comes back, with no second opener. `200`. A second post
  with other contents changes nothing: the first one stands.
- **Customer on the evaluation's opt-out list** (an earlier evaluator case with this phone
  said STOP): `201`, but the case is closed `suppressed` and never contacted.
  `conversation_id` is `null`.
- **The NDR cannot become a case** (the phone must be a 10-digit Indian number): `422
  ndr_not_accepted`. A malformed body: `422 validation_error`. Neither quotes the input.
- **The AWB has a case from the TMS feed:** `409 ndr_not_available`. An NDR id the feed
  also uses is not a conflict: the evaluator's case is a separate one.

**Writes need a shipment in the TMS tenant** behind `TMS_API_KEY`. Otherwise the TMS
answers `NOT_FOUND`, the write is recorded as failed, and the case goes to the ops desk
(the Phase 10 smoke test saw exactly that). And the shipment must not have a case from the
feed yet. So on an evaluation deployment whose tenant holds the evaluator's shipments,
**don't run the worker**: its poll would bring those NDRs in first, and the evaluator would
get `409`. The API answers messages by itself; without the worker there are no no-reply
reminders and no recovery (a message that could not be answered stays pending).

### Talk as the customer

The text follows the customer chat's rules: 1 to 1,000 characters after trimming, no NUL.
It is stored as the customer's message and answered before the response returns.

- Rules-only answers took 0.2 to 0.6 s in the smoke test. An LLM call or TMS retries can
  stretch one to about 30 s: give the client a 60 s timeout.
- `pending_customer_messages` above 0 means the message is stored but not answered yet:
  another process held the conversation, or answering failed. Read the case again: the
  worker's `recover()` answers it.
- Messages share the chat's limit: `CHAT_MAX_MESSAGES_PER_MINUTE` (8) per conversation.
  Past it: `429` with `Retry-After` (seconds).
- After the desk takes a conversation over, the bot stays silent and honours only STOP.
- `404 case_not_found`: no case of the evaluator's has this id. `409 no_conversation`: the
  case was never contacted (opt-out list), so there is nothing to write to. `409
  ndr_not_available`: the feed has since brought in a case for this shipment, so the
  evaluator may no longer talk on it; nothing is stored.

The bot's clock is real: "tomorrow" means tomorrow in IST, and Sundays are refused.

### Read a case

The case view, also returned by the two POST routes:

| Field | Meaning |
|---|---|
| `case_id`, `ndr_id`, `awb` | Our id, and the TMS's |
| `case_status` | `pending`, `in_progress`, `handed_off` (waiting for the desk) or `closed` |
| `outcome` | Set when closed: `reattempt_booked`, `address_updated`, `prepaid_switched`, `rto_requested`, `opted_out`, `ended_politely`, `suppressed`, `closed_by_desk` |
| `customer_opted_out` | The customer's phone is on our opt-out list |
| `conversation_id`, `language`, `handler`, `stage` | `null` until the customer is contacted. `handler` is `bot` or `desk` |
| `pending_customer_messages` | Customer messages not handled yet |
| `llm_calls` | LLM calls this conversation used |
| `messages` | The newest 200 messages, oldest first: `id`, `sender` (`customer`, `bot`, `desk`), `body`, `sent_at` |
| `tms_writes` | Each write: `action_type`, `status` (`pending`, `succeeded`, `failed`), `attempts`, `last_error_code` (the TMS's code, or our `GUARD_…` refusal), `created_at`, `completed_at` |

It never shows the phone or its hash, the draft (it may hold an address being
confirmed), desk notes, the chat link or a TMS payload. To see what was written, read the
shipment from the TMS.

### Metrics

The same numbers as `GET /api/v1/ops/metrics` ([10-ops-dashboard.md](10-ops-dashboard.md)):
cases by status and outcome, rescued, LLM tokens and cost, median time to rescue. They
cover every case in the database, not only the evaluator's.

## A short session (synthetic)

```bash
KEY=…   # EVAL_API_KEY
API=http://localhost:8000/api/v1/eval
curl -s -X POST "$API/ndr-events" -H "Authorization: Bearer $KEY" \
     -H "Content-Type: application/json" -d @ndr.json           # → 201, case_id, the opener
curl -s -X POST "$API/cases/<case_id>/messages" -H "Authorization: Bearer $KEY" \
     -H "Content-Type: application/json" -d '{"text": "Please come on Monday evening"}'   # → read-back
curl -s -X POST "$API/cases/<case_id>/messages" -H "Authorization: Bearer $KEY" \
     -H "Content-Type: application/json" -d '{"text": "Yes"}'   # → the write and the outcome
curl -s "$API/metrics" -H "Authorization: Bearer $KEY"
```

## Security

- **What the key can do:** create cases for shipments that have no case from the feed,
  talk as their customer, cause TMS writes for them (if they are in the tenant), and read
  them. Nothing else: no other case, no feed NDR id, no real customer's opt-out, never in
  production. Treat it like `TMS_API_KEY`.
- **What it relies on:** a TMS tenant with test shipments only. RescueFlow refuses every
  shipment the feed has brought in, but cannot know about one it has not.
- **Logs:** the routes log nothing of their own. The services log counts and ids only,
  and the access log records method, path, status and duration. The smoke test's server
  log held no name, phone, address, typed text, AWB or key.
- **Errors:** the usual envelope; validation errors never echo the input.
- Threats and controls: [08-security.md](08-security.md).

## Tests

| What | Where |
|---|---|
| The switch, the key rules, refused in production, the key never in a repr or an error | `backend/tests/test_config.py` |
| Routes exist only when switched on; 401 without the key, with a wrong, truncated or non-bearer key, or with `SECRET_KEY`; every other route still needs a sign-in | `backend/tests/test_route_guards.py` |
| Submit, resubmit, opt-out list, refused NDRs, answers before the response, a booked re-attempt, STOP, 404/409/422/429, a failed answer left waiting, no desk notes, metrics, no customer text in the logs | `backend/tests/integration/test_evaluator_api.py` (real Postgres and Redis, fake TMS and LLM) |
| Only the evaluator's own cases: marked; its NDR ids never take or block the feed's; a feed AWB refused before storing and before every message; a "yes" answered after the feed brought the shipment in writes nothing; a feed case neither read nor written to; a real customer's opt-out neither shown nor used, and never set by an evaluator STOP | same file, plus `test_ndr_ingestion.py` and `test_pii.py` |
| The last check at the write: every action type refused with `GUARD_FEED_SHIPMENT`, its code replacing the shipment's own refusal, and an evaluator shipment no feed case has still written | `backend/tests/integration/test_tms_writes.py` |
| The whole path against the real TMS sandbox | Phase 10 smoke test, results in [PROGRESS.md](../PROGRESS.md) |

## Limits

- Not the challenge's contract (Q1). Our proposal until one is published.
- No list and no reset. A conversation cannot be restarted: use a new NDR id.
- Evaluator cases are marked in the database but not on the ops desk or in the metrics.
  Hence: give an evaluation its own database.

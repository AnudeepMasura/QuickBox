# 05. Data model (Phase 2)

PostgreSQL 16, SQLAlchemy 2 models in `backend/app/models/`, Alembic migrations in
`backend/migrations/` (`0001` Phase 2, `0002` Phase 6 conversation state, `0003` Phase 7
ops users and sessions, `0004` Phase 9 desk takeover and audit notes). This page
explains **why** the schema
looks the way it does; the models and the migration are the source of truth for details.

## Tables

```mermaid
erDiagram
    ndr_cases ||--o| conversations : "has at most one"
    conversations ||--o{ messages : contains
    ndr_cases ||--o{ tms_actions : "writes to TMS"
    ndr_cases |o--o{ suppressions : "triggered (optional)"
    ops_users ||--o{ ops_sessions : "signed in"
    ops_users |o--o{ conversations : "holds (desk)"
    ops_users |o--o{ messages : "wrote (desk, notes)"
    ndr_cases ||--o{ case_events : "timeline (Phase 17)"
    ops_users |o--o{ case_events : "acted (desk)"

    ndr_cases {
        uuid id PK
        string tms_ndr_id UK "one case per NDR"
        string awb
        string reason_code "5 codes, CHECK"
        int attempt_no
        timestamptz attempted_at
        string city
        string preferred_language "en|hi|ta|null"
        string customer_name "PII, never to the LLM; removed by retention"
        string customer_phone_hash "HMAC only"
        string status "pending|in_progress|handed_off|closed"
        string outcome "set iff closed"
        timestamptz closed_at "set iff closed"
    }
    conversations {
        uuid id PK
        uuid case_id FK,UK
        string language "en|hi|hinglish|ta"
        string handler "bot|desk"
        uuid desk_user_id FK "who holds it; only when handler = desk"
        timestamptz last_message_at "desk list order"
        timestamptz reminder_sent_at "exactly one reminder"
        string stage "open|collecting_*|confirming|submitting|done"
        jsonb draft "the change being collected; PII while it lasts"
        int unclear_count "2 in a row = desk"
        int pincode_checks "never reset; 3 used = desk"
        bigint last_handled_message_id "messages handled in order"
        int llm_calls "plus prompt/output/thinking tokens (Q4)"
    }
    messages {
        bigint id PK "identity = order"
        uuid conversation_id FK
        string sender "customer|bot|desk|system"
        text body "PII possible, never logged"
        uuid author_id FK "the ops user, for desk messages and desk notes"
    }
    tms_actions {
        uuid id PK
        uuid case_id FK
        string action_type "reattempt|address_update|payment_mode|rto|opt_out"
        string idempotency_key UK
        jsonb payload "request body"
        string status "pending|succeeded|failed"
        int attempts
    }
    suppressions {
        uuid id PK
        string phone_hash UK "HMAC only"
        uuid source_case_id FK
    }
    case_events {
        bigint id PK "identity = order"
        uuid case_id FK
        string kind "18 kinds, CHECK"
        jsonb detail "closed values only: never PII"
        uuid actor_id FK "the desk user, for desk actions"
        timestamptz occurred_at
    }
```

| Table | One row per | Written by (phase) |
|---|---|---|
| `ndr_cases` | NDR event from the TMS feed/webhook | ingestion (4), workflows (6), desk (9) |
| `conversations` | case (1:1) | workflows (6), desk takeover (9) |
| `messages` | chat message, immutable | chat (6, 8), desk (9) |
| `tms_actions` | intended TMS write (outbox) | workflows (6) via TMS client (3) |
| `suppressions` | customer who said STOP | STOP handling (6, 7) |
| `ops_users` | ops staff account (no customer data) | `python -m app.cli.create_ops_user` (7), `manage_ops_user` (9) |
| `ops_sessions` | signed-in browser: SHA-256 of the token, expiry | sign-in / sign-out (7) |
| `brand_policies` | brand with a saved policy (Phase 20; no customer data) | the ops head, `PUT /api/v1/ops/brand-policies` |
| `case_events` | thing that happened to a case (append-only timeline) | the change's own transaction: case creation and close (`CaseRepository`), outreach, conversation, TMS writes, no-reply, desk (17) |

## Rules the database enforces

Enforced as constraints, so **every** code path obeys them, including a worker bug,
a race between two workers, or a manual SQL fix. Each one has an integration test
that asserts the exact constraint name (`tests/integration/test_schema_constraints.py`).

| Rule | Constraint | Why (requirement) |
|---|---|---|
| One case per NDR, even when polling and the webhook both deliver it | `uq_ndr_cases_tms_ndr_id` + `INSERT … ON CONFLICT DO NOTHING` | R-03, K2 |
| **At most one pending-or-succeeded re-attempt per case** | partial unique index `uq_tms_actions_live_reattempt_per_case` | R-11: never double-book |
| A retried write reuses its row and Idempotency-Key | `uq_tms_actions_idempotency_key` | R-11, N-02 |
| A closed case always has an outcome and a close time; an open one has neither | `ck_ndr_cases_outcome_iff_closed`, `ck_ndr_cases_closed_at_iff_closed` | R-32 (rescue counts stay trustworthy) |
| A brand policy can only narrow the bot: no STOP or unknown action, at least one known language, a hand-off after 1 or 2 unclear messages, a known tone (Phase 20; tested in `tests/integration/test_brand_policies.py`) | `ck_brand_policies_allowed_actions_known`, `ck_brand_policies_languages_known`, `ck_brand_policies_speaks_a_language`, `ck_brand_policies_hand_off_within_global_limit`, `ck_brand_policies_tone` | R-20 (STOP always honoured), R-34 |
| No raw phone number can be stored where a hash belongs | `ck_ndr_cases_customer_phone_hash_is_hmac`, `ck_suppressions_phone_hash_is_hmac` (`^[0-9a-f]{64}$`) | R-24, BRIEF:17 |
| One suppression per customer | `uq_suppressions_phone_hash` | R-20 |
| One conversation per case | `uq_conversations_case_id` | R-30/31 |
| Only known enum values | `ck_<table>_<column>` on every enum column | data integrity |
| `attempt_no ≥ 1`, `cod_amount_inr ≥ 0`, `attempts ≥ 0`, non-empty message body | `ck_…` | data integrity |
| Conversation counters never negative (`unclear_count`, `llm_calls`, the three token counts, `pincode_checks`) | `ck_conversations_<column>_not_negative` (Phase 6; `pincode_checks` Phase 13) | Q4 cost figures stay trustworthy |
| Only a desk conversation has a desk user | `ck_conversations_desk_user_only_for_desk` (Phase 9) | R-31: "who holds it" can't outlive a hand-back |
| Every desk message names the person who sent it | `ck_messages_desk_message_has_author` (Phase 9) | audit trail of desk replies |
| Personal data is removed only from a closed case | `ck_ndr_cases_personal_data_removed_only_when_closed` (Phase 13) | retention never touches a case someone may still work on |
| A case from the TMS feed is never the evaluator's | `ndr_cases.is_evaluation` (default `false`, set only by the evaluator API; migration `0007`) and `ndr_cases.eval_tenant_id` → `eval_tenants` (migration `0008`): CHECK `eval_tenant_id IS NULL OR is_evaluation`. Evaluator cases have their own namespaces: `tms_ndr_id` is `eval:` + a random id (new for every case), and `customer_phone_hash` is taken in the tenant's own domain (`evaluation_phone_domain`), so they never share an NDR id or an opt-out entry with the feed or with another tenant (Phase 10, 15) | an evaluator never reaches a real customer, and one evaluator's STOP never silences another's ([13-evaluator-api.md](13-evaluator-api.md)) |
| One live conversation per evaluator shipment | partial unique index `uq_ndr_cases_open_evaluation_shipment` on (`eval_tenant_id`, `awb`) where the case is not closed (Phase 15) | two live conversations on one shipment could each confirm a re-attempt |
| An evaluator's TMS key is stored only sealed | `eval_tenants.key_ciphertext` (AES-256-GCM, key from `SECRET_KEY` via HKDF) and `key_fingerprint` (keyed HMAC, unique: one tenant per key) (Phase 15) | a database dump alone reveals no key |
| A timeline event belongs to a real case and names a real desk user; only known kinds | `fk_case_events_case_id_ndr_cases`, `fk_case_events_actor_id_ops_users`, `ck_case_events_kind` (Phase 17). Rows are only ever added; a case that is deleted (demo data, tests) loses its events first, explicitly, like its messages and actions | the history cannot point at nothing |
| Only staff messages carry an author (`desk`, `system`) | `ck_messages_author_only_for_staff` (Phase 9) | a customer or bot message is never attributed to a person |
| An outbox row only moves `pending → succeeded` or `pending → failed`, never back | `UPDATE … WHERE status = 'pending'` in `TmsActionRepository.finish()` (Phase 3) | a late or conflicting result cannot rewrite history |
| `attempts` is counted **before** each send | `TmsActionRepository.start_attempt()`, committed before the HTTP call (Phase 3) | after a crash, `attempts > 0` tells the retry the TMS may already have it |

Not enforceable in the schema (code must do it): "exactly one reminder" (R-04) is
`reminder_sent_at`, checked under a row lock by `NoReplyService` (once per conversation,
also for silence mid-conversation since Phase 6); "confirm before writing" (R-15) is the
policy in `app/workflows/policy.py` (Phase 6, see `docs/07-conversation-workflows.md`).

Conventions from Phase 4:

- `pending` = ingested, not contacted. Outreach opens the conversation with one bot
  message and moves the case to `in_progress` in the same transaction.
- `suppressed` = the customer is on the opt-out list at a moment we would message them
  (opener or reminder): the case is closed and nothing is sent.
- No-reply hand-off: `handler = desk`, case `handed_off`, plus a `system` message
  (internal note for the desk, not sent to the customer).

Conventions from Phase 9 (`docs/10-ops-dashboard.md`):

- Takeover: `handler = desk`, `desk_user_id` = the person, case `handed_off`, plus a
  `system` note with `author_id` ("Took over the conversation." / "Took over from …").
- Desk close: outcome `closed_by_desk` (not a rescue), plus a note with `author_id`.
- Abuse pick-up: a case the bot ended politely stays `closed`; picking it up sets
  `handler = desk` and `desk_user_id`, plus a note. A NULL `desk_user_id` on such a
  case is what keeps it on the desk queue (R-34).
- The audit trail is these authored `system` notes: who took over, from whom, who
  closed, who looked at an abuse case. The customer never sees them.
- `messages` inserts go through `ConversationRepository.add_message()`, which also
  moves `conversations.last_message_at`.

## PII policy

| Data | Stored? | How / why |
|---|---|---|
| Customer phone | **No**, only `HMAC-SHA256(PII_HASH_KEY, normalised number)` | Needed only to recognise the same customer across shipments (opt-out list). Keyed, because ten-digit numbers can be brute-forced from a plain hash. |
| Customer address | **No** (not on cases) | The TMS shipment is re-read right before an address write (also the pre-write guard). It can still appear in `messages.body` (the customer types it), in an address action's `payload`, and in `conversations.draft` while it is collected and read back. The bot clears the draft when its flow ends (written, hand-off, abuse, STOP); a no-reply hand-off mid-address leaves it, next to the same text in `messages.body`. Retention removes all three (below). |
| Customer name | Yes | Chat greeting and desk view. Never sent to the LLM (assumption A3). |
| Message text | Yes | The desk must see every conversation (R-30). Never logged; redacted before any LLM call (Phase 5). |
| Ops staff password | **No**, only an argon2id hash | `app/security/passwords.py`; a stolen table costs a guesser 64 MiB and several passes per try. |
| Ops session token | **No**, only its SHA-256 | The browser holds the token; a leaked `ops_sessions` table signs nobody in. |
| Case timeline (`case_events`) | Yes, **closed values only** | Kinds, actions, intents, part *names*, pincode check results, HTTP statuses, error codes of the shape `^[A-Z][A-Z0-9_]{0,63}$` (else `OTHER`), counts, outcomes (`CaseEventDetail`, `extra="forbid"`). Never words, names, phones, addresses, pincodes, TMS bodies or model reasoning, so retention has nothing to remove here (Phase 17). |

Code-level guards: the `NewCase` input model forbids unknown fields (a raw `customer_phone`
can't slip in), hides the name and hash from `repr`, never echoes a rejected value in
validation errors (`hide_input_in_errors`), and rejects values a Postgres column can't
hold (NUL characters, integers beyond 32 bits) before they become driver errors.

**Database errors in logs.** Postgres error DETAIL lines quote row values
("Failing row contains (…)", "Key (x)=(…) already exists"), and SQLAlchemy appends the
bound parameters. Two layers stop them reaching logs: the engine runs with
`hide_parameters=True`, and the log formatters (`app/core/logging.py`) replace the
message of every SQLAlchemy/asyncpg exception in a traceback chain with its class and
schema-level fields (`sqlstate`, `table_name`, `constraint_name`). Covered by
`tests/test_logging.py` and `tests/integration/test_log_redaction.py` (real Postgres).

**Retention (Phase 13).** The worker's hourly `retention` job (`app/services/retention.py`)
takes cases closed more than `PERSONAL_DATA_RETENTION_DAYS` (default 90) ago, 200 at a
time, one case per transaction (`FOR UPDATE SKIP LOCKED`, re-checked under the lock). It
replaces `customer_name` and `courier_remark` with `(removed)`, the body of every customer,
bot and desk message too, empties `conversations.draft` and the `payload` of every TMS
action, and sets `ndr_cases.personal_data_removed_at` (so a case is done once). A write left
`pending` (stuck or abandoned, handed to a person) is marked `failed` with
`RETENTION_NOT_SENT` first: nothing sends a write of a closed case again. A case whose
conversation is still at `submitting` (STOP closes the case at once and retries its TMS
write) is not due until that write settles. Kept: desk
notes (`system`, our own text: the audit trail), the case facts (AWB, status, outcome, times,
counters) the ops head's numbers need, and the opt-out list (phone HMACs: forgetting a STOP
would be a legal breach). The same job deletes expired desk sessions. The 90 days are our
default, not a stated requirement: the brand's policy decides.

**`PII_HASH_KEY` must never be rotated without re-hashing.** A new key makes every stored
hash unrecognisable, and opted-out customers would be messaged again.

## Design decisions

| Decision | Alternatives | Why |
|---|---|---|
| Enums as `VARCHAR(32)` + named CHECK | native PostgreSQL `ENUM` | A native ENUM can't drop or rename values; a CHECK is replaced in one migration. |
| UUID primary keys (`gen_random_uuid()` + Python default) | serial ids | Safe in URLs and logs; reveal nothing about volume. `messages` uses an identity column instead, because insertion order *is* conversation order. |
| Outbox row **before** each TMS write | call first, record after | A crash between "TMS booked it" and "we recorded it" would otherwise lead to a second booking. The retry finds the row and re-sends the same key. |
| Constraint naming convention (`ix_/uq_/ck_/fk_/pk_`) | database-generated names | Alembic can only alter a constraint it can name; tests assert on the names. |
| All timestamps `timestamptz` | `timestamp` | Re-attempt windows are IST while the TMS speaks UTC; naive times cause wrong-day bookings (K6). |
| Repositories never commit | commit inside repository methods | The caller decides the unit of work (e.g. close case + record action + suppress, all or nothing). |
| Chat links derived from the conversation id (HMAC), not stored | a token column per conversation | Nothing to store or leak, and the link can be shown again; expiry comes from `conversations.created_at` (`docs/09-customer-chat.md`). |
| Desk list paged by `(last_message_at, id)` keyset, cursor in base64url | `OFFSET` pages | New messages reorder the list all day; an offset would skip or repeat rows. The id breaks ties between equal times. Index `ix_conversations_last_message_at_id`. |
| Audit trail as authored `system` messages (Phase 9) | a separate case-event table | The desk reads them in the thread, in order, where they explain the conversation; one table, one insert path. An event table can come if reporting needs it. |
| Integration tests in a throwaway schema per run | separate test database | The `rescueflow` role can't create databases; a schema gives the same isolation and is dropped afterwards. |

## Deferred (added when the first consumer needs it)

- Per-call LLM usage records. Phase 6 keeps running totals per conversation (`llm_calls`
  and token counts), which is enough for cost per rescue (R-33/Q4).
- A separate case-event table: Phase 9 records desk actions as authored `system` notes
  (see conventions above).

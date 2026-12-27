# Architecture

RescueFlow AI rescues failed deliveries. After a failed attempt (an NDR) it contacts the
customer in a web chat, understands the reply in English, Hindi, Hinglish or Tamil, reads
the change back, and only after an explicit "yes" writes it to the TMS: a re-attempt, an
address change, a switch to prepaid, or a return. STOP is honoured everywhere. What the bot
cannot settle goes to an ops desk.

Details live in [`docs/`](docs/README.md); this page is the map.

## Diagram

```mermaid
flowchart LR
    subgraph Internet
        C[Customer browser<br/>chat link]
        D[Ops desk browser<br/>sign-in]
        E[Evaluator<br/>own TMS sandbox key]
    end

    subgraph Frontend["Next.js 16 (only public part)"]
        CH["/chat page +<br/>Route Handlers /api/chat/*"]
        DK["/desk, /metrics<br/>Server Components + Server Actions"]
    end

    subgraph Backend["FastAPI (private)"]
        API["API /api/v1 chat · ops<br/>/api/eval (off by default)"]
        CS[ConversationService<br/>rules → redact → LLM → policy]
        TW[TmsWriteService<br/>outbox · guards · idempotency key]
    end

    W["Worker<br/>ndr-feed · outreach · no-reply<br/>recovery · retention"]
    PG[(Postgres 16)]
    RD[(Redis 7<br/>TMS rate limit · chat rate limit)]
    TMS[[Dellivery TMS<br/>sandbox API]]
    LLM[[Gemini Flash<br/>optional]]

    C --> CH --> API
    D --> DK --> API
    E -- "evaluation deployment only" --> API
    API --> CS --> TW --> TMS
    CS -. "redacted text only" .-> LLM
    W --> TMS
    W --> CS
    API --> PG
    W --> PG
    API --> RD
    W --> RD
```

The browser never calls the API: the chat goes through the frontend's Route Handlers and
the desk through Server Components and Server Actions, with the session token in an
`httpOnly` cookie. The Content-Security-Policy (`connect-src 'self'`) enforces that. The
one exception is the evaluator API (`/api/eval/...`, the challenge's contract): on an
evaluation deployment it must be reachable from outside. Each evaluator talks with their
own TMS sandbox key, which every later TMS call of their conversation uses
([docs/13-evaluator-api.md](docs/13-evaluator-api.md)).

## How a case moves

1. **NDR in.** The worker polls the TMS feed (`GET /v1/ndrs`). Ingestion stores one case per
   NDR id. The phone is stored only as an HMAC; the address is not stored.
2. **Opener.** Outreach checks the opt-out list and sends the first message in the
   customer's language. One reminder if they don't answer, then the desk takes over.
3. **Understanding.** Each customer message goes through deterministic rules first
   (language, STOP, yes/no, day and slot, address signs, clear requests). Only text the
   rules can't settle goes to the LLM, and only after redaction. Anything that looks like an
   address never leaves (fail closed). The LLM picks from a fixed schema; it never decides a
   write.
4. **Policy.** A pure function (`app/workflows/policy.py`, no I/O, the clock passed in)
   decides the reply or the next step: ask, read back, write, hand off, close.
5. **Confirm, then write.** A change is read back. Only a "yes" to that read-back records
   the write (stage `submitting`), commits it, then sends it through `TmsWriteService`.
6. **Outcome.** The case closes with an outcome (`reattempt_booked`, `address_updated`,
   `prepaid_switched`, `rto_requested`, `opted_out`, ...) or waits for a person on the desk.

## Components

| Part | Where | Job |
|---|---|---|
| API | `backend/app/api/` | HTTP only: validation, auth, error envelope |
| Services | `backend/app/services/` | the logic: ingestion, outreach, conversation, desk, metrics, retention |
| Rules | `backend/app/nlu/` | deterministic understanding, linear-time regexes |
| Agent | `backend/app/agents/` | LangGraph: rules → redact → LLM, behind an `LlmClient` interface |
| Policy and replies | `backend/app/workflows/` | pure decisions; reply text in 4 languages |
| TMS client | `backend/app/integrations/tms/` | rate limiter shared in Redis, retries, error mapping |
| Worker | `backend/app/workers/` | periodic jobs, each under an advisory lock |
| Customer chat | `frontend/src/app/chat` | mobile web chat, polls for new messages |
| Ops desk | `frontend/src/app/(desk)` | queue with filters, take over, reply, close, each case's timeline, the ops head's numbers |
| Evaluator API | `backend/app/api/evaluator.py`, `services/evaluator.py`, `services/eval_tenants.py` | the challenge's contract; each evaluator's TMS key sealed and used for their cases only |
| Evaluation | `backend/evals/` | replays the 300 pilot conversations through the real pipeline |

## Data model

```mermaid
erDiagram
    ndr_cases ||--o| conversations : "has at most one"
    conversations ||--o{ messages : contains
    ndr_cases ||--o{ tms_actions : "writes to TMS"
    ndr_cases |o--o{ suppressions : "triggered"
    ops_users ||--o{ ops_sessions : "signed in"
    ops_users |o--o{ conversations : "holds (desk)"
    eval_tenants |o--o{ ndr_cases : "evaluator's cases"
    ndr_cases ||--o{ case_events : "timeline"
    ops_users |o--o{ brand_policies : "last changed"

    ndr_cases {
        uuid id PK
        string tms_ndr_id UK "one case per NDR"
        string awb
        string customer_phone_hash "HMAC only"
        string status "pending|in_progress|handed_off|closed"
        string outcome "set iff closed"
        bool is_evaluation "evaluator API only"
        uuid eval_tenant_id FK "evaluator tenant: its TMS key"
    }
    conversations {
        uuid id PK
        uuid case_id FK
        string handler "bot|desk"
        string stage "open|collecting|confirming|submitting|done"
        jsonb draft "the change being collected; the read-back a yes may confirm"
    }
    messages {
        bigint id PK "identity = order"
        string sender "customer|bot|desk|system"
        text body "never logged"
    }
    tms_actions {
        uuid id PK
        string action_type "reattempt|address_update|payment_mode|rto|opt_out"
        string idempotency_key UK
        string status "pending|succeeded|failed"
        int attempts "counted before each send"
    }
    suppressions {
        string phone_hash UK "the opt-out list"
    }
    ops_users {
        string username UK
        string role "desk|ops_head"
        string password_hash "argon2id"
    }
    ops_sessions {
        string token_hash UK "SHA-256 of the token"
        timestamptz expires_at
    }
    eval_tenants {
        uuid id PK
        string key_fingerprint UK "keyed HMAC of the TMS key"
        bytes key_ciphertext "AES-256-GCM, never the key itself"
    }
    case_events {
        bigint id PK "identity = order"
        string kind "ndr_received ... resolved"
        jsonb detail "closed values only, never PII"
    }
    brand_policies {
        string brand UK "matches ndr_cases.brand"
        string tone "friendly|formal"
        string_array allowed_actions "never opt_out"
        string_array languages "at least one"
        int hand_off_after_unclear "1 or 2"
    }
```

The rules that matter most are database constraints, not only Python: one case per NDR,
one live re-attempt per case, closed if and only if there is an outcome, one row per
idempotency key. Full schema and every constraint: [`docs/05-data-model.md`](docs/05-data-model.md).

## Trade-offs

| Decision | Instead of | Why |
|---|---|---|
| **Rules first, LLM second** | An LLM for every message | Works with no LLM key at all (284 of 300 pilot conversations pass every check on rules alone; 61 of 62 held-out). Cheaper, faster, testable. The LLM only fills gaps. |
| **Fail closed on addresses** | Redacting addresses and sending the rest | The pack's legal rule: no phone numbers or addresses in third-party AI logs. A missed redaction can't leak what is never sent. Cost: some messages go to the desk. |
| **Read back, then an explicit yes** | Acting on the first clear request | A wrong re-attempt or return costs a delivery. The "yes" counts only for the read-back it follows. |
| **Outbox + deterministic idempotency keys** | Calling the TMS directly | TMS keys are global per tenant and a reused key silently replays the old answer. The row is committed before the send; a retry resends the same key; a crash is recovered. |
| **Our own write guards** | Trusting the TMS | The sandbox double-books, reverses returns and messages opted-out customers. We read the shipment before every write. |
| **Postgres advisory locks**, own connection pool | Redis locks | One conversation answered at a time, one write flow per case, across processes; Postgres drops the lock if the holder dies. A separate pool avoids a deadlock under load (load-tested). |
| **Phone as HMAC only, no stored address** | Encrypted columns | Nothing to leak. Closed cases lose names and message text after a retention period. |
| **Web chat** | WhatsApp | No WhatsApp Business API in scope. The chat is built like one (mobile, signed links), so a channel can be swapped in behind the same services. |
| **Brand policies only narrow the bot** | Per-brand prompts or rules | A brand picks its tone, its actions, its languages and a sooner hand-off; anything held out goes to the desk. STOP, the read-back, the no-promise check and the PII rules are global, so no brand setting can weaken safety (DB CHECKs refuse a policy that tries). |
| **Polling the feed** | A webhook | The sandbox offers a feed. Ingestion is idempotent, so a webhook can be added later. |
| **One send path** for bot messages | Sends from each feature | Every bot message checks the opt-out list and a "no promises" rule in one place, and a test fails on any other path. |
| **Evaluator calls use the evaluator's own TMS key, stored sealed** | One shared key, or the key sent with every message | The contract sends the key only on start; every later read and write must use the same tenant. Sealed with AES-256-GCM, never the feed's key (fail closed). Off by default, refused in production. |

What we would do next: run the LLM path live with a real key and tune it on held-out
data; native-speaker review of the Hindi and Tamil replies; WhatsApp as a channel; per-team
scoping and MFA on the desk.

## Read more

| Topic | Doc |
|---|---|
| Requirements and sources | [`docs/01-requirements.md`](docs/01-requirements.md) |
| TMS facts (documented and observed) | [`docs/03-tms-api.md`](docs/03-tms-api.md) |
| AI agent | [`docs/06-ai-agent.md`](docs/06-ai-agent.md) |
| Conversation rules | [`docs/07-conversation-workflows.md`](docs/07-conversation-workflows.md) |
| Security and threat model | [`docs/08-security.md`](docs/08-security.md) |
| Deployment runbook | [`docs/12-deployment.md`](docs/12-deployment.md) |

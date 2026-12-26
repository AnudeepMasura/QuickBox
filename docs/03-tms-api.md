# 03. TMS sandbox API

Base URL: `TMS_BASE_URL` = `https://d2fx6o52qv8n2b.cloudfront.net` (CloudFront).

**Rule: never invent endpoints or fields.** Everything below is marked as one of:

- **DOC**: stated in the official docs (verbatim copy at the bottom)
- **OBS**: observed in a real response on 2026-12-23 (reads in Phase 1; writes, errors and
  the rate limit in Phase 3, on a separate throwaway *probe* tenant so the development
  tenant's data stays untouched)
- **UNVERIFIED**: neither. Code must not rely on it

Observations were made with masked output only: names, phones, addresses, pincodes and
IDs never left the scratchpad. Values below are shapes, codes and counts.

## Authentication (DOC + OBS)

- Header: `Authorization: Bearer <key>`.
- Get a key: `POST /v1/sandbox/tenants {"name": "..."}` → **201**
  `{"tenant_id": str, "api_key": str, "ndr_events": 2000}` (OBS). No auth needed. Each key gets
  its own copy of the 2,000 seed NDRs with its own AWB/NDR-id prefix and fresh attempt times.
- No/invalid key → **401** `UNAUTHORIZED` (OBS).
- The development key is stored only in the git-ignored `.env` as `TMS_API_KEY`.

## Limits and reliability (OBS unless marked)

| Topic | Fact |
|---|---|
| Rate limit | **30 requests per window per key** (DOC: "30 requests per minute"). A burst after a 61 s pause got exactly 30 responses, then 429. **5xx responses count toward the 30.** |
| 429 response | `429` body `{"error": {"code": "RATE_LIMITED", "message": "Too many requests"}}`, header **`Retry-After: 50`** (integer seconds). An immediate retry got another 429. After waiting `Retry-After` + 1 s the next call succeeded. |
| Window type | One sample: `Retry-After` was 50 s, 1 s into a burst, which fits a **fixed window aligned to the clock minute** better than a 60 s sliding one. UNVERIFIED (one sample), so our limiter uses a sliding window, which is never looser than either. |
| Rate-limit headers on success | none (no `X-RateLimit-*`) |
| Random 5xx | `500 {"error": {"code": "INTERNAL", "message": "Upstream timeout"}}`, returned **fast** (not a real timeout). 4 of ~95 calls (≈4 %): 1 on `GET /v1/ndr?awb=`, 3 in a 33-call burst on `GET /v1/pincodes/…`. The same `?awb=` call then succeeded. DOC: "The service is flaky; retry 5xx." |
| Latency | 0.02–0.12 s per call |
| Response headers | `content-type: application/json` always; `idempotent-replay: true` on replays; `retry-after` on 429. Nothing else of interest (CloudFront headers only). |

## Error envelope (OBS)

```json
{"error": {"code": "UPPER_SNAKE_CODE", "message": "human text"}}
```

| HTTP | `code` | When (OBS) |
|---|---|---|
| 401 | `UNAUTHORIZED` | missing/invalid key |
| 404 | `NOT_FOUND` | unknown AWB, on reads and writes ("No such shipment") |
| 409 | `OPTED_OUT` | re-attempt on an opted-out shipment ("Customer opted out of messages") |
| 422 | `BAD_DATE` | re-attempt date outside today…+3 (IST), wrong format (`dd-mm-yyyy`), or missing. Message names the window: "date must be between 2026-12-23 and 2026-12-26" |
| 422 | `BAD_SLOT` | slot not `morning`/`afternoon`/`evening`, or missing |
| 422 | `NOT_SERVICEABLE` | address write with an unserviced pincode ("We do not deliver to this pincode") |
| 422 | `BAD_PINCODE` | address pincode not 6 digits, or missing |
| 422 | `BAD_ADDRESS` | address without `line1` ("line1 is required") |
| 422 | `BAD_MODE` | payment mode other than `prepaid` ("Only prepaid is supported") |
| 429 | `RATE_LIMITED` | over 30 requests per window |
| 500 | `INTERNAL` | random flakiness ("Upstream timeout") |

The Sunday rule could not be observed this week: today (Wednesday) + 3 days ends on Saturday,
so no Sunday falls inside the window. "Not Sunday" is DOC; we enforce it locally.

## Idempotency (OBS): read this before writing any write code

| Test | Result |
|---|---|
| Same key, same body | `200`, header `idempotent-replay: true`, **identical** body. No second timeline event. |
| Same key, **different body** (other slot) | `200`, `idempotent-replay: true`, the **first** response. The new body is silently ignored: the TMS does **not** compare bodies. |
| Same key on a **different AWB** | `200`, `idempotent-replay: true`, the response **for the first AWB**. The second shipment was **not** changed. Keys are **global per tenant**, not per shipment or endpoint. |
| No `Idempotency-Key` header | accepted (`200`): the key is optional, so the TMS dedupes only when we send one |
| New key, second re-attempt on an already-scheduled shipment | `200`: the TMS **double-books** (overwrites `next_attempt`, adds a second `REATTEMPT_SCHEDULED` event) |
| Second prepaid / opt-out / RTO with a new key | `200` each time, same state; each adds another timeline event |

Consequences, all enforced in our code:

1. A key must be **unique across every shipment, action and decision**, so we derive it from
   the NDR id, the action and an **intent id** supplied by the caller (one per decision to
   write, e.g. the customer's confirming message; `app/integrations/tms/idempotency.py`).
   A retry of that intent re-sends the same key; a new decision gets a new key even if its
   content repeats an earlier one. A new intent **supersedes** any older pending one of the
   same action type (row failed with `SUPERSEDED`), so a delayed retry of address A can
   never overwrite a newer address B. A superseded row may still have reached the TMS;
   the shipment re-read before the new write is what stops a double booking.
2. Because a reused key "succeeds" without writing, the client **rejects a write response
   whose `awb` is not the AWB we wrote to** (`TmsProtocolError`).
3. The TMS will not stop a double booking, so we do: a DB constraint (one live re-attempt
   per case) plus a shipment re-read before the first send (see *Write guards*).
4. UNVERIFIED: how long the TMS remembers a key, and whether a write that returned 500 was
   applied (and is then replayed) or not. Our retries always reuse the same key, which is
   correct either way.

## Endpoints

### `GET /v1/ndr`: NDR feed

Query (DOC): `status=open|closed`, `page`, `per_page` (50), `awb=` for one NDR.

```text
{
  data: [ NDR ],          // shape below
  page: int,
  per_page: int,
  total: int,
  next_page: int | null   // null on the last page
}
```

NDR (OBS):

```text
{
  ndr_id: str, awb: str, brand: str,
  reason_code: CUSTOMER_NOT_REACHABLE | ADDRESS_ISSUE | FUTURE_DELIVERY_REQUESTED
             | CUSTOMER_REFUSED | COD_NOT_READY,
  courier_remark: str, attempt_no: int, attempted_at: ISO-8601 UTC ("...T19:31:55.574Z"),
  payment_mode: "COD", cod_amount: int,
  customer: { name: str, phone: "10 digits", preferred_language: "en"|"hi"|"ta"|"hinglish"|null },
  address:  { line1: str, city: str, pincode: str },
  items:    [ { sku: str, name: str, qty: int } ]
}
```

| Behaviour | Fact (OBS) |
|---|---|
| `?awb=X` | same envelope, one item, `per_page: 1`; works for **open and closed** NDRs |
| `?awb=` unknown | **200**, `data: []` (not 404; 2026-12-26) |
| `?awb=` of **another tenant's** AWB | **200**, `data: []`: each key sees only its own tenant (2026-12-26, two fresh tenants) |
| Tenants | `POST /v1/sandbox/tenants` gives every key its own copy of the seed NDRs, with AWBs of its own (2026-12-26: two fresh tenants' first open AWBs differed) |
| Order | **seed order**, not sorted by `attempted_at`. Closed NDRs drop out; the rest keep their relative order. |
| New NDRs (`POST /v1/sandbox/ndr`) | **appended at the tail** (last positions of the last page); `attempted_at` is the creation time |
| Page past the end | **200**, `data: []`, `next_page: null`, `total` still the current total (page 41 and 9999 of 40, 2026-12-23) |
| Which writes **close** an NDR | **re-attempt** and **RTO** move it from `open` to `closed` (total 2000 + 2 created − 5 closed = 1997 open). **Address, prepaid and opt-out leave it open.** |
| Closed list order | seed order as well |
| IDs | seed AWB `AAA9A99999999`-like, sandbox AWB/NDR id 12 random letters+digits: only "alphanumeric" is safe to assume |
| Same phone on several NDRs | yes: 102 NDRs on the fetched pages had 95 distinct phones; sandbox NDRs reuse seed NDR #0's phone |

There is **no `since`/`updated_after` filter** (DOC lists none), so a full scan of ~2,000 open
NDRs costs **40 requests**. New NDRs arrive at the tail, so polling the last page(s) is the
cheap way to find them (Phase 4).

### `GET /v1/shipments/{awb}`: shipment (OBS)

```text
{
  awb: str, brand: str,
  status: "NDR" | "REATTEMPT_SCHEDULED" | "RTO_CONFIRMED",   // values seen so far
  payment_mode: "COD" | "PREPAID_PENDING",
  cod_amount: int,
  address: { line1, landmark?, city, pincode },   // landmark appears once an address write sets it
  next_attempt: null | { date: "YYYY-MM-DD", slot: "morning"|"afternoon"|"evening" },
  opted_out: bool,
  payment_link?: str,     // present only after a prepaid switch
  timeline: [ { at: ISO-8601 UTC, event: str, detail: str } ]
}
```

Timeline events seen: `DELIVERY_FAILED` (detail = reason code), `REATTEMPT_SCHEDULED`
(detail = `"2026-12-24 morning: <note>"`), `ADDRESS_UPDATED` (detail = **new line1 and pincode**:
customer data, never log it), `PAYMENT_LINK_SENT` (detail = the link), `RTO_CONFIRMED`
(detail = the RTO reason or `""`), `CUSTOMER_OPTED_OUT` (detail `""`).

Unknown AWB → 404 `NOT_FOUND`.

### `GET /v1/pincodes/{pincode}`: serviceability (OBS)

```json
{"pincode": "400021", "valid": true, "serviceable": true}
```

| Input | Result |
|---|---|
| 6-digit served pincode | `valid: true, serviceable: true` |
| 5-digit pincode (e.g. `40002`) | `valid: false, serviceable: false` (HTTP **200**, not 4xx) |
| 6-digit unserved (`999999`, and also `400001`) | `valid: true, serviceable: false` |

### Writes (OBS)

Every write answers **200** with the same **shipment-state** body:

```text
{
  awb: str,
  status: "NDR" | "REATTEMPT_SCHEDULED" | "RTO_CONFIRMED",
  next_attempt: null | { date, slot },
  address: { line1, landmark?, city, pincode },
  payment_mode: "COD" | "PREPAID_PENDING",
  payment_link: str | null,
  opted_out: bool
}
```

| Endpoint | Body | Observed behaviour |
|---|---|---|
| `POST /v1/shipments/{awb}/reattempt` | `{"date": "YYYY-MM-DD", "slot", "note"?}` | `status: REATTEMPT_SCHEDULED`, `next_attempt` set, **NDR closed**. `note` optional; it is copied into the timeline. Today is allowed. Window errors: `BAD_DATE`/`BAD_SLOT`. Opted out → 409 `OPTED_OUT`. **Accepted after RTO** (status flips back to `REATTEMPT_SCHEDULED`) and **accepted when already scheduled** (double booking). |
| `POST /v1/shipments/{awb}/address` | `{"line1", "landmark"?, "city"?, "pincode"}` | `status` stays `NDR`, `next_attempt` stays null: it does **not** book a re-attempt. Pincode is checked first (`BAD_PINCODE`, then `NOT_SERVICEABLE`), then `line1` (`BAD_ADDRESS`). Omitting `city` keeps the old city; omitting `landmark` sets it to null. |
| `POST /v1/shipments/{awb}/payment-mode` | `{"mode": "prepaid"}` | `payment_mode: PREPAID_PENDING`, `payment_link` = `https://pay.dellivery.example/<AWB>` (the TMS "sends" it: timeline `PAYMENT_LINK_SENT`). NDR stays open. Any other mode → `BAD_MODE`. |
| `POST /v1/shipments/{awb}/rto` | `{"reason"?}` | `status: RTO_CONFIRMED`, **NDR closed**. `reason` optional, free text, copied to the timeline. |
| `POST /v1/shipments/{awb}/opt-out` | `{}` | `opted_out: true`, status unchanged, NDR stays open. **Per AWB only**: other shipments with the same phone stay `opted_out: false`, so our own per-customer suppression list is required. |
| `POST /v1/sandbox/ndr` | `{"reason_code", "language", "customer_name"}` | **201**, returns a full NDR. `reason_code`, `language` (incl. `hinglish`) and `customer_name` are honoured; everything else (brand, phone, address, items, remark, `attempt_no: 2`) is **copied from seed NDR #0**, so the remark may not match the reason. Appears at the tail of the open feed. |
| `POST /v1/webhooks` | `{"url"}` | Not called: needs a public URL; the brief says it drops events. UNVERIFIED. |

## Write guards (our rules, from the observations)

Only one write flow per case runs at a time (Postgres advisory lock, across all processes).
Before every write **except opt-out** we re-read the shipment and refuse when:

| Shipment state | Refuses | Why |
|---|---|---|
| `opted_out: true` | re-attempt, address, prepaid, RTO | never act for a customer who said STOP; a prepaid switch would make the TMS **message** them a payment link |
| `status: RTO_CONFIRMED` | re-attempt, address, prepaid, RTO | the TMS would silently reverse the return |
| `next_attempt` set / `REATTEMPT_SCHEDULED` | re-attempt, RTO | the TMS would double-book; a booked attempt and a return conflict |
| `payment_mode` not `COD` (`PREPAID_PENDING`, or a mode never seen) | prepaid | only a COD order has anything to switch; a second switch would make the TMS send the customer another payment link (Phase 7) |

Opt-out is never refused (it is the safety action). An **evaluator case** reads and
writes with its tenant's own key, never ours (Phase 15; Phase 10's `GUARD_FEED_SHIPMENT`
went with the threat it answered: see [13-evaluator-api.md](13-evaluator-api.md)). An action type without a rule cannot be
written at all (fail closed). On a **resend** (an earlier attempt of the same row may have
reached the TMS), a shipment that shows exactly our effect (our date + slot, our RTO, or
our prepaid switch: `PREPAID_PENDING`) is a harmless replay and proceeds. A 401/403 leaves the row pending: it is a key problem, not
an answer about the request.

Local validation always runs before the TMS: IST date window (today … +3, never Sunday),
slot enum, 6-digit ASCII pincode, then the TMS pincode check before any address write.

## How our code uses this (Phases 3–4)

| Observation | Code |
|---|---|
| 30 requests/window per key, 5xx count, 429 + `Retry-After` | `integrations/tms/rate_limiter.py`: one sliding-window budget in Redis shared by every process; background polling (LOW) may use only part of it; a 429 pauses every caller for `Retry-After` (capped at 120 s) |
| Random fast 500s | `integrations/tms/client.py`: retries 5xx, timeouts and network errors with exponential backoff + full jitter (`TMS_MAX_ATTEMPTS`), each attempt spending a slot; any other 4xx → `TmsRejectedError` with the error `code` only |
| Keys global per tenant; reused key replays silently | `integrations/tms/idempotency.py`: key = hash of (NDR id, action, intent id); a new intent supersedes older pending ones of its type; the client rejects a write answer for another AWB (`TmsProtocolError`) |
| TMS double-books, undoes RTO, messages opted-out customers | `services/tms_writes.py`: per-case advisory lock, outbox row first, IST date check, shipment re-read before every write except opt-out, same key on every retry |
| Response shapes | `integrations/tms/schemas.py`: only DOC/OBS fields; unknown response fields ignored, unknown request fields refused; PII hidden from reprs and validation errors |
| URLs carry AWBs/pincodes | `httpx2`/`httpcore2` request logs silenced; their exception text redacted in tracebacks; retry warnings log the path template only |
| Feed: seed order, closures shift left, new NDRs at the tail, no `since` filter | `services/ndr_feed.py`: full scan **tail → head** at start and every 30 min (closures only move NDRs onto pages not read yet); last two pages every 60 s in between; an empty page past the end → re-read the real tail; out of budget → pause, resume next tick |
| One malformed NDR in a page | `NdrPage` drops and counts it (`skipped`), so the other items still reach ingestion |
| Live check | `tests/integration/test_tms_live.py` (opt-in `--run-tms-live`): real list/read/pincode/write/replay/wrong-AWB/`BAD_DATE` on a throwaway tenant |

## Verbatim docs (`GET /`, text/plain, 1,034 bytes, fetched 2026-12-23)

```text
Dellivery TMS API (sandbox)
Auth: Authorization: Bearer <key>. Get a key: POST /v1/sandbox/tenants {"name"}.
Limits: 30 requests per minute per key (429 + Retry-After). The service is flaky; retry 5xx.
GET  /v1/ndr?status=open|closed&page=1&per_page=50     NDR events, paginated (next_page null at the end); ?awb= for one
GET  /v1/shipments/{awb}                                shipment, status and timeline
POST /v1/shipments/{awb}/reattempt  {"date":"YYYY-MM-DD","slot":"morning|afternoon|evening","note"}
POST /v1/shipments/{awb}/address    {"line1","landmark","city","pincode"}
POST /v1/shipments/{awb}/payment-mode {"mode":"prepaid"}
POST /v1/shipments/{awb}/rto        {"reason"}
POST /v1/shipments/{awb}/opt-out    {}
GET  /v1/pincodes/{pincode}         serviceability
POST /v1/webhooks {"url"}           receive ndr.created events
POST /v1/sandbox/ndr {"reason_code","language","customer_name"}  create a fresh NDR for testing
Writes accept an Idempotency-Key header. Re-attempt dates: today to 3 days ahead (IST), not Sunday.
```

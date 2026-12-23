# 03. TMS sandbox API (Phase 1 discovery)

Base URL: `TMS_BASE_URL` = `https://d2fx6o52qv8n2b.cloudfront.net` (CloudFront).

**Rule: never invent endpoints or fields.** Everything below is marked as one of:

- **DOC**: stated in the official docs (verbatim copy at the bottom)
- **OBS**: observed in a real response on 2026-12-23
- **UNVERIFIED**: neither. Must be observed before code relies on it

## Authentication (DOC + OBS)

- Header: `Authorization: Bearer <key>`.
- Get a key: `POST /v1/sandbox/tenants {"name": "..."}` → **201**
  `{"tenant_id": str, "api_key": str, "ndr_events": 2000}` (OBS). Each key gets its own copy of
  the 2,000 seed NDRs with its own AWB/NDR-id prefix and fresh attempt times (README, OBS).
- No/invalid key → **401** `{"error": {"code": "UNAUTHORIZED", "message": "Missing or invalid API key"}}` (OBS).
- A development key was created on 2026-12-23 and stored only in the git-ignored `.env` as `TMS_API_KEY`.

## Limits and reliability

| Topic | Fact | Basis |
|---|---|---|
| Rate limit | 30 requests/min **per key** → 429 + `Retry-After` | DOC, CALL |
| Rate-limit headers on success | none seen (no `X-RateLimit-*`) | OBS |
| Failures | "The service is flaky; retry 5xx" | DOC. No 5xx in the 11 calls made today (OBS), too few to judge |
| Latency | 0.06–0.12 s per API call today (docs page 1.3 s including connection setup) | OBS (the brief warns it can be slow) |
| Idempotency | "Writes accept an Idempotency-Key header"; dedupe only if sent | DOC, CALL:9 |
| Re-attempt window | "today to 3 days ahead (IST), not Sunday" | DOC, BRIEF |

## Error envelope (OBS)

```json
{"error": {"code": "UNAUTHORIZED" | "NOT_FOUND" | "...", "message": "human text"}}
```

Seen: `UNAUTHORIZED` (401), `NOT_FOUND` (404, "No such shipment"). 429 and 5xx bodies, and
validation errors on writes, are **UNVERIFIED**.

## Endpoints

### `GET /v1/ndr`: NDR feed

Query (DOC): `status=open|closed`, `page`, `per_page` (50), `awb=` for one NDR.

Response (OBS):

```text
{
  data: [ NDR ],          // NDR = same shape as ndr_events.jsonl, see 02-pilot-data.md
  page: int,
  per_page: int,
  total: int,             // 2000 open on a new key; 0 closed
  next_page: int | null   // null on the last page
}
```

- `?awb=X` returns the same envelope with one item (`per_page: 1`) (OBS).
- Order: same as the seed file (OBS on page 1). Where **new** NDRs appear (last page?) is **UNVERIFIED**.
- When an NDR moves from `open` to `closed` (after which write?) is **UNVERIFIED**.
- There is **no `since`/`updated_after` filter** (DOC lists none), so a full scan of 2,000 open
  NDRs costs **40 requests ≈ 80 s of the 30/min budget**.

### `GET /v1/shipments/{awb}`: shipment (OBS)

```text
{
  awb: str, brand: str,
  status: "NDR" | ...,          // other values UNVERIFIED
  payment_mode: "COD" | ...,
  cod_amount: int,
  address: { line1, city, pincode },   // no landmark until one is written (UNVERIFIED)
  next_attempt: null | ...,     // shape after a re-attempt is booked: UNVERIFIED
  opted_out: bool,
  timeline: [ { at: ISO-8601 UTC, event: "DELIVERY_FAILED" | ..., detail: reason_code } ]
}
```

Unknown AWB → 404 `NOT_FOUND` (OBS). Useful as a **pre-write check**: `next_attempt` and
`opted_out` can guard against double-booking and messaging opted-out customers.

### `GET /v1/pincodes/{pincode}`: serviceability (OBS)

```json
{"pincode": "400021", "valid": true, "serviceable": true}
```

| Input | Result |
|---|---|
| 6-digit served pincode | `valid: true, serviceable: true` |
| 5-digit pincode (e.g. `40002`) | `valid: false, serviceable: false` (HTTP **200**, not 4xx) |
| 6-digit unserved (`999999`) | `valid: true, serviceable: false` |

### Writes (DOC only; every response shape is UNVERIFIED)

All accept `Idempotency-Key`. Not called in Phase 1, to avoid mutating state.

| Endpoint | Body (DOC) | Open questions |
|---|---|---|
| `POST /v1/shipments/{awb}/reattempt` | `{"date": "YYYY-MM-DD", "slot": "morning\|afternoon\|evening", "note"}` | Response shape; error for Sunday/out-of-window; is `note` required? Does it close the NDR? |
| `POST /v1/shipments/{awb}/address` | `{"line1", "landmark", "city", "pincode"}` | Response; error for an unserviced pincode; does it also book a re-attempt? |
| `POST /v1/shipments/{awb}/payment-mode` | `{"mode": "prepaid"}` | Does the response contain the payment link, or does the TMS send it to the customer itself? |
| `POST /v1/shipments/{awb}/rto` | `{"reason"}` | Allowed `reason` values |
| `POST /v1/shipments/{awb}/opt-out` | `{}` | Opt-out is **per AWB**; does it cover the customer's other shipments? |
| `POST /v1/webhooks` | `{"url"}` | `ndr.created` payload; needs a public URL; drops events (CALL:5) |
| `POST /v1/sandbox/ndr` | `{"reason_code", "language", "customer_name"}` | Response; where the new NDR appears in the feed |

All UNVERIFIED items are to be observed in **Phase 3** against our own sandbox tenant,
and recorded here before any client code depends on them.

## Design consequences

1. **One rate limiter per key** (token bucket, 30/min) shared by the poller, the
   readers and the writers, with headroom kept for writes and pincode checks.
2. **Poll smartly**: a full scan costs 40 requests, so poll new NDRs (probably the tail
   pages, to be verified) frequently and full scans rarely.
3. **Every write gets a deterministic Idempotency-Key** (e.g. derived from NDR id + action +
   parameters), persisted *before* the call, so any retry, crash or restart re-sends the
   same key, which is how double-booking is prevented.
4. **Pre-write guards**: re-read the shipment (`next_attempt`, `opted_out`) before writing;
   keep our own opt-out list keyed by customer, not just AWB.
5. **Validate locally first** (IST date window, no Sunday, slot enum, 6-digit pincode),
   then the TMS pincode check, then write. Never use the TMS as the validator.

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

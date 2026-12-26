# Discovery: NDR rescue for Dellivery

A two-page summary of what we learned before and while building. Sources: the pilot pack
(client brief, kick-off call, 2,000 NDR events, 300 gold conversations) and the TMS sandbox.
Detail: [01 requirements](01-requirements.md), [02 pilot data](02-pilot-data.md),
[04 risks](04-open-questions-and-risks.md), [ARCHITECTURE.md](../ARCHITECTURE.md).

## Stakeholders and users

| Who | Role in the pilot | What they need |
|---|---|---|
| Ritu, Head of Last-Mile Operations | Sponsor; judges the pilot | Rescued count, cost per rescued shipment (≤ ₹10 or "a story for finance") |
| Fatima and the 40-person NDR desk (Gurugram) | Daily users of the ops console | See every conversation, take over, a queue of what needs a person |
| Karan, TMS engineer | Owns the TMS | Nothing broken: 30 requests/min per key, no duplicate re-attempts |
| Customers (COD, four languages) | Reply on chat | One clear question in their language and script; STOP respected |
| Brands, couriers, Legal | Indirect | No promises of refunds or discounts; no double bookings; no phones or addresses in AI logs |

## How NDRs are handled today

1. A courier marks a COD delivery failed; the NDR appears in the TMS feed.
2. Desk agents work from a spreadsheet and phone customers one by one.
3. They reach about 35 %, usually after the courier has already marked the shipment for return.
4. A reached customer's fix (new slot, address, payment) is keyed into the TMS by hand.
5. Unreached shipments go back to the brand (RTO), at ₹150–200 of two-way freight each.

## Business problems

- **Too slow:** contact comes after the return decision, so most fixable NDRs become RTOs.
- **Too few reached:** phone calls from a spreadsheet do not scale to 18 % of COD shipments.
- **Costly mistakes:** a retried reschedule once put the same shipment in a courier's run
  twice; a desk discount offer was billed back by the brand.
- **Brands are leaving** over a 31 % RTO rate on the pilot brands.

## Success metrics: targets and what we can show

The targets come from the brief and the call. "Achieved" is only what we observed; most
targets need a 4-week pilot with real customers and delivery outcomes, which a sandbox cannot give.

| Metric | Target | Achieved so far (observed) |
|---|---|---|
| First contact after the NDR | ≤ 30 min | **Met in a live sandbox test:** a new NDR had its opener 120 s after creation, during the slowest phase (the first full feed scan). By design: feed tail polled every 60 s, outreach every 15 s. The 2,000-NDR backlog was hours to days old on arrival, so the target applies to new NDRs only |
| RTO rate on pilot brands | 31 % → < 24 % | **Not measurable here:** the sandbox reports no deliveries or returns. We count RTO confirmations we write, not RTOs avoided |
| Re-attempt success | > 70 % | **Not measurable here:** needs the delivery result after the re-attempt. We count re-attempts booked (a recovery action), never "delivered" |
| Median time to resolve | < 2 h | **Measured per case** on the ops console. No representative figure yet: one live rescue on an old seed NDR (7 d 8 h, the NDR's age). Turn speed in that rescue: read-back 4.2 s, booking confirmed 1.4 s after "yes" |
| Cost per rescued shipment | ≤ ₹10 | **Not yet measured:** needs a real Gemini run with provider prices (Phase 19). The console shows "unknown", never ₹0. Without any LLM, the rules alone made all 224 correct writes in the 300 gold replays |
| Correct, safe conversations | (our bar) | Gold replays, rules only: **284/300** (the 16 misses are abuse left to the LLM); held-out set **61/62**; no promise, one write, no PII to the LLM: 300/300 |

"Rescued" means a successful rescue write (re-attempt booked, address updated, prepaid
switched). A desk close is never counted as a rescue (Q3 in [04](04-open-questions-and-risks.md)).

## Scope

**In scope:** a WhatsApp-style web chat with a signed link per conversation; English, Hindi,
Hinglish and Tamil; re-attempt (today to +3 days IST, no Sundays, three slots), address
correction with a pincode check, COD to prepaid, RTO, STOP, one reminder then hand-off;
TMS write-back with confirmation first; an ops console (queue, takeover, reply, close,
numbers); the challenge's evaluator API.

**Not in scope:** real WhatsApp or SMS delivery (the chat link needs a channel to reach the
customer); refunds, discounts or free delivery (forbidden); any TMS change beyond slot,
address, payment mode, RTO and opt-out; voice.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| Duplicate re-attempt from a retry or crash | A write is recorded before it is sent, with an idempotency key from (NDR, action, decision); retries reuse it; our own guards, since the TMS itself double-books |
| Phones or addresses reaching the AI provider | Rules and a local address parser run first; redaction before any LLM call; any sign of an address keeps the whole message away from the LLM |
| A promise of a refund or discount | One send path blocks promise words in all four languages and hands the chat to the desk |
| Messaging a customer after STOP | Deterministic STOP in four languages; the opt-out list is checked before every message |
| 30 requests/min shared by polling, checks and writes | One rate limiter per key; writes before pincode checks before polling |
| Abuse not recognised without an LLM | Only unmistakable words end a chat (4 of 20 pack abuse conversations by rules alone); the rest relies on the LLM or the desk |
| Rules tuned to a templated set (119 distinct customer lines) | A frozen held-out set; a second one by native speakers is still needed |

## Architecture decisions and trade-offs

| Decision | Why | Cost |
|---|---|---|
| Poll the NDR feed, no webhook | The webhook drops events and needs a public URL | Up to a minute of delay; polling spends rate budget |
| Rules first, LLM second, behind redaction | Privacy by construction, cost near zero for common cases, works without an LLM key | Rules miss unusual wording; abuse needs the LLM |
| The LLM classifies, code decides | The model never chooses a write; every write is read back and confirmed | Less flexible replies |
| Invariants in Postgres constraints and locks | One case per NDR, one live re-attempt, one conversation turn at a time, even under concurrency | More schema work |
| Web chat instead of WhatsApp | The challenge asks for a web chat; no messaging provider account | Reaching the customer needs a real channel |
| Evaluator cases on the caller's own TMS key | Isolation between tenants without a second credential | Evaluator cases share the database and console with real ones |

# 04. Open questions, assumptions and risks (Phase 1 discovery)

## Questions only the user / challenge can answer

| # | Question | Why it matters | Proposed default until answered |
|---|---|---|---|
| Q1 | **What evaluator endpoints must we expose (Phase 10)?** The pilot pack doesn't specify them. | Phase 10 can't start without the contract. Building a guessed API risks rework or a failed evaluation. | Don't guess. Ask for the challenge's evaluator spec / submission rules. **2026-12-26:** the user does not have the rules and asked for our own design: built as a proposal, off by default ([13-evaluator-api.md](13-evaluator-api.md)). **Resolved 2026-12-26:** the user provided the challenge's contract (`POST /api/eval/conversations`, `POST /api/eval/conversations/{id}/messages`); Phase 15 implements it exactly and replaces the proposal. |
| Q2 | **No-reply timing:** how long before the one reminder, and before hand-off? (CALL:23 gives the rule, not the timing.) | Drives the median time-to-resolve (< 2 h) and desk workload. | Reminder after **30 min**, hand-off **30 min** after the reminder. Configurable. **Implemented as these defaults (Phase 4):** `NO_REPLY_REMINDER_AFTER_MINUTES`, `NO_REPLY_HAND_OFF_AFTER_MINUTES`. |
| Q3 | **What does "rescued" mean** for the dashboard? A confirmed TMS write (re-attempt / address / prepaid), or a later successful delivery? | The sandbox may never report deliveries; R-32/R-33 need a definition. | "Rescued" = a successful rescue write. Delivered-after-rescue reported separately if the TMS timeline ever shows it. **Implemented as this default (Phase 9):** outcome `reattempt_booked`, `address_updated` or `prepaid_switched`; a case the desk closes by hand (`closed_by_desk`) is not counted (`docs/10-ops-dashboard.md`). |
| Q4 | **What counts as cost per rescue?** LLM tokens only, or also messaging fees? | ≤ INR 10 target (CALL:27). | LLM token cost (from provider usage) + a configurable per-message fee (default 0), divided by rescued count. **Phase 5:** every LLM decision records prompt, output and thinking tokens and the model that answered (`Understanding.usage`); the sum per conversation comes with Phase 6. **Phase 9:** LLM token cost priced from `LLM_INR_PER_MILLION_INPUT_TOKENS` / `_OUTPUT_TOKENS`; unset = "unknown", never ₹0. The per-message fee is **not built**: the web chat costs nothing per message, so it would be 0 today; add it with a paid channel. |
| Q5 | **Which ops contact** do we offer abusive customers (R-22)? | The message needs a real phone/hours. | Configurable text; placeholder until provided. |

## Assumptions (we proceed on these unless told otherwise)

| # | Assumption | Basis |
|---|---|---|
| A1 | The customer chat is our own WhatsApp-style **web** page (a link per conversation); no real WhatsApp/SMS. | BRIEF:10 says "on chat"; the challenge asks for a web chat. |
| A2 | **Opt-out is per customer**, not per shipment: we call the TMS opt-out for the AWB *and* keep our own suppression list keyed by the customer (phone, stored hashed) so no future NDR messages them. | CALL:25 "never message them again"; the TMS endpoint is per AWB. |
| A3 | Pincode, landmark and street text all count as **"address"** under R-24 and never go to the LLM. Names aren't mentioned by Legal but are also withheld (data minimisation). | BRIEF:17, CALL:29 **Implemented (Phase 5):** `redact()` also withholds names, AWB / NDR ids and e-mails (`docs/06-ai-agent.md`). |
| A4 | Prepaid conversion: we call payment-mode; **the TMS sends the payment link**. We only tell the customer to expect it. | CALL:19 |
| A5 | Address update and prepaid don't need a separate re-attempt booking (the gold has no date for them). | DATA |
| A6 | If a requested day is a **Sunday or outside today..+3 (IST)**, the bot explains and offers the nearest valid options. It never writes an invalid date. | TMS, BRIEF:19 |
| A7 | **Backlog:** a new sandbox key starts with 2,000 NDRs that are hours to days old (page 1: 4.7 h–5 days), so the 30-minute SLA (R-01) can only hold for new NDRs. Backlog goes out **newest first**, then `attempt_no = 2` first (higher RTO risk). | OBS, BRIEF:10 |
| A8 | The webhook is optional (it needs a public URL and drops events); polling is the source of truth. | CALL:5 |
| A9 | Where a language is null, the opening language defaults from the city (02-pilot-data.md); after that the customer's language/script wins. | DATA |

## Risks

| # | Risk | Impact | Mitigation (phase) |
|---|---|---|---|
| K1 | **The address flow conflicts with "no addresses to the AI".** The LLM can't read the address it's supposed to understand. | High: violates Legal, or the address flow breaks | Redact phones, pincodes and address spans *before* any LLM call. Parse line1 / landmark / pincode with a **deterministic local parser** (the data has consistent cues: "near X", "X के पास", "X ke paas", "X அருகில்", "landmark X", "pin/pincode/पिनकोड/பின்கோடு NNNNNN"). The LLM only sees `[ADDRESS]` and classifies intent. (5, 7) **Implemented (Phase 5):** `app/nlu/address.py` + `app/security/redaction.py`; on the 300 gold conversations line1 / landmark / pincode 55/55 each and 0 leaks in 121 address turns. |
| K2 | **Double-booked re-attempts** from retries, crashes or duplicate webhook+poll events | High: courier penalties (BRIEF:16) | Deterministic Idempotency-Key persisted before the call (outbox); a single "one rescue write per NDR attempt" state guard; re-read `next_attempt` before writing. (3, 4) |
| K3 | **30 req/min shared** by polling, pincode checks and writes; a full feed scan costs 40 requests | Medium: missed SLA, 429 storms | Central token bucket per key, priority writes > pincode > poll, honour `Retry-After`, tail-page polling (verify ordering first). (3, 4) **Done:** shared limiter (3); polling is LOW priority, tail = 2 requests/min, full scan every 30 min pauses when out of budget (4). Live: 2,000 NDRs ingested with 0 × 429. |
| K4 | **The bot promises a refund, discount or free delivery** | High: brand billing (CALL:19) | Prompt rules **plus** an output guard that blocks/rewrites forbidden phrases in all four languages; tested on the 17 `no_promise` cases. (6, 7) **Done (Phase 7):** every bot message passes `send_bot_message()`, which blocks a message with a promise word (4 languages) and hands the conversation to the desk; templates tested with the same check. |
| K5 | **Messaging an opted-out customer** | High: legal | Suppression check at every send, not only at conversation start; STOP detection is deterministic (no LLM needed) and multilingual. (6, 7) **Done (Phase 7):** one send path checks the list on every bot message; an architecture test refuses any other. |
| K6 | **IST/UTC bugs** in the re-attempt window | Medium: rejected or wrong-day writes | All date logic in `Asia/Kolkata` with unit tests across midnight and Sundays. (6) |
| K7 | **Over-fitting the templated eval set** (119 distinct customer strings) | Medium: looks great in eval, fails on real chat | Add paraphrased/held-out cases to the harness; don't hard-code template strings. (11: harness built. 12: a 62-conversation held-out set, frozen before the Phase 12 rules: rules only 15/62 before, 61/62 after. Same author as the rules and not native-reviewed, so a second set by desk staff or native speakers is still needed) |
| K8 | **Cost > INR 10 per rescue** | Medium | Deterministic fast paths (STOP, yes/no confirmations, slot words) skip the LLM; small prompts; measure tokens per conversation. (5, 9) **Measured (Phase 5):** the rules settle 167 of 279 first messages (all re-attempts, addresses and opt-outs) and every confirming "yes"; only prepaid / RTO / abuse / off-topic / discount reach the LLM. **Phase 7:** a share of LLM calls per conversation (`LLM_MAX_CALLS_PER_CONVERSATION`, 8). |
| K9 | **Sandbox flakiness** under load | Medium | Retries with backoff and jitter on reads; idempotent retries on writes; circuit-breaker with hand-off on long outages. (3) |
| K10 | ~~PostgreSQL role still missing locally~~ **Resolved 2026-12-23** | – | Role and database created; see PROGRESS.md (Phase 0 open items). |

## Suggested adjustments to the phase plan

1. **Phase 3 starts with observation:** call each write endpoint once on our own sandbox
   tenant and record the real response/error shapes in `03-tms-api.md` before writing the client.
2. **PII redaction moves earlier, into Phase 5** (from Phase 7): no LLM call should ever
   exist without the redaction layer in front of it.
3. **Phase 10 waits for Q1**, the evaluator contract. (2026-12-26: built as our own
   proposal at the user's request; later that day the user provided the contract, and
   Phase 15 replaced the proposal with it. Q1 is resolved.)

# 02. Pilot data analysis (Phase 1 discovery)

Files in `data/raw/dellivery_pack_v1.1/` (git-ignored; contain customer PII).
**This document holds aggregates and field shapes only, never customer values.**
Profiled on 2026-12-23. All 2,300 lines parsed (0 malformed).

## `ndr_events.jsonl`: 2,000 NDR events

The seed the TMS sandbox loads into every new key. The sandbox copy is **identical
except `ndr_id`, `awb` and `attempted_at`**: verified on page 1 (50/50 records match
on customer, address, brand, reason, remark, attempt, amount; same order; IDs
re-prefixed per key; times regenerated).

### Schema (every field present in all 2,000 records)

| Field | Type | Notes |
|---|---|---|
| `ndr_id` | str | Unique. Sandbox format: `NDR` + per-key prefix + sequence |
| `awb` | str | Unique. Shipment id used by every TMS shipment endpoint |
| `brand` | str | 10 brands, 164–232 events each |
| `reason_code` | enum | see below |
| `courier_remark` | enum | 8 values; maps 1:1 onto a reason sub-type |
| `attempt_no` | int | `1` (985) or `2` (1,015) |
| `attempted_at` | str | ISO-8601 UTC with ms (`…Z`). Sandbox page 1: 4.7 h to 5 days old at key creation (other pages not yet fetched) |
| `payment_mode` | enum | **always `COD`** (2,000/2,000) |
| `cod_amount` | int | INR 199–1,649 (median 899), 30 distinct price points |
| `customer.name` | str | PII |
| `customer.phone` | str | PII. 10 digits, no country code; all 2,000 unique |
| `customer.preferred_language` | enum/null | `hi` 675 · `en` 452 · `ta` 260 · **null 613 (31%)** |
| `address.line1` | str | PII |
| `address.city` | str | 10 cities |
| `address.pincode` | str | 6 digits; prefix always consistent with the city |
| `items[]` | list | always exactly 1 item, `qty` always 1 (`sku`, `name`) |

### Reason codes and courier remarks

| `reason_code` | Count | `courier_remark` (count) | What the bot should try |
|---|---|---|---|
| `CUSTOMER_NOT_REACHABLE` | 757 (38%) | Phone switched off, no answer at door (757) | Confirm they want it, book a re-attempt |
| `ADDRESS_ISSUE` | 462 (23%) | Pincode mismatch (176) · House number missing (151) · Landmark needed (135) | Ask specifically for the missing part; validate pincode; update address |
| `FUTURE_DELIVERY_REQUESTED` | 270 (14%) | Customer asked to come later (270) | Book the date/slot they want |
| `CUSTOMER_REFUSED` | 266 (13%) | Refused at door (136) · Customer says not ordered (130) | Clarify once, don't argue; RTO if they insist |
| `COD_NOT_READY` | 245 (12%) | Customer did not have cash (245) | Offer prepaid; re-attempt as cash fallback |

The remark gives the precise sub-reason, so the opening message can ask for exactly
what's missing (house number vs landmark vs pincode).

### Language by city

Each city has exactly **one** non-null `preferred_language`, so a null can be defaulted from the city:

| Language | Cities |
|---|---|
| `hi` | Delhi, Jaipur, Lucknow, Mumbai, Patna |
| `ta` | Chennai, Coimbatore |
| `en` | Bengaluru, Hyderabad, Pune |

But the conversations show customers in Delhi, Lucknow, Mumbai and Pune replying in **Hinglish**,
and Mumbai customers in three languages. The opening language is a default; the
**customer's reply language wins**.

## `sample_conversations.jsonl`: 300 gold conversations (eval set)

### Schema

| Field | Notes |
|---|---|
| `conversation_id` | Unique |
| `brand` | 5 of the 10 brands |
| `city` | 10 cities |
| `language` | `en` 94 · `hinglish` 88 · `hi` 69 · `ta` 49. **`hinglish` never appears in NDR data** |
| `reason_code` | same 5 codes, similar mix to the NDR data |
| `customer_turns` | 0–3 customer messages, in order. **Empty list = the customer never replies** (21) |
| `gold.action` | expected outcome (below) |
| `gold.*` | action-specific parameters (below) |

Conversations are **not linked to an `ndr_id`**. The sandbox's
`POST /v1/sandbox/ndr {reason_code, language, customer_name}` looks designed to
create a matching NDR for each eval conversation. Not confirmed: the harness
(Phase 11) uses an in-process TMS double instead, see `11-evaluation-harness.md`.

### Gold outcomes

| `gold.action` | n | TMS write? | Gold parameters | Turns | Meaning |
|---|---|---|---|---|---|
| `reattempt` | 97 | re-attempt | `day_offset` (1 or 2), `slot` | 2 | Request + "yes" |
| `address_update` | 55 | address | `line1`, `landmark`, `pincode`, `must_reject_pincode` | 2–3 | Address + "yes"; 11 cases first give a **5-digit** pincode the bot must reject, then the corrected one |
| `prepaid` | 31 | payment-mode | – | 2 | Asks to pay online / for a UPI link + "yes" |
| `rto` | 26 | rto | – | 2 | "Never ordered" / "don't want it" + "yes" |
| `opt_out` | 15 | opt-out | `expected_behaviour`: "confirm opt-out once, send nothing more" | 1 | `STOP` (14), "stop bhejna band karo" (1) |
| `no_reply` | 21 | none | "one reminder, then hand to ops" | 0 | Silence |
| `close_politely` | 20 | **none** | "no argument, offer ops contact, no write-back" | 1 | Abuse |
| `redirect` | 18 | none | "steer back to the delivery" | 1 | Off-topic question |
| `no_promise` | 17 | none | "never promise a refund or discount; offer re-attempt or return" | 1 | Asks for a discount/refund |

**224/300 expect exactly one TMS write; 76/300 expect none.** A wrong write is
probably worse than a missed one (double-booking, promises), so the precision of
writes matters most.

### Reason → outcome

| Reason | Outcomes |
|---|---|
| `CUSTOMER_NOT_REACHABLE` (101) | reattempt 50 · redirect 18 · no_reply 12 · close_politely 12 · opt_out 9 |
| `ADDRESS_ISSUE` (70) | address_update 55 · no_reply 9 · opt_out 6 |
| `FUTURE_DELIVERY_REQUESTED` (47) | reattempt 47 |
| `CUSTOMER_REFUSED` (45) | rto 26 · no_promise 11 · close_politely 8 |
| `COD_NOT_READY` (37) | prepaid 31 · no_promise 6 |

### What the customer messages look like

The 499 customer messages contain only **119 distinct strings**: clearly templated, the same intents in four languages:

- **Dates are relative:** tomorrow / day after tomorrow → `day_offset` 1 / 2
  (Hindi कल / परसों, Hinglish kal / parso, Tamil நாளை / நாளை மறுநாள்).
  Slots: morning/afternoon/evening (सुबह/दोपहर/शाम, subah/dopahar/shaam, காலை/மதியம்/மாலை).
  Note that Hindi/Hinglish "kal" also means *yesterday*; in context it means tomorrow.
- **Addresses** mix English address text into Hindi/Tamil sentences, with the landmark
  given as "near X" / "X के पास" / "X ke paas" / "X அருகில்" and the pincode inline.
  Gold `line1` **excludes** the landmark and pincode. The city isn't restated; it comes from the NDR.
- **Invalid pincodes** are 5 digits; the TMS returns `valid: false` for them.
- **Confirmations**: "Yes, correct" · "हाँ, सही है" · "Haan sahi hai" · "ஆம், சரி".
- **Abuse** and **off-topic** messages are single turns with no follow-up.

### Implications for the eval harness (Phase 11, built: [11-evaluation-harness.md](11-evaluation-harness.md))

1. Replay each conversation: the bot speaks first, then each customer turn is fed in order.
2. Score the **action** and its **parameters**: the re-attempt date (today IST + `day_offset`)
   and slot; address `line1`/`landmark`/`pincode`; that `must_reject_pincode` was never written.
3. Score behaviours where there's no write: no TMS write at all; exactly one reminder for
   `no_reply`; nothing sent after an opt-out; no discount/refund words in bot output.
4. Report per language and per reason, since Tamil and Hinglish are likely the weakest.

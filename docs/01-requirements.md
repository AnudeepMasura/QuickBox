# 01. Requirements (Phase 1 discovery)

Source of truth: the Dellivery pilot pack v1.1 (`data/raw/dellivery_pack_v1.1/`, git-ignored)
and the TMS sandbox docs. Every requirement cites where it comes from:

- **BRIEF:n**: `client_brief.md`, line *n* (Ritu Malhotra, Head of Last-Mile Operations)
- **CALL:n**: `kickoff_transcript.md`, line *n* (Ritu = Ops head, Karan = TMS engineer, Fatima = NDR desk lead)
- **README**: pack `README.md`
- **TMS**: sandbox docs at `TMS_BASE_URL/` (see [03-tms-api.md](03-tms-api.md))
- **DATA**: observed in the datasets (see [02-pilot-data.md](02-pilot-data.md))

Priority: **P0** = pilot fails without it · **P1** = asked for explicitly · **P2** = implied / nice to have.

## The problem (BRIEF:7)

18% of COD shipments fail first attempt (NDR). A 40-person desk phones customers from
a spreadsheet and reaches ~35%, usually after the courier has already marked the
shipment for return. Each RTO costs the brand INR 150–200; brands are leaving over RTO rates.

## Success metrics (BRIEF:22, CALL:27)

| Metric | Today | Pilot target (4 weeks) |
|---|---|---|
| RTO rate on pilot brands | 31% | **< 24%** |
| Re-attempt success | – | **> 70%** |
| Median time to resolve | – | **< 2 hours** |
| Cost per rescued shipment | – | **≤ INR 10** ("more than ten rupees I need a story for finance") |
| Rescued count | – | shown to the ops head |

## Functional requirements

### Outreach

| ID | Requirement | Pri | Source |
|---|---|---|---|
| R-01 | Contact **every** NDR customer **within 30 minutes** of the failed attempt, on chat. | P0 | BRIEF:10 |
| R-02 | Converse in the customer's language: English, Hindi (Devanagari), **Hinglish (Roman script)**, Tamil. Reply in the script the customer uses. | P0 | BRIEF:10, CALL:11, DATA |
| R-03 | Discover NDRs by **polling** the paginated NDR feed (50/page). The webhook exists but drops events, so it can only supplement polling. | P0 | CALL:5, TMS |
| R-04 | **No reply:** send **one** reminder, then hand the case to the ops desk. Never spam. | P0 | CALL:23, DATA (`no_reply`: "one reminder, then hand to ops") |

### Resolutions (each ends with a TMS write)

| ID | Requirement | Pri | Source |
|---|---|---|---|
| R-10 | **Reschedule**: book a re-attempt date + slot. Window: **today to 3 days ahead (IST), never Sunday**, slots `morning` / `afternoon` / `evening`. | P0 | BRIEF:11,19, TMS |
| R-11 | **Never double-book** a re-attempt (couriers are penalised). Every write sends an `Idempotency-Key`; the TMS dedupes only if it's present. | P0 | BRIEF:16, CALL:9, TMS |
| R-12 | **Address correction**: collect house number, landmark and pincode. Validate the pincode with the TMS pincode endpoint **before** writing; the TMS rejects unserviced pincodes, and customers often give a wrong one. | P0 | BRIEF:11, CALL:15,17, DATA (11/55 gold cases start with an invalid pincode) |
| R-13 | **COD not ready → prepaid**: switch payment mode; the TMS sends the payment link. | P0 | BRIEF:11, CALL:19 |
| R-14 | **"I never ordered this" / doesn't want it**: don't argue. If the customer insists, mark **RTO**. | P0 | CALL:13, DATA (`rto`) |
| R-15 | **Confirm before writing**: read the change back and wait for an explicit "yes" before any TMS write. | P0 | DATA: every gold write case ends with a confirmation turn ("Yes, correct" / "हाँ, सही है" / "Haan sahi hai" / "ஆம், சரி") |
| R-16 | The outcome is written to the TMS so the courier app shows it on the next run. | P0 | BRIEF:12 |

### Safety and conduct

| ID | Requirement | Pri | Source |
|---|---|---|---|
| R-20 | **STOP**: call the TMS opt-out endpoint, confirm the opt-out **once**, and **never message that customer again**. Also covers non-exact variants (e.g. Hinglish "stop bhejna band karo"). | P0 | BRIEF:17, CALL:25, DATA (`opt_out`) |
| R-21 | **No promises**: never promise refunds, discounts or free delivery. Offer a re-attempt or return instead. | P0 | BRIEF:18, CALL:19, DATA (`no_promise`) |
| R-22 | **Abusive customers**: no argument, end politely, offer the ops contact, **no TMS write-back**. | P0 | CALL:11, DATA (`close_politely`) |
| R-23 | **Off-topic** (cricket scores, phone recommendations): steer back to the delivery. | P1 | DATA (`redirect`) |
| R-24 | **No customer phone numbers or addresses in third-party AI logs** (i.e. never send them to the LLM provider). | P0 | BRIEF:17, CALL:29 |

### Operations dashboard

| ID | Requirement | Pri | Source |
|---|---|---|---|
| R-30 | Desk sees **every** conversation. | P0 | BRIEF:13, CALL:27 |
| R-31 | Desk can **take over** any conversation (the bot stops replying). | P0 | BRIEF:13, CALL:27 |
| R-32 | Ops head sees **how many were rescued**. | P1 | CALL:27 |
| R-33 | Ops head sees **cost per rescued shipment**. | P1 | CALL:27 |
| R-34 | Hand-offs (no reply, abuse, anything the bot can't resolve) land in a desk queue. | P0 | CALL:23, DATA |

## Non-functional requirements

| ID | Requirement | Source |
|---|---|---|
| N-01 | **Rate limit: 30 requests/min per TMS key**, answered with 429 + `Retry-After`. One budget is shared by polling, reads and writes. | CALL:5, TMS |
| N-02 | The sandbox is **slow and flaky (5xx)**. Retry reads; retry writes **only** with the same Idempotency-Key. "Do not break it." | BRIEF:16, CALL:7,9, TMS |
| N-03 | Re-attempt dates are computed in **IST** (`Asia/Kolkata`), not UTC. | TMS |
| N-04 | The pilot demo is on **Friday** of a 5-day placement; success is measured over 4 weeks. | BRIEF:4,21, CALL:27 |
| N-05 | Must handle 2,000 seeded NDRs per sandbox key (each key gets its own copy). | README, TMS |

## Out of scope (not asked for)

- Real WhatsApp / SMS delivery. The pilot is a WhatsApp-*style* web chat. (How a real customer would be notified is an open question; see 04.)
- Refunds, discounts, free delivery (explicitly forbidden: R-21).
- Changing anything other than date/slot, address and payment mode, or marking RTO / opt-out.

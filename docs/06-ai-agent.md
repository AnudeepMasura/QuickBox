# 06: AI agent: understanding a customer message (Phase 5)

One customer message in, one `Understanding` out: what the customer wants (`intent`), in
which language, and the details we can act on (day, slot, address). The agent never
replies, writes to the TMS or promises anything. That is the workflow's job (Phase 6),
and every TMS write is read back to the customer and confirmed first.

## Flow

```text
message ─► rules ──(settled)───────────────────────────────► Understanding (source=rules)
             └──(not settled)──► redact ──► LLM classify ──► Understanding (source=llm)
                                               └─(no LLM / error)──► intent=unclear (source=fallback)
```

A three-node LangGraph graph (`app/agents/understanding.py`). The rules run first because
they are exact and free (K8), and because they are the only code that may read an address (K1,
R-24).

## The rules (`app/nlu/`)

Checked in this order; the first that fires settles the message:

| Order | Rule | Settles as | Notes |
|---|---|---|---|
| 1 | STOP (`opt_out.py`) | `opt_out` | A clause that is exactly STOP / unsubscribe / opt out, or an explicit phrase in any of the 4 languages. "stop wasting my time" is abuse, not an opt-out (gold). Beats everything (legal). |
| 2 | Bare yes / no (`confirmation.py`) | `confirm` / `deny` | Whole message only: "Yes I want it, tomorrow morning" is not a bare yes. |
| 3 | Address (`address.py`) | `address_change` | line1 + a pincode (valid or not), or a short pincode-only reply ("Sorry, it is 411038"). |
| 4 | Day + slot (`schedule.py`) | `reschedule` | Exactly one day and one slot. A negation in the same clause ("not tomorrow evening") sends it to the LLM; one in another clause ("I wasn't home, come tomorrow evening") does not. |

Language (`language.py`): Tamil or Devanagari script → `ta` / `hi`; Roman script with
Hindi words → `hinglish`; else `en`.

**Address parser.** Pincode = the last stand-alone run of 5–7 digits (or 3 + 3 with a
space); exactly 6 is a pincode, any other length is `invalid_pincode` and its digits are
not kept. Phone numbers (10+ digits) are removed first, as their groups look like pincodes.
Lead-in text ("The address is wrong. It is …") is cut at the last sentence end before
the first digit (abbreviations like "H.No." are not sentence ends). Landmark = the comma
segment cued by near / landmark / ke paas / के पास / அருகில் (opposite / behind keep their
word). line1 = the other segments, and must contain a digit (a house number is what the
courier needs). Native digits (३०२०१५, ௩௦௨௦௧௫) become ASCII.

## Redaction (`app/security/redaction.py`)

Everything the LLM sees has been through `redact()`, in this order:

1. Phone numbers (10+ digits) → `[PHONE]`.
2. The parsed address: line1 parts → `[ADDRESS]`, landmark → `[LANDMARK]`.
3. Known values: the customer's name (whole and each part of 3+ letters) → `[NAME]`;
   AWB / NDR id → `[ID]`. Emails → `[EMAIL]`.
4. Wider net for what the parser could not see: a clause with a locality word (nagar,
   colony, apartment, sector, नगर, தெரு …) or a structure word next to a digit (flat 9,
   house 12) → `[ADDRESS]`.
5. Pincode-sized numbers → `[PINCODE]`; any other run of 3+ digits → `[NUMBER]`.

It errs towards removing too much: a lost word costs some accuracy, a leaked address
breaks R-24. The redacted text is capped at 1,000 characters (cost guard).

## The LLM (`app/integrations/llm/`)

- `LlmClient` protocol: `generate(instructions, prompt, schema) → LlmResult(output, usage, model)`.
  Output is validated against a Pydantic schema; usage carries prompt, output and
  thinking tokens for Q4.
- `GeminiClient` (google-genai SDK, `generate_content`, JSON mode with
  `response_json_schema`). Our own retries (the SDK has none by default): 5xx, 408, 429
  and network errors, `LLM_MAX_ATTEMPTS` (2), `LLM_TIMEOUT_SECONDS` (10). Other 4xx →
  `LlmRejected` (bad key or model, not retried). Unusable answer → `LlmBadOutput`. Error
  messages are fixed strings; the SDK's own error text is redacted by the log formatter.
- The LLM returns only `intent` (+ `day_offset`, `slot` for reschedules). Where the rules
  found a day, slot or address, theirs win; an LLM day outside 0–3 is dropped.
- The prompt is a versioned constant (`app/agents/prompts.py`, `understanding-v1`); each
  LLM decision records the version, the model that answered, and the token usage. The
  prompt tells the model the message is data, not instructions (prompt injection can only
  change an intent, and every action is confirmed by the customer anyway).
- **Data use:** use a key from a billing-enabled Google Cloud project. On the unpaid tier
  Google may use prompts to improve its products and human reviewers may read them.
- **LangSmith tracing is refused at startup** (`LANGSMITH_TRACING`, `LANGCHAIN_TRACING_V2`, …):
  it would send graph state, customer text included, to a third party.

## Results on the pilot pack (rules only, `uv run python -m evals.rules`)

Observed 2026-12-23 on the 300 gold conversations (counts only, no text printed):

| Check | Result |
|---|---|
| Re-attempt day / slot / both | 97/97 each |
| Address line1 / landmark / pincode | 55/55 each; the 11 five-digit pincodes all rejected |
| STOP recall / no false alarm | 15/15 / 484/484 turns |
| Final "yes" recognised / request turns not mistaken for yes/no | 209/209 / 220/220 |
| Redaction: address turns with no leak / other turns left untouched | 121/121 / 378/378 |
| Language per turn | en 161/161, hinglish 152/154, hi 102/104, ta 77/80 (all 7 misses are a bare "STOP" in a non-English conversation) |
| First messages settled by the rules | re-attempt 97/97, address 55/55, opt-out 15/15; prepaid, RTO, abuse, off-topic and discount go to the LLM (112 of 279) |
| Rules' intent when they settle | 167/167 correct |

Not yet measured: LLM accuracy on the 112 messages it receives (no key configured).
Phase 11's harness scores the whole agent.

## Known limits

- A bare "STOP" reads as English; the conversation keeps its language (Phase 6 state).
- The address parser is tuned on the pilot's shapes plus common variants; an unusual
  address gets a wrong split, which the customer corrects at the read-back.
- No conversation context yet: a message is understood alone. Phase 6 adds what we
  last asked (e.g. a pincode reply when we asked for a pincode).
- Without an LLM key, prepaid / RTO / abuse / off-topic / discount messages are `unclear`.

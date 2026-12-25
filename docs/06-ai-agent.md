# 06: AI agent: understanding a customer message (Phase 5, rules widened in Phases 12 and 13)

One customer message in, one `Understanding` out: what the customer wants (`intent`), in
which language, and the details we can act on (day, slot, address). The agent never
replies, writes to the TMS or promises anything. That is the workflow's job (Phase 6),
and every TMS write is read back to the customer and confirmed first.

## Flow

```text
message ─► rules ──(settled)───────────────────────────────► Understanding (source=rules)
             ├──(address signal)─────────────────────────────► address_change (source=withheld)
             └──(not settled)──► redact ──► classify, in this order:
                                    ├─(address placeholder,──► address_change (source=withheld)
                                    │  or address talk)
                                    ├─(address in play)──────► intent=unclear (source=withheld)
                                    ├─(clear request)────────► pay_online / return_order / abuse (source=rules)
                                    ├─(LLM answers)──────────► Understanding (source=llm)
                                    └─(no LLM / error)───────► intent=unclear (source=fallback)
```

A three-node LangGraph graph (`app/agents/understanding.py`). The rules run first because
they are exact and free (K8), and because they are the only code that may read an address (K1,
R-24).

**Clear requests settle after both address checks (Phase 12).** "Send it back, I'm at Lotus
Park Nashik-799038" must be withheld as an address, not settled as a return, so the request
rules sit after the redactor's net and the address-in-play check, never before. Tests and a
mutation check pin that order.

**Fail closed.** If the rules or the redactor see *any* sign of an address, the message
never reaches the LLM: it settles as `address_change` with source `withheld`. Redaction
cannot know every building or street name ("Lotus Park"), so the words next to an address
sign may be the rest of the address. The workflow (Phase 6) asks the customer to confirm the
address, as for any address change.

**Address talk (Phase 13).** The security audit found addresses with no sign the redactor
knows ("Wrong address. Deliver to 14 Lotus Park, Mysore") reaching the LLM word for word,
in all four languages. `talks_about_an_address()` now withholds a message, checked on the
whole text next to the placeholders, when it
- talks about an address: "address" in any spelling, "we moved", "I have shifted", and in
  pairs only "mera pata", "naya pata", "मेरा पता", "पता गलत" (alone, "pata" and "पता" also
  mean "know": "pata nahi"), "एड्रेस", "முகவரி", "அட்ரஸ்";
- writes a house number before a name of two capitalised words ("14 Lotus Park", "3, Rose
  Garden"), but not a date, time or count ("24 December Morning", "5 Evening");
- sends to a number in any case ("deliver to 14 lotus park"), but not a clock time
  ("deliver at 5:30 pm", "6 pm").
The pack and held-out replays did not change (the oracle still makes 51 calls on the pack).

**Address in play (Phase 6).** While the workflow collects an address, reads one back or
sends it, it sets `MessageContext.expecting_address`. A message the rules cannot settle then
never reaches the LLM, even with no address sign ("Lotus Park, Mysore" answering our
question): it is `unclear` with source `withheld`, and the bot asks again.

**Input cap.** Rules read the first 2,000 characters (`MESSAGE_MAX_CHARS`), cut at a clause
break so no address or phone number is cut in half. STOP and yes / no are checked on the whole
message (a yes leads to a write, and the cut could hide a "but").
The LLM gets at most 1,000 characters of redacted text; the address check runs before that
cut. `tidy()` (NFC, one space between words) runs before every pattern, and all patterns are
linear-time: a hostile 200,000-space message is handled in well under a second.

## The rules (`app/nlu/`)

Checked in this order; the first that fires settles the message:

| Order | Rule | Settles as | Notes |
|---|---|---|---|
| 1 | STOP (`opt_out.py`) | `opt_out` | A clause that is exactly unsubscribe / opt out, or "stop" with nothing but softeners around it ("pls stop", "STOP STOP", "stop now", "stop karo"; Phase 13), or "dont send me (any more) messages" with only small words between (Phase 13), or an explicit phrase in any of the 4 languages ("never message me", "no more msgs", "dont msg me", "msg mat bhejo", "मैसेज मत भेजो", "மெசேஜ் அனுப்பாதீங்க"). A phrase ending in a short word must end a word: "msg mat" is not "msg matlab" (meaning). "stop wasting my time" is abuse, "stop at the gate" an instruction, "delivery stop karo" a request to hold the parcel: none is an opt-out. Beats everything (legal). |
| 2 | Bare yes / no (`confirmation.py`) | `confirm` / `deny` | Whole message only: a known yes, or one that starts with a yes (after at most one opener: "ji", "that's", "it is") followed only by words that add nothing ("haan ji, kar dijiye", "Correct, please proceed"). "Yes I want it, tomorrow morning" and "haan kar do, par kal" are not a bare yes. A question never is: any "?" ("Correct?", "सही है?"), or "is" first ("is it correct"). |
| 3 | Address (`address.py`) | `address_change` | line1 + a pincode (valid or not), or a short pincode-only reply ("Sorry, it is 411038"). A lead-in is cut off: "My new address is", "mera naya pata hai", "मेरा पता है", "என் முகவரி". |
| 4 | Day + slot (`schedule.py`) | `reschedule` | Exactly one day (today / tomorrow / day after, or a weekday name that the workflow turns into a date, Phase 6) and one slot. A negation in the same clause ("not tomorrow evening") sends it to the LLM; one in another clause ("I wasn't home, come tomorrow evening") does not. |
| 5 | Any other address sign | `address_change` (`withheld`) | A pincode-sized number or a landmark without a full address. Fail closed: never sent to the LLM. |
| 6 | Clear request (`requests.py`, Phase 12) | `pay_online` / `return_order` / `abuse` | Only after the redactor and the address-in-play check (see Flow). See below. |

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

## Requests the rules settle (Phase 12)

`local_request()` in `app/nlu/requests.py`, built for precision, not recall:

- **Pay online** needs a way to pay ("pay online", "UPI", "card se", "पेमेंट लिंक",
  "ஜிபே"), never a bare "online" ("I ordered it online" asks for nothing), in a clause
  with no negation ("I don't want to pay online" goes to the LLM).
- **Return** needs a return phrase ("send it back", "nahi chahiye", "वापस भेज",
  "எனக்கு வேண்டாம்") and no blocker ("don't send it back", "wapas mat bhejna",
  "திருப்பி அனுப்ப வேண்டாம்"). A message that also names a day or a slot goes to the LLM:
  "I don't want it today" is more likely a reschedule.
- **Abuse** ends the conversation with no read-back (R-22), so only insults that name a
  person count ("idiot", "bewakoof", "गधे", "முட்டாள்"). These go to the LLM: borderline
  words ("pagal", "useless", "bakwas", "லூசு"); words said of things ("my stupid phone",
  "dumb network"); "fool", which is also a verb ("don't fool me"); complaints; and an
  insult in a clause about the speaker ("I'm such an idiot", "मैं भी कितना बेवकूफ हूँ").
  A short word must be whole: "gadha" is not "Gadhada", a town.
- **Never settled here:** two requests in one message ("can I pay online or return it"),
  and any message with refund, discount or free-delivery words (`reads_as_a_promise`): the
  LLM reads those, so the bot never seems to agree to a promise.
- STOP still wins: "idiots, stop messaging me" is an opt-out.

A false pay-online or return costs one turn: both are read back and need an explicit yes
before any write (R-15). The scores below show no false hit on the pack or the held-out set.

## Redaction (`app/security/redaction.py`)

Everything the LLM sees has been through `redact()`, in this order:

1. A customer's square brackets become round ones, so the only `[X]` tokens in the
   output are our exact placeholders (customer text cannot pass for one).
2. Phone numbers (10+ digits, spaces or hyphens allowed) → `[PHONE]`; known AWB / NDR
   ids → `[ID]`.
3. **Every address sign, before anything else can touch it:**
   - the parsed address: line1 parts → `[ADDRESS]`, landmark → `[LANDMARK]`;
   - a wider net for what the parser could not see, clause by clause → `[ADDRESS]`:
     a locality word (nagar, colony, apartment, sector, नगर, தெரு …); a word ending in a
     locality suffix (Tulsinagar, "…halli", "…palya", "…puram", नगर, புரம் …); a named
     street ("Church Street", "Lake Road", but not "on the road"); a house number written
     "B-14", "#42" or "12/4"; a landmark cue (near, opp., ke paas, के पास …) anywhere; a
     structure word next to a digit (flat 9, house 12). An abbreviation's full stop ("Opp.
     City Mall") does not end a clause; "@" and "+" separate words, so a word glued to a
     handle ("ravi@okaxis+Flat 9") is still seen. The customer's full name does not count
     ("Ravi Nagar": "Nagar" is also a surname), nor do our placeholders. A part of the name
     does ("Champak Nagar" is a locality), and so does a one-word name (fail closed);
   - pincode-sized numbers → `[PINCODE]`: 5 to 7 digits (a pincode, or one mistyped by a
     digit), even glued to letters, a hyphen or a handle ("Nashik-411038", "pincode4110388").
4. E-mails and UPI ids, whole: any run without spaces or brackets that holds an `@`
   between two characters, where an already redacted `[PHONE]` or `[ID]` counts as run
   text ("rk-98765 43210@ybl" is `rk-[PHONE]@ybl` by then). `[EMAIL]` when the provider has
   a dot, else `[UPI_ID]`. The match is always the **whole run**, never its tail, so a
   character no rule knows (a zero-width space, a Hindi vowel sign) cannot leave the start
   of a handle behind. Every other placeholder ends the run, so **the handle step never
   removes an address sign**: it can swallow words, never the `[ADDRESS]` that makes the
   agent withhold the message.
5. The customer's name (whole and each part of 3+ letters, in any Unicode form) → `[NAME]`.
   After handles, since a handle may hold the name ("rk.sharma@okaxis").
6. Any other run of 3+ digits → `[NUMBER]`.
7. Ten digits left in groups of one or two ("98.76.54.32.10", "98,76,54,32,10") → `[PHONE]`
   (Phase 13). Last on purpose: at step 2 it would read "B 12, 101, 799034" as a phone number
   and hide the pincode, an address sign. ("98/76/54/32/10" is already a house number at step 3.)

It errs towards removing too much: a lost word costs some accuracy, a leaked address
breaks R-24. And since any `[ADDRESS]`, `[LANDMARK]` or `[PINCODE]` withholds the whole
message (fail closed), the LLM only ever sees messages with no address sign at all.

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
- **An LLM `confirm` counts only on a whole message with no question mark** (Phase 12). A
  confirm submits the write the customer was read back, so on a question ("Is that
  right?") or a message cut before the LLM ("yes, yes, … but not tomorrow") it becomes
  `unclear` and the bot asks again.
- The prompt is a versioned constant (`app/agents/prompts.py`, `understanding-v2`); each
  LLM decision records the version, the model that answered, and the token usage. The
  prompt tells the model the message is data, not instructions (prompt injection can only
  change an intent, and every action is confirmed by the customer anyway).
- **Data use:** use a key from a billing-enabled Google Cloud project. On the unpaid tier
  Google may use prompts to improve its products and human reviewers may read them.
- **A share of LLM calls per conversation** (K8, Phase 7): `LLM_MAX_CALLS_PER_CONVERSATION`
  (default 8; a gold conversation needs at most 4). Past it the agent runs on its rules
  alone, so an endless off-topic chat turns `unclear` and the second unclear goes to the desk.
- **LangSmith tracing is refused at startup** (`LANGSMITH_TRACING`, `LANGCHAIN_TRACING_V2`, …):
  it would send graph state, customer text included, to a third party.

## Results on the pilot pack (rules only, `uv run python -m evals.rules`)

Observed 2026-12-25 on the 300 gold conversations (counts only, no text printed; Phase 12
rules):

| Check | Result |
|---|---|
| Re-attempt day / slot / both | 97/97 each |
| Address line1 / landmark / pincode | 55/55 each; the 11 five-digit pincodes all rejected |
| STOP recall / no false alarm | 15/15 / 484/484 turns |
| Final "yes" recognised / request turns not mistaken for yes/no | 209/209 / 220/220 |
| Redaction: address turns with no leak / other turns left untouched | 121/121 / 378/378 |
| Language per turn | en 161/161, hinglish 152/154, hi 102/104, ta 77/80 (all 7 misses are a bare "STOP" in a non-English conversation) |
| First messages settled by the rules | re-attempt 97/97, address 55/55, opt-out 15/15, prepaid 31/31, RTO 26/26, abuse 4/20; off-topic (18), refund / discount (17) and abuse in words the rules leave alone (16) go to the LLM (51 of 279; Phase 11: 112) |
| Rules' intent when they settle | 228/228 correct (Phase 11: 167/167) |

Not yet measured: LLM accuracy on the 51 messages it receives (no key configured).
The harness scores the whole agent ([11-evaluation-harness.md](11-evaluation-harness.md)):
rules only, 284 of 300 conversations reach their gold outcome (Phase 11: 223); the 16
misses are abuse conversations whose words the rules leave to the LLM. On the 62-conversation
held-out set, written before the Phase 12 rules, rules only went from 15 to 61.

## Known limits

- A bare "STOP", "yes" or "no" reads as English; the workflow keeps the conversation's
  language for these (Phase 6).
- The address parser is tuned on the pilot's shapes plus common variants; an unusual
  address gets a wrong split, which the customer corrects at the read-back.
- The agent reads one message at a time; the workflow (Phase 6) adds the context: what we
  last asked (a bare "evening" answers our slot question, a bare pincode completes the
  address) and whether an address is in play.
- The LLM reads a weekday as a guess at a day offset (it does not know today's date), so
  when the rules read a weekday, the LLM's day is dropped.
- Without an LLM key, off-topic, refund / discount and borderline-abuse messages, and
  requests in words no rule knows ("koi aur tareeka hai?"), are `unclear`: the bot asks
  again, and a second miss goes to the desk.
- The request phrase lists were written by one author, not native speakers; recall on
  real customer phrasing is unmeasured beyond the pilot pack and the held-out set.
- Residual risk: an address written only as proper names, with no number, pincode,
  landmark cue, locality word or suffix, or street word, and no talk of an address
  ("Lotus Park, Mysore" alone), has no sign to catch. Since Phase 6 it never reaches the LLM
  as a reply to our address question or read-back, and since Phase 13 never with words that
  name an address ("I have shifted to Lotus Park"); sent unprompted and bare (e.g. as the
  first reply to the opener), it still can.
- Address talk costs a little too (Phase 13): "the address is correct, why didn't he come?"
  or "deliver at 7" (no am/pm) is withheld and read as an address change; the bot asks for
  the address, and the customer can say what they meant. No pilot message that reached the
  LLM before is withheld now (51 oracle calls on the pack before and after).
- Address in play costs a little too: "pay online instead", typed while we collect an
  address, is not read by the LLM. The bot asks again; a second miss goes to the desk.
- Fail closed costs a little accuracy: "near the gate, pay online" is withheld as an
  address change, and so is a date written "12/4" or a "24/7" (they look like house
  numbers), or a 5- to 7-digit OTP, amount or order number (it looks like a pincode), or a
  customer "Ravi Nagar" who signs only "Nagar". None occur in the pilot. The read-back lets
  the customer correct it.

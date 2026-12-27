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
  person count ("idiot", "bewakoof", "गधे", "முட்டாள்", "பயனற்றவர்"). Phase 18 added
  insults **aimed at us**: "you / tum (log) / aap (log) / तुम लोग" + "useless / bekaar /
  nikamme / faltu / बेकार" ("tum log bekaar ho"), "pagal ho kya", and curses ("go to hell",
  "bhaad mein jao", "भाड़ में जाओ", "நாசமா போ"). These still go to the LLM: the same words
  said of things ("you sent me a useless product", "இந்த ஆப் பயனற்றது"), "bekaar mein"
  (for nothing), a negation ("aap log bekaar nahi ho"), someone else ("delivery boy pagal
  hai kya"), "fool" (also a verb), and an insult in a clause about the speaker ("I'm such an
  idiot", "main pagal ho gaya hoon"). An insult beside a day or slot is a reschedule. The
  case's brand name never counts (a pilot brand is called Bewakoof; `MessageContext.brand`).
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
   After handles, since a handle may hold the name ("rk.sharma@okaxis"). Then a name the
   customer gives that the TMS spells another way (Phase 18): one or two words after "my
   name is", "mera naam", "मेरा नाम", "என் பெயர்", or between "main / मैं / this is / நான்" and
   "bol rahi / बोल रही / here / speaking / பேசு…" → `[NAME]` ("मैं सुनीता शर्मा बोल रही हूँ").
   Words such as "wrong", "galat", "गलत", "தவறு", "kal" after the cue are not a name.
6. Any other run of 3+ digits → `[NUMBER]`.
7. Ten digits left in groups of one or two ("98.76.54.32.10", "98,76,54,32,10") → `[PHONE]`
   (Phase 13). Last on purpose: at step 2 it would read "B 12, 101, 799034" as a phone number
   and hide the pincode, an address sign. ("98/76/54/32/10" is already a house number at step 3.)

**Talk about an address** (`talks_about_an_address`, checked on the whole raw message)
withholds the message too. Phase 18 widened it to postal words of village addresses
(vill, gram, post office, zila, distt, tehsil, taluk and their Hindi and Tamil forms),
`c/o` / `s/o` (a slash is required: "C.O.D." is a way to pay), "deliver / send it to
<place>" (not "to me", "to my house", a handle or "my email"; but after "to me" / "to my
home", in any case and after any separator or none, every word of the rest of the message
must be one known to name no place: a courtesy, a day or a time, "I am home"; one other word
anywhere, such as "...please, kamala mansion" or "...because I am at work", and the message
is withheld; a bare number after "at" or "in" may be a house number and counts), "my office /
my shop" and
"office pe bhej do", and moving house or "I live in" in Hindi and Tamil ("घर बदल लिया",
"रहता हूँ", "வீடு மாறி", "வசிக்கிறேன்"). Street words after a name now include park, garden,
heights, towers, complex, plaza, estate and bazaar ("Lotus Park", "Sadar Bazaar"). The
phrases are one compiled pattern: one pass over the message.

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
- `GroqClient` uses the Groq chat completions endpoint with strict JSON Schema
  outputs and the same retry, validation and fallback behavior. It defaults to
  `openai/gpt-oss-120b` when `LLM_PROVIDER=groq`. Set `LLM_MODEL` to override it.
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
- **Data use:** review the selected provider's data handling terms. Use a key from a
  billing-enabled Google Cloud project for Gemini. On the unpaid tier Google may use
  prompts to improve its products and human reviewers may read them.
- **A share of LLM calls per conversation** (K8, Phase 7): `LLM_MAX_CALLS_PER_CONVERSATION`
  (default 8; a gold conversation needs at most 4). Past it the agent runs on its rules
  alone, so an endless off-topic chat turns `unclear` and the second unclear goes to the desk.
- **LangSmith tracing is refused at startup** (`LANGSMITH_TRACING`, `LANGCHAIN_TRACING_V2`, …):
  it would send graph state, customer text included, to a third party.

## Results on the pilot pack (rules only, `uv run python -m evals.rules`)

Observed 2026-12-26 on the 300 gold conversations (counts only, no text printed; Phase 18
rules):

| Check | Result |
|---|---|
| Re-attempt day / slot / both | 97/97 each |
| Address line1 / landmark / pincode | 55/55 each; the 11 five-digit pincodes all rejected |
| STOP recall / no false alarm | 15/15 / 484/484 turns |
| Final "yes" recognised / request turns not mistaken for yes/no | 209/209 / 220/220 |
| Redaction: address turns with no leak / other turns left untouched | 121/121 / 378/378 |
| Language per turn | en 161/161, hinglish 152/154, hi 102/104, ta 77/80 (all 7 misses are a bare "STOP" in a non-English conversation) |
| First messages settled by the rules | re-attempt 97/97, address 55/55, opt-out 15/15, prepaid 31/31, RTO 26/26, abuse 20/20 (Phase 12: 4/20); off-topic (18) and refund / discount (17) go to the LLM (35 of 279; Phase 12: 51, Phase 11: 112) |
| Rules' intent when they settle | 244/244 correct (Phase 12: 228/228) |

Not yet measured: LLM accuracy on the 35 messages it receives (no key configured).
The harness scores the whole agent ([11-evaluation-harness.md](11-evaluation-harness.md)):
rules only, 300 of 300 conversations reach their gold outcome (Phase 12: 284; Phase 11: 223).
On the 62-conversation held-out set, rules only went from 15 to 61 (Phase 12) to 62 (Phase 18).
**Caveat:** the Phase 18 abuse rule was written after seeing the 16 pack failures and the one
held-out failure, so these two scores are not independent measures of it; the negative unit
tests (`test_borderline_words_not_aimed_at_us_stay_with_the_llm`) are the false-positive check.

## Known limits

- A bare "STOP", "yes" or "no" reads as English; the workflow keeps the conversation's
  language for these (Phase 6).
- The address parser is tuned on the pilot's shapes plus common variants; an unusual
  address gets a wrong split, which the customer corrects at the read-back.
- The agent reads one message at a time; the workflow (Phase 6) adds the context: what we
  last asked (a bare "evening" answers our slot question, a bare pincode completes the
  address) and whether an address is in play.
- The LLM reads a weekday as a guess at a day offset (it does not know today's date), so
  when the rules read a weekday, the LLM's day is dropped. A message that names a relative
  day and a day's name ("nobody was home today, come on Friday") keeps no day at all, the
  rules' or the LLM's: which one is asked for is a guess, so the policy asks (Phase 19).
- Without an LLM key, off-topic, refund / discount and borderline-abuse messages, and
  requests in words no rule knows ("koi aur tareeka hai?"), are `unclear`: the bot asks
  again, and a second miss goes to the desk.
- The request phrase lists were written by one author, not native speakers; recall on
  real customer phrasing is unmeasured beyond the pilot pack and the held-out set.
- Residual risk: an address written only as proper names, with no number, pincode,
  landmark cue, locality word or suffix, street word or postal word, and no talk of an
  address ("Kamala Mansion, Mysore" alone, or "நான் இப்போது வேளச்சேரியில் இருக்கிறேன்"),
  has no sign to catch. Since Phase 6 it never reaches the LLM
  as a reply to our address question or read-back, and since Phase 13 never with words that
  name an address ("I have shifted to Lotus Park"); sent unprompted and bare (e.g. as the
  first reply to the opener), it still can.
- Address talk costs a little too (Phase 13): "the address is correct, why didn't he come?"
  or "deliver at 7" (no am/pm) is withheld and read as an address change; the bot asks for
  the address, and the customer can say what they meant. No pilot message that reached the
  LLM before is withheld now (51 oracle calls on the pack before and after). Phase 18's wider
  net: 35 oracle calls, the 51 less the 16 abuse messages the rules now settle; nothing else
  newly withheld.
- Address in play costs a little too: "pay online instead", typed while we collect an
  address, is not read by the LLM. The bot asks again; a second miss goes to the desk.
- Fail closed costs a little accuracy: "near the gate, pay online" is withheld as an
  address change, and so is a date written "12/4" or a "24/7" (they look like house
  numbers), or a 5- to 7-digit OTP, amount or order number (it looks like a pincode), or a
  customer "Ravi Nagar" who signs only "Nagar". None occur in the pilot. The read-back lets
  the customer correct it.

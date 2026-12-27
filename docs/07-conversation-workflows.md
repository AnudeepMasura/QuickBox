# 07: Conversation workflows (Phase 6, hardened in Phases 13 and 18)

One customer message in; the bot's reply, and at most one TMS write, out. The agent
(`docs/06-ai-agent.md`) only *understands* a message. This layer decides what to do with it.

## Pieces

| Piece | File | Does |
|---|---|---|
| State | `app/workflows/state.py` | `ConversationState` (stage, draft, language, unclear count), stored on `conversations` |
| Policy | `app/workflows/policy.py` | Pure functions: state + understanding → `Decision`. No I/O, no clock of its own. |
| Replies | `app/workflows/replies.py` | 26 reply keys × 4 languages, rendered with the draft's date, slot and address |
| Service | `app/services/conversation.py` | `ConversationService`: locks, reads state, calls the agent, applies the decision, sends writes |
| Silence | `app/services/no_reply.py` | One reminder per conversation, then the desk (R-04) |
| Recovery | `app/workers/jobs.py` | Worker job `conversation-recovery`, every 60 s |
| Chat | `app/services/customer_chat.py`, `app/api/v1/chat.py` | Stores the customer's message, then the API runs `drain()` in the background (`docs/09-customer-chat.md`) |

The policy is pure, so every rule is a fast unit test (`tests/test_workflow_policy.py`).
The service does the I/O and is tested against Postgres and the fake TMS
(`tests/integration/test_conversation_service.py`).

## Stages

```text
open ──request──► collecting_schedule / collecting_address ──complete──► confirming
                          ▲                                                │
                          └─────────────── "no" (prepaid / RTO: to open) ◄─┤
                                                                           │ yes
          done ◄──── TMS answered (written, refused → desk) ◄──── submitting ◄┘
```

A discount question sends any stage back to `open`; STOP, abuse, a request for a person
and a second unclear message end the bot's part from any stage.

- `confirming`: the change was read back; only an explicit "yes" sends it (R-15).
  "No" asks for that change again.
- `submitting`: the write is recorded and on its way to the TMS. New messages get
  "we are confirming this" and nothing else.
- `done`: the bot is finished (case closed or handed off). Only STOP still counts.

## The rules, in order (`decide`)

1. **STOP** (from any stage, even `done`, even at the desk): opt out at once (R-20).
   One confirmation, the TMS opt-out call, our own suppression list, case closed
   `opted_out`. That confirmation is the last message the customer ever gets from us.
2. `done` → no reply. `submitting` → "we are confirming this".
3. **Abuse** → one polite closing line with the ops contact, case closed
   `ended_politely`, no write (R-22).
   **Brand language** (Phase 20) → a customer writing in a language the brand does not offer
   goes to the desk (`brand_policy`). After STOP and abuse, so neither depends on a brand.
4. **Asks for a person** → the desk (R-34).
5. **Discount / refund** → no promise, only the real options; back to `open`, so a later
   "yes" cannot confirm an earlier read-back (R-21).
6. **Off-topic** → steer back, then repeat our pending question (R-23).
7. **Yes** to a read-back → send the write, but only if the yes came *after* the read-back.
   The draft keeps the read-back's message id (`read_back_id`); a "yes" typed before it
   arrived (two quick messages) gets the read-back again. **No** → ask for that change again.
8. **Pay online / return the order** → read back the prepaid switch / RTO. A refusal
   said **again** in answer to the RTO read-back marks the RTO (R-14, kickoff: "If they
   insist, we mark RTO. Don't fight."; Phase 18). Only the rules' reading counts (the LLM
   never decides a write), only a **firm** refusal (`firm_refusal`: the whole message, no
   question mark, at most 12 words, no hedge or "but" such as "let me check", "shayad",
   "लेकिन", "ஆனால்"; the gates of a yes; and nothing but a refusal, `is_plain_refusal`:
   refusal phrases and courtesy words only, at most one refusal per clause, so "no, I never
   asked you to return it", "I don't want it sent back" or "dont want send it back" is
   none), and only a message sent after the read-back
   (`read_back_id`). Anything else gets the read-back again.
9. **Address** → merge the parts into the draft. Then: invalid pincode (5 or 7 digits)
   → ask again, without asking the TMS. Missing house/street → ask for the full address.
   Missing pincode → ask for it. Missing landmark → ask for it (Phase 18: the kickoff asks for
   "the house number, a landmark and the pincode"), still before any check. While only the
   landmark is missing (`awaits_landmark`), the agent takes a short plain reply ("Canara Bank ATM",
   "பெருமாள் கோயில்") as the landmark (`MessageContext.expecting_landmark`): at most 6 words,
   no day, request, question, negation or phone number. The read-back shows it before
   anything is written. Complete → check the pincode with the TMS, then read back (R-12).
   Every check is counted per conversation (`conversations.pincode_checks`), before the TMS
   is asked and whatever it answers. The count is never reset: a "no" at the read-back or a
   new topic starts a new draft, not a new count. With `MAX_PINCODE_CHECKS` (3) used, the
   next complete address, or a refused pincode, goes to the desk with a note (Phase 13):
   every check spends the TMS budget all callers share, so one customer cannot loop on it.
10. **Day / slot** (also a bare "evening" while we collect a re-attempt) → resolve the day,
    check the window (today to +3 days IST, never Sunday), ask for what is missing, then read back.
11. Anything else is **unclear**: say so and repeat the pending question. The second
    unclear message in a row goes to the desk (R-34), or the first, for a brand that hands
    off sooner (Phase 20).

**Brand policy** (Phase 20, docs/10-ops-dashboard.md): a request for an action the brand does
not allow (steps 8 to 10, and an insistence on the return) goes to the desk instead of a
read-back, and a "yes" (step 7) is checked against the policy again before anything is sent.
`decide` takes the policy as an argument, so it stays pure and every case is a unit test
(`tests/test_brand_policy.py`). An address we cannot read, while we
    already collect one, counts as unclear too, so the bot never asks forever.

## Writes: exactly once, even after a crash

1. The "yes" message's id is the **intent**: `msg-<message id>`. The TMS
   Idempotency-Key comes from it (`derive_idempotency_key`), so a retry of the same
   decision can never book twice (R-11).
2. Transaction 1 stores stage `submitting` with the intent in the draft, and the reply.
3. After that commit, `TmsWriteService.execute()` sends the write (per-case lock,
   outbox row first, guards).
4. Transaction 2 applies the result:

| TMS result | What happens |
|---|---|
| Written | Case closed with its outcome, success reply, draft cleared |
| Transient (5xx, rate limit, lock busy) | Stay `submitting`; `recover()` retries with the same key every minute. After 30 minutes (`SUBMIT_GIVE_UP_AFTER`) → desk. |
| `GUARD_DATE_NOT_BOOKABLE` (the day passed meanwhile) | Back to `collecting_schedule`: "that day is no longer available" |
| Any other refusal or guard | Desk, with the code in an internal note |
| The bot lost the conversation first (desk, closed case, opt-out list) | Not sent again: stage `done`, and a desk note says what was confirmed and that it may already be in the TMS. STOP's opt-out write is the exception: it always goes out |

STOP is special: the customer already got the one confirmation, so whatever the TMS
answers, they hear nothing more. A failed opt-out write leaves a note for the desk.

## Concurrency

- Each message is stored first (by the chat API, `CustomerChatService.send()`), then
  handled under a **per-conversation advisory lock**
  (`LockNamespace.CONVERSATION`). Messages are handled one at a time, oldest first
  (`last_handled_message_id`). Two messages typed fast never race.
- The lock is a try-lock: if another process holds it, that process handles the new message too.
  After releasing the lock, the holder checks once more for messages that arrived meanwhile.
- The LLM call happens outside any transaction. The decision is applied under a row
  lock that re-checks what may have changed meanwhile: an opt-out through another
  shipment, a desk takeover, a closed case. If any happened, the bot's decision is
  dropped (no state, reply or write); only STOP still counts.
- **A STOP waiting counts as lost too (Phase 13).** A STOP can arrive while the bot thinks
  about an earlier message (an LLM call takes seconds). Under the row lock the bot looks at
  the customer messages after the one it answers: if one is a STOP, its decision is dropped
  as above (a "yes" waiting behind a STOP books nothing), and a write that finished
  meanwhile is stored without its reply. The STOP is handled next, so its confirmation is
  the last message the customer gets.
- **Message order follows decisions (Phase 13).** `send()` takes `FOR KEY SHARE` on the
  conversation row before it stores a customer message, so it waits for a bot or desk
  answer being stored (they hold the row `FOR UPDATE`) before taking a message id. Without
  it a STOP typed in those milliseconds took an earlier id than the answer and sorted
  before it. Customer messages never wait on each other.
- Every TMS write is sent while the conversation lock is held (in `drain()` or
  `recover()`). **Anything that takes a conversation from the bot must take that lock
  too**, so it can never land between the last check and the send. The desk's takeover,
  reply and close do (`DeskService`, Phase 9): while the bot holds it the desk is told
  to try again (`409 conversation_busy`), and a customer message that arrived meanwhile
  is handled right after the desk action (`docs/10-ops-dashboard.md`).
- A crash in the middle leaves a message unhandled or a stage at `submitting`.
  `recover()` picks both up: messages older than 2 minutes, every 60 seconds.

## Who may be messaged

Every bot message (opener, reminder, reply) is stored by one function,
`send_bot_message()` (`app/services/bot_messages.py`), inside the caller's transaction and
after two checks: the opt-out list (K5) and the promise check (K4, `app/security/promises.py`).
`tests/test_promises.py` fails if any other module stores a bot message.

| Situation | The bot |
|---|---|
| Customer on the opt-out list (via any shipment) | Says nothing |
| The message reads as a refund, discount or free-delivery promise (K4) | Sends nothing; a desk note, and the conversation goes to the desk (a closed case stays closed). Usually a false alarm from a brand, name or street in it ("Free School Street"); 0 of the pilot's 1,404 address lines, 10 brands and 199 names trip it |
| Desk took over, or case closed | Says nothing; only STOP is honoured (with its one confirmation) |
| A STOP is waiting behind the message being answered | Says nothing about that message; the STOP's confirmation comes next (Phase 13) |
| Bot crashed on a message | Says nothing more; a note and the conversation go to the desk |
| Bot crashed on a STOP | Still opted out: our list and the case close at once, `recover()` sends the TMS opt-out; no confirmation (the reply path may be what broke) |

## Silence (`NoReplyService`)

The bot spoke last and waits: after the opener **or** after a question mid-conversation.
After 30 minutes one reminder; after 30 more the desk. **One reminder per conversation**
(R-04): silence after it was used goes straight to the desk. Not while a write is
`submitting` (the TMS has the next move) and not once the bot is `done`. Desk notes do
not count as the bot speaking.

## Decisions

| Decision | Why |
|---|---|
| Abuse **closes** the case (`ended_politely`) instead of handing it off | Matches the gold `close_politely` label (20 cases: "no argument, offer ops contact, no write-back"). R-34 lists abuse among the desk queue, so the desk queue lists `ended_politely` cases until someone picks one up (Phase 9); the case stays closed and takes no reply. |
| STOP is honoured at the desk and after close, with one confirmation | Legal (R-20). One confirmation is what R-20 asks for; after it, nothing. |
| Offered days exclude today | Today is bookable, but the courier already failed today; offering it is rarely useful. A customer who asks for today still gets it. |
| No "Reply STOP to opt out" line in conversation replies | It sits in the opener and the reminder (Phase 4). Repeating it in every reply adds noise. |
| The draft holds the address only while it is collected and read back | The write needs it. It is cleared when the bot's flow ends (see the PII table in `docs/05-data-model.md`). |
| While an address is in play, nothing goes to the LLM | An address with no sign the rules know ("Lotus Park, Mysore") would otherwise reach it (R-24). The cost: "pay online instead" typed then is unclear; the bot asks again. |
| A weekday ("Friday") means the next such day, today included | `is_bookable()` refuses one beyond +3 days, and the bot offers the days it can book. The LLM's day is dropped when the rules read a weekday (it does not know today's date). |
| No `tms_action_id` column on conversations | The intent id in the draft and the derived Idempotency-Key already tie a write to its outbox row. |
| LLM usage as running totals on the conversation | Enough for cost per rescue (R-33, Q4); per-call records can come later. |
| A decision that writes carries no reply, except STOP (`Decision` refuses it) | A reply can be blocked (K4) and hand the conversation to the desk in the same step; the write right after it would still go out. STOP's own write always goes out (R-20). |
| A share of LLM calls per conversation (K8) | An endless chat would otherwise cost without limit. Past `LLM_MAX_CALLS_PER_CONVERSATION` the rules decide alone; two unclear messages reach the desk. |

## Replies

`render()` joins the reply keys into one message in the conversation's language and
script (R-02). The templates use the "we" voice and never trip the promise check (tested
with the same `reads_as_a_promise()` the send path runs). **They need review by native Hindi and Tamil speakers** before a pilot.
The ops contact (`OPS_CONTACT`) is a placeholder until Q5 is answered.

## The desk (Phase 9)

The takeover, reply and close screens are in `docs/10-ops-dashboard.md`. Every desk
action holds the conversation lock (tested in `tests/integration/test_desk.py`). If a
future path ever forgets it, the reply after a write still sees the desk and stays quiet
(tested), but the write itself goes out.

## Phase 18: the client's rules, where each is enforced, and its tests

| # | Rule | Enforced in | Tests (examples) |
|---|---|---|---|
| 1 | Re-attempt today to +3 days (IST) | `_schedule` + `bookable_dates`; agent drops an LLM day outside it; `TmsWriteService` re-checks | `test_bookable_dates_cover_today_to_three_days_ahead_except_sunday`, `test_a_day_outside_the_booking_window_is_dropped`, `test_a_date_no_longer_bookable_asks_for_another_day` |
| 2 | Never Sunday | the same calendar | `test_sunday_is_never_bookable_even_inside_the_window` |
| 3 | Morning / afternoon / evening | `Slot` enum (TMS schema), asked for when missing | `test_a_missing_slot_is_asked_for_and_the_answer_completes_the_request` |
| 4 | Explicit confirmation before a change | read-back + `read_back_id`; a question is never a yes | `test_a_reschedule_is_read_back_then_booked_once_on_yes`, `test_a_yes_after_a_change_of_mind_confirms_only_the_new_read_back`, `test_a_yes_or_no_with_more_to_say_is_not_a_bare_answer` |
| 5 | House number, landmark, valid pincode | `parse_address` (line1 needs a digit), `_address` (landmark asked before the check), 5/7 digits refused locally | `test_an_address_without_a_landmark_asks_for_one_before_any_check`, `test_an_address_without_a_landmark_gets_one_before_the_read_back` |
| 6 | TMS pincode serviceability | `check_pincode` → `GET /v1/pincodes/{pin}` before the read-back, capped (`MAX_PINCODE_CHECKS`) | `test_a_full_address_is_checked_with_the_tms_before_the_read_back`, `test_a_pincode_that_cannot_be_used_is_asked_for_again` |
| 7 | Prepaid via the TMS's payment link | `POST …/payment-mode` only; the TMS makes and sends the link (docs/03); COD only (`GUARD_NOT_COD`) | `test_no_reply_carries_a_link_of_its_own`, the `GUARD_NOT_COD` tests |
| 8 | Confirmed refusal or persistent denial → RTO | read-back + yes, or the refusal repeated after the read-back (rules only) | `test_a_refusal_repeated_after_the_return_read_back_marks_rto`, `test_a_refusal_that_is_not_firm_is_read_back_again`, `test_the_llm_s_reading_of_a_refusal_never_marks_rto`, `test_a_customer_who_insists_they_never_ordered_it_gets_an_rto`, `test_a_hedged_refusal_at_the_read_back_writes_nothing` |
| 9 | One reminder, then a person | `NoReplyService` (`reminder_used`) | `tests/integration/test_no_reply.py` |
| 10 | Abuse → polite close | `local_request` (insults aimed at us, not at a product; the brand's own name excluded) → `ENDED_POLITELY` | `test_an_insult_aimed_at_us_is_abuse`, `test_borderline_words_not_aimed_at_us_stay_with_the_llm`, `test_the_brand_s_own_name_never_ends_the_conversation` |
| 11 | Off-topic → redirect | `OFF_TOPIC` → `REDIRECT` + the pending question | `test_an_off_topic_question_is_steered_back_to_the_pending_question` |
| 12 | STOP → never messaged again | STOP first in `decide`, opt-out list checked on every send | `test_stop_opts_out_at_once_from_any_stage`, `test_no_answer_goes_out_after_a_stop_that_arrived_meanwhile` |
| 13 | No refund, discount or free delivery promise | `NO_PROMISE`; `send_bot_message()` blocks a promise | `test_no_reply_promises_money_back_a_discount_or_free_delivery`, `tests/test_promises.py` |

The edge cases Phase 18 asked for:

| Case | Tests |
|---|---|
| Unrecognised address formats | `test_an_address_in_an_unfamiliar_format_never_reaches_the_llm` (village/post/district, `c/o`, "deliver to <place>", "my office", moved house in HI/TA), `test_a_reply_to_our_address_question_never_reaches_the_llm` |
| Names and phone numbers | `test_a_name_the_customer_gives_is_redacted_in_any_script`, `test_phone_numbers`, `test_no_private_data_reaches_the_llm` |
| Hindi and Tamil PII | the same tests (Devanagari and Tamil names, Tamil digits), `test_addresses_do_not_survive` |
| Prompt injection | `test_a_message_that_gives_orders_reaches_the_llm_only_as_redacted_data`, `test_an_llm_talked_into_a_yes_writes_nothing_without_a_read_back`, `test_orders_inside_a_yes_write_only_what_was_read_back` |
| Ambiguous confirmations | `test_a_yes_or_no_with_more_to_say_is_not_a_bare_answer`, the asked-back list in `tests/test_nlu_basics.py`, `test_a_stop_during_a_read_back_is_not_a_confirmation` |
| Change of mind | `test_a_new_request_at_a_read_back_replaces_it_and_writes_nothing`, `test_a_change_of_mind_after_the_write_is_not_written_again`, `test_a_new_request_inside_a_yes_is_read_back_not_written` |
| Concurrent messages | `tests/integration/test_conversation_load.py`, `test_messages_are_handled_in_order`, `test_concurrent_messages_cannot_pass_the_limit` |
| STOP during pending automation | `test_stop_opts_out_at_once_from_any_stage` (incl. `submitting`), `test_no_answer_goes_out_after_a_stop_that_arrived_meanwhile`, `test_a_customer_who_opted_out_meanwhile_gets_no_reminder` |
| Takeover during TMS operations | `test_a_takeover_stops_a_write_the_bot_had_decided`, `test_every_desk_action_waits_while_the_bot_works`, `test_a_write_still_waiting_is_never_sent_once_the_bot_lost_the_conversation` |

Known limit: with no address question in play, a bare place name with no address word
("I'm in Velachery now", "நான் இப்போது வேளச்சேரியில் இருக்கிறேன்") can still reach the LLM;
any address word, number pattern, postal word, "deliver/send it to", "my office", or talk of
moving keeps the message away from it.

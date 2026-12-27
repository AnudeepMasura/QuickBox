# 10. Ops dashboard (Phase 9; timeline, funnel and filters in Phase 17)

The desk sees every conversation, takes one over, replies and closes it. The ops head
also sees how many shipments were rescued and what each rescue cost. Requirements:
R-30 to R-34 in `docs/01-requirements.md`. Ritu: "my team opens a screen, sees every
conversation, can jump in, and I see how many we rescued … what it costs per rescued
shipment. If it's more than ten rupees I need a story for finance."

## Pages

| Page | Who | What |
|---|---|---|
| `/login` | anyone | Username and password. A failure keeps the username in the field. |
| `/desk` | desk, ops head | The list: tabs, search by AWB, filters, older pages. Refreshes every 10 s. |
| `/desk/<conversation id>` | desk, ops head | The list beside the conversation: case slip with the case history, thread with desk notes, actions. Refreshes every 4 s. On a narrow screen only the conversation shows, with a link back. |
| `/metrics` | ops head | The numbers. A desk user sees "Only the ops head sees these numbers." Refreshes every 60 s. |
| `/brands` | ops head | Brand policies (Phase 20): per brand, the tone, what the bot may do on its own, its languages and when it hands off. A desk user sees "Only the ops head sets brand policies." |

The pages live in the `src/app/(desk)` route group, with their own fonts and no
customer branding. Signed out, every desk page except `/login` sends you to `/login`.

## The list

| Tab | Shows |
|---|---|
| Waiting (`queue`) | Hand-offs nobody holds (no reply, asked for a person, bot unsure, blocked promise), **and** cases the bot ended after abuse that nobody has looked at yet (R-34). Amber. |
| Mine | Open conversations the signed-in person holds. |
| Bot | Open conversations the bot is handling. |
| Closed | Every closed case. An unseen abuse case is here too. |
| All | Everything. |

Each tab shows its count. Newest activity first (`conversations.last_message_at`, moved
by every stored message). Pages of 50, paged by a keyset cursor
(`(last_message_at, id)`, base64url), so new messages never skip or repeat a row. The
AWB search is exact, after removing spaces and upper-casing.

**Filters (Phase 17):** brand, failure reason (reason code), language and case status,
under "Filters" below the search. A plain GET form, so a filtered list is a link: the URL
carries `brand`, `reason`, `language` and `status` (`src/lib/ops/search.ts`), and the tabs,
the search, "Older conversations" and the conversation links keep them. The tab counts
follow the filters. The brand choices come from `GET /ops/brands` (brands that have a
conversation, at most 200); without that answer the list still works. A value the page
does not know is dropped, never sent.

## What the desk can do

The conversation's state for the signed-in person decides the controls at the bottom:

| State | Controls |
|---|---|
| The bot has it | "Take over" (the bot stops). |
| Waiting, nobody holds it | Amber band "Waiting for a person. Last message … ago." + "Take over". |
| A colleague holds it | "<name> holds this conversation." + "Take over from <name>". |
| I hold it | Reply box (Enter sends, Shift+Enter is a new line), "Copy chat link", "Close case" (asks first). If the customer said STOP: no reply box, a red line instead. |
| Abuse, not looked at | Amber band "The bot ended this conversation after abusive messages. Nobody can reply." + "Mark as seen". |
| Closed | "Closed: <outcome>." Nothing else. |

Backend rules (`app/services/desk.py`), the same whatever the page shows:

- **Every action holds the conversation's advisory lock**, the one the bot holds while it
  handles a message and sends a TMS write. A takeover can never land between the bot's
  last check and its write. The lock is a try-lock: while the bot is working the answer
  is `409 conversation_busy` ("try again in a moment"), never a wait on a slow TMS call.
- Only the person holding a conversation may reply or close it (`409 not_your_conversation`).
  A closed case takes no reply (`409 case_closed`).
- A reply checks the opt-out list in the same transaction (`409 customer_opted_out`), and
  is refused the same way while a STOP the bot has not handled yet is waiting (it arrived
  while the desk held the lock; `is_opt_out`, the rule the bot applies at the desk). The
  bot handles that STOP right after, or `recover()` within minutes.
  Desk messages are stored only by `DeskService.reply()` (`tests/test_desk_send_path.py`).
- Closing sets the outcome `closed_by_desk`. It is **not** counted as rescued: nothing
  of ours proves the delivery was saved.
- Picking up an abuse case records who looked at it and takes it off the queue. The
  case stays closed and takes no reply. A second pick-up is `409 case_closed`.
- After each action, a customer message that arrived meanwhile is handled at once
  (it found the lock taken by the desk and left it). Without a TMS key in the API
  process, the worker's `recover()` handles it within a few minutes.

**Audit trail.** Every takeover, hand-over between colleagues, close and abuse pick-up
adds a `system` note with the person as `author_id` ("Took over from asha."). The desk
sees the notes in the thread, dashed, with an eye-off icon (a screen reader says "Desk
note, only the desk sees this"). The
customer's chat never includes them. Desk replies name their author too (DB CHECK).

**Copy chat link.** Puts the customer's own chat link on the clipboard, so a person
can send it by another channel. The link is never shown as text on the page, and since
Phase 13 it reaches the browser only where the button shows: for the holder, before any
STOP (`chatLinkFor` in `src/lib/ops/display.ts`). Anyone else's page never carries it.

**The status page** (`/`, Phase 13) shows environments, versions and dependency health
only with a desk session: the customer chat shares the origin. No session goes to sign-in.

## The case timeline (Phase 17)

Every shipment's case keeps an append-only history in `case_events` (`docs/05-data-model.md`),
written **in the same transaction as the change it records**, so the history cannot claim
something that was rolled back. The conversation screen shows it under the case facts,
folded away ("Case history (n events)", a native `<details>`), oldest first, the latest 200.

| Event | Recorded when | Detail |
|---|---|---|
| NDR received | A case is created from the feed or by the evaluator (`CaseRepository`) | none |
| First message sent | The opener is stored (`OutreachService`) | none |
| Customer replied | The bot handles a customer message | none |
| Understood | The message was read | intent, source (rules, AI model, fallback, withheld) |
| Collected | A day, slot or address part is new or changed | action, the **names** of the parts |
| Pincode checked | After the TMS pincode check | ok, invalid, not serviceable, unavailable |
| Read back | The confirmation question is sent | action |
| Customer said yes | The read-back is confirmed and the write recorded | action |
| TMS update saved | The write's outbox row is created (`TmsWriteService`) | action |
| Sent to the TMS | Each attempt starts | action, attempt number |
| TMS did not answer | A 5xx, timeout or rate limit: retried later with the same key | action, HTTP status |
| TMS update not done | A guard or the TMS refused it | action, HTTP status, error code |
| TMS updated | The TMS accepted it | action, `verified` |
| Reminder sent | The one reminder (`NoReplyService`) | none |
| Handed to the desk | Any hand-off | reason (no reply, asked for a person, not understood, pincode checks used, write refused, write stuck, promise blocked, bot failed) |
| Taken over | A desk takeover (`DeskService`) | the person |
| Customer said STOP | STOP is understood | none |
| Closed | The case closes (`CaseRepository.close`, once) | outcome; the person for a desk close |

**Write verification.** `verified` says whether the TMS's own answer to the write shows
the change: the booked day and slot, the address line, pincode and landmark, the prepaid
switch, the RTO status or the opt-out flag (`write_verified` in `app/services/tms_writes.py`).
The comparison happens in memory; only the verdict is stored.

**Only closed values.** A detail is a `CaseEventDetail` (`app/schemas/case_events.py`,
`extra="forbid"`): enums, part names, an HTTP status, an error code that must look like
one (`^[A-Z][A-Z0-9_]{0,63}$`, anything else is stored as `OTHER`), a boolean, a count.
Never the customer's words, name, phone, address, pincode or landmark, a TMS body, a key or
the model's reasoning, so the timeline needs nothing from the retention job. The API sends
only the fields an event carries (no `null`s); the desk refuses a shape it does not know.

## The numbers

`GET /api/v1/ops/metrics` (ops head only), `app/services/ops_metrics.py`:

| Figure | Definition |
|---|---|
| Rescued | Cases closed with `reattempt_booked`, `address_updated` or `prepaid_switched` (Q3 default). |
| LLM cost | All prompt tokens × input price + all output and thinking tokens × output price, per million, over **every** conversation. Exact `Decimal`, rounded to the paisa. |
| Cost per rescued shipment | LLM cost ÷ rescued. Failed conversations cost too, and the rescues carry them (Q4). |
| Median time to rescue | From the failed attempt (`attempted_at`) to the close, over rescued cases. |
| Cases by status, by outcome, LLM calls and tokens | Counts. |
| NDRs received (`cases`) | Every case. The denominator of "% of NDRs". |
| Contacted | Cases whose customer got a first message, from the bot or the desk. The denominator of "% of customers contacted". |
| Resolved | Closed cases, whatever the outcome. |
| Escalated | Conversations a person holds or held (handler `desk`). |
| RTO confirmed | Cases closed with `rto_requested`. |
| Rescued share | Rescued ÷ contacted and rescued ÷ cases, `null` when the denominator is 0. |
| Median time to first contact | From the failed attempt to the first bot or desk message. Target ≤ 30 min. |
| Median time to resolve | From the failed attempt to the close, over closed cases. Target < 2 h. |

**Rescue is a write, not a delivery.** A rescue is a change the TMS accepted; whether the
parcel then arrived is the TMS's to report, and the sandbox reports no deliveries. The page
says "Delivered after a rescue: not available" instead of inventing a figure. A share above
0 never shows as 0% ("under 1%"), nor one below 1 as 100% ("over 99%").

Prices come from `LLM_INR_PER_MILLION_INPUT_TOKENS` and `LLM_INR_PER_MILLION_OUTPUT_TOKENS`
(both or neither; never negative). **Unset, the cost is "unknown", never ₹0:** the page
says which settings to fill in. Fill them from the rates on your provider's bill.
Q4 also proposed a per-message fee: not built, because the web chat costs nothing per
message.

The page leads with the rescued count, then the cost per rescued shipment on a ruler
from ₹0 to ₹15 with a dashed line at ₹10 (the finance line). Below the line the marker
is ink with "Within the ₹10 finance line"; above it the marker turns red, with an icon
and "Above the ₹10 finance line" (never colour alone). "From NDR to outcome" lists each
step with its count and the number it is a share of; "Time to act" puts each median beside
its target with "Met" or "Missed" (icon and word). Outcomes, statuses and AI usage follow
as tables with bars. The times run from the failed attempt, so an NDR that reached us late
brings its wait with it: on the seeded sandbox backlog (hours to days old on arrival) both
targets show as missed, which is the truth about that data, not about new NDRs.

## API

All under `/api/v1/ops`, signed in (`tests/test_route_guards.py`). Errors use the usual
envelope `{"error": {"code", "message", "request_id"}}`.

| Call | Answer |
|---|---|
| `GET /conversations?view=&awb=&brand=&reason_code=&language=&case_status=&cursor=&limit=` | `{items[], next_cursor, counts}`. `view` defaults to `queue`; `limit` 1 to 100 (50); a bad cursor is `422 invalid_cursor`; an unknown reason code, language or status is `422`. The counts follow the filters. |
| `GET /conversations/{id}` | The summary plus case facts, `customer_opted_out`, `stage`, `llm_calls`, `chat_url`, `chat_link_expires_at`, the latest 200 messages (with `author` for staff messages) and `timeline` (the latest 200 events, oldest first: `{kind, occurred_at, actor, detail}`). `404` if unknown. |
| `GET /brands` | `{brands[]}`: the brands that have a conversation, sorted, at most 200. |
| `POST /conversations/{id}/takeover` | `204`. Also "Mark as seen" for an abuse case. |
| `POST /conversations/{id}/messages` | `{text}`: the customer chat's rules (1,000 characters, no NUL). `204`. |
| `POST /conversations/{id}/close` | `204`. |
| `GET /metrics` | The figures above; money as strings (`"8.75"`), `null` when unknown. `403` for a desk user. |
| `GET /brand-policies` | `{brands[]}`: every brand with a case or a saved policy, by name, each `{brand, tone, allowed_actions[], languages[], hand_off_after_unclear, configured, updated_at}` (lists sorted; `configured: false` and `updated_at: null` where the default applies). `403` for a desk user. |
| `PUT /brand-policies` | The whole policy, every field named (`extra` fields refused): `{brand, tone, allowed_actions[], languages[], hand_off_after_unclear}`. `200` with the saved entry; `404 unknown_brand` when no case and no saved policy has that exact name (a typo would apply to nobody); `422` outside the limits (an unknown or STOP action, no language, a hand-off later than 2, a name with control characters). `403` for a desk user. |

## Brand policies (Phase 20)

A brand can only **narrow** what the bot does. Its policy (`app/workflows/brand_policy.py`,
table `brand_policies`, one row per configured brand) has four settings:

| Setting | Default | Effect |
|---|---|---|
| Tone | friendly | Only the greeting of the opener and the reminder: "Hi Asha" or "Dear Asha" ("नमस्ते Asha जी", "Namaste Asha ji", "வணக்கம் Asha அவர்களே"). Every other text is the one reviewed reply. |
| Allowed actions | all four | Re-attempt, address change, prepaid switch, return (RTO). A request for an action left out goes to the desk (`brand_policy` on the timeline), with no read-back and no write. |
| Languages | all four | The opener uses the customer's language if offered, else the first offered one (English first). A customer who writes in another language goes to the desk. |
| Hand off after | 2 unclear messages | 1 or 2. Never more than the global 2. |

Global safety is not a setting, so no brand can switch it off: STOP is always honoured (the
opt-out is no brand action, and the database refuses it in `allowed_actions`); every write is
read back and confirmed; nothing is promised; abuse ends politely; no phone number or address
reaches the LLM. These run before the brand check in `decide`.

The policy is read again for every customer message, every opener and every reminder, and
checked again when a "yes" confirms a read-back: a read-back sent before the ops head took an
action away confirms nothing. Who saved a policy and when is on the row (`updated_by`,
`updated_at`). The table holds no customer data, so retention does not touch it.

## How the pages reach the API

- The browser never sees the session token. `/login` is a Server Action: it signs in
  against the API and sets `rf_desk_session`, an `httpOnly` cookie (`secure` in staging
  and production, `SameSite=Lax`, with the session's own expiry). Sign-out deletes the
  session in the API and the cookie. Sign-in waits up to 10 s for the API
  (`SIGN_IN_TIMEOUT_MS`), other calls 3 s: password checks queue behind the API's hash
  limiter (4 at a time, about 0.16 s each here) when a shift signs in together, and a
  shorter wait would report a sign-in the API completes as "not answering" (Phase 14, seen
  in the browser tests on a loaded machine).
- Pages are Server Components. They read the cookie, call the API with a bearer token
  (`src/lib/ops/backend.ts`) and validate every answer's shape before rendering it
  (`src/lib/ops/types.ts`). An expired session sends you to `/login`.
- Take over, reply, close and mark as seen are Server Actions (POST, Origin checked by
  Next.js). A refusal comes back in words ("A colleague holds this conversation now.")
  and the page refreshes to show why. The draft survives a refusal.
- Data pages answer `Cache-Control: private, no-store`.

## Decisions

| Decision | Alternatives | Why |
|---|---|---|
| Session in an `httpOnly` cookie held by the Next.js server | token in `localStorage`; the browser calls the API | No script can read it, and the API needs no CORS or CSRF for browsers. |
| Server Actions for every change | client `fetch` to route handlers | POST-only with an Origin check out of the box; the token never reaches the browser. |
| Polling refresh (4 s / 10 s / 60 s) | WebSocket, server-sent events | Matches the customer chat; a few seconds is fine for a desk; no connection state. |
| Try-lock: busy = `409`, try again | wait for the bot's lock | The bot may be inside a slow TMS call; a page that hangs looks broken. |
| Abuse cases stay closed when picked up | reopen them for the desk | R-22: abuse ends politely with no write-back. The desk needs to see them (R-34), not continue them. |
| `closed_by_desk` is its own outcome, not a rescue | let the desk pick an outcome | We can't prove a hand-closed case was saved; the rescue count must stay trustworthy (R-32). |
| Audit as authored notes in the thread | a separate event table | The desk reads them where they explain the conversation. |

## Operating it

```bash
# accounts (from backend/): no default users
uv run python -m app.cli.create_ops_user --username asha --role desk
uv run python -m app.cli.manage_ops_user deactivate --username asha     # ends every session
uv run python -m app.cli.manage_ops_user activate --username asha
uv run python -m app.cli.manage_ops_user reset-password --username asha # ends every session
```

## Not in this phase

- An admin screen for accounts (the CLI does it).
- Per-team scoping of conversations: every desk user sees all of them (R-30).
- Reassigning a conversation to a named colleague, internal notes typed by the desk,
  canned replies.
- Delivered-after-rescue (Q3): the sandbox does not report deliveries.
- React component tests: the logic is in tested functions (`src/lib/ops/*.test.ts`), and
  the pages were checked end to end in a real browser against the real API (PROGRESS.md).

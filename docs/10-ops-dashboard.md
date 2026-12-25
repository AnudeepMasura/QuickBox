# 10. Ops dashboard (Phase 9)

The desk sees every conversation, takes one over, replies and closes it. The ops head
also sees how many shipments were rescued and what each rescue cost. Requirements:
R-30 to R-34 in `docs/01-requirements.md`. Ritu: "my team opens a screen, sees every
conversation, can jump in, and I see how many we rescued … what it costs per rescued
shipment. If it's more than ten rupees I need a story for finance."

## Pages

| Page | Who | What |
|---|---|---|
| `/login` | anyone | Username and password. A failure keeps the username in the field. |
| `/desk` | desk, ops head | The list: tabs, search by AWB, older pages. Refreshes every 10 s. |
| `/desk/<conversation id>` | desk, ops head | The list beside the conversation: case slip, thread with desk notes, actions. Refreshes every 4 s. On a narrow screen only the conversation shows, with a link back. |
| `/metrics` | ops head | The numbers. A desk user sees "Only the ops head sees these numbers." Refreshes every 60 s. |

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

## The numbers

`GET /api/v1/ops/metrics` (ops head only), `app/services/ops_metrics.py`:

| Figure | Definition |
|---|---|
| Rescued | Cases closed with `reattempt_booked`, `address_updated` or `prepaid_switched` (Q3 default). |
| LLM cost | All prompt tokens × input price + all output and thinking tokens × output price, per million, over **every** conversation. Exact `Decimal`, rounded to the paisa. |
| Cost per rescued shipment | LLM cost ÷ rescued. Failed conversations cost too, and the rescues carry them (Q4). |
| Median time to rescue | From the failed attempt (`attempted_at`) to the close, over rescued cases. |
| Cases by status, by outcome, LLM calls and tokens | Counts. |

Prices come from `LLM_INR_PER_MILLION_INPUT_TOKENS` and `LLM_INR_PER_MILLION_OUTPUT_TOKENS`
(both or neither; never negative). **Unset, the cost is "unknown", never ₹0:** the page
says which settings to fill in. Fill them from the rates on your provider's bill.
Q4 also proposed a per-message fee: not built, because the web chat costs nothing per
message.

The page leads with the rescued count, then the cost per rescued shipment on a ruler
from ₹0 to ₹15 with a dashed line at ₹10 (the finance line). Below the line the marker
is ink with "Within the ₹10 finance line"; above it the marker turns red, with an icon
and "Above the ₹10 finance line" (never colour alone). Outcomes, statuses and AI usage follow as tables with bars.

## API

All under `/api/v1/ops`, signed in (`tests/test_route_guards.py`). Errors use the usual
envelope `{"error": {"code", "message", "request_id"}}`.

| Call | Answer |
|---|---|
| `GET /conversations?view=&awb=&cursor=&limit=` | `{items[], next_cursor, counts}`. `view` defaults to `queue`; `limit` 1 to 100 (50); a bad cursor is `422 invalid_cursor`. |
| `GET /conversations/{id}` | The summary plus case facts, `customer_opted_out`, `stage`, `llm_calls`, `chat_url`, `chat_link_expires_at` and the latest 200 messages (with `author` for staff messages). `404` if unknown. |
| `POST /conversations/{id}/takeover` | `204`. Also "Mark as seen" for an abuse case. |
| `POST /conversations/{id}/messages` | `{text}`: the customer chat's rules (1,000 characters, no NUL). `204`. |
| `POST /conversations/{id}/close` | `204`. |
| `GET /metrics` | The figures above; money as strings (`"8.75"`), `null` when unknown. `403` for a desk user. |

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

# 09. Customer chat (Phase 8)

The customer's side of a rescue: a WhatsApp-style web page that opens from a link, in the
customer's language (English, Hindi, Hinglish, Tamil). The pilot has no real WhatsApp or
SMS channel (`docs/04` A1). A deployment would send the link with the first message; the
pilot gets it from a CLI command or from the desk's "Copy chat link" button (Phase 9).

## How a message travels

```mermaid
sequenceDiagram
    participant B as Customer's browser
    participant N as Next.js server (/api/chat)
    participant A as FastAPI (/api/v1/chat)
    participant DB as Postgres
    B->>N: POST /api/chat/messages, X-Chat-Token
    N->>A: POST /api/v1/chat/messages, X-Chat-Token
    A->>A: link valid? not expired? under the rate limit?
    A->>DB: store the customer message
    A-->>N: 202
    N-->>B: 202
    A->>A: background: ConversationService.drain()
    A->>DB: bot reply (send_bot_message), maybe a TMS write
    loop every 1.5 to 15 s
        B->>N: GET /api/chat/conversation
        N->>A: GET /api/v1/chat/conversation
        A-->>B: language, brand, status, latest messages
    end
```

- The browser only talks to the Next.js server; `BACKEND_URL` and the backend stay private.
- The API answers each message in the background, right after the response. If that run
  fails or the process dies, the worker's `recover()` answers it within about three minutes
  (`STALE_MESSAGE_AFTER` plus one recovery interval). Without `TMS_API_KEY` the API cannot
  answer at all: it stores the message and logs a warning at start-up.
- The page polls: every 1.5 s while the bot owes a reply, 4 s otherwise, 15 s when the chat
  is closed or the tab hidden. It refetches the latest messages each time instead of asking
  for "messages after id N": a message whose transaction commits late would otherwise be
  skipped for good.

## The chat link

`http://<FRONTEND_URL>/chat#<token>`. The token is the conversation id plus a 128-bit HMAC
of it, in unpadded URL-safe base64 (43 characters). The code is in `app/security/chat_links.py`.

| Property | How |
|---|---|
| Unguessable | 128-bit MAC, compared in constant time. A made-up or altered token answers 404, the same as a missing one. |
| Never in a log | The token sits in the URL **fragment**, which a browser never sends to a server: not to ours, not to a proxy, not in a `Referer`. From the page to the backend it travels in the `X-Chat-Token` header, never in a path. |
| Its own key | The MAC key is derived from `SECRET_KEY` for this one purpose (`rescueflow:chat-link:v1`), so no other HMAC made with `SECRET_KEY` can pass as a link. |
| Expires | `CHAT_LINK_TTL_DAYS` (default 7, at most 30) after the conversation opened: 410 after that. |
| Shown again | Derived, not stored: the same conversation always gets the same link. |
| Revoked | Only all at once: rotate `SECRET_KEY` (or bump the purpose version), and every open chat link stops working. |

Whoever holds a link can read that conversation and write to it until it expires. A
forwarded link is the main residual risk (see `docs/08-security.md`).

## Backend API

Public routes, guarded by the link (`tests/test_route_guards.py` lists them separately from
the ops routes, and checks that both answer 404 without a valid link).

| Route | Answers |
|---|---|
| `GET /api/v1/chat/conversation` | `200 {language, brand, status, messages[]}`. `status` is `bot`, `desk` (a person took over) or `closed` (case closed, or the customer is on the opt-out list). `messages` holds the latest 200 customer, bot and desk messages, oldest first. Desk notes (SYSTEM) are never included. Desk replies (Phase 9) are labelled "Dellivery support" in the customer's language, never with the person's name. |
| `POST /api/v1/chat/messages` `{"text": ...}` | `202` with no body. `422` for a blank text, more than 1,000 characters, a NUL character, a lone surrogate or an unknown field; the error never echoes the text. `429` + `Retry-After` past `CHAT_MAX_MESSAGES_PER_MINUTE` (default 8 per conversation, in Redis). |
| Either, without a valid link | `404` (`not_found`); `410` (`gone`) once expired. The link is checked before the body is **validated**: a stranger learns nothing about the request format. FastAPI does **read** a JSON body before the link check, so the API reads at most 16 KiB of any body (`413`, Phase 13). |

The rate limit protects what every customer shares: the TMS budget (30 requests a minute;
an address message can cost a pincode check) and the LLM. The LLM also has its own cap per
conversation (`LLM_MAX_CALLS_PER_CONVERSATION`).

## Frontend

| Path | What |
|---|---|
| `/chat` | Static page (`app/chat/`); `ChatRoom` reads the token from the fragment in the browser. Headers: `Referrer-Policy: no-referrer`, `X-Robots-Tag: noindex, nofollow`, plus `X-Frame-Options: DENY` and `nosniff` on every page. |
| `/api/chat/conversation`, `/api/chat/messages` | Route Handlers (backend-for-frontend). They check the token's shape and the body (at most 8 KiB, read with a byte cap) before calling the backend, and answer with a short code only (`not_found`, `expired`, `rate_limited`, `invalid`, `unavailable`) and `Cache-Control: no-store`. The conversation is rebuilt from the fields the chat shows (language, brand, status; sender, body and time per message), so a field the backend adds later stays on the server (Phase 13). |

The page's own words (header, status line, placeholder, errors) are in
`src/lib/chat/copy.ts`, in all four languages. Times and dates are shown in IST, like the
bot's dates. Hindi and Tamil use the Mukta / Mukta Malar fonts; only the Latin subset is
preloaded. Enter sends and Shift+Enter starts a new line, but not while an input method is
composing: Hindi and Tamil keyboards confirm a word with Enter.

## Getting a link

```bash
cd backend
uv run python -m app.cli.chat_link --awb <AWB>
# http://localhost:3000/chat#<token>  (in_progress)
```

One line per conversation about that shipment, newest first. Treat the output like a
password.

## Design decisions

| Decision | Alternatives | Why |
|---|---|---|
| HMAC-derived link | random token stored as a hash | Nothing to store or leak, and the link can be shown again. The price: no per-link revocation (accepted; expiry bounds it). |
| Token in the URL fragment | in the path (`/chat/<token>`) | Paths reach access logs, proxies and `Referer` headers; fragments never leave the browser. |
| Token in a header to the backend | in the path or query | Same reason: our access log records paths. |
| The API answers in a background task | a queue to the worker | Simplest, with no added latency; `recover()` already catches what a crash drops. The price: the API process needs the TMS and LLM keys too. |
| Polling | WebSocket, server-sent events | Works through every proxy and on flaky mobile data, with no connection state; a few seconds of delay is fine for a delivery chat. |
| Refetch the latest 200 messages each poll | a cursor ("after id N") | Message ids are taken at insert, but transactions commit out of order: a cursor can skip a message for good. |
| Next.js route handlers in front of the API | the browser calls the API | The backend needs no public address or CORS for customers, and `BACKEND_URL` stays server-only. |

## Not in this phase

- Sending the link by SMS or WhatsApp (out of scope for the pilot; `docs/01`).
- A Content-Security-Policy for the pages (needs nonces and dynamic rendering): Phase 13.
- Native-speaker review of the page's Hindi and Tamil text, with the bot templates.
- Request-size limits on the API itself: the reverse proxy, Phase 14.

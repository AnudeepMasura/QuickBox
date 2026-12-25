/**
 * What the chat's Route Handlers answer the browser (src/app/api/chat). The browser
 * only ever talks to this server; BACKEND_URL and the backend itself stay private.
 *
 * Errors carry a short code for the page to branch on, nothing else: no backend
 * detail ever reaches the customer's browser.
 */

import type { ConversationOutcome, SendOutcome } from "@/lib/chat/backend";
import type { ChatConversation } from "@/lib/chat/types";

// A message is at most 1000 characters: 4 bytes each in UTF-8, 6 if a client
// escapes them as \uXXXX, plus the JSON around it. Anything bigger is not a message.
export const MAX_REQUEST_BYTES = 8 * 1024;

const NO_STORE = { "Cache-Control": "no-store" };

type ErrorCode = "not_found" | "expired" | "rate_limited" | "invalid" | "unavailable";

const STATUS: Record<ErrorCode, number> = {
  not_found: 404,
  expired: 410,
  rate_limited: 429,
  invalid: 400,
  unavailable: 502,
};

function errorResponse(code: ErrorCode, headers: Record<string, string> = {}): Response {
  return Response.json({ error: code }, { status: STATUS[code], headers: { ...NO_STORE, ...headers } });
}

// Rebuilt field by field: the type guard that checked the backend's answer does not
// remove extra fields, and anything the backend adds later stays on this server.
function shownToCustomer(conversation: ChatConversation): ChatConversation {
  return {
    language: conversation.language,
    brand: conversation.brand,
    status: conversation.status,
    messages: conversation.messages.map(({ sender, body, sent_at }) => ({ sender, body, sent_at })),
  };
}

export function conversationResponse(outcome: ConversationOutcome): Response {
  if (outcome.kind === "ok") {
    return Response.json(shownToCustomer(outcome.conversation), { headers: NO_STORE });
  }
  return errorResponse(outcome.kind);
}

export function sendResponse(outcome: SendOutcome): Response {
  switch (outcome.kind) {
    case "accepted":
      return new Response(null, { status: 202, headers: NO_STORE });
    case "rate_limited":
      return errorResponse("rate_limited", { "Retry-After": String(outcome.retryAfter) });
    default:
      return errorResponse(outcome.kind);
  }
}

/** The `text` of a `{"text": "..."}` body, or null for anything else (or anything too big). */
export async function readMessageText(request: Request): Promise<string | null> {
  const declared = Number(request.headers.get("content-length") ?? "0");
  if (declared > MAX_REQUEST_BYTES) return null;
  const raw = await readAtMost(request, MAX_REQUEST_BYTES);
  if (raw === null) return null;
  let body: unknown;
  try {
    body = JSON.parse(raw);
  } catch {
    return null;
  }
  if (typeof body !== "object" || body === null || Array.isArray(body)) return null;
  const text: unknown = (body as Record<string, unknown>).text;
  return typeof text === "string" ? text : null;
}

// Content-Length can be missing (chunked) or wrong: count the bytes as they arrive.
async function readAtMost(request: Request, limit: number): Promise<string | null> {
  if (request.body === null) return "";
  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > limit) {
      await reader.cancel();
      return null;
    }
    chunks.push(value);
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    return null;
  }
}

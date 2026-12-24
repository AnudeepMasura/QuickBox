/**
 * Server-side calls to the backend's customer chat (Route Handlers only: they run
 * on the Next.js server, where BACKEND_URL is known and the backend reachable).
 *
 * The token travels in a header to the backend, never in a path: paths reach
 * access logs.
 */

import { ApiError, type ApiClient } from "@/lib/api/client";
import {
  cleanMessageText,
  isChatConversation,
  isChatToken,
  type ChatConversation,
} from "@/lib/chat/types";

export const BACKEND_CONVERSATION_PATH = "/api/v1/chat/conversation";
export const BACKEND_MESSAGES_PATH = "/api/v1/chat/messages";
export const CHAT_LINK_HEADER = "X-Chat-Token";
// When a 429 names no usable wait: the backend's window is one minute.
export const DEFAULT_RETRY_AFTER_SECONDS = 60;

export type ConversationOutcome =
  | { kind: "ok"; conversation: ChatConversation }
  | { kind: "not_found" }
  | { kind: "expired" }
  | { kind: "unavailable" };

export type SendOutcome =
  | { kind: "accepted" }
  | { kind: "not_found" }
  | { kind: "expired" }
  | { kind: "rate_limited"; retryAfter: number }
  | { kind: "invalid" }
  | { kind: "unavailable" };

const HTTP_ACCEPTED = 202;
const HTTP_NOT_FOUND = 404;
const HTTP_GONE = 410;
const HTTP_UNPROCESSABLE = 422;
const HTTP_TOO_MANY_REQUESTS = 429;

function linkHeaders(token: string): { headers: Record<string, string> } {
  return { headers: { [CHAT_LINK_HEADER]: token } };
}

export async function getConversation(
  client: ApiClient,
  token: string,
): Promise<ConversationOutcome> {
  // Anything else is not ours: no reason to spend a backend request on it.
  if (!isChatToken(token)) return { kind: "not_found" };
  let response;
  try {
    response = await client.get(BACKEND_CONVERSATION_PATH, linkHeaders(token));
  } catch (error) {
    if (error instanceof ApiError) return { kind: "unavailable" };
    throw error;
  }
  if (response.status === HTTP_NOT_FOUND) return { kind: "not_found" };
  if (response.status === HTTP_GONE) return { kind: "expired" };
  if (response.status === 200 && isChatConversation(response.body)) {
    return { kind: "ok", conversation: response.body };
  }
  return { kind: "unavailable" };
}

export async function sendMessage(
  client: ApiClient,
  token: string,
  raw: string,
): Promise<SendOutcome> {
  if (!isChatToken(token)) return { kind: "not_found" };
  const text = cleanMessageText(raw);
  if (text === null) return { kind: "invalid" };
  let response;
  try {
    response = await client.post(BACKEND_MESSAGES_PATH, { text }, linkHeaders(token));
  } catch (error) {
    if (error instanceof ApiError) return { kind: "unavailable" };
    throw error;
  }
  switch (response.status) {
    case HTTP_ACCEPTED:
      return { kind: "accepted" };
    case HTTP_NOT_FOUND:
      return { kind: "not_found" };
    case HTTP_GONE:
      return { kind: "expired" };
    case HTTP_UNPROCESSABLE:
      return { kind: "invalid" };
    case HTTP_TOO_MANY_REQUESTS:
      return { kind: "rate_limited", retryAfter: retryAfterSeconds(response.headers) };
    default:
      return { kind: "unavailable" };
  }
}

function retryAfterSeconds(headers: Headers): number {
  const seconds = Number.parseInt(headers.get("retry-after") ?? "", 10);
  return Number.isFinite(seconds) && seconds > 0 ? seconds : DEFAULT_RETRY_AFTER_SECONDS;
}

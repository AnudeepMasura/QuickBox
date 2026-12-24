/**
 * The chat page's calls, from the browser to this Next.js server (never to the
 * backend directly). The token goes in a header, like everywhere else.
 */

import { isChatConversation, type ChatConversation } from "@/lib/chat/types";

export const CHAT_CONVERSATION_URL = "/api/chat/conversation";
export const CHAT_MESSAGES_URL = "/api/chat/messages";
const CHAT_LINK_HEADER = "X-Chat-Token";
// Mobile data can be slow; past this, show "can't reach us" and try again later.
const REQUEST_TIMEOUT_MS = 10000;

export type LoadResult =
  | { kind: "ok"; conversation: ChatConversation }
  | { kind: "not_found" }
  | { kind: "expired" }
  | { kind: "offline" };

export type SendResult =
  | { kind: "sent" }
  | { kind: "not_found" }
  | { kind: "expired" }
  | { kind: "rate_limited" }
  | { kind: "invalid" }
  | { kind: "offline" };

export async function loadConversation(
  token: string,
  fetchImpl: typeof fetch = fetch,
): Promise<LoadResult> {
  try {
    const response = await fetchImpl(CHAT_CONVERSATION_URL, {
      method: "GET",
      headers: { [CHAT_LINK_HEADER]: token, Accept: "application/json" },
      cache: "no-store",
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
    if (response.status === 404) return { kind: "not_found" };
    if (response.status === 410) return { kind: "expired" };
    if (response.status !== 200) return { kind: "offline" };
    const body: unknown = await response.json();
    return isChatConversation(body) ? { kind: "ok", conversation: body } : { kind: "offline" };
  } catch {
    // No network, a timeout or a body that is not JSON: all mean "try again later".
    return { kind: "offline" };
  }
}

const SEND_RESULTS: Record<number, SendResult> = {
  202: { kind: "sent" },
  400: { kind: "invalid" },
  404: { kind: "not_found" },
  410: { kind: "expired" },
  429: { kind: "rate_limited" },
};

export async function postChatMessage(
  token: string,
  text: string,
  fetchImpl: typeof fetch = fetch,
): Promise<SendResult> {
  try {
    const response = await fetchImpl(CHAT_MESSAGES_URL, {
      method: "POST",
      headers: { [CHAT_LINK_HEADER]: token, "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
      cache: "no-store",
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
    return SEND_RESULTS[response.status] ?? { kind: "offline" };
  } catch {
    return { kind: "offline" };
  }
}

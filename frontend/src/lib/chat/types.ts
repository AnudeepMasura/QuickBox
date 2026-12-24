/**
 * The customer chat, as the browser sees it. Mirrors backend/app/schemas/chat.py
 * (ChatConversationOut). The backend is a separate deploy: never trust its payload
 * without checking it here first.
 */

export const CHAT_LANGUAGES = ["en", "hi", "hinglish", "ta"] as const;
export type ChatLanguage = (typeof CHAT_LANGUAGES)[number];

export const CHAT_STATUSES = ["bot", "desk", "closed"] as const;
export type ChatStatus = (typeof CHAT_STATUSES)[number];

// Desk notes ("system") never leave the backend; refuse them if one ever does.
export const CHAT_SENDERS = ["customer", "bot", "desk"] as const;
export type ChatSender = (typeof CHAT_SENDERS)[number];

// Same limit as the backend (MAX_CHAT_MESSAGE_CHARS): checked here first so a
// customer learns it before sending, not from an error.
export const MAX_CHAT_MESSAGE_CHARS = 1000;

export interface ChatMessage {
  sender: ChatSender;
  body: string;
  sent_at: string;
}

export interface ChatConversation {
  language: ChatLanguage;
  brand: string;
  status: ChatStatus;
  messages: ChatMessage[];
}

/**
 * The text as the backend will store it (ChatMessageIn), or null if it would
 * refuse it: empty, too long, or holding a character Postgres cannot store.
 */
export function cleanMessageText(raw: string): string | null {
  const text = raw.trim();
  // Spread counts code points, like Python's len(): an emoji is one character.
  if (text === "" || [...text].length > MAX_CHAT_MESSAGE_CHARS || text.includes("\u0000")) {
    return null;
  }
  try {
    encodeURIComponent(text); // throws on a lone surrogate, in every browser
  } catch {
    return null;
  }
  return text;
}

// The signed link's token (backend/app/security/chat_links.py): 32 bytes in
// unpadded URL-safe base64.
const CHAT_TOKEN = /^[A-Za-z0-9_-]{43}$/;

export function isChatToken(value: string): boolean {
  return CHAT_TOKEN.test(value);
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isOneOf<T extends string>(options: readonly T[], value: unknown): value is T {
  return typeof value === "string" && (options as readonly string[]).includes(value);
}

function isChatMessage(value: unknown): value is ChatMessage {
  return (
    isRecord(value) &&
    isOneOf(CHAT_SENDERS, value.sender) &&
    typeof value.body === "string" &&
    typeof value.sent_at === "string" &&
    !Number.isNaN(Date.parse(value.sent_at))
  );
}

export function isChatConversation(value: unknown): value is ChatConversation {
  return (
    isRecord(value) &&
    isOneOf(CHAT_LANGUAGES, value.language) &&
    typeof value.brand === "string" &&
    isOneOf(CHAT_STATUSES, value.status) &&
    Array.isArray(value.messages) &&
    value.messages.every(isChatMessage)
  );
}

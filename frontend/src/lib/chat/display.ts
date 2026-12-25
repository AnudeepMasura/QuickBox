/** Pure helpers behind the chat page: what to show, and when to look again. */

import { isChatToken, type ChatMessage, type ChatSender, type ChatStatus } from "@/lib/chat/types";

// The bot answers in a few seconds (one LLM call at most); poll quickly meanwhile.
export const FAST_POLL_MS = 1500;
export const POLL_MS = 4000;
// Closed chats and hidden tabs: someone may still write, but nobody is waiting.
export const IDLE_POLL_MS = 15000;
// Past this the bot is not coming (it handed the message to a person, or failed):
// stop pretending it is typing.
export const TYPING_TIMEOUT_MS = 45000;
// Customers, couriers and the bot's day words ("Thursday 24 December") are all in
// India: times read the same on every phone, wherever it thinks it is.
export const DISPLAY_TIME_ZONE = "Asia/Kolkata";

/** The token lives in the URL fragment, which the browser never sends to a server. */
export function tokenFromHash(hash: string): string | null {
  const token = hash.startsWith("#") ? hash.slice(1) : "";
  return isChatToken(token) ? token : null;
}

export interface DayGroup<T extends { sent_at: string } = ChatMessage> {
  key: string;
  label: string;
  messages: T[];
}

/** Consecutive messages of one calendar day, in `timeZone`, labelled like "24 December". */
// Generic: the desk's thread uses it too, with internal notes among the messages.
export function groupByDay<T extends { sent_at: string }>(
  messages: T[],
  locale: string,
  timeZone: string,
): DayGroup<T>[] {
  const dayKey = new Intl.DateTimeFormat("en-CA", { timeZone, dateStyle: "short" });
  const dayLabel = new Intl.DateTimeFormat(locale, { timeZone, day: "numeric", month: "long" });
  const groups: DayGroup<T>[] = [];
  for (const message of messages) {
    const sentAt = new Date(message.sent_at);
    const key = dayKey.format(sentAt);
    const last = groups.at(-1);
    if (last && last.key === key) {
      last.messages.push(message);
    } else {
      groups.push({ key, label: dayLabel.format(sentAt), messages: [message] });
    }
  }
  return groups;
}

export function formatTime(sentAt: string, locale: string, timeZone: string): string {
  return new Intl.DateTimeFormat(locale, { timeZone, hour: "numeric", minute: "2-digit" }).format(
    new Date(sentAt),
  );
}

export interface TypingInput {
  status: ChatStatus;
  lastSender: ChatSender | undefined;
  /**
   * A message was sent from this page and its reply has not come yet. Set by the
   * page and cleared after TYPING_TIMEOUT_MS on the phone's own clock: the server's
   * clock and the phone's may disagree by minutes.
   */
  awaitingReply: boolean;
}

export function showTyping({ status, lastSender, awaitingReply }: TypingInput): boolean {
  return status === "bot" && lastSender === "customer" && awaitingReply;
}

export interface PollInput {
  status: ChatStatus;
  awaitingReply: boolean;
  hidden: boolean;
}

export function nextPollDelay({ status, awaitingReply, hidden }: PollInput): number {
  if (hidden || status === "closed") return IDLE_POLL_MS;
  if (status === "bot" && awaitingReply) return FAST_POLL_MS;
  return POLL_MS;
}

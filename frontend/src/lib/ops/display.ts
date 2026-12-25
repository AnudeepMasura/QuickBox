/** Pure helpers behind the desk pages: plain-English labels, money, time, who holds what. */

import { DISPLAY_TIME_ZONE } from "@/lib/chat/display";
import type { ChatLanguage } from "@/lib/chat/types";
import type { ActionOutcome, DeskConflict, SignInOutcome } from "@/lib/ops/backend";
import { MAX_PASSWORD_LENGTH } from "@/lib/ops/backend";
import { MAX_CHAT_MESSAGE_CHARS } from "@/lib/chat/types";
import type {
  CaseOutcome,
  CaseStatus,
  ConversationSummary,
  ConversationView,
  ReasonCode,
} from "@/lib/ops/types";

// Ritu's line in the kickoff: above ten rupees per rescue, finance asks questions.
export const FINANCE_LINE_INR = 10;
// The cost ruler runs a little past the line, so "over" is visibly over.
export const COST_RULER_MAX_INR = 15;

const MINUTES_PER_HOUR = 60;
const MINUTES_PER_DAY = 24 * MINUTES_PER_HOUR;
const MS_PER_MINUTE = 60_000;

export const VIEW_LABELS: Record<ConversationView, { short: string; long: string }> = {
  queue: { short: "Waiting", long: "Waiting for a person" },
  mine: { short: "Mine", long: "Conversations I hold" },
  bot: { short: "Bot", long: "The bot is handling these" },
  closed: { short: "Closed", long: "Closed cases" },
  all: { short: "All", long: "Every conversation" },
};

export const REASON_LABELS: Record<ReasonCode, string> = {
  CUSTOMER_NOT_REACHABLE: "Customer not reachable",
  ADDRESS_ISSUE: "Address problem",
  FUTURE_DELIVERY_REQUESTED: "Asked for a later day",
  CUSTOMER_REFUSED: "Customer refused",
  COD_NOT_READY: "Cash not ready",
};

export const LANGUAGE_LABELS: Record<ChatLanguage, string> = {
  en: "English",
  hi: "Hindi",
  hinglish: "Hinglish",
  ta: "Tamil",
};

export const STATUS_LABELS: Record<CaseStatus, string> = {
  pending: "Not contacted yet",
  in_progress: "In conversation",
  handed_off: "With the desk",
  closed: "Closed",
};

export const OUTCOME_LABELS: Record<CaseOutcome, string> = {
  reattempt_booked: "Re-attempt booked",
  address_updated: "Address updated",
  prepaid_switched: "Switched to prepaid",
  rto_requested: "Return to seller",
  opted_out: "Customer said STOP",
  ended_politely: "Ended politely",
  suppressed: "Not messaged (opted out earlier)",
  closed_by_desk: "Closed by the desk",
};

const CONFLICT_MESSAGES: Record<DeskConflict, string> = {
  conversation_busy: "The bot is answering this customer right now. Try again in a few seconds.",
  case_closed: "This case is already closed.",
  not_your_conversation: "A colleague holds this conversation now. Take it over to reply.",
  customer_opted_out: "The customer said STOP. They cannot be messaged again.",
};

export function conflictMessage(code: DeskConflict): string {
  return CONFLICT_MESSAGES[code];
}

const SECONDS_PER_MINUTE = 60;

export function signInMessage(outcome: Exclude<SignInOutcome, { kind: "ok" }>): string {
  switch (outcome.kind) {
    case "refused":
      // The same words whether the name or the password was wrong: no hint for a guesser.
      return "Wrong username or password.";
    case "invalid":
      return `Enter your username and a password of up to ${MAX_PASSWORD_LENGTH} characters.`;
    case "throttled": {
      const minutes = Math.max(1, Math.ceil(outcome.retryAfter / SECONDS_PER_MINUTE));
      return `Too many tries. Wait ${minutes} ${minutes === 1 ? "minute" : "minutes"}, then try again.`;
    }
    case "unavailable":
      return "Sign-in is not answering right now. Try again in a minute.";
  }
}

export type ActionResult =
  | { kind: "done" }
  | { kind: "sign_in" }
  /** stale: the conversation may have changed under us, so show it afresh. */
  | { kind: "refused"; message: string; stale: boolean };

export function actionResult(outcome: ActionOutcome): ActionResult {
  switch (outcome.kind) {
    case "ok":
      return { kind: "done" };
    case "unauthorized":
      return { kind: "sign_in" };
    case "conflict":
      return { kind: "refused", message: conflictMessage(outcome.code), stale: true };
    case "not_found":
      return { kind: "refused", message: "This conversation no longer exists.", stale: true };
    case "invalid":
      return { kind: "refused", message: `Write a message of 1 to ${MAX_CHAT_MESSAGE_CHARS} characters.`, stale: false };
    case "unavailable":
      // A timeout can come after the backend acted: never claim nothing happened.
      return {
        kind: "refused",
        message: "RescueFlow did not answer. Check the conversation before you try again.",
        stale: true,
      };
  }
}

/**
 * What the desk can do with a conversation, seen by `me`. "review": the bot ended
 * the case after abuse and nobody at the desk has looked at it yet (R-34).
 */
export type DeskState = "bot" | "queue" | "review" | "mine" | "colleague" | "closed";

export function deskState(
  conversation: Pick<ConversationSummary, "handler" | "desk_user" | "case_status" | "outcome">,
  me: string,
): DeskState {
  if (conversation.case_status === "closed") {
    // Mirrors the backend's queue rule: picking it up sets desk_user, nothing else.
    const unseen = conversation.outcome === "ended_politely" && conversation.desk_user === null;
    return unseen ? "review" : "closed";
  }
  if (conversation.handler === "bot") return "bot";
  if (conversation.desk_user === null) return "queue";
  return conversation.desk_user === me ? "mine" : "colleague";
}

/**
 * The chat link opens the customer's chat for anyone who has it, so it goes to the
 * browser only where the copy button shows: the holder, before any STOP.
 */
export function chatLinkFor(state: DeskState, optedOut: boolean, url: string): string | null {
  return state === "mine" && !optedOut ? url : null;
}

/** Put in a switch's default: a new DeskState then fails the typecheck instead of rendering nothing. */
export function unhandledState(state: never): never {
  throw new Error(`Unhandled desk state: ${String(state)}`);
}

const INDIAN_GROUPING = new Intl.NumberFormat("en-IN");

/** Rupees from the backend's exact decimal string ("1234.50"): no float rounding. */
export function formatInr(value: string): string {
  const [rupees = "0", paise = "00"] = value.split(".");
  return `₹${INDIAN_GROUPING.format(BigInt(rupees))}.${paise}`;
}

export function formatMinutes(minutes: number): string {
  const total = Math.max(0, Math.round(minutes));
  if (total < MINUTES_PER_HOUR) return `${total} min`;
  if (total < MINUTES_PER_DAY) {
    const rest = total % MINUTES_PER_HOUR;
    return `${Math.floor(total / MINUTES_PER_HOUR)} h${rest ? ` ${rest} min` : ""}`;
  }
  const hours = Math.floor((total % MINUTES_PER_DAY) / MINUTES_PER_HOUR);
  return `${Math.floor(total / MINUTES_PER_DAY)} d${hours ? ` ${hours} h` : ""}`;
}

/** How long ago, for "waiting since". The two clocks may disagree a little. */
export function formatSince(iso: string, now: Date): string {
  const minutes = (now.getTime() - Date.parse(iso)) / MS_PER_MINUTE;
  return minutes < 1 ? "just now" : formatMinutes(Math.floor(minutes));
}

const CLOCK = new Intl.DateTimeFormat("en-GB", {
  timeZone: DISPLAY_TIME_ZONE,
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});

/** "24 Dec, 10:15" in India time: the desk, the couriers and the customers are all there. */
export function formatClock(iso: string): string {
  const parts = Object.fromEntries(CLOCK.formatToParts(new Date(iso)).map((part) => [part.type, part.value]));
  return `${parts.day} ${parts.month}, ${parts.hour}:${parts.minute}`;
}

// The modes the TMS has shown us (OBS in docs/03-tms-api.md). Anything else is
// shown as the TMS wrote it rather than guessed at.
const PAYMENT_LABELS: Record<string, (amount: string) => string> = {
  COD: (amount) => `Cash on delivery, ${amount}`,
  PREPAID_PENDING: (amount) => `Prepaid link sent, ${amount} due`,
};

export function paymentLabel(mode: string, codAmountInr: number): string {
  const label = Object.hasOwn(PAYMENT_LABELS, mode) ? PAYMENT_LABELS[mode] : undefined;
  return label ? label(`₹${INDIAN_GROUPING.format(codAmountInr)}`) : mode;
}

/** Where a cost sits on a ruler from ₹0 to `max`, from 0 to 1. */
export function costRulerPosition(value: string, max: number): number {
  return Math.min(1, Math.max(0, Number(value) / max));
}

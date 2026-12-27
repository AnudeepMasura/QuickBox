/** Pure helpers behind the desk pages: plain-English labels, money, time, who holds what. */

import { DISPLAY_TIME_ZONE } from "@/lib/chat/display";
import type { ChatLanguage } from "@/lib/chat/types";
import type { ActionOutcome, DeskConflict, SignInOutcome } from "@/lib/ops/backend";
import { MAX_PASSWORD_LENGTH } from "@/lib/ops/backend";
import { MAX_CHAT_MESSAGE_CHARS } from "@/lib/chat/types";
import type {
  BrandAction,
  CaseOutcome,
  CaseStatus,
  ConversationSummary,
  ConversationView,
  DraftPart,
  EscalationReason,
  Intent,
  IntentSource,
  PincodeResult,
  ReasonCode,
  TimelineDetail,
  TimelineEvent,
  TmsAction,
  Tone,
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

const ACTION_LABELS: Record<TmsAction, string> = {
  reattempt: "re-attempt",
  address_update: "address change",
  payment_mode: "switch to prepaid",
  rto: "return to seller",
  opt_out: "opt-out",
};

const INTENT_LABELS: Record<Intent, string> = {
  reschedule: "wants a new delivery day",
  address_change: "wants to change the address",
  pay_online: "wants to pay online",
  return_order: "wants to return the order",
  opt_out: "said STOP",
  confirm: "said yes",
  deny: "said no",
  abuse: "abusive message",
  off_topic: "off topic",
  asks_discount_or_refund: "asks for a discount or refund",
  wants_human: "wants a person",
  unclear: "not clear",
};

const SOURCE_LABELS: Record<IntentSource, string> = {
  rules: "Read by the rules",
  llm: "Read by the AI model, from the masked text",
  fallback: "The AI model was off or did not answer",
  withheld: "Read locally: the message holds an address, so it never went to the AI model",
};

const PART_LABELS: Record<DraftPart, string> = {
  date: "day",
  slot: "time slot",
  line1: "address",
  landmark: "landmark",
  pincode: "pincode",
};

const PINCODE_LABELS: Record<PincodeResult, string> = {
  ok: "Valid, and the courier delivers there",
  invalid: "Not a valid pincode",
  not_serviceable: "Valid, but the courier does not deliver there",
  unavailable: "The check did not go through",
};

const ESCALATION_LABELS: Record<EscalationReason, string> = {
  no_reply: "No reply after the reminder",
  asked_for_a_person: "The customer asked for a person",
  not_understood: "The bot could not understand the customer",
  pincode_checks_used: "Too many pincodes that could not be used",
  write_refused: "The TMS refused the update",
  write_stuck: "The TMS update did not go through",
  promise_blocked: "A reply was held back: it read like a promise",
  bot_failed: "The bot failed to answer",
  brand_policy: "The brand's policy leaves this to a person",
};

// Codes our write service records (backend/app/services/tms_writes.py); anything else is shown as is.
const WRITE_ERROR_LABELS: Record<string, string> = {
  GUARD_ALREADY_SCHEDULED: "A re-attempt was already booked",
  GUARD_DATE_NOT_BOOKABLE: "The day can no longer be booked",
  GUARD_NOT_COD: "The order is not cash on delivery",
  GUARD_OPTED_OUT: "The customer said STOP",
  GUARD_RTO_CONFIRMED: "A return to seller is already confirmed",
  // The write may have gone through: the answer was unreadable, not a refusal.
  PROTOCOL_ERROR: "The TMS answer could not be read: check the shipment in the TMS",
  SUPERSEDED: "Replaced by a newer request",
};

export interface TimelineText {
  title: string;
  detail: string | null;
}

function withAction(prefix: string, { action }: TimelineDetail): string {
  return action === undefined ? prefix : `${prefix}: ${ACTION_LABELS[action]}`;
}

function writeFailure({ http_status: status, error_code: code }: TimelineDetail): string | null {
  if (code !== undefined && Object.hasOwn(WRITE_ERROR_LABELS, code)) return WRITE_ERROR_LABELS[code];
  if (status !== undefined) return code === undefined ? `The TMS answered HTTP ${status}` : `The TMS answered HTTP ${status} (${code})`;
  return code === undefined ? null : `Refused (${code})`;
}

function writeCheck(verified: boolean | undefined): string | null {
  if (verified === undefined) return null;
  return verified ? "The TMS answer shows the change" : "The TMS answer does not show the change: check it in the TMS";
}

/** Put in a switch's default: a new event kind then fails the typecheck instead of rendering nothing. */
export function unhandledKind(kind: never): never {
  throw new Error(`Unhandled timeline event: ${String(kind)}`);
}

/** One timeline line in plain words. Every value is a closed one: nothing the customer typed. */
export function timelineText({ kind, actor, detail }: TimelineEvent): TimelineText {
  switch (kind) {
    case "ndr_received":
      return { title: "NDR received from the TMS", detail: null };
    case "contacted":
      return { title: "First message sent to the customer", detail: null };
    case "customer_replied":
      return { title: "Customer replied", detail: null };
    case "intent_understood":
      return {
        title: detail.intent === undefined ? "Message read" : `Understood: ${INTENT_LABELS[detail.intent]}`,
        detail: detail.source === undefined ? null : SOURCE_LABELS[detail.source],
      };
    case "details_collected":
      return {
        title:
          detail.parts === undefined || detail.parts.length === 0
            ? "Details collected"
            : `Collected: ${detail.parts.map((part) => PART_LABELS[part]).join(", ")}`,
        detail: null,
      };
    case "pincode_checked":
      return {
        title: "Pincode checked",
        detail: detail.pincode_result === undefined ? null : PINCODE_LABELS[detail.pincode_result],
      };
    case "confirmation_requested":
      return { title: withAction("Read back", detail), detail: "Waiting for a yes" };
    case "confirmed":
      return { title: withAction("Customer said yes", detail), detail: null };
    case "tms_write_requested":
      return { title: withAction("TMS update saved, ready to send", detail), detail: null };
    case "tms_write_sent":
      return {
        title: withAction("Sent to the TMS", detail),
        detail: detail.attempt === undefined ? null : `Attempt ${detail.attempt}`,
      };
    case "tms_write_failed_temporarily": {
      const again = "To be sent again with the same key, so the TMS applies it only once";
      return {
        title: withAction("The TMS did not answer", detail),
        detail: detail.http_status === undefined ? again : `HTTP ${detail.http_status}. ${again}`,
      };
    }
    case "tms_write_failed":
      return { title: withAction("TMS update not done", detail), detail: writeFailure(detail) };
    case "tms_write_succeeded":
      return { title: withAction("TMS updated", detail), detail: writeCheck(detail.verified) };
    case "reminder_sent":
      return { title: "Reminder sent", detail: null };
    case "escalated":
      return {
        title: "Handed to the desk",
        detail: detail.reason === undefined ? null : ESCALATION_LABELS[detail.reason],
      };
    case "taken_over":
      return { title: `Taken over by ${actor ?? "the desk"}`, detail: null };
    case "opted_out":
      return { title: "Customer said STOP", detail: "Never messaged again" };
    case "resolved":
      if (detail.outcome === undefined) return { title: "Case closed", detail: actor === null ? null : `Case closed by ${actor}` };
      return { title: OUTCOME_LABELS[detail.outcome], detail: actor === null ? "Case closed" : `Case closed by ${actor}` };
    default:
      return unhandledKind(kind);
  }
}

/** What the bot may do by itself for a brand, in the settings' words. */
export const BRAND_ACTION_LABELS: Record<BrandAction, string> = {
  reattempt: "Book a new delivery day",
  address_update: "Change the address",
  prepaid_switch: "Switch cash on delivery to prepaid",
  rto: "Return the parcel to the seller",
};

export const TONE_LABELS: Record<Tone, { name: string; example: string }> = {
  friendly: { name: "Friendly", example: "Hi Asha, this is Dellivery about your order." },
  formal: { name: "Formal", example: "Dear Asha, this is Dellivery about your order." },
};

export const BRAND_POLICY_SAVED = "Saved. The bot follows it from the next message.";

export type BrandPolicyProblem = "no_language" | "invalid" | "forbidden" | "not_found" | "unavailable";

export function brandPolicyMessage(problem: BrandPolicyProblem): string {
  switch (problem) {
    case "no_language":
      return "Keep at least one language: the bot must be able to answer.";
    case "invalid":
      return "These settings cannot be saved. Reload the page and try again.";
    case "forbidden":
      return "Only the ops head can change brand policies.";
    case "not_found":
      return "No case has this brand any more. Reload the page.";
    case "unavailable":
      return "Not saved: RescueFlow is not answering. Try again in a moment.";
    default:
      return unhandledProblem(problem);
  }
}

function unhandledProblem(problem: never): never {
  throw new Error(`Unhandled brand policy problem: ${String(problem)}`);
}

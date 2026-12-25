/**
 * The ops dashboard's data, as the Next.js server receives it. Mirrors
 * backend/app/schemas/ops.py and schemas/auth.py. The backend is a separate deploy:
 * check every payload here before rendering it.
 */

import { CHAT_LANGUAGES, type ChatLanguage } from "@/lib/chat/types";
import { isCount, isIsoTime, isOneOf, isRecord } from "@/lib/validate";

export const OPS_ROLES = ["desk", "ops_head"] as const;
export type OpsRole = (typeof OPS_ROLES)[number];

export const CONVERSATION_VIEWS = ["queue", "mine", "bot", "closed", "all"] as const;
export type ConversationView = (typeof CONVERSATION_VIEWS)[number];

export const CASE_STATUSES = ["pending", "in_progress", "handed_off", "closed"] as const;
export type CaseStatus = (typeof CASE_STATUSES)[number];

export const CASE_OUTCOMES = [
  "reattempt_booked",
  "address_updated",
  "prepaid_switched",
  "rto_requested",
  "opted_out",
  "ended_politely",
  "suppressed",
  "closed_by_desk",
] as const;
export type CaseOutcome = (typeof CASE_OUTCOMES)[number];

export const REASON_CODES = [
  "CUSTOMER_NOT_REACHABLE",
  "ADDRESS_ISSUE",
  "FUTURE_DELIVERY_REQUESTED",
  "CUSTOMER_REFUSED",
  "COD_NOT_READY",
] as const;
export type ReasonCode = (typeof REASON_CODES)[number];

export const HANDLERS = ["bot", "desk"] as const;
export type Handler = (typeof HANDLERS)[number];

// The desk also sees "system": internal notes the customer never does.
export const DESK_SENDERS = ["customer", "bot", "desk", "system"] as const;
export type DeskSender = (typeof DESK_SENDERS)[number];

export const STAGES = [
  "open",
  "collecting_schedule",
  "collecting_address",
  "confirming",
  "submitting",
  "done",
] as const;
export type Stage = (typeof STAGES)[number];

export interface OpsUser {
  username: string;
  role: OpsRole;
}

export interface ConversationSummary {
  conversation_id: string;
  awb: string;
  brand: string;
  customer_name: string;
  city: string;
  reason_code: ReasonCode;
  attempt_no: number;
  case_status: CaseStatus;
  outcome: CaseOutcome | null;
  handler: Handler;
  desk_user: string | null;
  language: ChatLanguage | null;
  last_message_at: string;
}

export type ViewCounts = Record<ConversationView, number>;

export interface ConversationPage {
  items: ConversationSummary[];
  next_cursor: string | null;
  counts: ViewCounts;
}

export interface DeskMessage {
  id: number;
  sender: DeskSender;
  body: string;
  sent_at: string;
  author: string | null;
}

export interface ConversationDetail extends ConversationSummary {
  courier_remark: string;
  attempted_at: string;
  payment_mode: string;
  cod_amount_inr: number;
  stage: Stage;
  customer_opted_out: boolean;
  llm_calls: number;
  chat_url: string;
  chat_link_expires_at: string;
  messages: DeskMessage[];
}

export interface OpsMetrics {
  cases: number;
  by_status: Record<CaseStatus, number>;
  by_outcome: Record<CaseOutcome, number>;
  rescued: number;
  llm_calls: number;
  llm_input_tokens: number;
  llm_output_tokens: number;
  /** Exact rupees as a decimal string ("6.50"), or null until prices are configured. */
  llm_cost_inr: string | null;
  cost_per_rescue_inr: string | null;
  median_minutes_to_rescue: number | null;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const RUPEES = /^\d+\.\d{2}$/;

/** A conversation id from a URL segment: user input until proven otherwise. */
export function isConversationId(value: string): boolean {
  return UUID.test(value);
}

export function isOpsUser(value: unknown): value is OpsUser {
  return isRecord(value) && typeof value.username === "string" && isOneOf(OPS_ROLES, value.role);
}

function isNullable<T>(check: (value: unknown) => value is T, value: unknown): boolean {
  return value === null || check(value);
}

function isString(value: unknown): value is string {
  return typeof value === "string";
}

function isCountsOf<T extends string>(keys: readonly T[], value: unknown): value is Record<T, number> {
  return isRecord(value) && keys.every((key) => isCount(value[key]));
}

function isSummary(value: unknown): value is ConversationSummary {
  return (
    isRecord(value) &&
    isString(value.conversation_id) &&
    isConversationId(value.conversation_id) &&
    isString(value.awb) &&
    isString(value.brand) &&
    isString(value.customer_name) &&
    isString(value.city) &&
    isOneOf(REASON_CODES, value.reason_code) &&
    isCount(value.attempt_no) &&
    isOneOf(CASE_STATUSES, value.case_status) &&
    isNullable((v): v is CaseOutcome => isOneOf(CASE_OUTCOMES, v), value.outcome) &&
    isOneOf(HANDLERS, value.handler) &&
    isNullable(isString, value.desk_user) &&
    isNullable((v): v is ChatLanguage => isOneOf(CHAT_LANGUAGES, v), value.language) &&
    isIsoTime(value.last_message_at)
  );
}

export function isConversationPage(value: unknown): value is ConversationPage {
  return (
    isRecord(value) &&
    Array.isArray(value.items) &&
    value.items.every(isSummary) &&
    isNullable(isString, value.next_cursor) &&
    isCountsOf(CONVERSATION_VIEWS, value.counts)
  );
}

function isDeskMessage(value: unknown): value is DeskMessage {
  return (
    isRecord(value) &&
    isCount(value.id) &&
    isOneOf(DESK_SENDERS, value.sender) &&
    isString(value.body) &&
    isIsoTime(value.sent_at) &&
    isNullable(isString, value.author)
  );
}

function isWebUrl(value: unknown): value is string {
  if (!isString(value)) return false;
  try {
    const { protocol } = new URL(value);
    // Rendered as a link the desk copies and sends: never a javascript: URL.
    return protocol === "https:" || protocol === "http:";
  } catch {
    return false;
  }
}

export function isConversationDetail(value: unknown): value is ConversationDetail {
  return (
    isSummary(value) &&
    isRecord(value) &&
    isString(value.courier_remark) &&
    isIsoTime(value.attempted_at) &&
    isString(value.payment_mode) &&
    isCount(value.cod_amount_inr) &&
    isOneOf(STAGES, value.stage) &&
    typeof value.customer_opted_out === "boolean" &&
    isCount(value.llm_calls) &&
    isWebUrl(value.chat_url) &&
    isIsoTime(value.chat_link_expires_at) &&
    Array.isArray(value.messages) &&
    value.messages.every(isDeskMessage)
  );
}

function isRupees(value: unknown): value is string {
  return isString(value) && RUPEES.test(value);
}

export function isOpsMetrics(value: unknown): value is OpsMetrics {
  const median = isRecord(value) ? value.median_minutes_to_rescue : undefined;
  return (
    isRecord(value) &&
    isCount(value.cases) &&
    isCountsOf(CASE_STATUSES, value.by_status) &&
    isCountsOf(CASE_OUTCOMES, value.by_outcome) &&
    isCount(value.rescued) &&
    isCount(value.llm_calls) &&
    isCount(value.llm_input_tokens) &&
    isCount(value.llm_output_tokens) &&
    isNullable(isRupees, value.llm_cost_inr) &&
    isNullable(isRupees, value.cost_per_rescue_inr) &&
    (median === null || (typeof median === "number" && Number.isFinite(median) && median >= 0))
  );
}

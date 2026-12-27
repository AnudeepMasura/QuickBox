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

/** What happened to a shipment's case: backend/app/models/enums.py CaseEventKind. */
export const CASE_EVENT_KINDS = [
  "ndr_received",
  "contacted",
  "customer_replied",
  "intent_understood",
  "details_collected",
  "pincode_checked",
  "confirmation_requested",
  "confirmed",
  "tms_write_requested",
  "tms_write_sent",
  "tms_write_failed_temporarily",
  "tms_write_failed",
  "tms_write_succeeded",
  "reminder_sent",
  "escalated",
  "taken_over",
  "opted_out",
  "resolved",
] as const;
export type CaseEventKind = (typeof CASE_EVENT_KINDS)[number];

export const TMS_ACTIONS = ["reattempt", "address_update", "payment_mode", "rto", "opt_out"] as const;
export type TmsAction = (typeof TMS_ACTIONS)[number];

export const INTENTS = [
  "reschedule",
  "address_change",
  "pay_online",
  "return_order",
  "opt_out",
  "confirm",
  "deny",
  "abuse",
  "off_topic",
  "asks_discount_or_refund",
  "wants_human",
  "unclear",
] as const;
export type Intent = (typeof INTENTS)[number];

export const INTENT_SOURCES = ["rules", "llm", "fallback", "withheld"] as const;
export type IntentSource = (typeof INTENT_SOURCES)[number];

/** The names of what the customer gave: never the values. */
export const DRAFT_PARTS = ["date", "slot", "line1", "landmark", "pincode"] as const;
export type DraftPart = (typeof DRAFT_PARTS)[number];

export const PINCODE_RESULTS = ["ok", "invalid", "not_serviceable", "unavailable"] as const;
export type PincodeResult = (typeof PINCODE_RESULTS)[number];

export const ESCALATION_REASONS = [
  "no_reply",
  "asked_for_a_person",
  "not_understood",
  "pincode_checks_used",
  "write_refused",
  "write_stuck",
  "promise_blocked",
  "bot_failed",
  "brand_policy",
] as const;
export type EscalationReason = (typeof ESCALATION_REASONS)[number];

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
  /** Oldest first; the latest TIMELINE_LIMIT events (backend/app/services/desk.py). */
  timeline: TimelineEvent[];
}

/** Closed values only (backend/app/schemas/case_events.py): never the customer's words. */
export interface TimelineDetail {
  action?: TmsAction;
  intent?: Intent;
  source?: IntentSource;
  parts?: DraftPart[];
  pincode_result?: PincodeResult;
  http_status?: number;
  error_code?: string;
  verified?: boolean;
  reason?: EscalationReason;
  outcome?: CaseOutcome;
  attempt?: number;
}

export interface TimelineEvent {
  kind: CaseEventKind;
  occurred_at: string;
  /** The desk user, for desk actions. */
  actor: string | null;
  detail: TimelineDetail;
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
  /** Cases whose customer got a first message (bot or desk). */
  contacted: number;
  resolved: number;
  /** Conversations a person holds or held. */
  escalated: number;
  rto_confirmed: number;
  /** Shares from 0 to 1, or null when the denominator is 0. */
  rescued_share_of_contacted: number | null;
  rescued_share_of_cases: number | null;
  median_minutes_to_resolve: number | null;
  median_minutes_to_first_contact: number | null;
}

export interface BrandList {
  brands: string[];
}

/** What a brand may let the bot do on its own (backend/app/models/enums.py BrandAction). STOP is never one. */
export const BRAND_ACTIONS = ["address_update", "prepaid_switch", "reattempt", "rto"] as const;
export type BrandAction = (typeof BRAND_ACTIONS)[number];

export const TONES = ["friendly", "formal"] as const;
export type Tone = (typeof TONES)[number];

/** Same limits as the backend: a brand name's column, and the global hand-off after two misses. */
export const BRAND_MAX_LENGTH = 100;
export const MAX_UNCLEAR_BEFORE_HAND_OFF = 2;

/** A whole policy, as the ops head sends it (PUT replaces, never merges). Lists sorted. */
export interface BrandPolicyChange {
  brand: string;
  tone: Tone;
  allowed_actions: BrandAction[];
  languages: ChatLanguage[];
  hand_off_after_unclear: number;
}

export interface BrandPolicy extends BrandPolicyChange {
  /** False: nothing saved for the brand, the default applies. */
  configured: boolean;
  updated_at: string | null;
}

export interface BrandPolicyList {
  brands: BrandPolicy[];
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const RUPEES = /^\d+\.\d{2}$/;
// The TMS's codes (NOT_FOUND) and ours (GUARD_NOT_COD): never free text.
const ERROR_CODE = /^[A-Z][A-Z0-9_]{0,63}$/;
const HTTP_STATUS_MIN = 100;
const HTTP_STATUS_MAX = 599;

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
    value.messages.every(isDeskMessage) &&
    Array.isArray(value.timeline) &&
    value.timeline.every(isTimelineEvent)
  );
}

/** Absent, or present and valid: the backend leaves out what an event does not carry. */
function isOptional<T>(check: (value: unknown) => value is T, value: unknown): boolean {
  return value === undefined || check(value);
}

function oneOf<T extends string>(options: readonly T[]): (value: unknown) => value is T {
  return (value: unknown): value is T => isOneOf(options, value);
}

function isHttpStatus(value: unknown): value is number {
  return isCount(value) && value >= HTTP_STATUS_MIN && value <= HTTP_STATUS_MAX;
}

function isErrorCode(value: unknown): value is string {
  return isString(value) && ERROR_CODE.test(value);
}

function isParts(value: unknown): value is DraftPart[] {
  return Array.isArray(value) && value.every(oneOf(DRAFT_PARTS));
}

function isAttempt(value: unknown): value is number {
  return isCount(value) && value >= 1;
}

function isBoolean(value: unknown): value is boolean {
  return typeof value === "boolean";
}

function isTimelineDetail(value: unknown): value is TimelineDetail {
  return (
    isRecord(value) &&
    isOptional(oneOf(TMS_ACTIONS), value.action) &&
    isOptional(oneOf(INTENTS), value.intent) &&
    isOptional(oneOf(INTENT_SOURCES), value.source) &&
    isOptional(isParts, value.parts) &&
    isOptional(oneOf(PINCODE_RESULTS), value.pincode_result) &&
    isOptional(isHttpStatus, value.http_status) &&
    isOptional(isErrorCode, value.error_code) &&
    isOptional(isBoolean, value.verified) &&
    isOptional(oneOf(ESCALATION_REASONS), value.reason) &&
    isOptional(oneOf(CASE_OUTCOMES), value.outcome) &&
    isOptional(isAttempt, value.attempt)
  );
}

function isTimelineEvent(value: unknown): value is TimelineEvent {
  return (
    isRecord(value) &&
    isOneOf(CASE_EVENT_KINDS, value.kind) &&
    isIsoTime(value.occurred_at) &&
    isNullable(isString, value.actor) &&
    isTimelineDetail(value.detail)
  );
}

function isRupees(value: unknown): value is string {
  return isString(value) && RUPEES.test(value);
}

function isMinutes(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0;
}

function isShare(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 1;
}

export function isOpsMetrics(value: unknown): value is OpsMetrics {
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
    isNullable(isMinutes, value.median_minutes_to_rescue) &&
    isCount(value.contacted) &&
    isCount(value.resolved) &&
    isCount(value.escalated) &&
    isCount(value.rto_confirmed) &&
    isNullable(isShare, value.rescued_share_of_contacted) &&
    isNullable(isShare, value.rescued_share_of_cases) &&
    isNullable(isMinutes, value.median_minutes_to_resolve) &&
    isNullable(isMinutes, value.median_minutes_to_first_contact)
  );
}

export function isBrandList(value: unknown): value is BrandList {
  return isRecord(value) && Array.isArray(value.brands) && value.brands.every(isString);
}

export function isHandOffLimit(value: unknown): value is number {
  return isCount(value) && value >= 1 && value <= MAX_UNCLEAR_BEFORE_HAND_OFF;
}

export function isBrandName(value: unknown): value is string {
  return isString(value) && value.length > 0 && [...value].length <= BRAND_MAX_LENGTH;
}

export function isBrandPolicy(value: unknown): value is BrandPolicy {
  return (
    isRecord(value) &&
    isBrandName(value.brand) &&
    isOneOf(TONES, value.tone) &&
    Array.isArray(value.allowed_actions) &&
    value.allowed_actions.every(oneOf(BRAND_ACTIONS)) &&
    Array.isArray(value.languages) &&
    value.languages.length > 0 &&
    value.languages.every(oneOf(CHAT_LANGUAGES)) &&
    isHandOffLimit(value.hand_off_after_unclear) &&
    isBoolean(value.configured) &&
    isNullable(isIsoTime, value.updated_at)
  );
}

export function isBrandPolicyList(value: unknown): value is BrandPolicyList {
  return isRecord(value) && Array.isArray(value.brands) && value.brands.every(isBrandPolicy);
}

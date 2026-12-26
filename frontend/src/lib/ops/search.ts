/**
 * The desk list's state lives in the URL (view, AWB search, filters, page), so a
 * refresh, a back button or a shared link shows the same list. Parsed here, on the server.
 */

import { CHAT_LANGUAGES, type ChatLanguage } from "@/lib/chat/types";
import {
  CASE_STATUSES,
  CONVERSATION_VIEWS,
  REASON_CODES,
  type CaseStatus,
  type ConversationView,
  type ReasonCode,
} from "@/lib/ops/types";
import { isOneOf } from "@/lib/validate";

export const DEFAULT_VIEW: ConversationView = "queue";
// Same rules as the backend's query checks (app/api/v1/ops.py).
export const MAX_AWB_LENGTH = 64;
export const MAX_BRAND_LENGTH = 100;
const AWB = /^[A-Z0-9_-]{1,64}$/;
const CURSOR = /^[A-Za-z0-9_-]{1,128}$/;

/** The list's filters (Phase 17); null = any. */
export interface DeskFilters {
  brand: string | null;
  reason: ReasonCode | null;
  language: ChatLanguage | null;
  status: CaseStatus | null;
}

export const NO_FILTERS: DeskFilters = { brand: null, reason: null, language: null, status: null };

export interface DeskQuery {
  view: ConversationView;
  awb: string | null;
  cursor: string | null;
  /** Left out by links that only change the view, the search or the page. */
  filters?: DeskFilters;
}

export interface ParsedDeskQuery extends DeskQuery {
  filters: DeskFilters;
  /** Something was typed in the search box that cannot be an AWB. */
  awbInvalid: boolean;
}

export type SearchParams = Record<string, string | string[] | undefined>;

function single(value: string | string[] | undefined): string | undefined {
  // ?view=a&view=b is not something our own links produce.
  return typeof value === "string" ? value : undefined;
}

function parseFilters(params: SearchParams): DeskFilters {
  const brand = (single(params.brand) ?? "").trim();
  const reason = single(params.reason);
  const language = single(params.language);
  const status = single(params.status);
  return {
    brand: brand !== "" && brand.length <= MAX_BRAND_LENGTH ? brand : null,
    reason: isOneOf(REASON_CODES, reason) ? reason : null,
    language: isOneOf(CHAT_LANGUAGES, language) ? language : null,
    status: isOneOf(CASE_STATUSES, status) ? status : null,
  };
}

export function parseDeskQuery(params: SearchParams): ParsedDeskQuery {
  const view = single(params.view);
  const cursor = single(params.cursor);
  // AWBs are upper case; people type them in any case, with spaces from a label.
  const awb = (single(params.awb) ?? "").replace(/\s+/g, "").toUpperCase();
  const awbOk = AWB.test(awb);
  return {
    view: isOneOf(CONVERSATION_VIEWS, view) ? view : DEFAULT_VIEW,
    awb: awbOk ? awb : null,
    cursor: cursor !== undefined && CURSOR.test(cursor) ? cursor : null,
    filters: parseFilters(params),
    awbInvalid: awb !== "" && !awbOk,
  };
}

export function activeFilterCount(filters: DeskFilters): number {
  return Object.values(filters).filter((value) => value !== null).length;
}

function searchString({ view, awb, cursor, filters = NO_FILTERS }: DeskQuery): string {
  const params = new URLSearchParams();
  if (view !== DEFAULT_VIEW) params.set("view", view);
  if (awb !== null) params.set("awb", awb);
  if (filters.brand !== null) params.set("brand", filters.brand);
  if (filters.reason !== null) params.set("reason", filters.reason);
  if (filters.language !== null) params.set("language", filters.language);
  if (filters.status !== null) params.set("status", filters.status);
  if (cursor !== null) params.set("cursor", cursor);
  const text = params.toString();
  return text === "" ? "" : `?${text}`;
}

export function deskListHref(query: DeskQuery): string {
  return `/desk${searchString(query)}`;
}

export function conversationHref(conversationId: string, query: DeskQuery): string {
  return `/desk/${encodeURIComponent(conversationId)}${searchString(query)}`;
}

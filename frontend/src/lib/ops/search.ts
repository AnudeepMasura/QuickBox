/**
 * The desk list's state lives in the URL (view, AWB search, page), so a refresh, a
 * back button or a shared link shows the same list. Parsed here, on the server.
 */

import { CONVERSATION_VIEWS, type ConversationView } from "@/lib/ops/types";
import { isOneOf } from "@/lib/validate";

export const DEFAULT_VIEW: ConversationView = "queue";
// Same rules as the backend's query checks (app/api/v1/ops.py).
export const MAX_AWB_LENGTH = 64;
const AWB = /^[A-Z0-9_-]{1,64}$/;
const CURSOR = /^[A-Za-z0-9_-]{1,128}$/;

export interface DeskQuery {
  view: ConversationView;
  awb: string | null;
  cursor: string | null;
}

export interface ParsedDeskQuery extends DeskQuery {
  /** Something was typed in the search box that cannot be an AWB. */
  awbInvalid: boolean;
}

export type SearchParams = Record<string, string | string[] | undefined>;

function single(value: string | string[] | undefined): string | undefined {
  // ?view=a&view=b is not something our own links produce.
  return typeof value === "string" ? value : undefined;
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
    awbInvalid: awb !== "" && !awbOk,
  };
}

function searchString({ view, awb, cursor }: DeskQuery): string {
  const params = new URLSearchParams();
  if (view !== DEFAULT_VIEW) params.set("view", view);
  if (awb !== null) params.set("awb", awb);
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

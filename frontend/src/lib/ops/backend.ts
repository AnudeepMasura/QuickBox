/**
 * Server-side calls to the backend's ops API (sign-in, the desk, the numbers).
 * Runs only on the Next.js server: the session token comes from the httpOnly cookie
 * and goes to the backend as "Authorization: Bearer", never to the browser.
 *
 * Every answer becomes an outcome the page can switch on; anything unexpected is
 * "unavailable", never trusted.
 */

import { ApiError, type ApiClient, type ApiResponse, type RequestOptions } from "@/lib/api/client";
import { cleanMessageText } from "@/lib/chat/types";
import { NO_FILTERS, type DeskQuery } from "@/lib/ops/search";
import { isSessionToken } from "@/lib/ops/session";
import {
  isBrandList,
  isBrandPolicy,
  isBrandPolicyList,
  isConversationDetail,
  isConversationId,
  isConversationPage,
  isOpsMetrics,
  isOpsUser,
  type BrandPolicy,
  type BrandPolicyChange,
  type ConversationDetail,
  type ConversationPage,
  type OpsMetrics,
  type OpsUser,
} from "@/lib/ops/types";
import { isIsoTime, isOneOf, isRecord } from "@/lib/validate";

export const LOGIN_PATH = "/api/v1/auth/login";
/**
 * Sign-in checks an argon2id hash behind the backend's hash limiter: when a shift
 * signs in at once the checks queue, and the default 3 s would report a sign-in the
 * backend completes as "not answering".
 */
export const SIGN_IN_TIMEOUT_MS = 10_000;
export const LOGOUT_PATH = "/api/v1/auth/logout";
export const ME_PATH = "/api/v1/auth/me";
export const CONVERSATIONS_PATH = "/api/v1/ops/conversations";
export const METRICS_PATH = "/api/v1/ops/metrics";
export const BRANDS_PATH = "/api/v1/ops/brands";
export const BRAND_POLICIES_PATH = "/api/v1/ops/brand-policies";

// Same limits as the backend's LoginRequest, in code points like Python's len().
export const MAX_USERNAME_LENGTH = 64;
export const MAX_PASSWORD_LENGTH = 128;
// When a 429 names no usable wait.
export const DEFAULT_RETRY_AFTER_SECONDS = 60;

/** The 409 codes the desk routes answer with (app/api/v1/ops.py). */
export const DESK_CONFLICTS = [
  "conversation_busy",
  "case_closed",
  "not_your_conversation",
  "customer_opted_out",
] as const;
export type DeskConflict = (typeof DESK_CONFLICTS)[number];

export type SignInOutcome =
  | { kind: "ok"; token: string; expiresAt: string; user: OpsUser }
  | { kind: "refused" }
  | { kind: "throttled"; retryAfter: number }
  | { kind: "invalid" }
  | { kind: "unavailable" };

type Unauthorized = { kind: "unauthorized" };
type Unavailable = { kind: "unavailable" };

export type MeOutcome = { kind: "ok"; user: OpsUser } | Unauthorized | Unavailable;
export type PageOutcome = { kind: "ok"; page: ConversationPage } | Unauthorized | { kind: "invalid" } | Unavailable;
export type DetailOutcome =
  | { kind: "ok"; detail: ConversationDetail }
  | Unauthorized
  | { kind: "not_found" }
  | Unavailable;
export type ActionOutcome =
  | { kind: "ok" }
  | Unauthorized
  | { kind: "not_found" }
  | { kind: "conflict"; code: DeskConflict }
  | { kind: "invalid" }
  | Unavailable;
export type MetricsOutcome =
  | { kind: "ok"; metrics: OpsMetrics }
  | Unauthorized
  | { kind: "forbidden" }
  | Unavailable;

export type BrandPoliciesOutcome =
  | { kind: "ok"; brands: BrandPolicy[] }
  | Unauthorized
  | { kind: "forbidden" }
  | Unavailable;
export type SavePolicyOutcome =
  | { kind: "ok"; policy: BrandPolicy }
  | Unauthorized
  | { kind: "forbidden" }
  | { kind: "not_found" }
  | { kind: "invalid" }
  | Unavailable;

const HTTP_OK = 200;
const HTTP_NO_CONTENT = 204;
const HTTP_UNAUTHORIZED = 401;
const HTTP_FORBIDDEN = 403;
const HTTP_NOT_FOUND = 404;
const HTTP_CONFLICT = 409;
const HTTP_UNPROCESSABLE = 422;
const HTTP_TOO_MANY_REQUESTS = 429;

function bearer(token: string): RequestOptions {
  return { headers: { Authorization: `Bearer ${token}` } };
}

/** null when the backend could not be reached: the caller answers "unavailable". */
async function reach(call: () => Promise<ApiResponse>): Promise<ApiResponse | null> {
  try {
    return await call();
  } catch (error) {
    if (error instanceof ApiError) return null;
    throw error;
  }
}

function codePoints(text: string): number {
  return [...text].length;
}

export async function signIn(client: ApiClient, username: string, password: string): Promise<SignInOutcome> {
  const fits = (text: string, max: number) => codePoints(text) >= 1 && codePoints(text) <= max;
  if (!fits(username, MAX_USERNAME_LENGTH) || !fits(password, MAX_PASSWORD_LENGTH)) {
    return { kind: "invalid" };
  }
  const response = await reach(() =>
    client.post(LOGIN_PATH, { username, password }, { timeoutMs: SIGN_IN_TIMEOUT_MS }),
  );
  if (response === null) return { kind: "unavailable" };
  switch (response.status) {
    case HTTP_OK: {
      const body = response.body;
      if (
        isRecord(body) &&
        typeof body.token === "string" &&
        isSessionToken(body.token) &&
        isIsoTime(body.expires_at) &&
        isOpsUser(body.user)
      ) {
        return { kind: "ok", token: body.token, expiresAt: body.expires_at, user: body.user };
      }
      return { kind: "unavailable" };
    }
    case HTTP_UNAUTHORIZED:
      return { kind: "refused" };
    case HTTP_TOO_MANY_REQUESTS:
      return { kind: "throttled", retryAfter: retryAfterSeconds(response.headers) };
    case HTTP_UNPROCESSABLE:
      return { kind: "invalid" };
    default:
      return { kind: "unavailable" };
  }
}

/** Best effort: the person leaves either way, and the cookie is cleared by the caller. */
export async function signOut(client: ApiClient, token: string | undefined): Promise<void> {
  if (!isSessionToken(token)) return;
  await reach(() => client.post(LOGOUT_PATH, undefined, bearer(token)));
}

export async function getMe(client: ApiClient, token: string | undefined): Promise<MeOutcome> {
  if (!isSessionToken(token)) return { kind: "unauthorized" };
  const response = await reach(() => client.get(ME_PATH, bearer(token)));
  if (response === null) return { kind: "unavailable" };
  if (response.status === HTTP_UNAUTHORIZED) return { kind: "unauthorized" };
  if (response.status === HTTP_OK && isOpsUser(response.body)) return { kind: "ok", user: response.body };
  return { kind: "unavailable" };
}

export async function listConversations(
  client: ApiClient,
  token: string | undefined,
  { view, awb, cursor, filters = NO_FILTERS }: DeskQuery,
): Promise<PageOutcome> {
  if (!isSessionToken(token)) return { kind: "unauthorized" };
  const params = new URLSearchParams({ view });
  if (awb !== null) params.set("awb", awb);
  // The URL's short names (search.ts) become the API's (app/api/v1/ops.py).
  if (filters.brand !== null) params.set("brand", filters.brand);
  if (filters.reason !== null) params.set("reason_code", filters.reason);
  if (filters.language !== null) params.set("language", filters.language);
  if (filters.status !== null) params.set("case_status", filters.status);
  if (cursor !== null) params.set("cursor", cursor);
  const response = await reach(() => client.get(`${CONVERSATIONS_PATH}?${params.toString()}`, bearer(token)));
  if (response === null) return { kind: "unavailable" };
  if (response.status === HTTP_UNAUTHORIZED) return { kind: "unauthorized" };
  // A cursor from an old link, say: the page shows the newest instead.
  if (response.status === HTTP_UNPROCESSABLE) return { kind: "invalid" };
  if (response.status === HTTP_OK && isConversationPage(response.body)) return { kind: "ok", page: response.body };
  return { kind: "unavailable" };
}

export async function getConversationDetail(
  client: ApiClient,
  token: string | undefined,
  conversationId: string,
): Promise<DetailOutcome> {
  if (!isSessionToken(token)) return { kind: "unauthorized" };
  // The id comes from the URL: only a UUID ever becomes part of a backend path.
  if (!isConversationId(conversationId)) return { kind: "not_found" };
  const response = await reach(() => client.get(`${CONVERSATIONS_PATH}/${conversationId}`, bearer(token)));
  if (response === null) return { kind: "unavailable" };
  if (response.status === HTTP_UNAUTHORIZED) return { kind: "unauthorized" };
  if (response.status === HTTP_NOT_FOUND) return { kind: "not_found" };
  if (response.status === HTTP_OK && isConversationDetail(response.body)) {
    return { kind: "ok", detail: response.body };
  }
  return { kind: "unavailable" };
}

async function act(
  client: ApiClient,
  token: string | undefined,
  conversationId: string,
  action: "takeover" | "messages" | "close",
  body?: { text: string },
): Promise<ActionOutcome> {
  if (!isSessionToken(token)) return { kind: "unauthorized" };
  if (!isConversationId(conversationId)) return { kind: "not_found" };
  const path = `${CONVERSATIONS_PATH}/${conversationId}/${action}`;
  const response = await reach(() => client.post(path, body, bearer(token)));
  if (response === null) return { kind: "unavailable" };
  switch (response.status) {
    case HTTP_NO_CONTENT:
      return { kind: "ok" };
    case HTTP_UNAUTHORIZED:
      return { kind: "unauthorized" };
    case HTTP_NOT_FOUND:
      return { kind: "not_found" };
    case HTTP_UNPROCESSABLE:
      return { kind: "invalid" };
    case HTTP_CONFLICT: {
      const code = errorCode(response.body);
      return isOneOf(DESK_CONFLICTS, code) ? { kind: "conflict", code } : { kind: "unavailable" };
    }
    default:
      return { kind: "unavailable" };
  }
}

export function takeOver(client: ApiClient, token: string | undefined, conversationId: string) {
  return act(client, token, conversationId, "takeover");
}

export function closeCase(client: ApiClient, token: string | undefined, conversationId: string) {
  return act(client, token, conversationId, "close");
}

export async function sendReply(
  client: ApiClient,
  token: string | undefined,
  conversationId: string,
  raw: string,
): Promise<ActionOutcome> {
  if (!isConversationId(conversationId)) return { kind: "not_found" };
  const text = cleanMessageText(raw);
  if (text === null) return { kind: "invalid" };
  return act(client, token, conversationId, "messages", { text });
}

export async function getMetrics(client: ApiClient, token: string | undefined): Promise<MetricsOutcome> {
  if (!isSessionToken(token)) return { kind: "unauthorized" };
  const response = await reach(() => client.get(METRICS_PATH, bearer(token)));
  if (response === null) return { kind: "unavailable" };
  if (response.status === HTTP_UNAUTHORIZED) return { kind: "unauthorized" };
  if (response.status === HTTP_FORBIDDEN) return { kind: "forbidden" };
  if (response.status === HTTP_OK && isOpsMetrics(response.body)) return { kind: "ok", metrics: response.body };
  return { kind: "unavailable" };
}

/** The brand filter's choices. Best effort: without them the list still works, unfiltered by brand. */
export async function listBrands(client: ApiClient, token: string | undefined): Promise<string[]> {
  if (!isSessionToken(token)) return [];
  const response = await reach(() => client.get(BRANDS_PATH, bearer(token)));
  if (response?.status === HTTP_OK && isBrandList(response.body)) return response.body.brands;
  return [];
}

export async function listBrandPolicies(
  client: ApiClient,
  token: string | undefined,
): Promise<BrandPoliciesOutcome> {
  if (!isSessionToken(token)) return { kind: "unauthorized" };
  const response = await reach(() => client.get(BRAND_POLICIES_PATH, bearer(token)));
  if (response === null) return { kind: "unavailable" };
  if (response.status === HTTP_UNAUTHORIZED) return { kind: "unauthorized" };
  if (response.status === HTTP_FORBIDDEN) return { kind: "forbidden" };
  if (response.status === HTTP_OK && isBrandPolicyList(response.body)) {
    return { kind: "ok", brands: response.body.brands };
  }
  return { kind: "unavailable" };
}

export async function saveBrandPolicy(
  client: ApiClient,
  token: string | undefined,
  change: BrandPolicyChange,
): Promise<SavePolicyOutcome> {
  if (!isSessionToken(token)) return { kind: "unauthorized" };
  const response = await reach(() => client.put(BRAND_POLICIES_PATH, change, bearer(token)));
  if (response === null) return { kind: "unavailable" };
  switch (response.status) {
    case HTTP_OK:
      return isBrandPolicy(response.body) ? { kind: "ok", policy: response.body } : { kind: "unavailable" };
    case HTTP_UNAUTHORIZED:
      return { kind: "unauthorized" };
    case HTTP_FORBIDDEN:
      return { kind: "forbidden" };
    case HTTP_NOT_FOUND:
      return { kind: "not_found" };
    case HTTP_UNPROCESSABLE:
      return { kind: "invalid" };
    default:
      return { kind: "unavailable" };
  }
}

function errorCode(body: unknown): unknown {
  return isRecord(body) && isRecord(body.error) ? body.error.code : undefined;
}

function retryAfterSeconds(headers: Headers): number {
  const seconds = Number.parseInt(headers.get("retry-after") ?? "", 10);
  return Number.isFinite(seconds) && seconds > 0 ? seconds : DEFAULT_RETRY_AFTER_SECONDS;
}

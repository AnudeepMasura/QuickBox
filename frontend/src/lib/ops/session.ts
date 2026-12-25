/**
 * The desk's session cookie. It holds the backend's opaque session token and lives
 * only on the Next.js server's side of the wire: httpOnly, so no page script (and
 * no injected one) can read it.
 */

import type { AppEnv } from "@/lib/config";

export const DESK_SESSION_COOKIE = "rf_desk_session";

// The backend hands out secrets.token_urlsafe(32): 43 URL-safe characters. A range,
// so a longer token there does not lock everyone out here.
const SESSION_TOKEN = /^[A-Za-z0-9_-]{32,128}$/;

export interface SessionCookieOptions {
  httpOnly: true;
  secure: boolean;
  // lax, not strict: a desk link opened from chat or email must arrive signed in.
  // Cross-site POSTs still go without the cookie, and Server Actions check Origin.
  sameSite: "lax";
  path: "/";
  expires: Date;
}

export function sessionCookieOptions(expiresAt: string, appEnv: AppEnv): SessionCookieOptions {
  return {
    httpOnly: true,
    // Local development runs on plain http://localhost.
    secure: appEnv === "staging" || appEnv === "production",
    sameSite: "lax",
    path: "/",
    expires: new Date(expiresAt),
  };
}

/** Anything else never reaches an Authorization header: the cookie is user-editable. */
export function isSessionToken(value: string | undefined): value is string {
  return value !== undefined && SESSION_TOKEN.test(value);
}

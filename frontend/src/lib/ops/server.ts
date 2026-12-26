/**
 * Request-time glue for the desk pages and actions: the session cookie, a backend
 * client, and who is signed in. Server Components and Server Actions only; the
 * logic it calls is in ./backend.ts (unit-tested).
 */

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { cache } from "react";

import { createApiClient, type ApiClient } from "@/lib/api/client";
import { readServerConfig } from "@/lib/config";
import { getMe } from "@/lib/ops/backend";
import { DESK_SESSION_COOKIE } from "@/lib/ops/session";
import type { OpsUser } from "@/lib/ops/types";

export const SIGN_IN_PATH = "/login";

export async function sessionToken(): Promise<string | undefined> {
  return (await cookies()).get(DESK_SESSION_COOKIE)?.value;
}

export function opsClient(): ApiClient {
  return createApiClient({ baseUrl: readServerConfig().backendUrl });
}

/**
 * The signed-in user, asked of the backend once per request (role and is_active
 * live there). No session sends the person to sign in; null means the backend did
 * not answer, which the page says rather than pretending they are signed out.
 */
export const currentUser = cache(async (): Promise<OpsUser | null> => {
  // Cookies first: prerendering stops there, so BACKEND_URL is read per request, never
  // at build time. getMe(opsClient(), await sessionToken()) would read it first.
  const token = await sessionToken();
  const me = await getMe(opsClient(), token);
  if (me.kind === "unauthorized") redirect(SIGN_IN_PATH);
  return me.kind === "ok" ? me.user : null;
});

"use server";

/**
 * The desk's Server Actions. Next.js accepts them only as same-origin POSTs (it
 * compares Origin with Host), and the session cookie is SameSite=Lax: together
 * that is the CSRF protection. Every argument comes from the browser, so each is
 * checked here or in lib/ops/backend.ts before it reaches the backend.
 */

import { refresh } from "next/cache";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

import { readServerConfig } from "@/lib/config";
import { policyChangeFromForm } from "@/lib/ops/brand-policies";
import {
  closeCase,
  saveBrandPolicy,
  sendReply,
  signIn,
  signOut,
  takeOver,
  type ActionOutcome,
} from "@/lib/ops/backend";
import { actionResult, BRAND_POLICY_SAVED, brandPolicyMessage, signInMessage } from "@/lib/ops/display";
import { opsClient, sessionToken, SIGN_IN_PATH } from "@/lib/ops/server";
import { DESK_SESSION_COOKIE, sessionCookieOptions } from "@/lib/ops/session";

export interface SignInState {
  message: string | null;
  /** Typed back into the field after a failed try; never the password. */
  username: string;
}

export async function signInAction(_previous: SignInState, form: FormData): Promise<SignInState> {
  const username = form.get("username");
  const password = form.get("password");
  if (typeof username !== "string" || typeof password !== "string") {
    return { message: signInMessage({ kind: "invalid" }), username: "" };
  }
  const outcome = await signIn(opsClient(), username, password);
  if (outcome.kind !== "ok") return { message: signInMessage(outcome), username };
  const options = sessionCookieOptions(outcome.expiresAt, readServerConfig().appEnv);
  (await cookies()).set(DESK_SESSION_COOKIE, outcome.token, options);
  redirect("/desk");
}

export async function signOutAction(): Promise<void> {
  const store = await cookies();
  await signOut(opsClient(), store.get(DESK_SESSION_COOKIE)?.value);
  store.delete(DESK_SESSION_COOKIE);
  redirect(SIGN_IN_PATH);
}

export type DeskActionState = { message: string | null };

async function finish(outcome: ActionOutcome): Promise<DeskActionState> {
  const result = actionResult(outcome);
  if (result.kind === "sign_in") redirect(SIGN_IN_PATH);
  if (result.kind === "done") {
    refresh();
    return { message: null };
  }
  if (result.stale) refresh();
  return { message: result.message };
}

function asText(value: unknown): string {
  return typeof value === "string" ? value : "";
}

export async function takeOverAction(conversationId: unknown): Promise<DeskActionState> {
  return finish(await takeOver(opsClient(), await sessionToken(), asText(conversationId)));
}

export async function closeCaseAction(conversationId: unknown): Promise<DeskActionState> {
  return finish(await closeCase(opsClient(), await sessionToken(), asText(conversationId)));
}

export async function sendReplyAction(conversationId: unknown, text: unknown): Promise<DeskActionState> {
  return finish(await sendReply(opsClient(), await sessionToken(), asText(conversationId), asText(text)));
}

export interface BrandPolicyFormState {
  message: string | null;
  saved: boolean;
}

/** Ops head only: the backend refuses anyone else (403), whatever the browser sends. */
export async function saveBrandPolicyAction(
  _previous: BrandPolicyFormState,
  form: FormData,
): Promise<BrandPolicyFormState> {
  const parsed = policyChangeFromForm(form);
  if (parsed.kind !== "ok") return { message: brandPolicyMessage(parsed.kind), saved: false };
  const outcome = await saveBrandPolicy(opsClient(), await sessionToken(), parsed.change);
  if (outcome.kind === "unauthorized") redirect(SIGN_IN_PATH);
  if (outcome.kind === "ok") {
    refresh();
    return { message: BRAND_POLICY_SAVED, saved: true };
  }
  return { message: brandPolicyMessage(outcome.kind), saved: false };
}

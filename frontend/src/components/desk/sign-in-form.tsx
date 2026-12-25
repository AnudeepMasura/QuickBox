"use client";

import { useActionState } from "react";

import { signInAction, type SignInState } from "@/app/(desk)/actions";
import { MAX_PASSWORD_LENGTH, MAX_USERNAME_LENGTH } from "@/lib/ops/backend";

const INITIAL: SignInState = { message: null, username: "" };

const FIELD =
  "mt-1 block w-full rounded-md border border-desk-rule bg-desk-paper px-3 py-2 text-base text-desk-ink outline-none focus-visible:border-desk-ink focus-visible:ring-2 focus-visible:ring-desk-ink/20";

export function SignInForm() {
  const [state, formAction, pending] = useActionState(signInAction, INITIAL);
  return (
    <form action={formAction} className="mt-6 flex flex-col gap-4">
      <label className="block text-sm font-medium">
        Username
        <input
          name="username"
          defaultValue={state.username}
          required
          maxLength={MAX_USERNAME_LENGTH}
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          className={FIELD}
        />
      </label>
      <label className="block text-sm font-medium">
        Password
        <input
          name="password"
          type="password"
          required
          maxLength={MAX_PASSWORD_LENGTH}
          autoComplete="current-password"
          className={FIELD}
        />
      </label>
      {state.message ? (
        <p role="alert" className="text-sm leading-snug text-desk-alert">
          {state.message}
        </p>
      ) : null}
      <button
        type="submit"
        disabled={pending}
        className="rounded-md bg-desk-ink px-4 py-2.5 text-base font-semibold text-desk-paper hover:bg-desk-ink/90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-desk-ink disabled:opacity-60"
      >
        {pending ? "Signing in…" : "Sign in"}
      </button>
    </form>
  );
}

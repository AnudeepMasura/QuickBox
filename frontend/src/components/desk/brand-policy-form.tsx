"use client";

import { useActionState, useId } from "react";

import {
  saveBrandPolicyAction,
  type BrandPolicyFormState,
} from "@/app/(desk)/actions";
import { CHAT_LANGUAGES } from "@/lib/chat/types";
import {
  BRAND_ACTION_LABELS,
  LANGUAGE_LABELS,
  TONE_LABELS,
} from "@/lib/ops/display";
import {
  BRAND_ACTIONS,
  MAX_UNCLEAR_BEFORE_HAND_OFF,
  TONES,
  type BrandPolicy,
} from "@/lib/ops/types";

const IDLE: BrandPolicyFormState = { message: null, saved: false };
const HAND_OFF_CHOICES = Array.from(
  { length: MAX_UNCLEAR_BEFORE_HAND_OFF },
  (_, index) => index + 1,
);

const LEGEND = "text-sm font-semibold";
const CHOICE = "flex items-start gap-2 py-1 text-[0.9375rem] leading-snug";
const BOX = "mt-0.5 size-4 shrink-0 accent-desk-ink";
const SAVE =
  "rounded-md bg-desk-ink px-3.5 py-1.5 text-[0.9375rem] font-semibold text-desk-paper hover:bg-desk-ink/90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-desk-ink disabled:opacity-60";

/**
 * One brand's settings. The browser keeps what is ticked; the server checks all of it again.
 * The form takes a new key after a save, so it starts again from what was stored, while the
 * answer, kept here and shown outside it, survives that.
 */
export function BrandPolicyForm({ policy }: { policy: BrandPolicy }) {
  const [state, action, pending] = useActionState(saveBrandPolicyAction, IDLE);
  // Unique per form, whatever characters the brand name holds.
  const prefix = useId();
  const id = (name: string) => `${prefix}-${name}`;

  return (
    <div className="mt-3">
      <form key={policy.updated_at ?? "default"} action={action}>
        <input type="hidden" name="brand" value={policy.brand} />
        <div className="grid gap-x-8 gap-y-4 sm:grid-cols-2 xl:grid-cols-[1.1fr_1.4fr_0.9fr_1fr]">
          <fieldset>
            <legend className={LEGEND}>Tone of the first message</legend>
            {TONES.map((tone) => (
              <label key={tone} className={CHOICE}>
                <input
                  type="radio"
                  name="tone"
                  value={tone}
                  defaultChecked={policy.tone === tone}
                  className={BOX}
                />
                <span>
                  {TONE_LABELS[tone].name}
                  <span className="block text-sm text-desk-muted">
                    {TONE_LABELS[tone].example}
                  </span>
                </span>
              </label>
            ))}
          </fieldset>

          <fieldset aria-describedby={id("actions-note")}>
            <legend className={LEGEND}>
              The bot may, after the customer says yes
            </legend>
            {BRAND_ACTIONS.map((brandAction) => (
              <label key={brandAction} className={CHOICE}>
                <input
                  type="checkbox"
                  name="allowed_actions"
                  value={brandAction}
                  defaultChecked={policy.allowed_actions.includes(brandAction)}
                  className={BOX}
                />
                {BRAND_ACTION_LABELS[brandAction]}
              </label>
            ))}
            <p id={id("actions-note")} className="mt-1 text-sm text-desk-muted">
              Anything unticked goes to the desk.
            </p>
          </fieldset>

          <fieldset aria-describedby={id("languages-note")}>
            <legend className={LEGEND}>Languages the bot answers in</legend>
            {CHAT_LANGUAGES.map((language) => (
              <label key={language} className={CHOICE}>
                <input
                  type="checkbox"
                  name="languages"
                  value={language}
                  defaultChecked={policy.languages.includes(language)}
                  className={BOX}
                />
                {LANGUAGE_LABELS[language]}
              </label>
            ))}
            <p
              id={id("languages-note")}
              className="mt-1 text-sm text-desk-muted"
            >
              A customer writing in another one goes to the desk.
            </p>
          </fieldset>

          <fieldset>
            <legend className={LEGEND}>Hand to the desk after</legend>
            {HAND_OFF_CHOICES.map((count) => (
              <label key={count} className={CHOICE}>
                <input
                  type="radio"
                  name="hand_off_after_unclear"
                  value={count}
                  defaultChecked={policy.hand_off_after_unclear === count}
                  className={BOX}
                />
                <span>
                  {count === 1
                    ? "1 message it cannot understand"
                    : `${count} messages it cannot understand`}
                  {count === MAX_UNCLEAR_BEFORE_HAND_OFF ? (
                    <span className="block text-sm text-desk-muted">
                      The most any brand can set
                    </span>
                  ) : null}
                </span>
              </label>
            ))}
          </fieldset>
        </div>

        <button type="submit" disabled={pending} className={`mt-4 ${SAVE}`}>
          {pending ? "Saving…" : `Save ${policy.brand}`}
        </button>
      </form>
      <p
        role="status"
        className={`mt-2 min-h-5 text-sm ${state.saved ? "text-desk-ink" : "font-medium text-desk-alert"}`}
      >
        {pending ? null : state.message}
      </p>
    </div>
  );
}

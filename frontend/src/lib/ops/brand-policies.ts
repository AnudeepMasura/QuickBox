/**
 * The brand-policy form (Phase 20): what the ops head ticked, checked before it goes
 * to the backend. The form comes from the browser, so every value is user input.
 */

import { CHAT_LANGUAGES } from "@/lib/chat/types";
import { BRAND_ACTIONS, TONES, isBrandName, isHandOffLimit, type BrandPolicyChange } from "@/lib/ops/types";
import { isOneOf } from "@/lib/validate";

export type PolicyForm = { kind: "ok"; change: BrandPolicyChange } | { kind: "no_language" } | { kind: "invalid" };

/** The ticked boxes of one group, each once, in the list's own order; null if any is unknown. */
function ticked<T extends string>(form: FormData, name: string, options: readonly T[]): T[] | null {
  const values = form.getAll(name);
  if (!values.every((value) => isOneOf(options, value))) return null;
  return options.filter((option) => values.includes(option));
}

export function policyChangeFromForm(form: FormData): PolicyForm {
  const brand = form.get("brand");
  const tone = form.get("tone");
  const handOff = Number(form.get("hand_off_after_unclear"));
  const actions = ticked(form, "allowed_actions", BRAND_ACTIONS);
  const languages = ticked(form, "languages", CHAT_LANGUAGES);
  if (!isBrandName(brand) || !isOneOf(TONES, tone) || !isHandOffLimit(handOff) || actions === null || languages === null) {
    return { kind: "invalid" };
  }
  if (languages.length === 0) return { kind: "no_language" };
  return {
    kind: "ok",
    change: { brand, tone, allowed_actions: actions, languages, hand_off_after_unclear: handOff },
  };
}

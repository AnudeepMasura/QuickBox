import { describe, expect, it } from "vitest";

import { policyChangeFromForm } from "@/lib/ops/brand-policies";

function form(entries: [string, string][]): FormData {
  const data = new FormData();
  for (const [name, value] of entries) data.append(name, value);
  return data;
}

const STRICT: [string, string][] = [
  ["brand", "Test Brand"],
  ["tone", "formal"],
  ["allowed_actions", "rto"],
  ["allowed_actions", "reattempt"],
  ["languages", "hi"],
  ["languages", "en"],
  ["hand_off_after_unclear", "1"],
];

describe("policyChangeFromForm", () => {
  it("reads a whole policy, in a fixed order", () => {
    expect(policyChangeFromForm(form(STRICT))).toEqual({
      kind: "ok",
      change: {
        brand: "Test Brand",
        tone: "formal",
        allowed_actions: ["reattempt", "rto"],
        languages: ["en", "hi"],
        hand_off_after_unclear: 1,
      },
    });
  });

  it("lets a brand leave every action to the desk", () => {
    const outcome = policyChangeFromForm(form(STRICT.filter(([name]) => name !== "allowed_actions")));

    expect(outcome.kind === "ok" && outcome.change.allowed_actions).toEqual([]);
  });

  it("asks for a language when none is ticked", () => {
    expect(policyChangeFromForm(form(STRICT.filter(([name]) => name !== "languages")))).toEqual({
      kind: "no_language",
    });
  });

  it("counts a ticked box once", () => {
    const outcome = policyChangeFromForm(form([...STRICT, ["languages", "en"]]));

    expect(outcome.kind === "ok" && outcome.change.languages).toEqual(["en", "hi"]);
  });

  it.each([
    ["no brand", STRICT.filter(([name]) => name !== "brand")],
    ["an empty brand", [["brand", ""], ...STRICT.slice(1)]],
    ["a brand too long", [["brand", "B".repeat(101)], ...STRICT.slice(1)]],
    ["an unknown tone", STRICT.map(([n, v]) => [n, n === "tone" ? "sarcastic" : v])],
    ["STOP as an action", [...STRICT, ["allowed_actions", "opt_out"]]],
    ["an unknown language", [...STRICT, ["languages", "fr"]]],
    ["a later hand-off than global", STRICT.map(([n, v]) => [n, n === "hand_off_after_unclear" ? "3" : v])],
    ["no hand-off", STRICT.filter(([name]) => name !== "hand_off_after_unclear")],
  ] as [string, [string, string][]][])("refuses %s", (_name, entries) => {
    expect(policyChangeFromForm(form(entries))).toEqual({ kind: "invalid" });
  });
});

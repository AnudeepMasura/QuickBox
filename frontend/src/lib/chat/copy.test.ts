import { describe, expect, it } from "vitest";

import { CHAT_LANGUAGES } from "@/lib/chat/types";
import { chatCopy, htmlLangFor, languageFromBrowser, localeFor } from "@/lib/chat/copy";

describe("chatCopy", () => {
  it("has every text in every language, none left empty", () => {
    const keys = Object.keys(chatCopy("en")).sort();
    for (const language of CHAT_LANGUAGES) {
      const copy = chatCopy(language);
      expect(Object.keys(copy).sort()).toEqual(keys);
      for (const value of Object.values(copy)) {
        const text = typeof value === "function" ? value("Test Brand") : value;
        expect(text.trim()).not.toBe("");
      }
    }
  });

  it("names the brand in the header line", () => {
    for (const language of CHAT_LANGUAGES) {
      expect(chatCopy(language).aboutOrder("Test Brand")).toContain("Test Brand");
    }
  });

  it("writes Hindi in Devanagari, Tamil in Tamil script and Hinglish in Roman script", () => {
    const devanagari = /[\u0900-\u097F]/;
    const tamil = /[\u0B80-\u0BFF]/;
    expect(chatCopy("hi").placeholder).toMatch(devanagari);
    expect(chatCopy("ta").placeholder).toMatch(tamil);
    expect(chatCopy("hinglish").placeholder).not.toMatch(devanagari);
    expect(chatCopy("hinglish").placeholder).toMatch(/^[\x20-\x7E…]+$/);
  });
});

describe("languageFromBrowser", () => {
  it.each([
    [["hi-IN", "en"], "hi"],
    [["ta"], "ta"],
    [["en-GB", "hi"], "en"],
    [["fr-FR"], "en"],
    [[], "en"],
  ])("%j reads as %s", (languages, expected) => {
    expect(languageFromBrowser(languages)).toBe(expected);
  });
});

describe("locale and lang attribute", () => {
  it("formats in Indian locales", () => {
    expect(localeFor("en")).toBe("en-IN");
    expect(localeFor("hi")).toBe("hi-IN");
    expect(localeFor("hinglish")).toBe("en-IN");
    expect(localeFor("ta")).toBe("ta-IN");
  });

  it("tells screen readers Hinglish is Hindi in Latin script", () => {
    expect(htmlLangFor("hinglish")).toBe("hi-Latn");
    expect(htmlLangFor("ta")).toBe("ta");
  });
});

import { describe, expect, it } from "vitest";

import {
  MAX_CHAT_MESSAGE_CHARS,
  cleanMessageText,
  isChatConversation,
  isChatToken,
} from "@/lib/chat/types";

const TOKEN = "b2NjdXBpZWQtYnktYS1zaWduZWQtY2hhdC1saW5rLTA";

const CONVERSATION = {
  language: "hi",
  brand: "Test Brand",
  status: "bot",
  messages: [
    { sender: "bot", body: "नमस्ते", sent_at: "2026-12-24T04:30:00Z" },
    { sender: "customer", body: "kal shaam", sent_at: "2026-12-24T04:31:00Z" },
    { sender: "desk", body: "Hello", sent_at: "2026-12-24T04:32:00Z" },
  ],
};

describe("isChatToken", () => {
  it("accepts 43 URL-safe base64 characters", () => {
    expect(TOKEN).toHaveLength(43);
    expect(isChatToken(TOKEN)).toBe(true);
    expect(isChatToken("A".repeat(41) + "-_")).toBe(true);
  });

  it.each([
    ["empty", ""],
    ["too short", "A".repeat(42)],
    ["too long", "A".repeat(44)],
    ["standard base64", "+".repeat(43)],
    ["padding", "A".repeat(42) + "="],
    ["a newline", "A".repeat(42) + "\n"],
    ["a path", "../".repeat(14) + "A"],
  ])("refuses %s", (_label, value) => {
    expect(isChatToken(value)).toBe(false);
  });
});

describe("isChatConversation", () => {
  it("accepts what the backend sends", () => {
    expect(isChatConversation(CONVERSATION)).toBe(true);
  });

  it.each([
    ["not an object", "nope"],
    ["an unknown language", { ...CONVERSATION, language: "fr" }],
    ["an unknown status", { ...CONVERSATION, status: "paused" }],
    ["a missing brand", { ...CONVERSATION, brand: undefined }],
    ["messages that are not a list", { ...CONVERSATION, messages: {} }],
    [
      "a desk note leaking through",
      { ...CONVERSATION, messages: [{ sender: "system", body: "x", sent_at: "2026-12-24T04:30:00Z" }] },
    ],
    [
      "a message without a time",
      { ...CONVERSATION, messages: [{ sender: "bot", body: "x" }] },
    ],
    [
      "a message with a time that is not a date",
      { ...CONVERSATION, messages: [{ sender: "bot", body: "x", sent_at: "soon" }] },
    ],
  ])("refuses %s", (_label, value) => {
    expect(isChatConversation(value)).toBe(false);
  });
});

describe("cleanMessageText", () => {
  it("trims what was typed", () => {
    expect(cleanMessageText("  kal shaam \n")).toBe("kal shaam");
  });

  it("keeps line breaks inside a message", () => {
    expect(cleanMessageText("Flat 9\nRose Villa")).toBe("Flat 9\nRose Villa");
  });

  it("accepts the longest message the backend allows", () => {
    expect(cleanMessageText("x".repeat(MAX_CHAT_MESSAGE_CHARS))).toHaveLength(MAX_CHAT_MESSAGE_CHARS);
  });

  it("counts characters as the backend does: an emoji is one, not two", () => {
    const emoji = "\u{1F4E6}";
    expect(cleanMessageText(emoji.repeat(MAX_CHAT_MESSAGE_CHARS))).not.toBeNull();
    expect(cleanMessageText(emoji.repeat(MAX_CHAT_MESSAGE_CHARS + 1))).toBeNull();
  });

  it.each([
    ["nothing", ""],
    ["only space", " \n\t "],
    ["too long", "x".repeat(MAX_CHAT_MESSAGE_CHARS + 1)],
    ["a NUL character", "come at 5\u0000pm"],
    ["a lone surrogate", "come \ud800 at 5pm"],
  ])("refuses %s", (_label, value) => {
    expect(cleanMessageText(value)).toBeNull();
  });
});

import { describe, expect, it } from "vitest";

import {
  FAST_POLL_MS,
  IDLE_POLL_MS,
  POLL_MS,
  formatTime,
  groupByDay,
  nextPollDelay,
  showTyping,
  tokenFromHash,
} from "@/lib/chat/display";
import type { ChatMessage } from "@/lib/chat/types";

const TOKEN = "b2NjdXBpZWQtYnktYS1zaWduZWQtY2hhdC1saW5rLTA";

function message(sender: ChatMessage["sender"], sentAt: string, body = "x"): ChatMessage {
  return { sender, body, sent_at: sentAt };
}

describe("tokenFromHash", () => {
  it("reads the token from the link's fragment", () => {
    expect(tokenFromHash(`#${TOKEN}`)).toBe(TOKEN);
  });

  it.each(["", "#", "#short", `#${TOKEN}x`, `#${TOKEN.slice(0, 42)}=`, TOKEN])(
    "finds no token in %j",
    (hash) => {
      expect(tokenFromHash(hash)).toBeNull();
    },
  );
});

describe("groupByDay", () => {
  it("starts a new group when the calendar day changes in India", () => {
    const messages = [
      // 23 Dec, 23:50 IST and 24 Dec, 00:10 IST: two days, though 20 minutes apart.
      message("bot", "2026-12-23T18:20:00Z"),
      message("customer", "2026-12-23T18:40:00Z"),
      message("bot", "2026-12-24T04:30:00Z"),
    ];

    const groups = groupByDay(messages, "en-IN", "Asia/Kolkata");

    expect(groups.map((g) => [g.label, g.messages.length])).toEqual([
      ["23 December", 1],
      ["24 December", 2],
    ]);
  });

  it("labels the day in the conversation's language", () => {
    const [group] = groupByDay([message("bot", "2026-12-24T04:30:00Z")], "hi-IN", "Asia/Kolkata");

    expect(group.label).toBe("24 दिसंबर");
  });

  it("returns nothing for no messages", () => {
    expect(groupByDay([], "en-IN", "Asia/Kolkata")).toEqual([]);
  });
});

describe("showTyping", () => {
  const waiting = { status: "bot" as const, lastSender: "customer" as const, awaitingReply: true };

  it("shows while the bot owes a reply to a message sent from this page", () => {
    expect(showTyping(waiting)).toBe(true);
  });

  it("never shows for a person or a closed chat, or once the bot has replied", () => {
    expect(showTyping({ ...waiting, status: "desk" })).toBe(false);
    expect(showTyping({ ...waiting, status: "closed" })).toBe(false);
    expect(showTyping({ ...waiting, lastSender: "bot" })).toBe(false);
  });

  it("does not show when nothing was sent from here, or the wait ran out", () => {
    expect(showTyping({ ...waiting, awaitingReply: false })).toBe(false);
  });
});

describe("nextPollDelay", () => {
  it("polls fast while a reply is expected, normally otherwise, slowly once closed", () => {
    expect(nextPollDelay({ status: "bot", awaitingReply: true, hidden: false })).toBe(FAST_POLL_MS);
    expect(nextPollDelay({ status: "bot", awaitingReply: false, hidden: false })).toBe(POLL_MS);
    expect(nextPollDelay({ status: "desk", awaitingReply: true, hidden: false })).toBe(POLL_MS);
    expect(nextPollDelay({ status: "closed", awaitingReply: false, hidden: false })).toBe(
      IDLE_POLL_MS,
    );
  });

  it("polls slowly while the page is hidden", () => {
    expect(nextPollDelay({ status: "bot", awaitingReply: true, hidden: true })).toBe(IDLE_POLL_MS);
  });
});

describe("formatTime", () => {
  it("shows the time in India, whatever the phone's own zone", () => {
    expect(formatTime("2026-12-24T04:30:00Z", "en-IN", "Asia/Kolkata")).toMatch(/^10:00\s?am$/i);
    expect(formatTime("2026-12-24T13:05:00Z", "en-IN", "Asia/Kolkata")).toMatch(/^6:35\s?pm$/i);
  });
});

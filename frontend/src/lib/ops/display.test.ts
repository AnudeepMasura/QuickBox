import { describe, expect, it } from "vitest";

import {
  actionResult,
  brandPolicyMessage,
  chatLinkFor,
  conflictMessage,
  costRulerPosition,
  deskState,
  formatClock,
  formatInr,
  formatMinutes,
  formatSince,
  paymentLabel,
  signInMessage,
  timelineText,
} from "@/lib/ops/display";
import { DESK_CONFLICTS } from "@/lib/ops/backend";
import { DETAIL } from "@/lib/ops/fixtures";
import { CASE_EVENT_KINDS, type TimelineEvent } from "@/lib/ops/types";

describe("deskState", () => {
  const me = "asha";

  it.each([
    ["the bot has it", { handler: "bot", desk_user: null, case_status: "in_progress" }, "bot"],
    ["nobody on the desk has it yet", { handler: "desk", desk_user: null, case_status: "handed_off" }, "queue"],
    ["I hold it", { handler: "desk", desk_user: "asha", case_status: "handed_off" }, "mine"],
    ["a colleague holds it", { handler: "desk", desk_user: "bharat", case_status: "handed_off" }, "colleague"],
    ["it is closed", { handler: "desk", desk_user: "asha", case_status: "closed" }, "closed"],
    ["the bot closed it", { handler: "bot", desk_user: null, case_status: "closed", outcome: "reattempt_booked" }, "closed"],
    // R-34: abuse closes the case, but a person should still look at it once.
    ["the bot ended it after abuse", { handler: "bot", desk_user: null, case_status: "closed", outcome: "ended_politely" }, "review"],
    ["someone looked at the abuse case", { handler: "desk", desk_user: "bharat", case_status: "closed", outcome: "ended_politely" }, "closed"],
  ] as const)("says %s", (_why, fields, state) => {
    expect(deskState({ ...DETAIL, ...fields }, me)).toBe(state);
  });
});

describe("chatLinkFor", () => {
  const url = "https://chat.example.test/chat/1#t=occupied";

  // The link opens the chat for anyone: it reaches the browser only where the button shows.
  it.each(["bot", "queue", "review", "colleague", "closed"] as const)("keeps the link on the server when it is %s", (state) => {
    expect(chatLinkFor(state, false, url)).toBeNull();
  });

  it("keeps the link on the server when the customer said STOP", () => {
    expect(chatLinkFor("mine", true, url)).toBeNull();
  });

  it("hands the link to the holder", () => {
    expect(chatLinkFor("mine", false, url)).toBe(url);
  });
});

describe("conflictMessage", () => {
  it("explains every refusal differently", () => {
    const messages = DESK_CONFLICTS.map(conflictMessage);

    expect(new Set(messages).size).toBe(DESK_CONFLICTS.length);
    expect(messages.every((message) => message.length > 0)).toBe(true);
  });
});

describe("formatInr", () => {
  it.each([
    ["0.24", "₹0.24"],
    ["0.00", "₹0.00"],
    ["10.00", "₹10.00"],
    ["1234567.50", "₹12,34,567.50"],
  ])("shows %s as %s", (value, shown) => {
    expect(formatInr(value)).toBe(shown);
  });
});

describe("formatMinutes", () => {
  it.each([
    [0, "0 min"],
    [42.5, "43 min"],
    [59.6, "1 h"],
    [125, "2 h 5 min"],
    [1440, "1 d"],
    [1500, "1 d 1 h"],
  ])("shows %d minutes as %s", (minutes, shown) => {
    expect(formatMinutes(minutes)).toBe(shown);
  });
});

describe("formatSince", () => {
  const now = new Date("2026-12-24T05:00:00Z");

  it.each([
    ["2026-12-24T04:59:30Z", "just now"],
    ["2026-12-24T05:00:20Z", "just now"],
    ["2026-12-24T04:48:00Z", "12 min"],
    ["2026-12-24T02:55:00Z", "2 h 5 min"],
  ])("shows %s as %s", (since, shown) => {
    expect(formatSince(since, now)).toBe(shown);
  });
});

describe("formatClock", () => {
  it("shows India time, whatever the server's zone", () => {
    expect(formatClock("2026-12-24T04:45:00Z")).toBe("24 Dec, 10:15");
    expect(formatClock("2026-12-24T20:05:00Z")).toBe("25 Dec, 01:35");
  });
});

describe("costRulerPosition", () => {
  it.each([
    ["0.00", 0],
    ["7.50", 0.5],
    ["15.00", 1],
    ["40.00", 1],
  ])("places %s at %d of the ruler", (value, position) => {
    expect(costRulerPosition(value, 15)).toBe(position);
  });
});

describe("signInMessage", () => {
  it.each([
    [{ kind: "refused" }, "Wrong username or password."],
    [{ kind: "invalid" }, "Enter your username and a password of up to 128 characters."],
    [{ kind: "unavailable" }, "Sign-in is not answering right now. Try again in a minute."],
    [{ kind: "throttled", retryAfter: 30 }, "Too many tries. Wait 1 minute, then try again."],
    // Rounded up: telling someone to wait 1 minute when it is 90 seconds wastes a try.
    [{ kind: "throttled", retryAfter: 90 }, "Too many tries. Wait 2 minutes, then try again."],
    [{ kind: "throttled", retryAfter: 240 }, "Too many tries. Wait 4 minutes, then try again."],
  ] as const)("explains %j", (outcome, message) => {
    expect(signInMessage(outcome)).toBe(message);
  });
});

describe("actionResult", () => {
  it("says a done action needs a fresh page", () => {
    expect(actionResult({ kind: "ok" })).toEqual({ kind: "done" });
  });

  it("sends an expired session to sign-in", () => {
    expect(actionResult({ kind: "unauthorized" })).toEqual({ kind: "sign_in" });
  });

  it("refreshes the page after a conflict: someone else changed it", () => {
    expect(actionResult({ kind: "conflict", code: "not_your_conversation" })).toEqual({
      kind: "refused",
      message: conflictMessage("not_your_conversation"),
      stale: true,
    });
  });

  it.each([
    [{ kind: "not_found" }, "This conversation no longer exists.", true],
    [{ kind: "invalid" }, "Write a message of 1 to 1000 characters.", false],
    // A timeout can come after the backend acted: never claim nothing happened.
    [{ kind: "unavailable" }, "RescueFlow did not answer. Check the conversation before you try again.", true],
  ] as const)("explains %j", (outcome, message, stale) => {
    expect(actionResult(outcome)).toEqual({ kind: "refused", message, stale });
  });
});

describe("paymentLabel", () => {
  it.each([
    ["COD", 899, "Cash on delivery, ₹899"],
    ["COD", 125000, "Cash on delivery, ₹1,25,000"],
    ["PREPAID_PENDING", 899, "Prepaid link sent, ₹899 due"],
    // A mode the TMS has not shown us yet: say what it said, not a guess.
    ["PREPAID", 0, "PREPAID"],
  ])("shows %s with %d as %s", (mode, amount, shown) => {
    expect(paymentLabel(mode, amount)).toBe(shown);
  });
});

describe("timelineText", () => {
  const at = "2026-12-24T04:31:00Z";
  const event = (kind: TimelineEvent["kind"], detail: TimelineEvent["detail"] = {}, actor: string | null = null) =>
    ({ kind, occurred_at: at, actor, detail }) satisfies TimelineEvent;

  it.each(CASE_EVENT_KINDS)("names %s in plain words", (kind) => {
    expect(timelineText(event(kind)).title).not.toBe("");
  });

  it.each([
    [event("ndr_received"), "NDR received from the TMS", null],
    [event("contacted"), "First message sent to the customer", null],
    [
      event("intent_understood", { intent: "reschedule", source: "rules" }),
      "Understood: wants a new delivery day",
      "Read by the rules",
    ],
    [
      event("intent_understood", { intent: "address_change", source: "withheld" }),
      "Understood: wants to change the address",
      "Read locally: the message holds an address, so it never went to the AI model",
    ],
    [event("details_collected", { action: "reattempt", parts: ["date", "slot"] }), "Collected: day, time slot", null],
    [event("pincode_checked", { pincode_result: "invalid" }), "Pincode checked", "Not a valid pincode"],
    [event("confirmation_requested", { action: "address_update" }), "Read back: address change", "Waiting for a yes"],
    [event("confirmed", { action: "reattempt" }), "Customer said yes: re-attempt", null],
    [event("tms_write_sent", { action: "reattempt", attempt: 2 }), "Sent to the TMS: re-attempt", "Attempt 2"],
    [
      event("tms_write_failed_temporarily", { action: "reattempt", http_status: 503, error_code: "TRANSIENT" }),
      "The TMS did not answer: re-attempt",
      "HTTP 503. To be sent again with the same key, so the TMS applies it only once",
    ],
    [
      event("tms_write_failed", { action: "reattempt", error_code: "GUARD_ALREADY_SCHEDULED" }),
      "TMS update not done: re-attempt",
      "A re-attempt was already booked",
    ],
    [
      event("tms_write_failed", { action: "address_update", http_status: 422, error_code: "BAD_PINCODE" }),
      "TMS update not done: address change",
      "The TMS answered HTTP 422 (BAD_PINCODE)",
    ],
    [
      event("tms_write_succeeded", { action: "reattempt", verified: true }),
      "TMS updated: re-attempt",
      "The TMS answer shows the change",
    ],
    [
      event("tms_write_succeeded", { action: "address_update", verified: false }),
      "TMS updated: address change",
      "The TMS answer does not show the change: check it in the TMS",
    ],
    [event("escalated", { reason: "no_reply" }), "Handed to the desk", "No reply after the reminder"],
    [
      event("escalated", { reason: "brand_policy" }),
      "Handed to the desk",
      "The brand's policy leaves this to a person",
    ],
    [event("taken_over", {}, "asha"), "Taken over by asha", null],
    [event("opted_out"), "Customer said STOP", "Never messaged again"],
    [event("resolved", { outcome: "closed_by_desk" }, "asha"), "Closed by the desk", "Case closed by asha"],
    [event("resolved", { outcome: "reattempt_booked" }), "Re-attempt booked", "Case closed"],
    [event("resolved"), "Case closed", null],
    [event("taken_over"), "Taken over by the desk", null],
    [
      event("tms_write_failed", { action: "reattempt", error_code: "PROTOCOL_ERROR" }),
      "TMS update not done: re-attempt",
      "The TMS answer could not be read: check the shipment in the TMS",
    ],
    [event("tms_write_failed", { action: "rto", error_code: "SOMETHING_NEW" }), "TMS update not done: return to seller", "Refused (SOMETHING_NEW)"],
  ])("describes %j", (value, title, detail) => {
    expect(timelineText(value)).toEqual({ title, detail });
  });
});

describe("brandPolicyMessage", () => {
  it.each([
    ["no_language", "Keep at least one language: the bot must be able to answer."],
    ["invalid", "These settings cannot be saved. Reload the page and try again."],
    ["forbidden", "Only the ops head can change brand policies."],
    ["not_found", "No case has this brand any more. Reload the page."],
    ["unavailable", "Not saved: RescueFlow is not answering. Try again in a moment."],
  ] as const)("explains %s", (problem, message) => {
    expect(brandPolicyMessage(problem)).toBe(message);
  });
});

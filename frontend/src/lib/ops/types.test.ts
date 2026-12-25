import { describe, expect, it } from "vitest";

import {
  isConversationDetail,
  isConversationId,
  isConversationPage,
  isOpsMetrics,
  isOpsUser,
} from "@/lib/ops/types";
import { DETAIL, METRICS, PAGE, SUMMARY } from "@/lib/ops/fixtures";

describe("isOpsUser", () => {
  it("accepts a username and a known role", () => {
    expect(isOpsUser({ username: "asha", role: "desk" })).toBe(true);
    expect(isOpsUser({ username: "ravi", role: "ops_head" })).toBe(true);
  });

  it.each([null, {}, { username: "asha" }, { username: "asha", role: "admin" }, { username: 7, role: "desk" }])(
    "refuses %j",
    (value) => {
      expect(isOpsUser(value)).toBe(false);
    },
  );
});

describe("isConversationId", () => {
  it("accepts a UUID in either case", () => {
    expect(isConversationId(SUMMARY.conversation_id)).toBe(true);
    expect(isConversationId(SUMMARY.conversation_id.toUpperCase())).toBe(true);
  });

  it.each(["", "not-a-uuid", `${SUMMARY.conversation_id}x`, "../../auth/me", "0".repeat(36)])(
    "refuses %j",
    (value) => {
      expect(isConversationId(value)).toBe(false);
    },
  );
});

describe("isConversationPage", () => {
  it("accepts a page from the backend", () => {
    expect(isConversationPage(PAGE)).toBe(true);
  });

  it.each([
    ["an unknown case status", { ...PAGE, items: [{ ...SUMMARY, case_status: "lost" }] }],
    ["an unknown reason code", { ...PAGE, items: [{ ...SUMMARY, reason_code: "ALIENS" }] }],
    ["a missing count", { ...PAGE, counts: { ...PAGE.counts, mine: undefined } }],
    ["a negative count", { ...PAGE, counts: { ...PAGE.counts, all: -1 } }],
    ["a bad time", { ...PAGE, items: [{ ...SUMMARY, last_message_at: "soon" }] }],
    ["a numeric cursor", { ...PAGE, next_cursor: 7 }],
  ])("refuses %s", (_, value) => {
    expect(isConversationPage(value)).toBe(false);
  });
});

describe("isConversationDetail", () => {
  it("accepts a conversation with its messages and internal notes", () => {
    expect(isConversationDetail(DETAIL)).toBe(true);
  });

  it.each([
    ["an unknown sender", { ...DETAIL, messages: [{ ...DETAIL.messages[0], sender: "admin" }] }],
    ["a link that is not a URL", { ...DETAIL, chat_url: "javascript:alert(1)" }],
    ["a missing opt-out flag", { ...DETAIL, customer_opted_out: undefined }],
    ["a summary without its case facts", SUMMARY],
  ])("refuses %s", (_, value) => {
    expect(isConversationDetail(value)).toBe(false);
  });
});

describe("isOpsMetrics", () => {
  it("accepts the numbers, with money as exact strings or unknown", () => {
    expect(isOpsMetrics(METRICS)).toBe(true);
    expect(isOpsMetrics({ ...METRICS, llm_cost_inr: null, cost_per_rescue_inr: null })).toBe(true);
  });

  it.each([
    ["money as a float", { ...METRICS, llm_cost_inr: 12.5 }],
    ["money that is not a number", { ...METRICS, cost_per_rescue_inr: "cheap" }],
    ["an outcome missing", { ...METRICS, by_outcome: { reattempt_booked: 3 } }],
    ["a negative median", { ...METRICS, median_minutes_to_rescue: -4 }],
  ])("refuses %s", (_, value) => {
    expect(isOpsMetrics(value)).toBe(false);
  });
});

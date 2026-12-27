import { describe, expect, it } from "vitest";

import {
  isBrandList,
  isBrandPolicy,
  isBrandPolicyList,
  isConversationDetail,
  isConversationId,
  isConversationPage,
  isOpsMetrics,
  isOpsUser,
} from "@/lib/ops/types";
import { BRAND_POLICY, DEFAULT_BRAND_POLICY, DETAIL, METRICS, PAGE, SUMMARY } from "@/lib/ops/fixtures";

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

describe("the timeline (Phase 17)", () => {
  const event = DETAIL.timeline[2];

  it("accepts a conversation with its timeline", () => {
    expect(isConversationDetail(DETAIL)).toBe(true);
  });

  it.each([
    ["no timeline", { ...DETAIL, timeline: undefined }],
    ["an unknown kind", { ...DETAIL, timeline: [{ ...event, kind: "teleported" }] }],
    ["a bad time", { ...DETAIL, timeline: [{ ...event, occurred_at: "later" }] }],
    ["a numeric actor", { ...DETAIL, timeline: [{ ...event, actor: 7 }] }],
    ["an unknown intent", { ...DETAIL, timeline: [{ ...event, detail: { intent: "gossip" } }] }],
    ["an attempt as text", { ...DETAIL, timeline: [{ ...event, detail: { attempt: "2" } }] }],
    ["an unknown part", { ...DETAIL, timeline: [{ ...event, detail: { parts: ["mood"] } }] }],
    ["free text as an error code", { ...DETAIL, timeline: [{ ...event, detail: { error_code: "pin 1 bad" } }] }],
  ])("refuses %s", (_, value) => {
    expect(isConversationDetail(value)).toBe(false);
  });
});

describe("the funnel numbers (Phase 17)", () => {
  it("accepts the numbers with their rates and times", () => {
    expect(isOpsMetrics(METRICS)).toBe(true);
    expect(isOpsMetrics({ ...METRICS, rescued_share_of_contacted: null, median_minutes_to_resolve: null })).toBe(
      true,
    );
  });

  it.each([
    ["no contacted count", { ...METRICS, contacted: undefined }],
    ["a rate above one", { ...METRICS, rescued_share_of_cases: 1.5 }],
    ["a negative time", { ...METRICS, median_minutes_to_first_contact: -1 }],
    ["an escalated count as text", { ...METRICS, escalated: "2" }],
  ])("refuses %s", (_, value) => {
    expect(isOpsMetrics(value)).toBe(false);
  });
});

describe("isBrandList", () => {
  it("accepts names", () => {
    expect(isBrandList({ brands: ["Alpha", "Beta"] })).toBe(true);
  });

  it.each([null, {}, { brands: "Alpha" }, { brands: [1] }])("refuses %j", (value) => {
    expect(isBrandList(value)).toBe(false);
  });
});

describe("isBrandPolicyList", () => {
  it("accepts the brands with their policies", () => {
    expect(isBrandPolicyList({ brands: [BRAND_POLICY, DEFAULT_BRAND_POLICY] })).toBe(true);
    expect(isBrandPolicyList({ brands: [] })).toBe(true);
  });

  it.each([
    ["no list", {}],
    ["an unknown tone", { brands: [{ ...BRAND_POLICY, tone: "sarcastic" }] }],
    ["STOP as a brand action", { brands: [{ ...BRAND_POLICY, allowed_actions: ["opt_out"] }] }],
    ["no language", { brands: [{ ...BRAND_POLICY, languages: [] }] }],
    ["an unknown language", { brands: [{ ...BRAND_POLICY, languages: ["fr"] }] }],
    ["a later hand-off than global", { brands: [{ ...BRAND_POLICY, hand_off_after_unclear: 3 }] }],
    ["no hand-off at all", { brands: [{ ...BRAND_POLICY, hand_off_after_unclear: 0 }] }],
    ["a bad time", { brands: [{ ...BRAND_POLICY, updated_at: "yesterday" }] }],
    ["a missing flag", { brands: [{ ...BRAND_POLICY, configured: undefined }] }],
  ])("refuses %s", (_name, value) => {
    expect(isBrandPolicyList(value)).toBe(false);
  });

  it("checks a single saved policy the same way", () => {
    expect(isBrandPolicy(BRAND_POLICY)).toBe(true);
    expect(isBrandPolicy({ ...BRAND_POLICY, brand: "" })).toBe(false);
  });
});

import { describe, expect, it } from "vitest";

import type { ReadinessReport } from "@/lib/api/health";
import { summarizeBackendStatus } from "@/lib/status-display";

const REPORT: ReadinessReport = {
  status: "ok",
  service: "rescueflow-backend",
  version: "0.1.0",
  environment: "development",
  checked_at: "2026-12-22T10:00:00Z",
  checks: {
    database: { status: "ok", latency_ms: 3, error: null },
    redis: { status: "ok", latency_ms: 1, error: null },
  },
};

describe("summarizeBackendStatus", () => {
  it("summarizes a healthy backend", () => {
    expect(summarizeBackendStatus({ state: "online", report: REPORT })).toEqual({
      label: "Online",
      tone: "ok",
      detail: "All 2 dependency checks passed.",
    });
  });

  it("names the failing dependencies when degraded", () => {
    const degraded: ReadinessReport = {
      ...REPORT,
      status: "degraded",
      checks: { ...REPORT.checks, redis: { status: "error", latency_ms: 2000, error: "timeout" } },
    };

    const summary = summarizeBackendStatus({ state: "degraded", report: degraded });

    expect(summary.label).toBe("Degraded");
    expect(summary.tone).toBe("warn");
    expect(summary.detail).toBe("Backend is up, but these checks are failing: redis.");
  });

  it.each([
    ["timeout", /did not respond within 3 seconds/],
    ["unreachable", /cannot reach the backend/i],
    ["bad_response", /not a valid health report/],
  ] as const)("explains offline reason %s", (reason, expected) => {
    const summary = summarizeBackendStatus({ state: "offline", reason });

    expect(summary.label).toBe("Offline");
    expect(summary.tone).toBe("error");
    expect(summary.detail).toMatch(expected);
  });
});

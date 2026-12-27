import { describe, expect, it } from "vitest";

import { ApiError, type ApiClient, type ApiResponse } from "@/lib/api/client";
import { getBackendStatus } from "@/lib/api/health";

const OK_REPORT = {
  status: "ok",
  service: "rescueflow-backend",
  version: "0.1.0",
  environment: "development",
  checked_at: "2026-12-22T10:00:00Z",
  checks: {
    database: { status: "ok", latency_ms: 3.2, error: null },
    redis: { status: "ok", latency_ms: 1.1, error: null },
  },
};

const DEGRADED_REPORT = {
  ...OK_REPORT,
  status: "degraded",
  checks: {
    ...OK_REPORT.checks,
    redis: { status: "error", latency_ms: 2000, error: "timeout" },
  },
};

async function neverPosts(): Promise<ApiResponse> {
  throw new Error("the readiness check never posts");
}

function clientReturning(response: Omit<ApiResponse, "headers">): ApiClient {
  return { get: async () => ({ ...response, headers: new Headers() }), post: neverPosts, put: neverPosts };
}

function clientThrowing(error: unknown): ApiClient {
  return {
    get: async () => {
      throw error;
    },
    post: neverPosts,
    put: neverPosts,
  };
}

describe("getBackendStatus", () => {
  it("reports online when the backend is ready", async () => {
    const status = await getBackendStatus(clientReturning({ status: 200, body: OK_REPORT }));

    expect(status).toEqual({ state: "online", report: OK_REPORT });
  });

  it("reports degraded when a dependency is down", async () => {
    const status = await getBackendStatus(
      clientReturning({ status: 503, body: DEGRADED_REPORT }),
    );

    expect(status).toEqual({ state: "degraded", report: DEGRADED_REPORT });
  });

  it("reports offline/bad_response when the body is not a readiness report", async () => {
    const status = await getBackendStatus(
      clientReturning({ status: 200, body: { hello: "world" } }),
    );

    expect(status).toEqual({ state: "offline", reason: "bad_response" });
  });

  it.each([
    ["timeout", "timeout"],
    ["network", "unreachable"],
    ["invalid_json", "bad_response"],
  ] as const)("maps ApiError kind %s to offline reason %s", async (kind, reason) => {
    const status = await getBackendStatus(clientThrowing(new ApiError(kind, "boom")));

    expect(status).toEqual({ state: "offline", reason });
  });

  it("does not swallow programming errors", async () => {
    await expect(getBackendStatus(clientThrowing(new RangeError("bug")))).rejects.toThrow(
      RangeError,
    );
  });
});

import { describe, expect, it } from "vitest";

import { ApiError, createApiClient } from "@/lib/api/client";

const BASE_URL = "http://localhost:8000";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

// Never resolves on its own; rejects only when the client's abort signal fires.
const hangingFetch: typeof fetch = (_input, init) =>
  new Promise((_resolve, reject) => {
    const signal = init?.signal;
    signal?.addEventListener("abort", () => reject(signal.reason));
  });

describe("createApiClient", () => {
  it("joins the base URL and path and asks for JSON", async () => {
    let requestedUrl = "";
    let acceptHeader: string | null = null;
    const client = createApiClient({
      baseUrl: `${BASE_URL}/`,
      fetchImpl: async (input, init) => {
        requestedUrl = String(input);
        acceptHeader = new Headers(init?.headers).get("accept");
        return jsonResponse({ ok: true });
      },
    });

    await client.get("/api/v1/health");

    expect(requestedUrl).toBe("http://localhost:8000/api/v1/health");
    expect(acceptHeader).toBe("application/json");
  });

  it("returns status and parsed body for non-2xx responses", async () => {
    const client = createApiClient({
      baseUrl: BASE_URL,
      fetchImpl: async () => jsonResponse({ status: "degraded" }, 503),
    });

    const response = await client.get("/api/v1/health");

    expect(response).toEqual({ status: 503, body: { status: "degraded" } });
  });

  it("throws a timeout ApiError when the server is too slow", async () => {
    const client = createApiClient({ baseUrl: BASE_URL, timeoutMs: 10, fetchImpl: hangingFetch });

    await expect(client.get("/slow")).rejects.toMatchObject({
      name: "ApiError",
      kind: "timeout",
    });
  });

  it("throws a network ApiError when the server is unreachable", async () => {
    const client = createApiClient({
      baseUrl: BASE_URL,
      fetchImpl: async () => {
        throw new TypeError("fetch failed");
      },
    });

    await expect(client.get("/down")).rejects.toMatchObject({ kind: "network" });
  });

  it("throws an invalid_json ApiError when the body is not JSON", async () => {
    const client = createApiClient({
      baseUrl: BASE_URL,
      fetchImpl: async () => new Response("<html>proxy error</html>", { status: 502 }),
    });

    const error = await client.get("/html").catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ kind: "invalid_json", status: 502 });
  });
});

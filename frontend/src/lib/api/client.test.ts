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

    expect(response.status).toBe(503);
    expect(response.body).toEqual({ status: "degraded" });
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

  it("sends extra request headers and hands back the response headers", async () => {
    let sent: Headers | undefined;
    const client = createApiClient({
      baseUrl: BASE_URL,
      fetchImpl: async (_input, init) => {
        sent = new Headers(init?.headers);
        return new Response(JSON.stringify({ ok: true }), {
          status: 429,
          headers: { "Content-Type": "application/json", "Retry-After": "12" },
        });
      },
    });

    const response = await client.get("/chat", { headers: { "X-Chat-Token": "abc" } });

    expect(sent?.get("x-chat-token")).toBe("abc");
    expect(sent?.get("accept")).toBe("application/json");
    expect(response.headers.get("retry-after")).toBe("12");
  });

  it("posts a JSON body", async () => {
    let method = "";
    let body = "";
    let contentType: string | null = null;
    const client = createApiClient({
      baseUrl: BASE_URL,
      fetchImpl: async (_input, init) => {
        method = init?.method ?? "";
        body = String(init?.body);
        contentType = new Headers(init?.headers).get("content-type");
        return jsonResponse({ ok: true }, 201);
      },
    });

    const response = await client.post("/messages", { text: "kal shaam" });

    expect(method).toBe("POST");
    expect(JSON.parse(body)).toEqual({ text: "kal shaam" });
    expect(contentType).toBe("application/json");
    expect(response.status).toBe(201);
  });

  it("puts a JSON body", async () => {
    let method = "";
    let body = "";
    const client = createApiClient({
      baseUrl: BASE_URL,
      fetchImpl: async (_input, init) => {
        method = init?.method ?? "";
        body = String(init?.body);
        return jsonResponse({ ok: true });
      },
    });

    const response = await client.put("/policies", { tone: "formal" });

    expect(method).toBe("PUT");
    expect(JSON.parse(body)).toEqual({ tone: "formal" });
    expect(response.status).toBe(200);
  });

  it("treats an empty body as no body, not as broken JSON", async () => {
    const client = createApiClient({
      baseUrl: BASE_URL,
      fetchImpl: async () => new Response(null, { status: 202 }),
    });

    const response = await client.post("/messages", { text: "hi" });

    expect(response.status).toBe(202);
    expect(response.body).toBeNull();
  });

  it("lets one request wait longer than the client's timeout", async () => {
    // Answers after 50 ms unless the abort signal fires first.
    const slowFetch: typeof fetch = (_input, init) =>
      new Promise((resolve, reject) => {
        const timer = setTimeout(() => resolve(jsonResponse({ ok: true })), 50);
        const signal = init?.signal;
        signal?.addEventListener("abort", () => {
          clearTimeout(timer);
          reject(signal.reason);
        });
      });
    const client = createApiClient({ baseUrl: BASE_URL, timeoutMs: 10, fetchImpl: slowFetch });

    await expect(client.post("/slow", {}, { timeoutMs: 1000 })).resolves.toMatchObject({ status: 200 });
    await expect(client.post("/slow", {})).rejects.toMatchObject({ kind: "timeout" });
  });

  it("times out a post like a get", async () => {
    const client = createApiClient({ baseUrl: BASE_URL, timeoutMs: 10, fetchImpl: hangingFetch });

    await expect(client.post("/slow", {})).rejects.toMatchObject({ kind: "timeout" });
  });
});

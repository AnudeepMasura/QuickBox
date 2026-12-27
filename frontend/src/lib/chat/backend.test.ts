import { describe, expect, it } from "vitest";

import { ApiError, type ApiClient, type ApiResponse, type RequestOptions } from "@/lib/api/client";
import {
  BACKEND_CONVERSATION_PATH,
  BACKEND_MESSAGES_PATH,
  getConversation,
  sendMessage,
} from "@/lib/chat/backend";

const TOKEN = "b2NjdXBpZWQtYnktYS1zaWduZWQtY2hhdC1saW5rLTA";
const CONVERSATION = {
  language: "en",
  brand: "Test Brand",
  status: "bot",
  messages: [{ sender: "bot", body: "Hi", sent_at: "2026-12-24T04:30:00Z" }],
};

interface Call {
  method: string;
  path: string;
  body?: unknown;
  options?: RequestOptions;
}

function fakeClient(answer: Partial<ApiResponse> | Error): { client: ApiClient; calls: Call[] } {
  const calls: Call[] = [];
  const respond = async (): Promise<ApiResponse> => {
    if (answer instanceof Error) throw answer;
    return { status: 200, body: null, headers: new Headers(), ...answer };
  };
  return {
    calls,
    client: {
      get: async (path, options) => {
        calls.push({ method: "GET", path, options });
        return respond();
      },
      post: async (path, body, options) => {
        calls.push({ method: "POST", path, body, options });
        return respond();
      },
      put: async (path, body, options) => {
        calls.push({ method: "PUT", path, body, options });
        return respond();
      },
    },
  };
}

describe("getConversation", () => {
  it("passes the token in a header and returns a checked conversation", async () => {
    const { client, calls } = fakeClient({ status: 200, body: CONVERSATION });

    const outcome = await getConversation(client, TOKEN);

    expect(outcome).toEqual({ kind: "ok", conversation: CONVERSATION });
    expect(calls).toEqual([
      { method: "GET", path: BACKEND_CONVERSATION_PATH, options: { headers: { "X-Chat-Token": TOKEN } } },
    ]);
  });

  it.each([
    [404, "not_found"],
    [410, "expired"],
    [500, "unavailable"],
    [503, "unavailable"],
  ])("maps a %i to %s", async (status, kind) => {
    const { client } = fakeClient({ status, body: { error: { code: "x" } } });

    expect(await getConversation(client, TOKEN)).toEqual({ kind });
  });

  it("does not trust a 200 whose body is not a conversation", async () => {
    const { client } = fakeClient({ status: 200, body: { ...CONVERSATION, status: "weird" } });

    expect(await getConversation(client, TOKEN)).toEqual({ kind: "unavailable" });
  });

  it("reports an unreachable backend as unavailable", async () => {
    const { client } = fakeClient(new ApiError("network", "down"));

    expect(await getConversation(client, TOKEN)).toEqual({ kind: "unavailable" });
  });

  it("never calls the backend with something that is not a token", async () => {
    const { client, calls } = fakeClient({ status: 200, body: CONVERSATION });

    expect(await getConversation(client, "../../admin")).toEqual({ kind: "not_found" });
    expect(calls).toEqual([]);
  });
});

describe("sendMessage", () => {
  it("posts the text with the token and reports it accepted", async () => {
    const { client, calls } = fakeClient({ status: 202, body: null });

    const outcome = await sendMessage(client, TOKEN, "kal shaam");

    expect(outcome).toEqual({ kind: "accepted" });
    expect(calls).toEqual([
      {
        method: "POST",
        path: BACKEND_MESSAGES_PATH,
        body: { text: "kal shaam" },
        options: { headers: { "X-Chat-Token": TOKEN } },
      },
    ]);
  });

  it("passes the wait on from a rate limit", async () => {
    const { client } = fakeClient({ status: 429, headers: new Headers({ "Retry-After": "17" }) });

    expect(await sendMessage(client, TOKEN, "hi")).toEqual({ kind: "rate_limited", retryAfter: 17 });
  });

  it("waits a minute when the rate limit names no wait", async () => {
    const { client } = fakeClient({ status: 429, headers: new Headers({ "Retry-After": "soon" }) });

    expect(await sendMessage(client, TOKEN, "hi")).toEqual({ kind: "rate_limited", retryAfter: 60 });
  });

  it.each([
    [404, "not_found"],
    [410, "expired"],
    [422, "invalid"],
    [500, "unavailable"],
    [200, "unavailable"],
  ])("maps a %i to %s", async (status, kind) => {
    const { client } = fakeClient({ status });

    expect(await sendMessage(client, TOKEN, "hi")).toEqual({ kind });
  });

  it("checks the text before sending it", async () => {
    const { client, calls } = fakeClient({ status: 202 });

    expect(await sendMessage(client, TOKEN, "   ")).toEqual({ kind: "invalid" });
    expect(await sendMessage(client, TOKEN, "x".repeat(1001))).toEqual({ kind: "invalid" });
    expect(calls).toEqual([]);
  });

  it("never calls the backend with something that is not a token", async () => {
    const { client, calls } = fakeClient({ status: 202 });

    expect(await sendMessage(client, "nope", "hi")).toEqual({ kind: "not_found" });
    expect(calls).toEqual([]);
  });

  it("reports a timeout as unavailable", async () => {
    const { client } = fakeClient(new ApiError("timeout", "slow"));

    expect(await sendMessage(client, TOKEN, "hi")).toEqual({ kind: "unavailable" });
  });
});

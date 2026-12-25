import { describe, expect, it } from "vitest";

import { MAX_REQUEST_BYTES, conversationResponse, readMessageText, sendResponse } from "@/lib/chat/bff";

const CONVERSATION = {
  language: "en" as const,
  brand: "Test Brand",
  status: "bot" as const,
  messages: [{ sender: "bot" as const, body: "Hi", sent_at: "2026-12-24T04:30:00Z" }],
};

function post(body: string, headers: Record<string, string> = {}): Request {
  return new Request("http://test/api/chat/messages", {
    method: "POST",
    body,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

describe("conversationResponse", () => {
  it("sends the conversation, never cached", async () => {
    const response = conversationResponse({ kind: "ok", conversation: CONVERSATION });

    expect(response.status).toBe(200);
    expect(response.headers.get("cache-control")).toBe("no-store");
    expect(await response.json()).toEqual(CONVERSATION);
  });

  it("sends only the fields the chat shows, whatever else the backend adds", async () => {
    // A type guard checks fields, it does not remove extra ones: a field added to the
    // backend later (a desk username, an internal id) must not reach the customer.
    const fromBackend = {
      ...CONVERSATION,
      conversation_id: "internal",
      messages: [{ ...CONVERSATION.messages[0], author: "desk-user", id: 7 }],
    };

    const response = conversationResponse({ kind: "ok", conversation: fromBackend });

    expect(await response.json()).toEqual(CONVERSATION);
  });

  it.each([
    ["not_found", 404],
    ["expired", 410],
    ["unavailable", 502],
  ] as const)("answers %s with %i and a code the page can branch on", async (kind, status) => {
    const response = conversationResponse({ kind });

    expect(response.status).toBe(status);
    expect(await response.json()).toEqual({ error: kind });
    expect(response.headers.get("cache-control")).toBe("no-store");
  });
});

describe("sendResponse", () => {
  it("answers an accepted message with an empty 202", async () => {
    const response = sendResponse({ kind: "accepted" });

    expect(response.status).toBe(202);
    expect(await response.text()).toBe("");
  });

  it("passes the wait on with a rate limit", async () => {
    const response = sendResponse({ kind: "rate_limited", retryAfter: 17 });

    expect(response.status).toBe(429);
    expect(response.headers.get("retry-after")).toBe("17");
    expect(await response.json()).toEqual({ error: "rate_limited" });
  });

  it.each([
    ["not_found", 404],
    ["expired", 410],
    ["invalid", 400],
    ["unavailable", 502],
  ] as const)("answers %s with %i", (kind, status) => {
    expect(sendResponse({ kind }).status).toBe(status);
  });
});

describe("readMessageText", () => {
  it("reads the text field", async () => {
    expect(await readMessageText(post(JSON.stringify({ text: "kal shaam" })))).toBe("kal shaam");
  });

  it.each([
    ["not JSON", "text=hello"],
    ["no text field", JSON.stringify({ message: "hi" })],
    ["a text that is not a string", JSON.stringify({ text: 42 })],
    ["a list", JSON.stringify(["hi"])],
  ])("refuses %s", async (_label, body) => {
    expect(await readMessageText(post(body))).toBeNull();
  });

  it("refuses a body bigger than any message, before parsing it", async () => {
    const big = JSON.stringify({ text: "x".repeat(MAX_REQUEST_BYTES) });

    expect(await readMessageText(post(big))).toBeNull();
  });

  it("refuses a body that claims to be bigger than allowed", async () => {
    const request = post(JSON.stringify({ text: "hi" }), {
      "Content-Length": String(MAX_REQUEST_BYTES + 1),
    });

    expect(await readMessageText(request)).toBeNull();
  });
});

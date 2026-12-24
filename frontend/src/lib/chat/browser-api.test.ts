import { describe, expect, it } from "vitest";

import {
  CHAT_CONVERSATION_URL,
  CHAT_MESSAGES_URL,
  loadConversation,
  postChatMessage,
} from "@/lib/chat/browser-api";

const TOKEN = "b2NjdXBpZWQtYnktYS1zaWduZWQtY2hhdC1saW5rLTA";
const CONVERSATION = {
  language: "ta",
  brand: "Test Brand",
  status: "desk",
  messages: [{ sender: "desk", body: "வணக்கம்", sent_at: "2026-12-24T04:30:00Z" }],
};

interface Seen {
  url: string;
  method: string;
  token: string | null;
  body: string | null;
}

function fakeFetch(response: Response | Error): { fetchImpl: typeof fetch; seen: Seen[] } {
  const seen: Seen[] = [];
  const fetchImpl: typeof fetch = async (input, init) => {
    seen.push({
      url: String(input),
      method: init?.method ?? "GET",
      token: new Headers(init?.headers).get("x-chat-token"),
      body: typeof init?.body === "string" ? init.body : null,
    });
    if (response instanceof Error) throw response;
    return response;
  };
  return { fetchImpl, seen };
}

function json(body: unknown, status: number): Response {
  return new Response(JSON.stringify(body), { status });
}

describe("loadConversation", () => {
  it("asks our own server, with the token in a header", async () => {
    const { fetchImpl, seen } = fakeFetch(json(CONVERSATION, 200));

    const result = await loadConversation(TOKEN, fetchImpl);

    expect(result).toEqual({ kind: "ok", conversation: CONVERSATION });
    expect(seen).toEqual([{ url: CHAT_CONVERSATION_URL, method: "GET", token: TOKEN, body: null }]);
    expect(CHAT_CONVERSATION_URL.startsWith("/api/")).toBe(true);
  });

  it.each([
    [404, "not_found"],
    [410, "expired"],
    [502, "offline"],
  ])("reads a %i as %s", async (status, kind) => {
    const { fetchImpl } = fakeFetch(json({ error: "x" }, status));

    expect(await loadConversation(TOKEN, fetchImpl)).toEqual({ kind });
  });

  it("reads a broken answer or no network as offline", async () => {
    expect(await loadConversation(TOKEN, fakeFetch(json({ nope: 1 }, 200)).fetchImpl)).toEqual({
      kind: "offline",
    });
    expect(await loadConversation(TOKEN, fakeFetch(new TypeError("offline")).fetchImpl)).toEqual({
      kind: "offline",
    });
  });
});

describe("postChatMessage", () => {
  it("posts the text with the token", async () => {
    const { fetchImpl, seen } = fakeFetch(new Response(null, { status: 202 }));

    const result = await postChatMessage(TOKEN, "kal shaam", fetchImpl);

    expect(result).toEqual({ kind: "sent" });
    expect(seen).toEqual([
      { url: CHAT_MESSAGES_URL, method: "POST", token: TOKEN, body: JSON.stringify({ text: "kal shaam" }) },
    ]);
  });

  it.each([
    [400, "invalid"],
    [404, "not_found"],
    [410, "expired"],
    [429, "rate_limited"],
    [502, "offline"],
  ])("reads a %i as %s", async (status, kind) => {
    const { fetchImpl } = fakeFetch(json({ error: "x" }, status));

    expect(await postChatMessage(TOKEN, "hi", fetchImpl)).toEqual({ kind });
  });

  it("reads no network as offline", async () => {
    const { fetchImpl } = fakeFetch(new TypeError("offline"));

    expect(await postChatMessage(TOKEN, "hi", fetchImpl)).toEqual({ kind: "offline" });
  });
});

"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { loadConversation, postChatMessage, type LoadResult } from "@/lib/chat/browser-api";
import { TYPING_TIMEOUT_MS, nextPollDelay } from "@/lib/chat/display";
import { cleanMessageText, type ChatConversation } from "@/lib/chat/types";

export type ChatView =
  | { kind: "loading" }
  | { kind: "not_found" }
  | { kind: "expired" }
  | { kind: "ready"; conversation: ChatConversation; offline: boolean };

export type FailReason = "rate_limited" | "invalid" | "offline";

/** A message typed here that the server's list does not show yet. */
export interface PendingMessage {
  id: number;
  text: string;
  state: "sending" | "sent" | "failed";
  reason?: FailReason;
  /** "sent": shown until a load that started after the server accepted it. */
  acceptedBeforeLoad?: number;
}

export interface Chat {
  view: ChatView;
  pending: PendingMessage[];
  awaitingReply: boolean;
  send: (text: string) => void;
  retry: (id: number) => void;
}

/**
 * Loads the conversation and polls it; sends messages. The server's list is the
 * truth: a message sent from here stays on screen as "pending" until a load that
 * began after the server accepted it (and so must contain it) comes back.
 */
export function useChat(token: string): Chat {
  const [view, setView] = useState<ChatView>({ kind: "loading" });
  const [pending, setPending] = useState<PendingMessage[]>([]);
  const [awaitingReply, setAwaitingReply] = useState(false);

  // Loads overlap (a poll and the refresh after a send): apply only the newest.
  const loadsStarted = useRef(0);
  const newestApplied = useRef(0);
  const nextPendingId = useRef(1);
  const typingTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  // Read by the poll loop, which outlives any one render.
  const pollState = useRef({ status: "bot" as ChatConversation["status"], awaitingReply: false });

  useEffect(() => {
    pollState.current.awaitingReply = awaitingReply;
    if (view.kind === "ready") pollState.current.status = view.conversation.status;
  }, [view, awaitingReply]);

  const apply = useCallback((result: LoadResult, loadNumber: number) => {
    if (loadNumber <= newestApplied.current) return;
    newestApplied.current = loadNumber;
    switch (result.kind) {
      case "ok": {
        setView({ kind: "ready", conversation: result.conversation, offline: false });
        setPending((current) =>
          current.filter(
            (p) => !(p.state === "sent" && (p.acceptedBeforeLoad ?? Infinity) < loadNumber),
          ),
        );
        if (result.conversation.messages.at(-1)?.sender !== "customer") setAwaitingReply(false);
        break;
      }
      case "offline":
        setView((current) => (current.kind === "ready" ? { ...current, offline: true } : current));
        break;
      default:
        setView({ kind: result.kind });
    }
  }, []);

  const refresh = useCallback(async (): Promise<LoadResult> => {
    loadsStarted.current += 1;
    const loadNumber = loadsStarted.current;
    const result = await loadConversation(token);
    apply(result, loadNumber);
    return result;
  }, [token, apply]);

  // The poll loop: one load at a time, the next one scheduled after it lands.
  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function tick(): Promise<void> {
      clearTimeout(timer);
      const result = await refresh();
      if (stopped || result.kind === "not_found" || result.kind === "expired") return;
      timer = setTimeout(
        tick,
        nextPollDelay({ ...pollState.current, hidden: document.visibilityState === "hidden" }),
      );
    }

    // Back on the tab: look now, not at the end of a long hidden-tab wait.
    function onVisibilityChange(): void {
      if (document.visibilityState === "visible") void tick();
    }

    void tick();
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [refresh]);

  useEffect(() => () => clearTimeout(typingTimer.current), []);

  const deliver = useCallback(
    async (id: number, text: string): Promise<void> => {
      const result = await postChatMessage(token, text);
      if (result.kind === "sent") {
        const acceptedBeforeLoad = loadsStarted.current;
        setPending((current) =>
          current.map((p) => (p.id === id ? { ...p, state: "sent", acceptedBeforeLoad } : p)),
        );
        setAwaitingReply(true);
        clearTimeout(typingTimer.current);
        typingTimer.current = setTimeout(() => setAwaitingReply(false), TYPING_TIMEOUT_MS);
        void refresh();
        return;
      }
      if (result.kind === "not_found" || result.kind === "expired") {
        setView({ kind: result.kind });
        return;
      }
      const reason: FailReason = result.kind;
      setPending((current) =>
        current.map((p) => (p.id === id ? { ...p, state: "failed", reason } : p)),
      );
    },
    [token, refresh],
  );

  const send = useCallback(
    (raw: string) => {
      const text = cleanMessageText(raw);
      if (text === null) return;
      const id = nextPendingId.current;
      nextPendingId.current += 1;
      setPending((current) => [...current, { id, text, state: "sending" }]);
      void deliver(id, text);
    },
    [deliver],
  );

  const retry = useCallback(
    (id: number) => {
      const failed = pending.find((p) => p.id === id && p.state === "failed");
      if (!failed) return;
      setPending((current) =>
        current.map((p) => (p.id === id ? { id, text: p.text, state: "sending" } : p)),
      );
      void deliver(id, failed.text);
    },
    [pending, deliver],
  );

  return { view, pending, awaitingReply, send, retry };
}

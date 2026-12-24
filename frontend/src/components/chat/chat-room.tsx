"use client";

import { useSyncExternalStore } from "react";

import {
  ChatHeader,
  ChatLoading,
  ChatNotice,
  Composer,
  MessageList,
  OfflineBar,
} from "@/components/chat/chat-parts";
import { useChat } from "@/components/chat/use-chat";
import { chatCopy, htmlLangFor, languageFromBrowser, localeFor } from "@/lib/chat/copy";
import { DISPLAY_TIME_ZONE, groupByDay, showTyping, tokenFromHash } from "@/lib/chat/display";
import type { ChatLanguage } from "@/lib/chat/types";

function subscribeToHash(onChange: () => void): () => void {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

const readToken = (): string | null => tokenFromHash(window.location.hash);
// The server never sees the fragment: it renders the loading state.
const noTokenOnServer = (): undefined => undefined;

function browserLanguage(): ChatLanguage {
  return languageFromBrowser(typeof navigator === "undefined" ? [] : navigator.languages);
}

/** The customer chat. The link's token is read from the URL fragment, in the browser only. */
export function ChatRoom() {
  const token = useSyncExternalStore(subscribeToHash, readToken, noTokenOnServer);
  if (token === undefined) return <ChatLoading label={chatCopy("en").loading} />;
  if (token === null) return <LinkProblem kind="not_found" />;
  // Keyed: another link in the same tab starts from a clean slate.
  return <Conversation key={token} token={token} />;
}

function LinkProblem({ kind }: { kind: "not_found" | "expired" }) {
  // No conversation, so no conversation language: the browser's is the best guess.
  const language = browserLanguage();
  const copy = chatCopy(language);
  const [title, body] =
    kind === "expired"
      ? [copy.expiredTitle, copy.expiredBody]
      : [copy.notFoundTitle, copy.notFoundBody];
  return (
    <div lang={htmlLangFor(language)} className="flex flex-1 flex-col">
      <ChatNotice kind={kind} title={title} body={body} />
    </div>
  );
}

function Conversation({ token }: { token: string }) {
  const { view, pending, awaitingReply, send, retry } = useChat(token);

  if (view.kind === "loading") return <ChatLoading label={chatCopy(browserLanguage()).loading} />;
  if (view.kind !== "ready") return <LinkProblem kind={view.kind} />;

  const { conversation, offline } = view;
  const copy = chatCopy(conversation.language);
  const locale = localeFor(conversation.language);
  const typing = showTyping({
    status: conversation.status,
    lastSender: conversation.messages.at(-1)?.sender,
    awaitingReply: awaitingReply && pending.length === 0,
  });

  return (
    <div lang={htmlLangFor(conversation.language)} className="flex min-h-0 flex-1 flex-col">
      <ChatHeader copy={copy} brand={conversation.brand} status={conversation.status} />
      {offline ? <OfflineBar copy={copy} /> : null}
      <MessageList
        groups={groupByDay(conversation.messages, locale, DISPLAY_TIME_ZONE)}
        pending={pending}
        typing={typing}
        copy={copy}
        locale={locale}
        onRetry={retry}
      />
      <Composer copy={copy} onSend={send} />
    </div>
  );
}

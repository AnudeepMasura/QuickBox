"use client";

import { LinkOff, Package, SendHorizontal, TimerOff, WifiOff } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from "react";

import type { PendingMessage } from "@/components/chat/use-chat";
import type { ChatCopy } from "@/lib/chat/copy";
import { DISPLAY_TIME_ZONE, formatTime, type DayGroup } from "@/lib/chat/display";
import {
  MAX_CHAT_MESSAGE_CHARS,
  cleanMessageText,
  type ChatMessage,
  type ChatStatus,
} from "@/lib/chat/types";

// Show the count only near the limit; a counter on every message is noise.
const SHOW_COUNT_FROM = 900;
// Within this of the bottom, the customer is reading the latest: keep up with it.
const STICK_TO_BOTTOM_PX = 96;

function BrandTile() {
  return (
    <span className="flex size-10 shrink-0 items-center justify-center rounded-lg bg-chat-ink">
      <Package aria-hidden className="size-5 text-chat-amber" strokeWidth={2.25} />
    </span>
  );
}

/** The shipping label at the top: who we are, which order, who is answering. */
export function ChatHeader({
  copy,
  brand,
  status,
}: {
  copy: ChatCopy;
  brand: string;
  status: ChatStatus;
}) {
  const statusText = { bot: copy.statusBot, desk: copy.statusDesk, closed: copy.statusClosed }[
    status
  ];
  return (
    <header className="relative z-10 shrink-0 drop-shadow-[0_1px_1px_rgb(20_35_58/0.14)]">
      <div className="chat-label bg-chat-paper px-4 pt-3">
        <div className="flex items-center gap-3">
          <BrandTile />
          <div className="min-w-0">
            <h1 className="text-lg leading-tight font-bold text-chat-ink">Dellivery</h1>
            <p className="truncate text-[0.9375rem] leading-snug text-chat-muted">
              {copy.aboutOrder(brand)}
            </p>
          </div>
        </div>
        <p
          className="mt-3 flex items-center gap-2 border-t border-dashed border-chat-ink/25 pt-2 text-sm text-chat-ink"
          aria-live="polite"
        >
          <span
            aria-hidden
            className={`size-2 rounded-full ${status === "closed" ? "bg-chat-muted" : "bg-chat-amber"}`}
          />
          {statusText}
        </p>
      </div>
    </header>
  );
}

export function OfflineBar({ copy }: { copy: ChatCopy }) {
  return (
    <p
      role="status"
      className="mx-3 mt-2 flex items-center gap-2 rounded-md bg-chat-paper px-3 py-2 text-sm text-chat-alert"
    >
      <WifiOff aria-hidden className="size-4 shrink-0" />
      {copy.offline}
    </p>
  );
}

function Bubble({
  side,
  children,
  footer,
  muted = false,
}: {
  side: "left" | "right";
  children: ReactNode;
  footer?: ReactNode;
  muted?: boolean;
}) {
  const shape =
    side === "right"
      ? "ml-auto rounded-2xl rounded-br-sm bg-chat-amber-tint"
      : "mr-auto rounded-2xl rounded-bl-sm bg-chat-paper";
  return (
    <div
      className={`max-w-[85%] px-3.5 pt-2 pb-1.5 text-chat-ink shadow-[0_1px_0_rgb(20_35_58/0.08)] sm:max-w-[75%] ${shape} ${muted ? "opacity-70" : ""}`}
    >
      <p className="text-base leading-[1.55] break-words whitespace-pre-wrap">{children}</p>
      {footer ? <div className="mt-0.5 text-right text-xs text-chat-muted">{footer}</div> : null}
    </div>
  );
}

function ServerMessage({
  message,
  previous,
  copy,
  locale,
}: {
  message: ChatMessage;
  previous: ChatMessage | undefined;
  copy: ChatCopy;
  locale: string;
}) {
  const time = (
    <time dateTime={message.sent_at}>{formatTime(message.sent_at, locale, DISPLAY_TIME_ZONE)}</time>
  );
  if (message.sender === "customer") {
    return (
      <Bubble side="right" footer={time}>
        {message.body}
      </Bubble>
    );
  }
  // Name a person from the desk when they start speaking: the customer should know
  // a human has taken over from the assistant.
  const named = message.sender === "desk" && previous?.sender !== "desk";
  return (
    <div className="flex flex-col gap-1">
      {named ? <p className="px-1 text-sm font-medium text-chat-ink">{copy.deskName}</p> : null}
      <Bubble side="left" footer={time}>
        {message.body}
      </Bubble>
    </div>
  );
}

function PendingBubble({
  message,
  copy,
  onRetry,
}: {
  message: PendingMessage;
  copy: ChatCopy;
  onRetry: (id: number) => void;
}) {
  if (message.state !== "failed") {
    return (
      <Bubble side="right" muted={message.state === "sending"} footer={message.state === "sending" ? copy.sending : null}>
        {message.text}
      </Bubble>
    );
  }
  const why = message.reason === "rate_limited" ? copy.tooFast : message.reason === "invalid" ? copy.tooLong : null;
  return (
    <div className="flex flex-col items-end gap-1">
      <Bubble side="right" muted>
        {message.text}
      </Bubble>
      <p className="max-w-[85%] text-right text-sm text-chat-alert">
        {copy.notSent} {why}{" "}
        {message.reason === "invalid" ? null : (
          <button
            type="button"
            onClick={() => onRetry(message.id)}
            className="font-medium underline underline-offset-2 focus-visible:rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-chat-amber"
          >
            {copy.retry}
          </button>
        )}
      </p>
    </div>
  );
}

function TypingBubble({ copy }: { copy: ChatCopy }) {
  return (
    <div className="mr-auto rounded-2xl rounded-bl-sm bg-chat-paper px-4 py-3 shadow-[0_1px_0_rgb(20_35_58/0.08)]">
      <span className="chat-typing flex gap-1" aria-hidden>
        <span className="size-2 rounded-full bg-chat-muted" />
        <span className="size-2 rounded-full bg-chat-muted" />
        <span className="size-2 rounded-full bg-chat-muted" />
      </span>
      <span className="sr-only">{copy.typing}</span>
    </div>
  );
}

export function MessageList({
  groups,
  pending,
  typing,
  copy,
  locale,
  onRetry,
}: {
  groups: DayGroup[];
  pending: PendingMessage[];
  typing: boolean;
  copy: ChatCopy;
  locale: string;
  onRetry: (id: number) => void;
}) {
  const scroller = useRef<HTMLDivElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  const count = groups.reduce((n, g) => n + g.messages.length, 0) + pending.length;

  useEffect(() => {
    if (!stick.current) return;
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    end.current?.scrollIntoView({ block: "end", behavior: reduce ? "auto" : "smooth" });
  }, [count, typing]);

  function onScroll(): void {
    const el = scroller.current;
    if (el) stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < STICK_TO_BOTTOM_PX;
  }

  return (
    <div ref={scroller} onScroll={onScroll} className="min-h-0 flex-1 overflow-y-auto">
      <div role="log" aria-live="polite" className="flex flex-col gap-2 px-3 py-4">
        {groups.map((group) => (
          <section key={group.key} aria-label={group.label} className="flex flex-col gap-2">
            <p className="mx-auto my-1 rounded-full bg-chat-paper/80 px-3 py-0.5 text-xs text-chat-muted">
              {group.label}
            </p>
            {group.messages.map((message, index) => (
              <ServerMessage
                key={`${message.sent_at}-${index}`}
                message={message}
                previous={group.messages[index - 1]}
                copy={copy}
                locale={locale}
              />
            ))}
          </section>
        ))}
        {pending.map((message) => (
          <PendingBubble key={message.id} message={message} copy={copy} onRetry={onRetry} />
        ))}
        {typing ? <TypingBubble copy={copy} /> : null}
        <div ref={end} />
      </div>
    </div>
  );
}

export function Composer({ copy, onSend }: { copy: ChatCopy; onSend: (text: string) => void }) {
  const [text, setText] = useState("");
  const length = [...text.trim()].length;
  const ready = cleanMessageText(text) !== null;

  function submit(event?: FormEvent): void {
    event?.preventDefault();
    if (!ready) return;
    onSend(text);
    setText("");
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>): void {
    // Enter sends, Shift+Enter starts a new line. Never while an input method is
    // composing a word: Hindi and Tamil keyboards confirm their choice with Enter.
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <form
      onSubmit={submit}
      className="flex shrink-0 items-end gap-2 bg-chat-asphalt px-3 pt-2 pb-[max(0.75rem,env(safe-area-inset-bottom))]"
    >
      <div className="flex min-w-0 flex-1 flex-col rounded-3xl bg-chat-paper px-4 py-2 focus-within:outline-2 focus-within:outline-chat-amber">
        <label htmlFor="chat-message" className="sr-only">
          {copy.placeholder}
        </label>
        <textarea
          id="chat-message"
          value={text}
          onChange={(event) => setText(event.target.value)}
          onKeyDown={onKeyDown}
          placeholder={copy.placeholder}
          rows={1}
          enterKeyHint="send"
          autoComplete="off"
          className="field-sizing-content max-h-32 min-h-7 w-full resize-none bg-transparent text-base leading-[1.55] text-chat-ink outline-none placeholder:text-chat-muted"
        />
        {length >= SHOW_COUNT_FROM ? (
          <span
            className={`self-end text-xs ${length > MAX_CHAT_MESSAGE_CHARS ? "text-chat-alert" : "text-chat-muted"}`}
          >
            {length}/{MAX_CHAT_MESSAGE_CHARS}
          </span>
        ) : null}
      </div>
      <button
        type="submit"
        disabled={!ready}
        aria-label={copy.send}
        className="flex size-11 shrink-0 items-center justify-center rounded-full bg-chat-ink text-chat-paper transition-opacity focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-chat-amber disabled:opacity-40"
      >
        <SendHorizontal aria-hidden className="size-5" />
      </button>
    </form>
  );
}

/** A full-page answer when there is no conversation to show: the label again, voided. */
export function ChatNotice({
  kind,
  title,
  body,
}: {
  kind: "not_found" | "expired";
  title: string;
  body: string;
}) {
  const Icon = kind === "expired" ? TimerOff : LinkOff;
  return (
    <div className="flex flex-1 items-start justify-center px-4 pt-[18vh]">
      <div className="w-full max-w-sm drop-shadow-[0_1px_1px_rgb(20_35_58/0.14)]">
        <div className="chat-label bg-chat-paper px-5 pt-5">
          <div className="flex items-center gap-3">
            <BrandTile />
            <p className="text-lg font-bold text-chat-ink">Dellivery</p>
          </div>
          <div className="mt-4 border-t border-dashed border-chat-ink/25 pt-4">
            <h1 className="flex items-start gap-2 text-lg leading-snug font-semibold text-chat-ink">
              <Icon aria-hidden className="mt-1 size-5 shrink-0 text-chat-alert" />
              {title}
            </h1>
            <p className="mt-2 text-base leading-[1.55] text-chat-muted">{body}</p>
          </div>
        </div>
      </div>
    </div>
  );
}

export function ChatLoading({ label }: { label: string }) {
  return (
    <div className="flex flex-1 items-center justify-center" role="status">
      <span className="chat-typing flex gap-1.5" aria-hidden>
        <span className="size-2.5 rounded-full bg-chat-ink/50" />
        <span className="size-2.5 rounded-full bg-chat-ink/50" />
        <span className="size-2.5 rounded-full bg-chat-ink/50" />
      </span>
      <span className="sr-only">{label}</span>
    </div>
  );
}

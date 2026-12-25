"use client";

import { Ban, SendHorizontal } from "lucide-react";
import { useActionState, useState, type KeyboardEvent, type ReactNode } from "react";

import {
  closeCaseAction,
  sendReplyAction,
  takeOverAction,
  type DeskActionState,
} from "@/app/(desk)/actions";
import { CopyLinkButton } from "@/components/desk/copy-link-button";
import { MAX_CHAT_MESSAGE_CHARS, cleanMessageText } from "@/lib/chat/types";
import { unhandledState, type DeskState } from "@/lib/ops/display";

const IDLE: DeskActionState = { message: null };
// Show the count only near the limit, as the customer chat does.
const SHOW_COUNT_FROM = 900;

const PRIMARY =
  "rounded-md bg-desk-ink px-3.5 py-1.5 text-[0.9375rem] font-semibold text-desk-paper hover:bg-desk-ink/90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-desk-ink disabled:opacity-60";
const SECONDARY =
  "rounded-md border border-desk-rule bg-desk-paper px-3.5 py-1.5 text-[0.9375rem] font-medium hover:border-desk-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-desk-ink disabled:opacity-60";

/** Every action reports here: the bar keeps the answer even when the refresh it causes swaps the controls. */
type Report = (result: DeskActionState) => void;

function TakeOver({
  conversationId,
  label,
  pendingLabel = "Taking over…",
  primary,
  report,
}: {
  conversationId: string;
  label: string;
  pendingLabel?: string;
  primary: boolean;
  report: Report;
}) {
  const [, action, pending] = useActionState(async () => {
    const result = await takeOverAction(conversationId);
    report(result);
    return result;
  }, IDLE);
  return (
    <form action={action}>
      <button type="submit" disabled={pending} className={primary ? PRIMARY : SECONDARY}>
        {pending ? pendingLabel : label}
      </button>
    </form>
  );
}

function Composer({
  conversationId,
  draft,
  setDraft,
  report,
}: {
  conversationId: string;
  draft: string;
  setDraft: (text: string) => void;
  report: Report;
}) {
  const [, action, pending] = useActionState(async (_previous: DeskActionState, form: FormData) => {
    const result = await sendReplyAction(conversationId, form.get("text"));
    // A refused reply keeps its text: the person may take the conversation back and send it.
    if (result.message === null) setDraft("");
    report(result);
    return result;
  }, IDLE);
  const length = [...draft].length;
  const sendable = cleanMessageText(draft) !== null;

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // Enter sends, Shift+Enter starts a new line; never mid-composition (Hindi, Tamil IMEs).
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      if (sendable && !pending) event.currentTarget.form?.requestSubmit();
    }
  }

  return (
    <form action={action} className="flex flex-col gap-1.5">
      <label htmlFor="desk-reply" className="sr-only">
        Reply to the customer
      </label>
      <div className="flex items-end gap-2">
        <textarea
          id="desk-reply"
          name="text"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={onKeyDown}
          rows={2}
          placeholder="Write to the customer. Enter sends, Shift+Enter adds a line."
          className="max-h-40 min-h-11 flex-1 resize-y rounded-md border border-desk-rule bg-desk-paper px-3 py-2 text-base leading-snug outline-none placeholder:text-desk-muted focus-visible:border-desk-ink focus-visible:ring-2 focus-visible:ring-desk-ink/15"
        />
        <button type="submit" disabled={!sendable || pending} className={`${PRIMARY} flex items-center gap-1.5 py-2`}>
          <SendHorizontal aria-hidden className="size-4" />
          {pending ? "Sending…" : "Send"}
        </button>
      </div>
      {length >= SHOW_COUNT_FROM ? (
        <p className={`text-right text-sm tabular-nums ${length > MAX_CHAT_MESSAGE_CHARS ? "text-desk-alert" : "text-desk-muted"}`}>
          {length} / {MAX_CHAT_MESSAGE_CHARS}
        </p>
      ) : null}
    </form>
  );
}

function CloseCase({ conversationId, report }: { conversationId: string; report: Report }) {
  const [confirming, setConfirming] = useState(false);
  const [, action, pending] = useActionState(async () => {
    const result = await closeCaseAction(conversationId);
    report(result);
    if (result.message !== null) setConfirming(false);
    return result;
  }, IDLE);
  if (!confirming) {
    return (
      <button type="button" onClick={() => setConfirming(true)} className={SECONDARY}>
        Close case
      </button>
    );
  }
  return (
    <form action={action} className="flex flex-col gap-1.5">
      <p className="text-sm leading-snug">
        Close this case? It counts as closed by the desk, not as rescued, and nobody can reply to the customer after it.
      </p>
      <div className="flex gap-2">
        <button type="submit" disabled={pending} className={PRIMARY}>
          {pending ? "Closing…" : "Yes, close it"}
        </button>
        <button type="button" onClick={() => setConfirming(false)} disabled={pending} className={SECONDARY}>
          Keep it open
        </button>
      </div>
    </form>
  );
}

function Band({ tone, children }: { tone: "plain" | "waiting"; children: ReactNode }) {
  return (
    <div
      className={`flex flex-col gap-3 border-t border-desk-rule px-4 py-3 sm:flex-row sm:items-center sm:justify-between ${
        tone === "waiting" ? "bg-desk-amber-tint" : "bg-desk-paper"
      }`}
    >
      {children}
    </div>
  );
}

export interface ActionBarProps {
  conversationId: string;
  state: DeskState;
  optedOut: boolean;
  holder: string | null;
  closedAs: string | null;
  lastMessageSince: string;
  /** Null unless the copy button shows (`chatLinkFor`). */
  chatUrl: string | null;
  linkExpires: string;
}

/** Render with key={conversationId}: the notice and the draft belong to one conversation. */
export function DeskActionBar(props: ActionBarProps) {
  const { conversationId, state, optedOut, holder } = props;
  const [notice, setNotice] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const report: Report = (result) => setNotice(result.message);

  const noticeLine = notice ? (
    <p role="alert" className="border-t border-desk-rule bg-desk-paper px-4 py-2.5 text-[0.9375rem] leading-snug text-desk-alert">
      {notice}
    </p>
  ) : null;
  const stop =
    optedOut && state !== "closed" && state !== "review" ? (
      <p className="flex items-center gap-2 border-t border-desk-rule bg-desk-paper px-4 py-2.5 text-[0.9375rem] font-medium text-desk-alert">
        <Ban aria-hidden className="size-4 shrink-0" />
        The customer said STOP. Nobody may message them again.
      </p>
    ) : null;

  let controls: ReactNode;
  switch (state) {
    case "closed":
      controls = (
        <Band tone="plain">
          <p className="text-[0.9375rem] text-desk-muted">Closed: {props.closedAs ?? "no outcome recorded"}.</p>
        </Band>
      );
      break;
    case "bot":
      controls = (
        <Band tone="plain">
          <p className="text-[0.9375rem]">The bot is handling this conversation. Taking over stops the bot.</p>
          <TakeOver conversationId={conversationId} label="Take over" primary={false} report={report} />
        </Band>
      );
      break;
    case "queue":
      controls = (
        <Band tone="waiting">
          <p className="text-[0.9375rem]">
            <span className="font-semibold">Waiting for a person.</span> Last message {props.lastMessageSince}
            {props.lastMessageSince === "just now" ? "" : " ago"}.
          </p>
          <TakeOver conversationId={conversationId} label="Take over" primary report={report} />
        </Band>
      );
      break;
    case "review":
      // Same backend call as a takeover: it records who looked, and the case stays closed.
      controls = (
        <Band tone="waiting">
          <p className="text-[0.9375rem]">
            <span className="font-semibold">The bot ended this conversation after abusive messages.</span> Nobody can
            reply. Read it, then mark it as seen.
          </p>
          <TakeOver
            conversationId={conversationId}
            label="Mark as seen"
            pendingLabel="Marking…"
            primary
            report={report}
          />
        </Band>
      );
      break;
    case "colleague":
      controls = (
        <Band tone="plain">
          <p className="text-[0.9375rem]">
            <span className="font-semibold">{holder}</span> holds this conversation.
          </p>
          <TakeOver conversationId={conversationId} label={`Take over from ${holder}`} primary={false} report={report} />
        </Band>
      );
      break;
    case "mine":
      controls = (
        <div className="flex flex-col gap-3 border-t border-desk-rule bg-desk-paper px-4 py-3">
          {optedOut ? null : (
            <Composer conversationId={conversationId} draft={draft} setDraft={setDraft} report={report} />
          )}
          <div className="flex flex-wrap items-start justify-between gap-3">
            {props.chatUrl === null ? <span /> : <CopyLinkButton url={props.chatUrl} expires={props.linkExpires} />}
            <CloseCase conversationId={conversationId} report={report} />
          </div>
        </div>
      );
      break;
    default:
      unhandledState(state);
  }
  return (
    <>
      {stop}
      {noticeLine}
      {controls}
    </>
  );
}

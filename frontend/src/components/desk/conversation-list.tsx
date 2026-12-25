import { Search } from "lucide-react";
import Form from "next/form";
import Link from "next/link";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";

import { listConversations } from "@/lib/ops/backend";
import {
  deskState,
  formatSince,
  OUTCOME_LABELS,
  REASON_LABELS,
  unhandledState,
  VIEW_LABELS,
  type DeskState,
} from "@/lib/ops/display";
import { conversationHref, deskListHref, MAX_AWB_LENGTH, type ParsedDeskQuery } from "@/lib/ops/search";
import { currentUser, opsClient, sessionToken, SIGN_IN_PATH } from "@/lib/ops/server";
import { CONVERSATION_VIEWS, type ConversationSummary, type ConversationView } from "@/lib/ops/types";

const EMPTY: Record<ConversationView, string> = {
  queue: "Nobody is waiting for a person. Hand-offs and abuse cases from the bot land here.",
  mine: "You hold no open conversations. Take one over from Waiting.",
  bot: "The bot has no open conversations.",
  closed: "No closed cases yet.",
  all: "No conversations yet.",
};

function Tabs({ query, counts }: { query: ParsedDeskQuery; counts: Record<ConversationView, number> }) {
  return (
    <nav aria-label="Conversation views" className="flex justify-between overflow-x-auto px-2 pt-2">
      {CONVERSATION_VIEWS.map((view) => {
        const current = view === query.view;
        const waiting = view === "queue" && counts.queue > 0;
        return (
          <Link
            key={view}
            href={deskListHref({ view, awb: query.awb, cursor: null })}
            aria-current={current ? "page" : undefined}
            title={VIEW_LABELS[view].long}
            className={`flex shrink-0 items-center gap-1 border-b-2 px-1.5 pt-1 pb-2 text-[0.9375rem] focus-visible:rounded-sm focus-visible:outline-2 focus-visible:outline-desk-ink ${
              current ? "border-desk-ink font-semibold" : "border-transparent text-desk-muted hover:text-desk-ink"
            }`}
          >
            <span>
              {VIEW_LABELS[view].short}
              <span className="sr-only">: {VIEW_LABELS[view].long},</span>
            </span>
            <span
              className={`rounded-full px-1.5 text-[0.8125rem] tabular-nums ${
                waiting ? "bg-desk-amber font-semibold text-desk-ink" : "bg-desk-floor"
              }`}
            >
              {counts[view]}
            </span>
          </Link>
        );
      })}
    </nav>
  );
}

function AwbSearch({ query }: { query: ParsedDeskQuery }) {
  return (
    <Form action="/desk" className="px-3 py-2.5" role="search">
      {query.view === "queue" ? null : <input type="hidden" name="view" value={query.view} />}
      <label htmlFor="awb-search" className="sr-only">
        Find a shipment by AWB
      </label>
      <div className="flex rounded-md border border-desk-rule bg-desk-paper focus-within:border-desk-ink focus-within:ring-2 focus-within:ring-desk-ink/15">
        <input
          id="awb-search"
          name="awb"
          defaultValue={query.awb ?? ""}
          placeholder="Find by AWB"
          maxLength={MAX_AWB_LENGTH}
          autoComplete="off"
          spellCheck={false}
          className="min-w-0 flex-1 bg-transparent px-3 py-1.5 text-[0.9375rem] outline-none placeholder:text-desk-muted"
        />
        <button
          type="submit"
          className="flex items-center gap-1 rounded-r-md px-3 text-sm font-medium text-desk-muted hover:text-desk-ink focus-visible:outline-2 focus-visible:outline-desk-ink"
        >
          <Search aria-hidden className="size-4" />
          <span className="sr-only">Find</span>
        </button>
      </div>
      {query.awbInvalid ? (
        <p role="alert" className="mt-1.5 text-sm text-desk-alert">
          An AWB has only letters, digits, - and _.
        </p>
      ) : null}
      {query.awb !== null ? (
        <p className="mt-1.5 text-sm text-desk-muted">
          Showing AWB <span className="font-semibold text-desk-ink">{query.awb}</span> only.{" "}
          <Link
            href={deskListHref({ view: query.view, awb: null, cursor: null })}
            className="font-medium text-desk-ink underline underline-offset-2"
          >
            Clear
          </Link>
        </p>
      ) : null}
    </Form>
  );
}

function Holder({ state, conversation }: { state: DeskState; conversation: ConversationSummary }) {
  const chip = "shrink-0 rounded px-1.5 text-sm leading-6";
  switch (state) {
    case "queue":
      return <span className={`${chip} bg-desk-amber-tint font-semibold`}>Waiting</span>;
    case "review":
      return <span className={`${chip} bg-desk-amber-tint font-semibold`}>To review</span>;
    case "mine":
      return <span className={`${chip} bg-desk-ink font-semibold text-desk-paper`}>You</span>;
    case "colleague":
      return <span className={`${chip} border border-desk-rule`}>{conversation.desk_user}</span>;
    case "bot":
      return <span className={`${chip} text-desk-muted`}>Bot</span>;
    case "closed":
      return (
        <span className={`${chip} text-desk-muted`}>
          {conversation.outcome ? OUTCOME_LABELS[conversation.outcome] : "Closed"}
        </span>
      );
    default:
      return unhandledState(state);
  }
}

function Row({
  conversation,
  href,
  selected,
  state,
  now,
}: {
  conversation: ConversationSummary;
  href: string;
  selected: boolean;
  state: DeskState;
  now: Date;
}) {
  const waiting = state === "queue" || state === "review";
  const edge = selected ? "border-desk-ink" : waiting ? "border-desk-amber" : "border-transparent";
  return (
    <li>
      <Link
        href={href}
        aria-current={selected ? "page" : undefined}
        className={`block border-b border-l-[3px] border-b-desk-rule/70 py-2.5 pr-3 pl-3 focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-desk-ink ${edge} ${
          selected ? "bg-desk-floor" : "hover:bg-desk-floor/60"
        }`}
      >
        <span className="flex items-baseline justify-between gap-2">
          <span className="truncate font-semibold tabular-nums">{conversation.awb}</span>
          <time dateTime={conversation.last_message_at} className="shrink-0 text-sm text-desk-muted tabular-nums">
            {formatSince(conversation.last_message_at, now)}
          </time>
        </span>
        <span className="block truncate text-[0.9375rem]">
          {conversation.customer_name}, {conversation.city}
        </span>
        <span className="mt-0.5 flex items-center justify-between gap-2">
          <span className="truncate text-sm text-desk-muted">{REASON_LABELS[conversation.reason_code]}</span>
          <Holder state={state} conversation={conversation} />
        </span>
      </Link>
    </li>
  );
}

function Notice({ children }: { children: ReactNode }) {
  return <div className="px-4 py-6 text-[0.9375rem] leading-relaxed text-desk-muted">{children}</div>;
}

export async function ConversationList({
  query,
  selectedId,
}: {
  query: ParsedDeskQuery;
  selectedId: string | null;
}) {
  const [user, outcome] = await Promise.all([
    currentUser(),
    sessionToken().then((token) => listConversations(opsClient(), token, query)),
  ]);
  if (outcome.kind === "unauthorized") redirect(SIGN_IN_PATH);
  // Read after the request data: this list is never prerendered with a stale clock.
  const now = new Date();
  const pageHref = (cursor: string | null) =>
    selectedId === null ? deskListHref({ ...query, cursor }) : conversationHref(selectedId, { ...query, cursor });

  if (outcome.kind !== "ok") {
    return (
      <Notice>
        {outcome.kind === "invalid" ? (
          <>
            This page of the list has expired.{" "}
            <Link href={pageHref(null)} className="font-medium text-desk-ink underline underline-offset-2">
              Show the newest
            </Link>
          </>
        ) : (
          "Cannot load conversations: RescueFlow is not answering. The list tries again by itself."
        )}
      </Notice>
    );
  }
  const { items, next_cursor: nextCursor, counts } = outcome.page;
  return (
    <>
      <Tabs query={query} counts={counts} />
      <AwbSearch query={query} />
      <div className="min-h-0 flex-1 overflow-y-auto border-t border-desk-rule">
        {items.length === 0 ? (
          <Notice>{query.awb === null ? EMPTY[query.view] : "No conversation with that AWB in this view."}</Notice>
        ) : (
          <ul aria-label={VIEW_LABELS[query.view].long}>
            {items.map((conversation) => (
              <Row
                key={conversation.conversation_id}
                conversation={conversation}
                href={conversationHref(conversation.conversation_id, query)}
                selected={conversation.conversation_id === selectedId}
                state={deskState(conversation, user?.username ?? "")}
                now={now}
              />
            ))}
          </ul>
        )}
        {nextCursor !== null || query.cursor !== null ? (
          <div className="flex flex-wrap gap-x-4 gap-y-2 px-4 py-3 text-[0.9375rem]">
            {nextCursor !== null ? (
              <Link href={pageHref(nextCursor)} className="font-medium underline underline-offset-2">
                Older conversations
              </Link>
            ) : null}
            {query.cursor !== null ? (
              <Link href={pageHref(null)} className="font-medium underline underline-offset-2">
                Back to the newest
              </Link>
            ) : null}
          </div>
        ) : null}
      </div>
    </>
  );
}

import { ChevronLeft, EyeOff } from "lucide-react";
import Link from "next/link";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";

import { DeskActionBar } from "@/components/desk/desk-actions";
import { DISPLAY_TIME_ZONE, formatTime, groupByDay } from "@/lib/chat/display";
import { getConversationDetail } from "@/lib/ops/backend";
import {
  chatLinkFor,
  deskState,
  formatClock,
  formatSince,
  LANGUAGE_LABELS,
  OUTCOME_LABELS,
  paymentLabel,
  REASON_LABELS,
  STATUS_LABELS,
  timelineText,
} from "@/lib/ops/display";
import { deskListHref, type DeskQuery } from "@/lib/ops/search";
import { currentUser, opsClient, sessionToken, SIGN_IN_PATH } from "@/lib/ops/server";
import type { ConversationDetail, DeskMessage, TimelineEvent } from "@/lib/ops/types";

// Day labels like "24 December" and 24-hour times: how the desk writes them.
const DAY_LOCALE = "en-GB";

function BackLink({ query }: { query: DeskQuery }) {
  return (
    <Link
      href={deskListHref(query)}
      className="flex items-center gap-1 px-4 pt-3 text-[0.9375rem] font-medium lg:hidden"
    >
      <ChevronLeft aria-hidden className="size-4" />
      All conversations
    </Link>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-sm text-desk-muted">{label}</dt>
      <dd className="text-[0.9375rem] leading-snug break-words">{children}</dd>
    </div>
  );
}

/** The case on a shipping label: what a desk agent needs before typing a word. */
function CaseSlip({ detail }: { detail: ConversationDetail }) {
  const holder =
    detail.handler === "bot" ? "The bot" : detail.desk_user === null ? "Nobody yet" : detail.desk_user;
  return (
    <section aria-label="Case" className="shrink-0 px-4 pt-3 drop-shadow-[0_1px_1px_rgb(20_35_58/0.14)]">
      <div className="desk-slip bg-desk-paper px-4 pt-3">
        <div className="flex flex-wrap items-baseline justify-between gap-x-4">
          <h1 className="text-2xl font-semibold tracking-tight tabular-nums">{detail.awb}</h1>
          <p className="text-[0.9375rem] text-desk-muted">{detail.brand}</p>
        </div>
        <p className="mt-1 text-[0.9375rem]">
          <span className="font-semibold">{REASON_LABELS[detail.reason_code]}</span>
          <span className="text-desk-muted">
            {" "}
            on attempt {detail.attempt_no}, {formatClock(detail.attempted_at)}
          </span>
        </p>
        <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-2.5 border-t border-dashed border-desk-ink/25 pt-3 xl:grid-cols-4">
          <Fact label="Customer">
            {detail.customer_name}, {detail.city}
          </Fact>
          <Fact label="Payment">{paymentLabel(detail.payment_mode, detail.cod_amount_inr)}</Fact>
          <Fact label="Status">
            {detail.outcome ? OUTCOME_LABELS[detail.outcome] : STATUS_LABELS[detail.case_status]}
          </Fact>
          <Fact label="Handled by">{holder}</Fact>
          <div className="col-span-2">
            <Fact label="Courier's note">{detail.courier_remark || "None"}</Fact>
          </div>
          <Fact label="Language">{detail.language ? LANGUAGE_LABELS[detail.language] : "Not known yet"}</Fact>
          <Fact label="AI calls">{detail.llm_calls}</Fact>
        </dl>
        <Timeline events={detail.timeline} />
      </div>
    </section>
  );
}

/**
 * What happened to the shipment, oldest first: closed facts only, never the customer's
 * words. Folded away by default (a native <details>, no script) so the thread keeps its room.
 */
function Timeline({ events }: { events: TimelineEvent[] }) {
  if (events.length === 0) return null;
  return (
    <details className="mt-3 border-t border-dashed border-desk-ink/25 pt-2.5">
      <summary className="cursor-pointer text-[0.9375rem] font-medium marker:text-desk-muted">
        Case history{" "}
        <span className="font-normal text-desk-muted">
          ({events.length} {events.length === 1 ? "event" : "events"})
        </span>
      </summary>
      <ol aria-label="Case history, oldest first" className="mt-1.5 max-h-56 overflow-y-auto pr-1" tabIndex={0}>
        {events.map((event, index) => {
          const { title, detail } = timelineText(event);
          return (
            <li
              key={`${event.occurred_at}-${event.kind}-${index}`}
              className="grid grid-cols-[6.5rem_1fr] gap-x-3 border-b border-desk-rule/70 py-1.5 last:border-b-0"
            >
              <time dateTime={event.occurred_at} className="pt-px text-sm text-desk-muted tabular-nums">
                {formatClock(event.occurred_at)}
              </time>
              <div className="min-w-0">
                <p className="text-[0.9375rem] leading-snug">{title}</p>
                {detail ? <p className="text-sm leading-snug text-desk-muted">{detail}</p> : null}
              </div>
            </li>
          );
        })}
      </ol>
    </details>
  );
}

function Message({ message, previous }: { message: DeskMessage; previous: DeskMessage | undefined }) {
  const time = <time dateTime={message.sent_at}>{formatTime(message.sent_at, DAY_LOCALE, DISPLAY_TIME_ZONE)}</time>;
  if (message.sender === "system") {
    return (
      <div className="mx-auto flex max-w-[90%] items-start gap-2 rounded-md border border-dashed border-desk-muted/60 px-3 py-1.5 text-sm text-desk-muted">
        <EyeOff aria-hidden className="mt-0.5 size-4 shrink-0" />
        <p>
          <span className="sr-only">Desk note, only the desk sees this: </span>
          {message.author ? <span className="font-medium text-desk-ink">{message.author}: </span> : null}
          {message.body} {time}
        </p>
      </div>
    );
  }
  const ours = message.sender !== "customer";
  const who = message.sender === "customer" ? "Customer" : message.sender === "bot" ? "Bot" : (message.author ?? "Desk");
  const named = previous?.sender !== message.sender || previous?.author !== message.author;
  const bubble = {
    customer: "mr-auto rounded-bl-sm bg-desk-paper",
    bot: "ml-auto rounded-br-sm border border-desk-rule bg-desk-floor",
    desk: "ml-auto rounded-br-sm bg-desk-ink text-desk-paper",
  }[message.sender];
  return (
    <div className={`flex flex-col gap-0.5 ${ours ? "items-end" : "items-start"}`}>
      {named ? <p className="px-1 text-sm font-medium text-desk-muted">{who}</p> : null}
      <div className={`max-w-[85%] rounded-2xl px-3.5 pt-1.5 pb-1 xl:max-w-[70%] ${bubble}`}>
        <p className="text-base leading-[1.55] break-words whitespace-pre-wrap">{message.body}</p>
        <p className={`text-right text-xs ${message.sender === "desk" ? "text-desk-paper/70" : "text-desk-muted"}`}>
          {time}
        </p>
      </div>
    </div>
  );
}

function Thread({ messages }: { messages: DeskMessage[] }) {
  const groups = groupByDay(messages, DAY_LOCALE, DISPLAY_TIME_ZONE);
  return (
    // column-reverse: the browser opens the thread at its newest message, no script.
    <div className="flex min-h-0 flex-1 flex-col-reverse overflow-y-auto" tabIndex={0} aria-label="Conversation">
      <ol className="flex flex-col gap-2 px-4 py-4">
        {messages.length === 0 ? (
          <li className="text-center text-[0.9375rem] text-desk-muted">No messages yet.</li>
        ) : null}
        {groups.map((group) => (
          <li key={group.key} className="flex flex-col gap-2">
            <p className="py-1 text-center text-sm font-medium text-desk-muted">{group.label}</p>
            <ol className="flex flex-col gap-2">
              {group.messages.map((message, index) => (
                <li key={message.id}>
                  <Message message={message} previous={group.messages[index - 1]} />
                </li>
              ))}
            </ol>
          </li>
        ))}
      </ol>
    </div>
  );
}

function Notice({ query, children }: { query: DeskQuery; children: ReactNode }) {
  return (
    <div className="flex flex-col">
      <BackLink query={query} />
      <p className="px-6 py-10 text-[0.9375rem] leading-relaxed text-desk-muted">{children}</p>
    </div>
  );
}

export async function ConversationPanel({ conversationId, query }: { conversationId: string; query: DeskQuery }) {
  const [user, outcome] = await Promise.all([
    currentUser(),
    sessionToken().then((token) => getConversationDetail(opsClient(), token, conversationId)),
  ]);
  if (outcome.kind === "unauthorized") redirect(SIGN_IN_PATH);
  if (outcome.kind === "not_found") {
    return <Notice query={query}>This conversation does not exist. Pick one from the list.</Notice>;
  }
  if (outcome.kind === "unavailable" || user === null) {
    return <Notice query={query}>Cannot load this conversation: RescueFlow is not answering. It tries again by itself.</Notice>;
  }
  const { detail } = outcome;
  const now = new Date();
  const state = deskState(detail, user.username);
  return (
    <>
      <BackLink query={query} />
      <CaseSlip detail={detail} />
      <Thread messages={detail.messages} />
      <DeskActionBar
        key={detail.conversation_id}
        conversationId={detail.conversation_id}
        state={state}
        optedOut={detail.customer_opted_out}
        holder={detail.desk_user}
        closedAs={detail.outcome ? OUTCOME_LABELS[detail.outcome] : null}
        lastMessageSince={formatSince(detail.last_message_at, now)}
        chatUrl={chatLinkFor(state, detail.customer_opted_out, detail.chat_url)}
        linkExpires={formatClock(detail.chat_link_expires_at)}
      />
    </>
  );
}

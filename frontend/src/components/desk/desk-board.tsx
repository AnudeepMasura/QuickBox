import type { ReactNode } from "react";

import { ConversationList } from "@/components/desk/conversation-list";
import { parseDeskQuery, type SearchParams } from "@/lib/ops/search";

/**
 * The dispatch board: the list on the left, one conversation on the right. Below
 * the lg breakpoint only one pane shows: the list, or the open conversation.
 */
export function DeskBoard({ hasSelection, list, panel }: { hasSelection: boolean; list: ReactNode; panel: ReactNode }) {
  return (
    <div className="flex min-h-0 flex-1">
      <aside
        aria-label="Conversations"
        className={`min-h-0 w-full flex-col border-r border-desk-rule bg-desk-paper lg:flex lg:w-[26rem] lg:shrink-0 ${
          hasSelection ? "hidden" : "flex"
        }`}
      >
        {list}
      </aside>
      <main className={`min-h-0 min-w-0 flex-1 flex-col lg:flex ${hasSelection ? "flex" : "hidden"}`}>{panel}</main>
    </div>
  );
}

export async function ListFromParams({
  searchParams,
  selectedId,
}: {
  searchParams: Promise<SearchParams>;
  selectedId: Promise<string | null>;
}) {
  const [params, selected] = await Promise.all([searchParams, selectedId]);
  return <ConversationList query={parseDeskQuery(params)} selectedId={selected} />;
}

export function ListSkeleton() {
  return (
    <div aria-hidden className="flex flex-col gap-3 px-4 py-4">
      <div className="h-7 w-3/4 rounded bg-desk-floor" />
      <div className="h-9 rounded bg-desk-floor" />
      {[0, 1, 2, 3, 4].map((row) => (
        <div key={row} className="h-16 rounded bg-desk-floor/70" />
      ))}
    </div>
  );
}

export function PanelSkeleton() {
  return (
    <div aria-hidden className="flex flex-col gap-4 px-4 py-3">
      <div className="h-40 rounded bg-desk-paper/70" />
      <div className="h-10 w-1/2 rounded-2xl bg-desk-paper/70" />
      <div className="ml-auto h-10 w-1/2 rounded-2xl bg-desk-paper/50" />
    </div>
  );
}

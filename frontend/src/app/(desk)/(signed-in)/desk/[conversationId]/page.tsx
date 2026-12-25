import { Suspense } from "react";

import { AutoRefresh } from "@/components/desk/auto-refresh";
import { ConversationPanel } from "@/components/desk/conversation-panel";
import { DeskBoard, ListFromParams, ListSkeleton, PanelSkeleton } from "@/components/desk/desk-board";
import { parseDeskQuery, type SearchParams } from "@/lib/ops/search";

// A customer may be typing: their messages should appear within a few seconds.
const CONVERSATION_REFRESH_MS = 4_000;

async function PanelFromParams({
  params,
  searchParams,
}: {
  params: Promise<{ conversationId: string }>;
  searchParams: Promise<SearchParams>;
}) {
  const [{ conversationId }, search] = await Promise.all([params, searchParams]);
  return <ConversationPanel conversationId={conversationId} query={parseDeskQuery(search)} />;
}

export default function ConversationPage({ params, searchParams }: PageProps<"/desk/[conversationId]">) {
  return (
    <DeskBoard
      hasSelection
      list={
        <Suspense fallback={<ListSkeleton />}>
          <ListFromParams searchParams={searchParams} selectedId={params.then((p) => p.conversationId)} />
        </Suspense>
      }
      panel={
        <Suspense fallback={<PanelSkeleton />}>
          <PanelFromParams params={params} searchParams={searchParams} />
          <AutoRefresh everyMs={CONVERSATION_REFRESH_MS} />
        </Suspense>
      }
    />
  );
}

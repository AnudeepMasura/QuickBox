import { Suspense } from "react";

import { AutoRefresh } from "@/components/desk/auto-refresh";
import { DeskBoard, ListFromParams, ListSkeleton } from "@/components/desk/desk-board";

// The list alone: new hand-offs should show up without anyone pressing reload.
const LIST_REFRESH_MS = 10_000;

export default function DeskPage({ searchParams }: PageProps<"/desk">) {
  return (
    <DeskBoard
      hasSelection={false}
      list={
        <Suspense fallback={<ListSkeleton />}>
          <ListFromParams searchParams={searchParams} selectedId={Promise.resolve(null)} />
          <AutoRefresh everyMs={LIST_REFRESH_MS} />
        </Suspense>
      }
      panel={
        <div className="flex flex-1 items-center justify-center px-8">
          <p className="max-w-sm text-center text-[0.9375rem] leading-relaxed text-desk-muted">
            Pick a conversation. Start with Waiting: those customers have nobody yet.
          </p>
        </div>
      }
    />
  );
}

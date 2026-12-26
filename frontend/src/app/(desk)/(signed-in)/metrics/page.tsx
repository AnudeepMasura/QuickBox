import Link from "next/link";
import { redirect } from "next/navigation";
import { Suspense, type ReactNode } from "react";

import { AutoRefresh } from "@/components/desk/auto-refresh";
import { OpsNumbers } from "@/components/desk/ops-numbers";
import { getMetrics } from "@/lib/ops/backend";
import { currentUser, opsClient, sessionToken, SIGN_IN_PATH } from "@/lib/ops/server";

// Counts over every case: nobody needs them to the second.
const NUMBERS_REFRESH_MS = 60_000;

function Notice({ children }: { children: ReactNode }) {
  return <p className="mx-auto max-w-xl px-6 py-16 text-center text-[0.9375rem] leading-relaxed text-desk-muted">{children}</p>;
}

const OPS_HEAD_ONLY = (
  <Notice>
    Only the ops head sees these numbers.{" "}
    <Link href="/desk" className="font-medium text-desk-ink underline underline-offset-2">
      Back to the conversations
    </Link>
  </Notice>
);

async function Numbers() {
  const user = await currentUser();
  if (user === null) return <Notice>Cannot load the numbers: RescueFlow is not answering. The page tries again by itself.</Notice>;
  // The backend refuses a desk user too (403); asking first saves the call.
  if (user.role !== "ops_head") return OPS_HEAD_ONLY;
  const token = await sessionToken(); // before opsClient(): see currentUser
  const outcome = await getMetrics(opsClient(), token);
  if (outcome.kind === "unauthorized") redirect(SIGN_IN_PATH);
  if (outcome.kind === "forbidden") return OPS_HEAD_ONLY;
  if (outcome.kind === "unavailable") {
    return <Notice>Cannot load the numbers: RescueFlow is not answering. The page tries again by itself.</Notice>;
  }
  return <OpsNumbers metrics={outcome.metrics} asOf={new Date()} />;
}

export default function MetricsPage() {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto bg-desk-paper">
      <Suspense fallback={<div aria-hidden className="mx-auto h-96 max-w-5xl" />}>
        <Numbers />
        <AutoRefresh everyMs={NUMBERS_REFRESH_MS} />
      </Suspense>
    </div>
  );
}

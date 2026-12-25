import Link from "next/link";
import { Suspense } from "react";

import { SystemStatus } from "@/components/status/system-status";
import { SystemStatusSkeleton } from "@/components/status/system-status-skeleton";

// The system status page: proves the frontend runs and can reach the backend.
// The ops desk itself is at /desk (app/(desk)). Customers never see either: their
// chat lives at /chat, outside these route groups.
export default function HomePage() {
  return (
    <div className="flex flex-col gap-10">
      <section className="flex flex-col gap-2">
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">RescueFlow AI</h1>
        <p className="text-lg text-muted-foreground">Intelligent Last-Mile Delivery Recovery</p>
        <p>
          <Link href="/desk" className="font-medium underline underline-offset-4">
            Open the ops desk
          </Link>
        </p>
      </section>

      <section aria-labelledby="system-status-heading" className="flex flex-col gap-4">
        <h2 id="system-status-heading" className="text-sm font-medium text-muted-foreground">
          System status
        </h2>
        <Suspense fallback={<SystemStatusSkeleton />}>
          <SystemStatus />
        </Suspense>
      </section>
    </div>
  );
}

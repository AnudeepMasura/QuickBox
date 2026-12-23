import { LoaderCircle } from "lucide-react";

import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

// Part of the prerendered static shell: shown instantly while the live status streams in.
export function SystemStatusSkeleton() {
  return (
    <div className="grid gap-4 md:grid-cols-2" aria-busy="true">
      {["Backend connection", "Development environment"].map((title) => (
        <Card key={title}>
          <CardHeader>
            <CardTitle>{title}</CardTitle>
            <CardDescription className="flex items-center gap-2">
              <LoaderCircle aria-hidden className="size-4 animate-spin" />
              Checking…
            </CardDescription>
          </CardHeader>
        </Card>
      ))}
    </div>
  );
}

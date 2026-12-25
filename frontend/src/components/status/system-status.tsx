import { Database, MonitorCog, Server, Zap, type LucideIcon } from "lucide-react";
import { connection } from "next/server";

import { StatusBadge } from "@/components/status/status-badge";
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { createApiClient } from "@/lib/api/client";
import { getBackendStatus, type ReadinessReport } from "@/lib/api/health";
import { ConfigError, readServerConfig, type ServerConfig } from "@/lib/config";
import { currentUser } from "@/lib/ops/server";
import { summarizeBackendStatus } from "@/lib/status-display";

const CHECK_ICONS: Record<string, LucideIcon> = { database: Database, redis: Zap };

export async function SystemStatus() {
  // Prerendering stops here. Everything below runs per request, so the status
  // is live and BACKEND_URL is read at runtime instead of frozen at build time.
  await connection();

  let config: ServerConfig;
  try {
    config = readServerConfig();
  } catch (error) {
    if (error instanceof ConfigError) {
      return <ConfigErrorCard message={error.message} />;
    }
    throw error;
  }

  // Environment names, versions and dependency health are for staff only: this
  // origin also serves the customer chat. No session sends the visitor to sign in.
  if ((await currentUser()) === null) {
    return <SignInUncheckedCard />;
  }

  const status = await getBackendStatus(createApiClient({ baseUrl: config.backendUrl }));
  const summary = summarizeBackendStatus(status);
  const report = status.state === "offline" ? null : status.report;

  return (
    <div className="grid gap-4 md:grid-cols-2">
      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <Server aria-hidden className="size-4" />
            Backend connection
          </CardTitle>
          <CardDescription>{summary.detail}</CardDescription>
          <CardAction>
            <StatusBadge tone={summary.tone} label={summary.label} />
          </CardAction>
        </CardHeader>
        {report && (
          <CardContent>
            <DependencyList report={report} />
          </CardContent>
        )}
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <MonitorCog aria-hidden className="size-4" />
            Development environment
          </CardTitle>
          <CardDescription>What this instance is running.</CardDescription>
        </CardHeader>
        <CardContent>
          <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2">
            <EnvRow label="Frontend environment" value={config.appEnv} />
            <EnvRow label="Frontend build" value={process.env.NODE_ENV} />
            <EnvRow label="Backend environment" value={report?.environment} />
            <EnvRow label="Backend version" value={report?.version} />
            <EnvRow label="Last checked" value={report && formatUtcTime(report.checked_at)} />
          </dl>
        </CardContent>
      </Card>
    </div>
  );
}

function DependencyList({ report }: { report: ReadinessReport }) {
  return (
    <ul className="divide-y divide-border">
      {Object.entries(report.checks).map(([name, check]) => {
        const Icon = CHECK_ICONS[name] ?? Server;
        const ok = check.status === "ok";
        return (
          <li key={name} className="flex items-center justify-between py-2">
            <span className="flex items-center gap-2 capitalize">
              <Icon aria-hidden className="size-4 text-muted-foreground" />
              {name}
            </span>
            <span className="flex items-center gap-3">
              <span className="text-xs tabular-nums text-muted-foreground">
                {check.latency_ms.toFixed(1)} ms
              </span>
              <StatusBadge tone={ok ? "ok" : "error"} label={ok ? "OK" : (check.error ?? "error")} />
            </span>
          </li>
        );
      })}
    </ul>
  );
}

function EnvRow({ label, value }: { label: string; value: string | null | undefined }) {
  return (
    <>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="font-mono text-xs leading-5">{value ?? "unknown"}</dd>
    </>
  );
}

function SignInUncheckedCard() {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Backend not answering</CardTitle>
        <CardDescription>
          Your sign-in could not be checked, so the system details stay hidden. Try again in a
          minute.
        </CardDescription>
      </CardHeader>
    </Card>
  );
}

function ConfigErrorCard({ message }: { message: string }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Frontend configuration error</CardTitle>
        <CardDescription>
          {message}. Set it in <code>frontend/.env.local</code> (native) or in Docker Compose.
        </CardDescription>
        <CardAction>
          <StatusBadge tone="error" label="Misconfigured" />
        </CardAction>
      </CardHeader>
    </Card>
  );
}

function formatUtcTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return `${date.toLocaleTimeString("en-GB", { timeZone: "UTC" })} UTC`;
}

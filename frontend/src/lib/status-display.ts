/** Turns a BackendStatus into the words and colour tone the UI shows. */

import { DEFAULT_TIMEOUT_MS } from "@/lib/api/client";
import type { BackendStatus, OfflineReason } from "@/lib/api/health";

export type StatusTone = "ok" | "warn" | "error";

export interface StatusSummary {
  label: string;
  tone: StatusTone;
  detail: string;
}

const OFFLINE_DETAIL: Record<OfflineReason, string> = {
  timeout: `Backend did not respond within ${DEFAULT_TIMEOUT_MS / 1000} seconds.`,
  unreachable: "Cannot reach the backend. Check that it is running and BACKEND_URL is correct.",
  bad_response: "The backend replied, but not a valid health report.",
};

export function summarizeBackendStatus(status: BackendStatus): StatusSummary {
  switch (status.state) {
    case "online": {
      const total = Object.keys(status.report.checks).length;
      return { label: "Online", tone: "ok", detail: `All ${total} dependency checks passed.` };
    }
    case "degraded": {
      const failing = Object.entries(status.report.checks)
        .filter(([, check]) => check.status !== "ok")
        .map(([name]) => name);
      return {
        label: "Degraded",
        tone: "warn",
        detail: `Backend is up, but these checks are failing: ${failing.join(", ")}.`,
      };
    }
    case "offline":
      return { label: "Offline", tone: "error", detail: OFFLINE_DETAIL[status.reason] };
  }
}

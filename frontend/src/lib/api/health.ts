/**
 * Backend readiness, as the UI needs it: online / degraded / offline.
 * Mirrors backend/app/schemas/health.py (ReadinessResponse).
 */

import { ApiError, type ApiClient, type ApiErrorKind } from "@/lib/api/client";

export const READINESS_PATH = "/api/v1/health";

export interface ComponentHealth {
  status: "ok" | "error";
  latency_ms: number;
  error?: "timeout" | "unavailable" | null;
}

export interface ReadinessReport {
  status: "ok" | "degraded";
  service: string;
  version: string;
  environment: string;
  checked_at: string;
  checks: Record<string, ComponentHealth>;
}

export type OfflineReason = "timeout" | "unreachable" | "bad_response";

export type BackendStatus =
  | { state: "online"; report: ReadinessReport }
  | { state: "degraded"; report: ReadinessReport }
  | { state: "offline"; reason: OfflineReason };

const OFFLINE_REASON_BY_ERROR: Record<ApiErrorKind, OfflineReason> = {
  timeout: "timeout",
  network: "unreachable",
  invalid_json: "bad_response",
};

export async function getBackendStatus(client: ApiClient): Promise<BackendStatus> {
  let response;
  try {
    response = await client.get(READINESS_PATH);
  } catch (error) {
    // Transport failures are an expected state to render, not a crash.
    // Anything else is a bug and must surface.
    if (error instanceof ApiError) {
      return { state: "offline", reason: OFFLINE_REASON_BY_ERROR[error.kind] };
    }
    throw error;
  }

  const { status, body } = response;
  if (!isReadinessReport(body)) {
    return { state: "offline", reason: "bad_response" };
  }
  const healthy = status === 200 && body.status === "ok";
  return healthy ? { state: "online", report: body } : { state: "degraded", report: body };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isComponentHealth(value: unknown): value is ComponentHealth {
  return (
    isRecord(value) &&
    (value.status === "ok" || value.status === "error") &&
    typeof value.latency_ms === "number"
  );
}

// The backend is a separate deploy; never trust that its payload matches our types.
export function isReadinessReport(value: unknown): value is ReadinessReport {
  return (
    isRecord(value) &&
    (value.status === "ok" || value.status === "degraded") &&
    typeof value.service === "string" &&
    typeof value.version === "string" &&
    typeof value.environment === "string" &&
    typeof value.checked_at === "string" &&
    isRecord(value.checks) &&
    Object.values(value.checks).every(isComponentHealth)
  );
}

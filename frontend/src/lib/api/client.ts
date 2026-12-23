/**
 * Minimal JSON API client for the RescueFlow backend.
 *
 * It only knows about transport: timeouts, unreachable servers and non-JSON
 * bodies become a typed ApiError. Interpreting status codes and payloads is
 * left to per-endpoint modules (see ./health.ts), because what a 503 means
 * depends on the endpoint.
 */

// A backend slower than this is "down" from the user's point of view.
export const DEFAULT_TIMEOUT_MS = 3000;

export type ApiErrorKind = "timeout" | "network" | "invalid_json";

export class ApiError extends Error {
  override name = "ApiError";
  readonly kind: ApiErrorKind;
  readonly status: number | undefined;

  constructor(kind: ApiErrorKind, message: string, status?: number, options?: ErrorOptions) {
    super(message, options);
    this.kind = kind;
    this.status = status;
  }
}

export interface ApiResponse {
  status: number;
  body: unknown;
}

export interface ApiClient {
  get(path: string): Promise<ApiResponse>;
}

export interface ApiClientOptions {
  baseUrl: string;
  timeoutMs?: number;
  /** Injectable for tests; defaults to the platform fetch. */
  fetchImpl?: typeof fetch;
}

export function createApiClient({
  baseUrl,
  timeoutMs = DEFAULT_TIMEOUT_MS,
  fetchImpl = fetch,
}: ApiClientOptions): ApiClient {
  const root = baseUrl.replace(/\/+$/, "");

  return {
    async get(path) {
      // The signal also covers reading the body, not just the response headers.
      const signal = AbortSignal.timeout(timeoutMs);
      let response: Response;
      try {
        response = await fetchImpl(`${root}${path}`, {
          method: "GET",
          headers: { Accept: "application/json" },
          cache: "no-store",
          signal,
        });
      } catch (error) {
        if (signal.aborted) {
          throw new ApiError("timeout", `GET ${path} timed out after ${timeoutMs}ms`, undefined, {
            cause: error,
          });
        }
        throw new ApiError("network", `GET ${path} could not reach the backend`, undefined, {
          cause: error,
        });
      }

      let body: unknown;
      try {
        body = await response.json();
      } catch (error) {
        const kind: ApiErrorKind = signal.aborted ? "timeout" : "invalid_json";
        throw new ApiError(kind, `GET ${path} returned a non-JSON body`, response.status, {
          cause: error,
        });
      }
      return { status: response.status, body };
    },
  };
}

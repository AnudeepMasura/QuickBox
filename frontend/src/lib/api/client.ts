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
  /** null when the response had no body (a 202 or 204, say). */
  body: unknown;
  headers: Headers;
}

export interface RequestOptions {
  headers?: Record<string, string>;
  /** This request's own limit, instead of the client's. */
  timeoutMs?: number;
}

export interface ApiClient {
  get(path: string, options?: RequestOptions): Promise<ApiResponse>;
  post(path: string, body: unknown, options?: RequestOptions): Promise<ApiResponse>;
  put(path: string, body: unknown, options?: RequestOptions): Promise<ApiResponse>;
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

  async function send(
    method: "GET" | "POST" | "PUT",
    path: string,
    body: unknown,
    options: RequestOptions = {},
  ): Promise<ApiResponse> {
    const limitMs = options.timeoutMs ?? timeoutMs;
    // The signal also covers reading the body, not just the response headers.
    const signal = AbortSignal.timeout(limitMs);
    const headers: Record<string, string> = { ...options.headers, Accept: "application/json" };
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
    }
    let response: Response;
    try {
      response = await fetchImpl(`${root}${path}`, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body),
        cache: "no-store",
        signal,
      });
    } catch (error) {
      if (signal.aborted) {
        throw new ApiError("timeout", `${method} ${path} timed out after ${limitMs}ms`, undefined, {
          cause: error,
        });
      }
      throw new ApiError("network", `${method} ${path} could not reach the backend`, undefined, {
        cause: error,
      });
    }

    let parsed: unknown;
    try {
      const text = await response.text();
      parsed = text === "" ? null : JSON.parse(text);
    } catch (error) {
      const kind: ApiErrorKind = signal.aborted ? "timeout" : "invalid_json";
      throw new ApiError(kind, `${method} ${path} returned a non-JSON body`, response.status, {
        cause: error,
      });
    }
    return { status: response.status, body: parsed, headers: response.headers };
  }

  return {
    get: (path, options) => send("GET", path, undefined, options),
    post: (path, body, options) => send("POST", path, body, options),
    put: (path, body, options) => send("PUT", path, body, options),
  };
}

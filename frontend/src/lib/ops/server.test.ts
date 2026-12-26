import { afterEach, describe, expect, it, vi } from "vitest";

// While Next.js prerenders a page, cookies() never resolves: the page stops there and the
// rest runs per request. Anything read before it is read at build time.
vi.mock("next/headers", () => ({ cookies: () => new Promise(() => {}) }));
vi.mock("next/navigation", () => ({ redirect: vi.fn() }));

import { currentUser } from "./server";

// Long enough for a rejection that happens before cookies() to surface.
const SETTLE_MS = 50;
const STILL_WAITING = "still waiting";

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("currentUser", () => {
  it("reads no runtime setting before the request's cookies, so none at build time", async () => {
    vi.stubEnv("BACKEND_URL", ""); // a CI build has none

    const outcome = await Promise.race([
      currentUser().then(
        () => "finished",
        (error: unknown) => (error instanceof Error ? error.name : "failed"),
      ),
      new Promise((resolve) => setTimeout(() => resolve(STILL_WAITING), SETTLE_MS)),
    ]);

    expect(outcome).toBe(STILL_WAITING);
  });
});

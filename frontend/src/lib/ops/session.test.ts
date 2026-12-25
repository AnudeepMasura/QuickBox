import { describe, expect, it } from "vitest";

import { DESK_SESSION_COOKIE, isSessionToken, sessionCookieOptions } from "@/lib/ops/session";

// Same shape as secrets.token_urlsafe(32): 43 URL-safe characters. Synthetic.
const TOKEN = "q3Zt0Yb8M1x4Rk2Vw9Ls7Pn6Hd5Jc0Ga3Fe1Ui8Oy4T";

describe("session cookie", () => {
  it("has a name of its own", () => {
    expect(DESK_SESSION_COOKIE).toBe("rf_desk_session");
  });

  it("keeps the token away from page scripts and other sites", () => {
    const options = sessionCookieOptions("2026-12-24T16:30:00Z", "development");

    expect(options).toMatchObject({ httpOnly: true, sameSite: "lax", path: "/" });
    expect(options.expires.toISOString()).toBe("2026-12-24T16:30:00.000Z");
  });

  it.each([
    ["development", false],
    ["test", false],
    ["staging", true],
    ["production", true],
  ] as const)("is secure-only in %s: %s", (appEnv, secure) => {
    expect(sessionCookieOptions("2026-12-24T16:30:00Z", appEnv).secure).toBe(secure);
  });
});

describe("isSessionToken", () => {
  it("accepts a token the backend hands out", () => {
    expect(isSessionToken(TOKEN)).toBe(true);
  });

  it.each([undefined, "", "short", `${TOKEN}\r\nX-Evil: 1`, `Bearer ${TOKEN}`, "a".repeat(129), `${TOKEN}=`])(
    "refuses %j before it reaches a header",
    (value) => {
      expect(isSessionToken(value)).toBe(false);
    },
  );
});

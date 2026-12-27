import { describe, expect, it } from "vitest";

import { ApiError, DEFAULT_TIMEOUT_MS, type ApiClient, type ApiResponse, type RequestOptions } from "@/lib/api/client";
import {
  closeCase,
  getConversationDetail,
  getMe,
  getMetrics,
  listBrandPolicies,
  listBrands,
  saveBrandPolicy,
  listConversations,
  sendReply,
  SIGN_IN_TIMEOUT_MS,
  signIn,
  signOut,
  takeOver,
} from "@/lib/ops/backend";
import { BRAND_POLICY, DEFAULT_BRAND_POLICY, DETAIL, METRICS, PAGE } from "@/lib/ops/fixtures";
import type { BrandPolicyChange } from "@/lib/ops/types";

// Synthetic, same shape as secrets.token_urlsafe(32).
const TOKEN = "q3Zt0Yb8M1x4Rk2Vw9Ls7Pn6Hd5Jc0Ga3Fe1Ui8Oy4T";
const BEARER = { headers: { Authorization: `Bearer ${TOKEN}` } };
const ID = DETAIL.conversation_id;
const SIGNED_IN = {
  token: TOKEN,
  expires_at: "2026-12-24T16:30:00Z",
  user: { username: "asha", role: "desk" },
};

interface Call {
  method: string;
  path: string;
  body?: unknown;
  options?: RequestOptions;
}

function fakeClient(answer: Partial<ApiResponse> | Error): { client: ApiClient; calls: Call[] } {
  const calls: Call[] = [];
  const respond = async (): Promise<ApiResponse> => {
    if (answer instanceof Error) throw answer;
    return { status: 200, body: null, headers: new Headers(), ...answer };
  };
  return {
    calls,
    client: {
      get: async (path, options) => {
        calls.push({ method: "GET", path, options });
        return respond();
      },
      post: async (path, body, options) => {
        calls.push({ method: "POST", path, body, options });
        return respond();
      },
      put: async (path, body, options) => {
        calls.push({ method: "PUT", path, body, options });
        return respond();
      },
    },
  };
}

function errorBody(code: string) {
  return { error: { code, message: "x", request_id: "r" } };
}

describe("signIn", () => {
  it("returns the session and who signed in", async () => {
    const { client, calls } = fakeClient({ status: 200, body: SIGNED_IN });

    const outcome = await signIn(client, "asha", "a long passphrase");

    expect(outcome).toEqual({
      kind: "ok",
      token: TOKEN,
      expiresAt: "2026-12-24T16:30:00Z",
      user: { username: "asha", role: "desk" },
    });
    expect(calls).toEqual([
      {
        method: "POST",
        path: "/api/v1/auth/login",
        body: { username: "asha", password: "a long passphrase" },
        options: { timeoutMs: SIGN_IN_TIMEOUT_MS },
      },
    ]);
  });

  it("waits longer for sign-in than for other calls", () => {
    // Password checks queue behind the backend's hash limiter when a shift signs in at once.
    expect(SIGN_IN_TIMEOUT_MS).toBeGreaterThan(DEFAULT_TIMEOUT_MS);
  });

  it("says a wrong password is refused", async () => {
    const { client } = fakeClient({ status: 401, body: errorBody("unauthorized") });

    expect(await signIn(client, "asha", "wrong")).toEqual({ kind: "refused" });
  });

  it("passes on how long to wait after too many tries", async () => {
    const { client } = fakeClient({ status: 429, body: null, headers: new Headers({ "Retry-After": "240" }) });

    expect(await signIn(client, "asha", "wrong")).toEqual({ kind: "throttled", retryAfter: 240 });
  });

  it.each([
    ["", "a long passphrase"],
    ["asha", ""],
    ["a".repeat(65), "a long passphrase"],
    ["asha", "p".repeat(129)],
  ])("refuses %j / a bad password without a request", async (username, password) => {
    const { client, calls } = fakeClient({ status: 200, body: SIGNED_IN });

    expect(await signIn(client, username, password)).toEqual({ kind: "invalid" });
    expect(calls).toEqual([]);
  });

  it.each([
    ["a token that could break a header", { ...SIGNED_IN, token: "x\r\ny" }],
    ["an unknown role", { ...SIGNED_IN, user: { username: "asha", role: "admin" } }],
    ["no expiry", { ...SIGNED_IN, expires_at: "soon" }],
  ])("does not trust a 200 with %s", async (_why, body) => {
    const { client } = fakeClient({ status: 200, body });

    expect(await signIn(client, "asha", "a long passphrase")).toEqual({ kind: "unavailable" });
  });

  it("reports an unreachable backend as unavailable", async () => {
    const { client } = fakeClient(new ApiError("timeout", "slow"));

    expect(await signIn(client, "asha", "a long passphrase")).toEqual({ kind: "unavailable" });
  });
});

describe("signOut", () => {
  it("ends the session on the backend", async () => {
    const { client, calls } = fakeClient({ status: 204 });

    await signOut(client, TOKEN);

    expect(calls).toEqual([{ method: "POST", path: "/api/v1/auth/logout", body: undefined, options: BEARER }]);
  });

  it("still lets the person leave when the backend is down", async () => {
    const { client } = fakeClient(new ApiError("network", "down"));

    await expect(signOut(client, TOKEN)).resolves.toBeUndefined();
  });

  it("sends nothing for a cookie that is not a token", async () => {
    const { client, calls } = fakeClient({ status: 204 });

    await signOut(client, "x\r\ny");

    expect(calls).toEqual([]);
  });
});

describe("getMe", () => {
  it("returns the signed-in user", async () => {
    const { client, calls } = fakeClient({ status: 200, body: { username: "asha", role: "ops_head" } });

    expect(await getMe(client, TOKEN)).toEqual({ kind: "ok", user: { username: "asha", role: "ops_head" } });
    expect(calls).toEqual([{ method: "GET", path: "/api/v1/auth/me", options: BEARER }]);
  });

  it("sends nobody without a token to the backend", async () => {
    const { client, calls } = fakeClient({ status: 200, body: { username: "asha", role: "desk" } });

    expect(await getMe(client, undefined)).toEqual({ kind: "unauthorized" });
    expect(calls).toEqual([]);
  });

  it.each([
    [401, "unauthorized"],
    [500, "unavailable"],
  ])("maps a %i to %s", async (status, kind) => {
    const { client } = fakeClient({ status, body: errorBody("x") });

    expect(await getMe(client, TOKEN)).toEqual({ kind });
  });
});

describe("listConversations", () => {
  it("asks for one view, search and page", async () => {
    const { client, calls } = fakeClient({ status: 200, body: PAGE });

    const outcome = await listConversations(client, TOKEN, { view: "mine", awb: "DLV1", cursor: "abc" });

    expect(outcome).toEqual({ kind: "ok", page: PAGE });
    expect(calls).toEqual([
      { method: "GET", path: "/api/v1/ops/conversations?view=mine&awb=DLV1&cursor=abc", options: BEARER },
    ]);
  });

  it("leaves out what was not asked for", async () => {
    const { client, calls } = fakeClient({ status: 200, body: PAGE });

    await listConversations(client, TOKEN, { view: "queue", awb: null, cursor: null });

    expect(calls[0]?.path).toBe("/api/v1/ops/conversations?view=queue");
  });

  it("passes the filters under the backend's names", async () => {
    const { client, calls } = fakeClient({ status: 200, body: PAGE });
    const filters = { brand: "Alpha Mart", reason: "COD_NOT_READY", language: "ta", status: "closed" } as const;

    await listConversations(client, TOKEN, { view: "all", awb: null, cursor: null, filters });

    expect(calls[0]?.path).toBe(
      "/api/v1/ops/conversations?view=all&brand=Alpha+Mart&reason_code=COD_NOT_READY&language=ta&case_status=closed",
    );
  });

  it.each([
    [401, "unauthorized"],
    [422, "invalid"],
    [503, "unavailable"],
  ])("maps a %i to %s", async (status, kind) => {
    const { client } = fakeClient({ status, body: errorBody("x") });

    expect(await listConversations(client, TOKEN, { view: "queue", awb: null, cursor: null })).toEqual({ kind });
  });

  it("does not trust a page of the wrong shape", async () => {
    const { client } = fakeClient({ status: 200, body: { ...PAGE, counts: {} } });

    expect(await listConversations(client, TOKEN, { view: "queue", awb: null, cursor: null })).toEqual({
      kind: "unavailable",
    });
  });
});

describe("getConversationDetail", () => {
  it("returns a checked conversation", async () => {
    const { client, calls } = fakeClient({ status: 200, body: DETAIL });

    expect(await getConversationDetail(client, TOKEN, ID)).toEqual({ kind: "ok", detail: DETAIL });
    expect(calls).toEqual([{ method: "GET", path: `/api/v1/ops/conversations/${ID}`, options: BEARER }]);
  });

  it("never puts something that is not an id into the path", async () => {
    const { client, calls } = fakeClient({ status: 200, body: DETAIL });

    expect(await getConversationDetail(client, TOKEN, "../../auth/me")).toEqual({ kind: "not_found" });
    expect(calls).toEqual([]);
  });

  it.each([
    [401, "unauthorized"],
    [404, "not_found"],
    [500, "unavailable"],
  ])("maps a %i to %s", async (status, kind) => {
    const { client } = fakeClient({ status, body: errorBody("x") });

    expect(await getConversationDetail(client, TOKEN, ID)).toEqual({ kind });
  });
});

describe("desk actions", () => {
  it("takes over and closes with an empty body", async () => {
    const { client, calls } = fakeClient({ status: 204 });

    expect(await takeOver(client, TOKEN, ID)).toEqual({ kind: "ok" });
    expect(await closeCase(client, TOKEN, ID)).toEqual({ kind: "ok" });
    expect(calls).toEqual([
      { method: "POST", path: `/api/v1/ops/conversations/${ID}/takeover`, body: undefined, options: BEARER },
      { method: "POST", path: `/api/v1/ops/conversations/${ID}/close`, body: undefined, options: BEARER },
    ]);
  });

  it("sends a tidied reply", async () => {
    const { client, calls } = fakeClient({ status: 204 });

    expect(await sendReply(client, TOKEN, ID, "  Your parcel comes tomorrow.  ")).toEqual({ kind: "ok" });
    expect(calls).toEqual([
      {
        method: "POST",
        path: `/api/v1/ops/conversations/${ID}/messages`,
        body: { text: "Your parcel comes tomorrow." },
        options: BEARER,
      },
    ]);
  });

  it.each(["", "   ", "x".repeat(1001)])("refuses the reply %j without a request", async (text) => {
    const { client, calls } = fakeClient({ status: 204 });

    expect(await sendReply(client, TOKEN, ID, text)).toEqual({ kind: "invalid" });
    expect(calls).toEqual([]);
  });

  it.each(["conversation_busy", "case_closed", "not_your_conversation", "customer_opted_out"])(
    "names the conflict %s",
    async (code) => {
      const { client } = fakeClient({ status: 409, body: errorBody(code) });

      expect(await takeOver(client, TOKEN, ID)).toEqual({ kind: "conflict", code });
    },
  );

  it("does not invent a conflict it does not know", async () => {
    const { client } = fakeClient({ status: 409, body: errorBody("something_new") });

    expect(await takeOver(client, TOKEN, ID)).toEqual({ kind: "unavailable" });
  });

  it.each([
    [401, "unauthorized"],
    [404, "not_found"],
    [422, "invalid"],
    [500, "unavailable"],
  ])("maps a %i to %s", async (status, kind) => {
    const { client } = fakeClient({ status, body: errorBody("x") });

    expect(await closeCase(client, TOKEN, ID)).toEqual({ kind });
  });

  it("never acts on something that is not an id", async () => {
    const { client, calls } = fakeClient({ status: 204 });

    expect(await takeOver(client, TOKEN, "1/close")).toEqual({ kind: "not_found" });
    expect(await sendReply(client, TOKEN, "1/close", "hi")).toEqual({ kind: "not_found" });
    expect(calls).toEqual([]);
  });

  it("acts for nobody without a token", async () => {
    const { client, calls } = fakeClient({ status: 204 });

    expect(await closeCase(client, undefined, ID)).toEqual({ kind: "unauthorized" });
    expect(calls).toEqual([]);
  });
});

describe("getMetrics", () => {
  it("returns checked numbers", async () => {
    const { client, calls } = fakeClient({ status: 200, body: METRICS });

    expect(await getMetrics(client, TOKEN)).toEqual({ kind: "ok", metrics: METRICS });
    expect(calls).toEqual([{ method: "GET", path: "/api/v1/ops/metrics", options: BEARER }]);
  });

  it.each([
    [401, "unauthorized"],
    [403, "forbidden"],
    [500, "unavailable"],
  ])("maps a %i to %s", async (status, kind) => {
    const { client } = fakeClient({ status, body: errorBody("x") });

    expect(await getMetrics(client, TOKEN)).toEqual({ kind });
  });
});

describe("listBrands", () => {
  it("lists the brands", async () => {
    const { client, calls } = fakeClient({ status: 200, body: { brands: ["Alpha", "Beta"] } });

    expect(await listBrands(client, TOKEN)).toEqual(["Alpha", "Beta"]);
    expect(calls).toEqual([{ method: "GET", path: "/api/v1/ops/brands", options: BEARER }]);
  });

  it.each([
    [{ status: 200, body: { brands: [1] } }],
    [{ status: 401, body: errorBody("x") }],
    [new ApiError("network", "down")],
  ])("offers no brands when the answer is not usable", async (answer) => {
    const { client } = fakeClient(answer);

    expect(await listBrands(client, TOKEN)).toEqual([]);
  });

  it("asks nothing without a session", async () => {
    const { client, calls } = fakeClient({ status: 200, body: { brands: [] } });

    expect(await listBrands(client, undefined)).toEqual([]);
    expect(calls).toEqual([]);
  });
});

describe("listBrandPolicies", () => {
  it("returns every brand's checked policy", async () => {
    const body = { brands: [BRAND_POLICY, DEFAULT_BRAND_POLICY] };
    const { client, calls } = fakeClient({ status: 200, body });

    expect(await listBrandPolicies(client, TOKEN)).toEqual({ kind: "ok", brands: body.brands });
    expect(calls).toEqual([{ method: "GET", path: "/api/v1/ops/brand-policies", options: BEARER }]);
  });

  it.each([
    [{ status: 401, body: errorBody("unauthorized") }, "unauthorized"],
    [{ status: 403, body: errorBody("forbidden") }, "forbidden"],
    [{ status: 200, body: { brands: [{ ...BRAND_POLICY, tone: "rude" }] } }, "unavailable"],
    [new ApiError("network", "down"), "unavailable"],
  ])("maps %j to %s", async (answer, kind) => {
    const { client } = fakeClient(answer);

    expect(await listBrandPolicies(client, TOKEN)).toEqual({ kind });
  });

  it("asks nothing without a session", async () => {
    const { client, calls } = fakeClient({ status: 200, body: { brands: [] } });

    expect(await listBrandPolicies(client, undefined)).toEqual({ kind: "unauthorized" });
    expect(calls).toEqual([]);
  });
});

describe("saveBrandPolicy", () => {
  const change: BrandPolicyChange = {
    brand: "Test Brand",
    tone: "formal",
    allowed_actions: ["reattempt", "rto"],
    languages: ["en", "hi"],
    hand_off_after_unclear: 1,
  };

  it("puts the whole policy and returns the saved one", async () => {
    const { client, calls } = fakeClient({ status: 200, body: BRAND_POLICY });

    expect(await saveBrandPolicy(client, TOKEN, change)).toEqual({ kind: "ok", policy: BRAND_POLICY });
    expect(calls).toEqual([
      { method: "PUT", path: "/api/v1/ops/brand-policies", body: change, options: BEARER },
    ]);
  });

  it.each([
    [{ status: 401, body: errorBody("unauthorized") }, "unauthorized"],
    [{ status: 403, body: errorBody("forbidden") }, "forbidden"],
    [{ status: 404, body: errorBody("unknown_brand") }, "not_found"],
    [{ status: 422, body: errorBody("validation_error") }, "invalid"],
    [{ status: 200, body: { brand: "Test Brand" } }, "unavailable"],
    [{ status: 500, body: errorBody("x") }, "unavailable"],
    [new ApiError("timeout", "slow"), "unavailable"],
  ])("maps %j to %s", async (answer, kind) => {
    const { client } = fakeClient(answer);

    expect(await saveBrandPolicy(client, TOKEN, change)).toEqual({ kind });
  });

  it("sends nothing without a session", async () => {
    const { client, calls } = fakeClient({ status: 200, body: BRAND_POLICY });

    expect(await saveBrandPolicy(client, "not a token", change)).toEqual({ kind: "unauthorized" });
    expect(calls).toEqual([]);
  });
});

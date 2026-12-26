import { describe, expect, it } from "vitest";

import { activeFilterCount, conversationHref, deskListHref, parseDeskQuery } from "@/lib/ops/search";

const ID = "3f2b8c1e-6d4a-4f7b-9a1c-2e5d8f0b7a64";
const CURSOR = "MjAyNi0xMi0yNFQwNDozMDowMCswMDowMHwzZjJi";

describe("parseDeskQuery", () => {
  it("opens the waiting queue by default", () => {
    expect(parseDeskQuery({})).toEqual({
      view: "queue",
      awb: null,
      cursor: null,
      awbInvalid: false,
      filters: { brand: null, reason: null, language: null, status: null },
    });
  });

  it.each(["queue", "mine", "bot", "closed", "all"])("keeps the %s view", (view) => {
    expect(parseDeskQuery({ view }).view).toBe(view);
  });

  it.each([["everything"], [["mine", "bot"]], [""]])("falls back to the queue for view %j", (view) => {
    expect(parseDeskQuery({ view }).view).toBe("queue");
  });

  it("tidies a typed AWB the way the TMS writes it", () => {
    expect(parseDeskQuery({ awb: "  dlv 1234-5 " }).awb).toBe("DLV1234-5");
  });

  it("treats an empty search as no search", () => {
    expect(parseDeskQuery({ awb: "   " })).toMatchObject({ awb: null, awbInvalid: false });
  });

  it.each(["DLV/123", "DLV%00", "x".repeat(65), "'; drop"])("refuses the AWB %j", (awb) => {
    expect(parseDeskQuery({ awb })).toMatchObject({ awb: null, awbInvalid: true });
  });

  it("keeps a page cursor", () => {
    expect(parseDeskQuery({ cursor: CURSOR }).cursor).toBe(CURSOR);
  });

  it.each(["not a cursor", "a".repeat(129), "abc=", ["a", "b"]])("drops the cursor %j", (cursor) => {
    expect(parseDeskQuery({ cursor }).cursor).toBeNull();
  });
});

describe("hrefs", () => {
  const home = { view: "queue", awb: null, cursor: null } as const;

  it("leaves the defaults out", () => {
    expect(deskListHref(home)).toBe("/desk");
  });

  it("carries the view, the search and the page", () => {
    expect(deskListHref({ view: "mine", awb: "DLV1", cursor: CURSOR })).toBe(
      `/desk?view=mine&awb=DLV1&cursor=${CURSOR}`,
    );
  });

  it("opens a conversation without losing the list beside it", () => {
    expect(conversationHref(ID, { view: "closed", awb: null, cursor: CURSOR })).toBe(
      `/desk/${ID}?view=closed&cursor=${CURSOR}`,
    );
    expect(conversationHref(ID, home)).toBe(`/desk/${ID}`);
  });
});

describe("filters (Phase 17)", () => {
  it("keeps a brand, a failure reason, a language and a status", () => {
    expect(
      parseDeskQuery({ brand: " Alpha Mart ", reason: "ADDRESS_ISSUE", language: "ta", status: "handed_off" })
        .filters,
    ).toEqual({ brand: "Alpha Mart", reason: "ADDRESS_ISSUE", language: "ta", status: "handed_off" });
  });

  it.each([
    [{ reason: "ALIENS" }],
    [{ language: "fr" }],
    [{ status: "lost" }],
    [{ brand: "   " }],
    [{ brand: "b".repeat(101) }],
    [{ brand: ["A", "B"] }],
  ])("drops %j", (params) => {
    expect(parseDeskQuery(params).filters).toEqual({ brand: null, reason: null, language: null, status: null });
  });

  it("carries the filters in the links", () => {
    const filters = { brand: "Alpha Mart", reason: "COD_NOT_READY", language: "hi", status: "closed" } as const;

    expect(deskListHref({ view: "all", awb: null, cursor: null, filters })).toBe(
      "/desk?view=all&brand=Alpha+Mart&reason=COD_NOT_READY&language=hi&status=closed",
    );
    expect(conversationHref(ID, { view: "queue", awb: null, cursor: null, filters })).toBe(
      `/desk/${ID}?brand=Alpha+Mart&reason=COD_NOT_READY&language=hi&status=closed`,
    );
  });

  it("counts the filters set", () => {
    expect(activeFilterCount({ brand: "A", reason: null, language: "ta", status: null })).toBe(2);
  });
});

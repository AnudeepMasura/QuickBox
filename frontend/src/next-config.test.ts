import { describe, expect, it } from "vitest";

import nextConfig from "../next.config";
import { contentSecurityPolicy } from "./lib/security/csp";

async function headersFor(source: string): Promise<Record<string, string>> {
  if (!nextConfig.headers) throw new Error("next.config.ts sets no headers");
  const rules = await nextConfig.headers();
  const rule = rules.find((r) => r.source === source);
  return Object.fromEntries((rule?.headers ?? []).map((h) => [h.key.toLowerCase(), h.value]));
}

describe("next.config headers", () => {
  it("never lets a page be framed or sniffed", async () => {
    const every = await headersFor("/:path*");

    expect(every["x-frame-options"]).toBe("DENY");
    expect(every["x-content-type-options"]).toBe("nosniff");
    expect(every["referrer-policy"]).toBe("strict-origin-when-cross-origin");
  });

  it("tells browsers to come back over HTTPS only", async () => {
    // Harmless over plain http in development: browsers ignore it there.
    const every = await headersFor("/:path*");

    expect(every["strict-transport-security"]).toBe("max-age=31536000");
  });

  it("keeps the chat page out of search engines and Referer headers", async () => {
    const chat = await headersFor("/chat");

    expect(chat["referrer-policy"]).toBe("no-referrer");
    expect(chat["x-robots-tag"]).toBe("noindex, nofollow");
  });

  it("lists the chat rule after the general one, so its Referrer-Policy wins", async () => {
    if (!nextConfig.headers) throw new Error("next.config.ts sets no headers");
    const sources = (await nextConfig.headers()).map((r) => r.source);

    expect(sources.indexOf("/:path*")).toBeLessThan(sources.indexOf("/chat"));
  });
});

describe("next.config Content-Security-Policy", () => {
  it("sends the production policy on every page", async () => {
    const every = await headersFor("/:path*");

    expect(every["content-security-policy"]).toBe(contentSecurityPolicy({ development: false }));
  });
});

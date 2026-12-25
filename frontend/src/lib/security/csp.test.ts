import { describe, expect, it } from "vitest";

import { contentSecurityPolicy } from "./csp";

function directives(policy: string): Map<string, string[]> {
  return new Map(
    policy
      .split(";")
      .map((part) => part.trim().split(/\s+/))
      .filter((words) => words[0] !== "")
      .map(([name, ...sources]) => [name, sources]),
  );
}

describe("contentSecurityPolicy", () => {
  it("allows only this origin by default and forbids plugins, framing and base rewrites", () => {
    const policy = directives(contentSecurityPolicy({ development: false }));

    expect(policy.get("default-src")).toEqual(["'self'"]);
    expect(policy.get("object-src")).toEqual(["'none'"]);
    expect(policy.get("frame-ancestors")).toEqual(["'none'"]);
    expect(policy.get("base-uri")).toEqual(["'self'"]);
    expect(policy.get("form-action")).toEqual(["'self'"]);
  });

  it("never lets a production page eval code", () => {
    const scripts = directives(contentSecurityPolicy({ development: false })).get("script-src");

    expect(scripts).toContain("'self'");
    expect(scripts).not.toContain("'unsafe-eval'");
  });

  it("lets the development server eval, which React's dev tooling needs", () => {
    const scripts = directives(contentSecurityPolicy({ development: true })).get("script-src");

    expect(scripts).toContain("'unsafe-eval'");
  });

  it("names no other host and no whole scheme", () => {
    const sources = [...directives(contentSecurityPolicy({ development: false })).values()].flat();

    for (const source of sources) {
      expect(source, source).toMatch(/^'[a-z-]+'$|^(data|blob):$/);
    }
  });

  it("fits on one header line", () => {
    expect(contentSecurityPolicy({ development: false })).not.toMatch(/[\r\n]/);
  });
});

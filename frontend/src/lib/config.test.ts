import { describe, expect, it } from "vitest";

import { ConfigError, readServerConfig } from "@/lib/config";

describe("readServerConfig", () => {
  it("reads the backend URL and app environment", () => {
    const config = readServerConfig({ BACKEND_URL: "http://localhost:8000", APP_ENV: "test" });

    expect(config).toEqual({ backendUrl: "http://localhost:8000", appEnv: "test" });
  });

  it("strips trailing slashes from the backend URL", () => {
    const config = readServerConfig({ BACKEND_URL: "http://backend:8000//" });

    expect(config.backendUrl).toBe("http://backend:8000");
  });

  it("defaults APP_ENV to development outside a production server", () => {
    const config = readServerConfig({ BACKEND_URL: "http://localhost:8000", NODE_ENV: "development" });

    expect(config.appEnv).toBe("development");
  });

  it("refuses a production server without APP_ENV", () => {
    // Defaulting to development there would send the session cookie without Secure.
    expect(() =>
      readServerConfig({ BACKEND_URL: "http://localhost:8000", NODE_ENV: "production" }),
    ).toThrow(ConfigError);
  });

  it("rejects a missing BACKEND_URL", () => {
    expect(() => readServerConfig({})).toThrow(ConfigError);
  });

  it.each(["not a url", "ftp://files.example", "javascript:alert(1)"])(
    "rejects a non-http BACKEND_URL: %s",
    (value) => {
      expect(() => readServerConfig({ BACKEND_URL: value })).toThrow(ConfigError);
    },
  );

  it("rejects an unknown APP_ENV", () => {
    expect(() =>
      readServerConfig({ BACKEND_URL: "http://localhost:8000", APP_ENV: "prod" }),
    ).toThrow(ConfigError);
  });
});

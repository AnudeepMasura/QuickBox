/**
 * Server-side runtime configuration.
 *
 * Read at request time (after `connection()`), never baked in at build time,
 * so one build runs everywhere: Docker passes BACKEND_URL=http://backend:8000,
 * native development reads frontend/.env.local.
 *
 * These variables have no NEXT_PUBLIC_ prefix, so Next.js never ships them to
 * the browser; calling this from client code would just see `undefined`.
 */

export const APP_ENVS = ["development", "test", "staging", "production"] as const;
export type AppEnv = (typeof APP_ENVS)[number];

export interface ServerConfig {
  backendUrl: string;
  appEnv: AppEnv;
}

export class ConfigError extends Error {
  override name = "ConfigError";
}

type Env = Record<string, string | undefined>;

export function readServerConfig(env: Env = process.env): ServerConfig {
  return {
    backendUrl: parseBackendUrl(env.BACKEND_URL),
    appEnv: parseAppEnv(env.APP_ENV, env.NODE_ENV),
  };
}

function parseBackendUrl(raw: string | undefined): string {
  if (!raw) {
    throw new ConfigError("BACKEND_URL is not set");
  }
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    throw new ConfigError("BACKEND_URL is not a valid URL");
  }
  // Blocks javascript:, file:, ftp: etc. from ever becoming a fetch target.
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new ConfigError("BACKEND_URL must use http or https");
  }
  return raw.replace(/\/+$/, "");
}

function parseAppEnv(raw: string | undefined, nodeEnv: string | undefined): AppEnv {
  if (!raw) {
    // A production server (next start, the Docker image) must say where it runs:
    // defaulting to development there would send the session cookie without Secure.
    if (nodeEnv === "production") {
      throw new ConfigError("APP_ENV must be set on a production server");
    }
    return "development";
  }
  const match = APP_ENVS.find((appEnv) => appEnv === raw);
  if (!match) {
    throw new ConfigError(`APP_ENV must be one of: ${APP_ENVS.join(", ")}`);
  }
  return match;
}

import { defineConfig } from "@playwright/test";

// Browser tests against a real backend and the production build of this app (`npm run
// build` first), on ports of their own so a dev server can keep running. The backend
// reads ../.env like any local run; global-setup.ts seeds synthetic demo data.
const FRONTEND_PORT = Number(process.env.E2E_FRONTEND_PORT ?? 3100);
const BACKEND_PORT = Number(process.env.E2E_BACKEND_PORT ?? 8001);
const BACKEND_URL = `http://127.0.0.1:${BACKEND_PORT}`;
// Starting uvicorn and the Next.js server takes seconds; the first render a bit more.
const SERVER_START_MS = 120_000;
// The standalone server, as the Docker image runs it (`next start` does not support
// `output: "standalone"`), with the static files copied next to it like frontend/Dockerfile does.
const STANDALONE_SERVER =
  `node -e "const fs = require('fs'); fs.rmSync('.next/standalone/.next/static', { recursive: true, force: true }); ` +
  `fs.cpSync('.next/static', '.next/standalone/.next/static', { recursive: true })" ` +
  "&& node .next/standalone/server.js";

export default defineConfig({
  testDir: "./e2e",
  // One shared set of demo data that the tests change (a take-over, a reply).
  workers: 1,
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  reporter: "list",
  globalSetup: "./e2e/global-setup.ts",
  globalTeardown: "./e2e/global-teardown.ts",
  use: {
    baseURL: `http://localhost:${FRONTEND_PORT}`,
    // The installed Google Chrome: no browser download. E2E_BROWSER_CHANNEL overrides it.
    channel: process.env.E2E_BROWSER_CHANNEL ?? "chrome",
    // The chat picks its notices' language from the browser: English whatever the machine's.
    locale: "en-IN",
    // A trace would hold the desk's session cookie; a screenshot of synthetic data is fine.
    trace: "off",
    screenshot: "only-on-failure",
  },
  webServer: [
    {
      command: `uv run uvicorn app.main:create_app --factory --port ${BACKEND_PORT} --no-access-log`,
      cwd: "../backend",
      url: `${BACKEND_URL}/health`,
      reuseExistingServer: !process.env.CI,
      timeout: SERVER_START_MS,
    },
    {
      command: STANDALONE_SERVER,
      url: `http://localhost:${FRONTEND_PORT}/login`,
      reuseExistingServer: !process.env.CI,
      timeout: SERVER_START_MS,
      env: { BACKEND_URL, APP_ENV: "test", PORT: String(FRONTEND_PORT), HOSTNAME: "localhost" },
    },
  ],
});

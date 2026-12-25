import { randomBytes } from "node:crypto";

import { backendCli, DESK_USER, HEAD_USER } from "./backend";

// Enough random bytes for a password well past the 12-character minimum.
const PASSWORD_BYTES = 18;

/** Makes the account, or switches an earlier run's back on with a new password. */
function account(username: string, role: "desk" | "ops_head"): string {
  const password = randomBytes(PASSWORD_BYTES).toString("base64url");
  try {
    backendCli(
      ["app.cli.create_ops_user", "--username", username, "--role", role, "--password-stdin"],
      `${password}\n`,
    );
  } catch {
    backendCli(["app.cli.manage_ops_user", "activate", "--username", username]);
    backendCli(
      ["app.cli.manage_ops_user", "reset-password", "--username", username, "--password-stdin"],
      `${password}\n`,
    );
  }
  return password;
}

export default function globalSetup(): void {
  backendCli(["app.cli.demo_data", "remove"]);
  const awbs = backendCli(["app.cli.demo_data", "create"]).trim().split(/\r?\n/);
  // "http://…/chat#<token>  (in_progress)": the token is the fragment.
  const link = backendCli(["app.cli.chat_link", "--awb", awbs[0]]);
  const token = link.split("#")[1]?.split(/\s/)[0];
  if (!token) throw new Error("chat_link printed no link for the first demo case");
  // Read by the tests (workers start after this, with this environment).
  process.env.E2E_DEMO_AWBS = awbs.join(",");
  process.env.E2E_CHAT_TOKEN = token;
  process.env.E2E_DESK_PASSWORD = account(DESK_USER, "desk");
  process.env.E2E_HEAD_PASSWORD = account(HEAD_USER, "ops_head");
}

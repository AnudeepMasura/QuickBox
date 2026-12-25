import { backendCli, DESK_USER, HEAD_USER } from "./backend";

export default function globalTeardown(): void {
  backendCli(["app.cli.demo_data", "remove"]);
  // Switched off, not deleted: the next run switches them on with a new password.
  for (const username of [DESK_USER, HEAD_USER]) {
    backendCli(["app.cli.manage_ops_user", "deactivate", "--username", username]);
  }
}

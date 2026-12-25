import { execFileSync } from "node:child_process";
import path from "node:path";

// The backend's operator commands seed and clean the database the backend under test
// uses. Passwords go in on stdin, never as arguments (they would show in process lists).
const BACKEND_DIR = path.resolve(__dirname, "..", "..", "backend");

export const DESK_USER = "e2e.desk";
export const HEAD_USER = "e2e.head";

export function backendCli(args: string[], input?: string): string {
  return execFileSync("uv", ["run", "python", "-m", ...args], {
    cwd: BACKEND_DIR,
    input,
    encoding: "utf8",
    stdio: ["pipe", "pipe", "pipe"],
  });
}

import { expect, test } from "@playwright/test";

import { DESK_USER, HEAD_USER } from "./backend";
import { env, expectSecurityHeaders, signIn, watchForErrors } from "./helpers";

test("public pages carry the security headers and break nothing under them", async ({ page }) => {
  const problems = watchForErrors(page);
  expectSecurityHeaders(await page.goto("/login"));
  // Typing proves the client code ran under the policy.
  await page.getByLabel("Username").fill("someone");
  expectSecurityHeaders(await page.goto(`/chat#${env("E2E_CHAT_TOKEN")}`));
  await expect(page.getByRole("log")).toBeVisible();
  expect(problems).toEqual([]);
});

test("desk pages carry the security headers and break nothing under them", async ({ page }) => {
  const problems = watchForErrors(page);
  await signIn(page, DESK_USER, env("E2E_DESK_PASSWORD"));
  for (const path of ["/desk", "/desk?view=all", "/metrics", "/"]) {
    expectSecurityHeaders(await page.goto(path));
  }
  expect(problems).toEqual([]);
});

test("the ops head's numbers carry the security headers and break nothing under them", async ({ page }) => {
  const problems = watchForErrors(page);
  await signIn(page, HEAD_USER, env("E2E_HEAD_PASSWORD"));
  expectSecurityHeaders(await page.goto("/metrics"));
  await expect(page.getByRole("heading", { name: "Numbers" })).toBeVisible();
  expectSecurityHeaders(await page.goto("/brands"));
  await expect(page.getByRole("heading", { name: "Brand policies" })).toBeVisible();
  expect(problems).toEqual([]);
});

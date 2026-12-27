import { expect, test } from "@playwright/test";

import { DESK_USER, HEAD_USER } from "./backend";
import { demoAwbs, env, signIn, watchForErrors } from "./helpers";

test("a wrong password is refused with a message, the right one opens the desk", async ({ page }) => {
  const problems = watchForErrors(page);
  await page.goto("/login");
  await page.getByLabel("Username").fill(DESK_USER);
  await page.getByLabel("Password").fill("not-the-password-at-all");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("Wrong username or password.")).toBeVisible();
  await expect(page).toHaveURL(/\/login$/);
  // React resets the form after the action: the refused password is gone, the
  // username comes back. Typing before that reset would be wiped by it.
  await expect(page.getByLabel("Password")).toHaveValue("");
  await expect(page.getByLabel("Username")).toHaveValue(DESK_USER);

  await page.getByLabel("Password").fill(env("E2E_DESK_PASSWORD"));
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/desk$/);
  await expect(page.getByRole("button", { name: "Sign out" })).toBeVisible();
  expect(problems).toEqual([]);
});

test("someone not signed in is sent to the sign-in page", async ({ page }) => {
  for (const path of ["/", "/desk", "/metrics", "/brands"]) {
    await page.goto(path);
    await expect(page, `${path} without a session`).toHaveURL(/\/login$/);
  }
});

test("the desk finds a case by AWB, takes it over and replies", async ({ page }) => {
  const problems = watchForErrors(page);
  // The second demo case: the chat test talks to the first, which must stay with the bot.
  const awb = demoAwbs()[1];
  await signIn(page, DESK_USER, env("E2E_DESK_PASSWORD"));

  await page.goto(`/desk?view=all&awb=${awb}`);
  await page.getByRole("link", { name: new RegExp(awb) }).click();
  await expect(page).toHaveURL(/\/desk\/[0-9a-f-]{36}/);
  // The timeline as the real backend serves it: the desk refuses a shape it does not know.
  await page.getByText("Case history").click();
  await expect(page.getByText("NDR received from the TMS")).toBeVisible();

  await page.getByRole("button", { name: "Take over", exact: true }).click();
  const reply = page.getByLabel("Reply to the customer");
  await expect(reply).toBeVisible();
  const send = page.getByRole("button", { name: "Send" });
  // Disabled until there is text: an enabled button proves the page hydrated.
  await expect(send).toBeDisabled();
  const text = "Hello, this is the delivery desk. When would suit you?";
  await reply.fill(text);
  await expect(send).toBeEnabled();
  await send.click();
  await expect(page.getByText(text)).toBeVisible();
  expect(problems).toEqual([]);
});

test("the ops head sees the numbers, a desk user does not", async ({ page }) => {
  const problems = watchForErrors(page);
  await signIn(page, HEAD_USER, env("E2E_HEAD_PASSWORD"));
  await page.goto("/metrics");
  await expect(page.getByRole("heading", { name: "Numbers" })).toBeVisible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login$/);

  await signIn(page, DESK_USER, env("E2E_DESK_PASSWORD"));
  await page.goto("/metrics");
  await expect(page.getByText("Only the ops head sees these numbers.")).toBeVisible();
  expect(problems).toEqual([]);
});

test("the ops head changes a brand's tone, a desk user cannot", async ({ page }) => {
  const problems = watchForErrors(page);
  await signIn(page, HEAD_USER, env("E2E_HEAD_PASSWORD"));
  await page.getByRole("link", { name: "Brand policies" }).click();
  await expect(page.getByRole("heading", { name: "Brand policies" })).toBeVisible();
  // The synthetic demo brand: removing the demo data resets its policy.
  const demo = page.getByRole("region", { name: "Demo Brand" });
  await expect(demo.getByText("Nothing saved: the bot does everything it can")).toBeVisible();

  await demo.getByRole("radio", { name: /^Formal/ }).check();
  await demo.getByRole("button", { name: "Save Demo Brand" }).click();
  await expect(demo.getByText("Saved. The bot follows it from the next message.")).toBeVisible();
  await expect(demo.getByText(/^Saved \d+ \w+, \d\d:\d\d India time$/)).toBeVisible();
  await expect(demo.getByRole("radio", { name: /^Formal/ })).toBeChecked();
  await page.getByRole("button", { name: "Sign out" }).click();

  await signIn(page, DESK_USER, env("E2E_DESK_PASSWORD"));
  await expect(page.getByRole("link", { name: "Brand policies" })).toHaveCount(0);
  await page.goto("/brands");
  await expect(page.getByText("Only the ops head sets brand policies.")).toBeVisible();
  expect(problems).toEqual([]);
});

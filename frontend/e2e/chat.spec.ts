import { expect, test } from "@playwright/test";

import { env, watchForErrors } from "./helpers";

// The pay-online read-back (CONFIRM_PREPAID in backend/app/workflows/replies.py): the
// rules settle this wording on a COD case without an LLM, and it holds on any day.
const PAY_ONLINE = "can i pay with my debit card";
const READ_BACK = "To confirm: you would like to pay online instead of cash on delivery";
// The API answers in a background task; the chat picks the answer up on its next poll.
const ANSWER_MS = 20_000;

test("a customer opens the chat link and the bot reads back a switch to paying online", async ({ page }) => {
  const problems = watchForErrors(page);
  await page.goto(`/chat#${env("E2E_CHAT_TOKEN")}`);
  await expect(page.getByRole("heading", { name: "Dellivery" })).toBeVisible();
  // The customer sees the courier's name only, never the internal tool's.
  await expect(page.getByText(/RescueFlow/i)).toHaveCount(0);

  const thread = page.getByRole("log");
  await page.getByPlaceholder("Type a message").fill(PAY_ONLINE);
  await page.getByRole("button", { name: "Send" }).click();
  await expect(thread.getByText(PAY_ONLINE)).toBeVisible();
  await expect(thread.getByText(READ_BACK)).toBeVisible({ timeout: ANSWER_MS });
  expect(problems).toEqual([]);
});

test("a chat link with a broken token says so and shows no conversation", async ({ page }) => {
  await page.goto("/chat#not-a-real-token");
  await expect(page.getByRole("heading", { name: "This chat link doesn't work" })).toBeVisible();
  await expect(page.getByRole("log")).toHaveCount(0);
});

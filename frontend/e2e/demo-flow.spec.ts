import { expect, test } from "@playwright/test";
import { accountFixture, cardId, demoUser, fulfillSse, signIn } from "./fixtures";

const threadId = `${demoUser.id}:9d63cb1d-225f-4f9b-9757-cf00937926c1`;

test("streams a policy answer with citation metadata and keeps the JWT out of page JavaScript", async ({ page }) => {
  await signIn(page);
  expect(await page.evaluate(() => document.cookie)).not.toContain("mock-jwt");
  expect(await page.evaluate(() => JSON.stringify(localStorage))).not.toContain("mock-jwt");

  await page.route("**/api/chat/stream", (route) => fulfillSse(route, [
    ["token", { text: "You can block your **card** at any time.\n\n" }],
    ["sources", { items: [{
      document_title: "Card blocking and lost cards",
      section_title: "Blocking a card",
      chunk_id: "card-blocking-01",
    }] }],
    ["done", { thread_id: threadId }],
  ]));

  await page.getByRole("button", { name: "What is the card blocking policy?" }).click();
  await expect(page.getByText("You can block your card at any time.")).toBeVisible();
  const citation = page.getByRole("button", { name: "Citation: Card blocking and lost cards, Blocking a card" });
  await expect(citation).toBeVisible();
  await citation.click();
  await expect(page.getByText("card-blocking-01")).toBeHidden();
  await page.getByText("Citation reference", { exact: true }).click();
  await expect(page.getByText("card-blocking-01")).toBeVisible();
  await expect(page.getByText("Reversed")).toBeVisible();
  // Reversals have no net effect on the current balance.
  await expect(page.getByText("₹1,299.00", { exact: true })).toBeVisible();
});

test("requires a click before resume approval and refreshes card status from /me", async ({ page }) => {
  let cardStatus = "active";
  let resumeCount = 0;
  const decisions: boolean[] = [];
  await signIn(page, () => accountFixture({ status: cardStatus }));
  await page.route("**/api/chat/stream", (route) => fulfillSse(route, [
    ["confirmation_required", {
      confirmation_id: "b732fbb8-ca4b-4916-a154-0d406376cda9",
      action: "block_card",
      confirmation: "Block your Visa card ending 1234?",
      args: { card_id: cardId },
    }],
    ["done", { thread_id: threadId }],
  ]));
  await page.route("**/api/chat/resume", async (route) => {
    resumeCount += 1;
    const submitted = route.request().postDataJSON();
    expect(submitted.confirmation_id).toBe("b732fbb8-ca4b-4916-a154-0d406376cda9");
    const decision = submitted.approved as boolean;
    decisions.push(decision);
    await page.waitForTimeout(250);
    if (decision) cardStatus = "blocked";
    await fulfillSse(route, [
      ["token", { text: decision ? "Your card is now blocked." : "The request was cancelled." }],
      ["done", { thread_id: threadId, confirmation_status: decision ? "applied" : "declined" }],
    ]);
  });

  await page.getByRole("button", { name: "Block my card" }).click();
  await expect(page.getByText("Block your Visa card ending 1234?")).toBeVisible();
  await expect.poll(() => resumeCount).toBe(0);
  await page.getByRole("button", { name: "New chat" }).click();
  await expect(page.getByRole("heading", { name: "Leave this request unconfirmed?" })).toBeVisible();
  await page.getByRole("button", { name: "Stay in chat" }).click();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(page.getByText("Request cancelled.")).toBeVisible();
  expect(decisions).toEqual([false]);
  await expect(page.getByText("Active").last()).toBeVisible();

  await page.getByRole("textbox", { name: "Message support" }).fill("Block my card");
  await page.getByRole("textbox", { name: "Message support" }).press("Enter");
  await expect(page.getByText("Block your Visa card ending 1234?").last()).toBeVisible();
  await page.getByRole("button", { name: "Block card" }).click();
  await expect(page.getByText("Sending your decision…")).toBeVisible();
  await expect(page.getByText("Active").last()).toBeVisible();
  await expect(page.getByText("Blocked").last()).toBeVisible();
  expect(decisions).toEqual([false, true]);
  expect(resumeCount).toBe(2);
});

test("works at 375 px with keyboard input and both themes", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await signIn(page);
  await expect(page.getByRole("button", { name: "Account" })).toBeVisible();
  await page.getByRole("button", { name: "Account" }).click();
  await expect(page.getByRole("heading", { name: "Account details" })).toBeVisible();
  await page.keyboard.press("Escape");

  const theme = page.getByRole("button", { name: "Choose theme" });
  await theme.click();
  await page.getByRole("menuitem", { name: "Dark" }).click();
  await expect(page.locator("html")).toHaveClass(/dark/);
  await theme.click();
  await page.getByRole("menuitem", { name: "Light" }).click();
  await expect(page.locator("html")).not.toHaveClass(/dark/);

  await page.route("**/api/chat/stream", (route) => fulfillSse(route, [
    ["token", { text: "Keyboard reply." }],
    ["done", { thread_id: threadId }],
  ]));
  const composer = page.getByRole("textbox", { name: "Message support" });
  await composer.fill("Show my recent transactions");
  await composer.press("Shift+Enter");
  await expect(composer).toHaveValue("Show my recent transactions\n");
  await expect(page.getByText("Keyboard reply.")).not.toBeVisible();
  await composer.press("Enter");
  await expect(page.getByText("Keyboard reply.")).toBeVisible();
  const dimensions = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
  expect(dimensions.scrollWidth).toBeLessThanOrEqual(dimensions.innerWidth);
});

test("keeps long replies in the chat pane and expands tables without a vertical scrollbar", async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 780 });
  await signIn(page);
  const transactionId = "1f1955ed-1f5e-4d35-9baf-df52a71b33ac";
  const rows = Array.from({ length: 10 }, (_, i) =>
    `| **${transactionId}** | Store ${i} | ₹1,299.00 | Success | 20 Dec 2026 |`
  );
  const text = [
    "| Transaction ID | Merchant | Amount | Status | Date |",
    "| --- | --- | --- | --- | --- |",
    ...rows,
  ].join("\n");
  await page.route("**/api/chat/stream", (route) => fulfillSse(route, [
    ["token", { text }], ["done", { thread_id: threadId }],
  ]));
  const composer = page.getByRole("textbox", { name: "Message support" });
  for (let i = 0; i < 3; i++) {
    await composer.fill("Show my transactions");
    await composer.press("Enter");
    await expect(page.getByRole("table")).toHaveCount(i + 1);
  }

  const pane = page.getByRole("region", { name: "Support chat" });
  const log = page.getByRole("log");
  const table = log.getByRole("region", { name: "Table in reply" }).last();
  await expect(table.getByText("Completed", { exact: true })).toHaveCount(10);
  await expect(table.getByRole("button", { name: `Copy Transaction ID ${transactionId}` })).toHaveCount(10);
  await expect(table.getByText("Store 9")).toBeInViewport();
  expect(await table.evaluate((el) => el.scrollHeight - el.clientHeight)).toBeLessThanOrEqual(1);
  expect(await log.evaluate((el) => el.clientWidth)).toBeGreaterThan(1000);
  expect(await log.boundingBox().then((rect) => rect?.width)).toBe(await pane.boundingBox().then((rect) => rect?.width));

  await log.evaluate((el) => { el.scrollTop = 0; });
  const jump = page.getByRole("button", { name: "Jump to latest" });
  await expect(jump).toBeVisible();
  await expect(composer).toBeInViewport();
  await jump.click();
  await expect(jump).toBeHidden();
  await expect(table.getByText("Store 9")).toBeInViewport();

  await page.setViewportSize({ width: 375, height: 740 });
  await expect(composer).toBeInViewport();
  await expect.poll(() => table.evaluate((el) => el.scrollWidth > el.clientWidth)).toBe(true);
  expect(await table.evaluate((el) => el.scrollHeight - el.clientHeight)).toBeLessThanOrEqual(1);
  expect(await log.evaluate((el) => el.scrollWidth - el.clientWidth)).toBe(0);
});

test("reveals the transaction reference on demand and offers help for a failed debit", async ({ page }) => {
  const account = accountFixture();
  account.recent_transactions[0].status = "failed";
  await signIn(page, account);
  await expect(page.getByRole("button", { name: /Why was I debited/ })).toBeVisible();
  await expect(page.getByText("−₹1,299.00", { exact: true })).toBeVisible();
  await expect(page.getByText("TXN-DEMO-01")).toBeHidden();
  await page.getByText("Metro Foods", { exact: true }).click();
  await expect(page.getByText("TXN-DEMO-01")).toBeVisible();
});

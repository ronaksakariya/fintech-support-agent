import { expect, test, type Page } from "@playwright/test";

// Run against a seeded test API with policies ingested and Groq enabled.
test.skip(process.env.DEMOPAY_LIVE !== "1", "Opt in to live Groq requests");
test.setTimeout(480_000);

async function openChat(page: Page, customer: string) {
  await page.goto("/");
  await page.getByRole("button", { name: new RegExp("Demo Customer " + customer) }).click();
  const input = page.getByRole("textbox", { name: "Message support" });
  const log = page.getByRole("log", { name: "Conversation messages" });

  async function submit(action: () => Promise<void>, endpoint: "stream" | "resume") {
    const [response] = await Promise.all([
      page.waitForResponse(response => new URL(response.url()).pathname === "/api/chat/" + endpoint &&
        response.request().method() === "POST", { timeout: 120_000 }),
      action(),
    ]);
    expect(response.ok(), `Chat API returned ${response.status()}`).toBeTruthy();
    expect(await response.finished()).toBeNull();
    await expect(log.getByRole("alert")).toHaveCount(0);
  }

  return {
    log,
    reply: log.getByRole("article").filter({
      has: page.getByText("Meridian AI", { exact: true }),
    }).last(),
    async send(text: string) {
      await input.fill(text);
      await submit(() => input.press("Enter"), "stream");
    },
    async approve() {
      await submit(() => page.getByRole("button", { name: "Raise complaint", exact: true }).click(), "resume");
    },
  };
}

test("investigate a duplicate and confirm one complaint", async ({ page }) => {
  const { send, approve, reply } = await openChat(page, "03");
  await send("Check my last 30 days for duplicate payments and explain the dispute policy with sources.");
  const rows = reply.getByRole("row").filter({ hasText: "Northwind Market" });
  await expect(rows).toHaveCount(2);
  await expect(rows.nth(0)).toContainText("₹2,750.00");
  await expect(rows.nth(1)).toContainText("₹2,750.00");
  const code = (await rows.nth(1).innerText()).match(/TX-[A-F0-9]{24}/)![0];
  await expect(reply.getByRole("button", { name: /Citation: .*Suspected duplicate payments/i })).toBeVisible();
  await expect(reply).toContainText(/if the merchant confirms.*reversed within 3 business days/i);
  await expect(reply).toContainText(/if the merchant does not confirm.*raise a complaint/i);
  await expect(reply).toContainText("identify both transaction entries");

  await send("Show me the second one.");
  await expect(reply).toContainText(code);
  await send("Raise a complaint about that payment.");
  await expect(page.getByRole("region", { name: "Action confirmation" })).toContainText(code);
  await approve();
  await expect(reply).toContainText(/Complaint raised.*Reference/i);
  const reference = (await reply.innerText()).match(/Reference ([a-f\d-]{36})/i)![1];

  await send("Raise a complaint about that payment again.");
  await expect(reply).toContainText(/open complaint already exists/i);
  await expect(reply).toContainText(reference);
});

test("explain unusual spending using the customer's category baseline", async ({ page }) => {
  const { send, reply } = await openChat(page, "10");
  await send("Check my last 30 days for both duplicate payments and unusual spending.");
  await expect(reply).toContainText(/Suspected duplicate pairs:\s*0/i);
  await expect(reply).toContainText(/Unusual purchases:\s*1/i);
  await expect(reply.getByRole("row").filter({ hasText: "Summit Electronics" })).toContainText("₹82,000.00");
  await expect(reply).toContainText(/earlier purchases in this category ranged from ₹.* to ₹/);
});

test("explain when there are no purchases to investigate", async ({ page }) => {
  const { send, reply } = await openChat(page, "08");
  await send("Check my last 30 days for duplicate payments and unusual spending.");
  await expect(reply).toContainText("There are no eligible purchases to assess");
  await expect(reply).toContainText(/Unusual purchases:\s*0/i);
  await expect(reply).not.toContainText("These exceed");
  await expect(reply.getByRole("row")).toHaveCount(0);
});

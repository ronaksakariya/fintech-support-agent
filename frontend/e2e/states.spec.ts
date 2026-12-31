import { expect, test, type Page } from "@playwright/test";
import { accountFixture, demoUser, fulfillSse, installPickerMocks, signIn } from "./fixtures";

const threadId = `${demoUser.id}:9d63cb1d-225f-4f9b-9757-cf00937926c1`;

test("keeps the picker and chat on the same palette across both themes", async ({ page }) => {
  const failed = { id: "6f8caaef-41d3-5c1a-b0b5-d4cf436e2315", name: "Demo Customer 01", scenario: "Failed payment", profile: "Salaried employee" };
  const duplicate = { id: "636ba382-4abb-59a6-a78e-67bdcfef0242", name: "Demo Customer 03", scenario: "Duplicate charge", profile: "Frequent shopper" };
  await installPickerMocks(page);
  await page.route("**/api/demo-users", (route) => route.fulfill({ json: [duplicate, failed] }));
  await page.route("**/api/me", (route) => route.fulfill({ json: { ...accountFixture(), ...failed } }));
  await page.goto("/");

  await expect(page).toHaveTitle("Meridian — Fintech AI Support Agent");
  const faviconColors = await page.locator('link[rel="icon"]').evaluate(async (element: HTMLLinkElement) => {
    const response = await fetch(element.href);
    if (!response.ok || !response.headers.get("content-type")?.includes("image/png")) return null;
    const icon = await createImageBitmap(await response.blob());
    const canvas = document.createElement("canvas");
    canvas.width = icon.width;
    canvas.height = icon.height;
    const context = canvas.getContext("2d")!;
    context.drawImage(icon, 0, 0);
    const { data } = context.getImageData(0, 0, icon.width, icon.height);
    let seafoam = 0;
    let coral = 0;
    for (let offset = 0; offset < data.length; offset += 4) {
      const [red, green, blue, alpha] = data.subarray(offset, offset + 4);
      if (alpha > 200 && green > 150 && green > red + 30) seafoam += 1;
      if (alpha > 200 && red > 170 && red > green + 38 && red > blue + 38) coral += 1;
    }
    return { width: icon.width, seafoam, coral };
  });
  expect(faviconColors?.width).toBe(64);
  expect(faviconColors?.seafoam).toBeGreaterThan(20);
  expect(faviconColors?.coral).toBeGreaterThan(10);
  const wordmark = page.locator("header").getByText("Meridian", { exact: true });
  const mark = page.locator('header img[src*="meridian-mark"]');
  const customer = page.getByRole("button", { name: /Failed payment Demo Customer 01/ });
  const options = page.getByRole("region", { name: "Featured scenarios" });
  const rowCount = () => options.evaluate((grid) =>
    new Set(Array.from(grid.querySelectorAll("button"), (button) => button.offsetTop)).size
  );
  const toggle = page.getByRole("button", { name: "Choose theme" });
  await toggle.click();
  await page.getByRole("menuitem", { name: "Dark" }).click();
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(16, 17, 20)");
  await expect(wordmark).toHaveCSS("color", "rgb(244, 244, 246)");
  await expect(mark).toBeVisible();
  await expect.poll(() => mark.evaluate((image: HTMLImageElement) => image.complete && image.naturalWidth > 0)).toBe(true);
  await expect(customer).toHaveCSS("background-color", "rgb(25, 26, 32)");
  await customer.hover();
  await expect(customer).toHaveCSS("background-color", "rgb(19, 59, 54)");
  await expect(customer).toHaveCSS("border-top-color", "rgb(101, 223, 202)");
  expect(await rowCount()).toBe(1);

  await page.setViewportSize({ width: 375, height: 780 });
  await expect.poll(rowCount).toBe(2);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  await customer.click();
  await page.waitForURL("**/chat");
  const send = page.getByRole("button", { name: "Send message" });
  await expect(send).toHaveCSS("background-color", "rgb(101, 223, 202)");
  await toggle.click();
  await page.getByRole("menuitem", { name: "Light" }).click();
  await expect(wordmark).toHaveCSS("color", "rgb(27, 27, 41)");
  await expect(mark).toBeVisible();
  await expect.poll(() => mark.evaluate((image: HTMLImageElement) => image.complete && image.naturalWidth > 0)).toBe(true);
  await expect(send).toHaveCSS("background-color", "rgb(15, 118, 110)");
  await page.getByRole("button", { name: "Switch customer" }).click();
  await expect(page.getByRole("dialog", { name: "Switch customer" })).toBeVisible();
  await customer.hover();
  await expect(customer).toHaveCSS("background-color", "rgb(213, 245, 236)");
});

test("keeps the chat when a customer switch fails or is dismissed, then starts a clean chat on success", async ({ page }) => {
  const next = { id: "636ba382-4abb-59a6-a78e-67bdcfef0242", name: "Demo Customer 06", scenario: "Multiple active cards", profile: "Working professional" };
  let chosenId = demoUser.id;
  let allowSwitch = false;
  let streamCalls = 0;
  await signIn(page);
  await page.route("**/api/demo-users", (route) => route.fulfill({ json: [demoUser, next] }));
  await page.route("**/api/session", async (route) => {
    expect(route.request().method()).toBe("POST");
    expect(route.request().postDataJSON()).toEqual({ user_id: next.id });
    if (allowSwitch) chosenId = next.id;
    await route.fulfill({ status: allowSwitch ? 200 : 503, json: { authenticated: allowSwitch } });
  });
  await page.route("**/api/me", (route) => route.fulfill({ json: {
    ...accountFixture(), ...(chosenId === next.id ? next : {}),
  } }));
  await page.route("**/api/chat/stream", async (route) => {
    streamCalls += 1;
    await fulfillSse(route, [["token", { text: "You have an active card." }], ["done", { thread_id: threadId }]]);
  });

  const composer = page.getByRole("textbox", { name: "Message support" });
  await composer.fill("Is my card active?");
  await composer.press("Enter");
  await expect(page.getByText("You have an active card.")).toBeVisible();
  const switchButton = page.getByRole("button", { name: "Switch customer" });
  await switchButton.click();
  const picker = page.getByRole("dialog", { name: "Switch customer" });
  const nextCustomer = picker.getByRole("button", { name: /Multiple active cards Demo Customer 06/ });
  await nextCustomer.click();
  await expect(picker.getByRole("alert")).toHaveText("Couldn’t open this scenario. Try again.");
  await expect(picker.getByRole("region", { name: "More scenarios" }).getByRole("button", { name: demoUser.name })).toBeVisible();
  expect(chosenId).toBe(demoUser.id);
  await picker.getByRole("button", { name: "Keep current chat" }).click();
  await expect(page.getByText("You have an active card.")).toBeVisible();

  allowSwitch = true;
  await switchButton.click();
  await nextCustomer.click();
  await expect(picker).toBeHidden();
  await expect(page.getByText("You have an active card.")).toHaveCount(0);
  await page.getByRole("button", { name: /Multiple active cards How do I block my card/ }).click();
  await expect(composer).toBeFocused();
  await expect(composer).toHaveValue("How do I block my card?");
  expect(streamCalls).toBe(1);
});
test("shows customer-load error, retries, and shows empty account data", async ({ page }) => {
  let userFetches = 0;
  await installPickerMocks(page);
  await page.unroute("**/api/demo-users");
  await page.route("**/api/demo-users", async (route) => {
    userFetches += 1;
    if (userFetches === 1) {
      await route.fulfill({ status: 502, json: { error: "down" } });
      return;
    }
    await route.fulfill({ json: [demoUser] });
  });
  await page.route("**/api/me", (route) => route.fulfill({ json: accountFixture({ cards: false, transactions: false }) }));
  await page.goto("/");
  await expect(page.getByText("Couldn’t load demo customers.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Try again" }).click();
  await page.getByRole("button", { name: /Aarav Mehta/ }).click();
  await page.waitForURL("**/chat");
  await expect(page.getByText("No cards on this account.")).toBeVisible();
  await expect(page.getByText("No recent transactions.")).toBeVisible();
});

test("shows the account skeleton while /me is loading", async ({ page }) => {
  let releaseAccount: (() => void) | undefined;
  const accountGate = new Promise<void>((resolve) => { releaseAccount = resolve; });
  await installPickerMocks(page);
  await page.route("**/api/me", async (route) => {
    await accountGate;
    await route.fulfill({ json: accountFixture() });
  });
  await page.goto("/");
  await page.getByRole("button", { name: /Aarav Mehta/ }).click();
  await page.waitForURL("**/chat");
  await expect(page.getByRole("status", { name: "Loading account details" })).toBeVisible();
  releaseAccount?.();
  await expect(page.getByText("Metro Foods", { exact: true })).toBeVisible();
});

test("returns to the picker when the session expires", async ({ page }) => {
  await installPickerMocks(page);
  await page.route("**/api/me", (route) => route.fulfill({ status: 401, json: { error: "expired" } }));
  await page.goto("/");
  await page.getByRole("button", { name: /Aarav Mehta/ }).click();
  await page.waitForURL("**/chat");
  await page.waitForURL("**/?session=expired");
  await expect(page.getByText("Your demo session ended. Choose a customer again.")).toBeVisible();
});

test("shows tool progress, first-token waiting, and retries a failed reply", async ({ page }) => {
  await signIn(page);
  let streamCalls = 0;
  let releaseStream: (() => void) | undefined;
  const streamGate = new Promise<void>((resolve) => { releaseStream = resolve; });
  await page.route("**/api/chat/stream", async (route) => {
    streamCalls += 1;
    if (streamCalls === 1) {
      await streamGate;
      await fulfillSse(route, [
        ["tool_status", { status: "Checking your transactions" }],
        ["token", { text: "I found your recent transactions." }],
        ["done", { thread_id: threadId }],
      ]);
    } else if (streamCalls === 2) {
      await route.fulfill({ status: 502, json: { error: "down" } });
    } else {
      await fulfillSse(route, [["token", { text: "The service is back." }], ["done", { thread_id: threadId }]]);
    }
  });

  const composer = page.getByRole("textbox", { name: "Message support" });
  await composer.fill("Show my recent transactions");
  await composer.press("Enter");
  await expect(page.getByRole("status")).toContainText("Working on it");
  releaseStream?.();
  await expect(page.getByText("I found your recent transactions.")).toBeVisible();

  await composer.fill("Is my card active?");
  await composer.press("Enter");
  await expect(page.getByText("Can’t reach the support service.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("The service is back.")).toBeVisible();
});

test("shows access denied and honors the 429 Retry-After duration", async ({ page }) => {
  await signIn(page);
  await page.route("**/api/chat/stream", async (route) => {
    const { message } = route.request().postDataJSON() as { message: string };
    if (message === "denied") {
      await route.fulfill({ status: 403, json: { error: "denied" } });
      return;
    }
    await route.fulfill({
      status: 429,
      headers: { "Retry-After": "42" },
      json: { error: "limited" },
    });
  });

  const composer = page.getByRole("textbox", { name: "Message support" });
  await composer.fill("denied");
  await composer.press("Enter");
  await expect(page.getByText("This chat isn’t available to you.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "New chat" }).last().click();
  await composer.fill("rate");
  await composer.press("Enter");
  await expect(page.getByText(/Wait 42 seconds and try again\./)).toBeVisible();
});

const recoveryId = "b732fbb8-ca4b-4916-a154-0d406376cda9";

async function mockBlockPrompt(page: Page) {
  await page.route("**/api/chat/stream", (route) => fulfillSse(route, [
    ["confirmation_required", {
      confirmation_id: recoveryId, action: "block_card",
      confirmation: "Block your Visa card ending 1234?",
      args: { card_id: "e12cdb4b-2780-4a74-bae5-a61cb1d722b4" },
    }],
    ["done", { thread_id: threadId }],
  ]));
  await page.getByRole("button", { name: "Block my card" }).click();
  await expect(page.getByRole("region", { name: "Action confirmation" })).toBeVisible();
}

test("recovers a saved action when its reply is lost, without resending approval", async ({ page }) => {
  let resumes = 0;
  await signIn(page, () => accountFixture({ status: resumes ? "blocked" : "active" }));
  await page.route("**/api/chat/resume", async (route) => {
    resumes += 1;
    await route.abort("failed");
  });
  await page.route("**/api/chat/confirmation-status", async (route) => {
    expect(route.request().postDataJSON()).toEqual({ thread_id: threadId, confirmation_id: recoveryId });
    await route.fulfill({ json: { status: "applied", message: "Your card is now blocked." } });
  });
  await mockBlockPrompt(page);
  await page.getByRole("button", { name: "Block card" }).click();
  await expect(page.getByText("Your card is now blocked.")).toBeVisible();
  await expect(page.getByText("Blocked", { exact: true })).toBeVisible();
  expect(resumes).toBe(1);
});

test("checks an uncertain outcome and offers a pending action for explicit approval again", async ({ page }) => {
  await signIn(page);
  let resumes = 0;
  let checks = 0;
  await page.route("**/api/chat/resume", async (route) => {
    resumes += 1;
    if (resumes === 1) await route.fulfill({ status: 503, json: { error: "unavailable" } });
    else await fulfillSse(route, [
      ["token", { text: "Your card is now blocked." }],
      ["done", { thread_id: threadId, confirmation_status: "applied" }],
    ]);
  });
  await page.route("**/api/chat/confirmation-status", async (route) => {
    checks += 1;
    await route.fulfill({ json: { status: checks === 1 ? "processing" : "pending" } });
  });
  await mockBlockPrompt(page);
  await page.getByRole("button", { name: "Block card" }).click();
  await expect(page.getByText(/confirmation is still processing/i)).toBeVisible();
  expect(resumes).toBe(1);
  await page.getByRole("button", { name: "Check result" }).click();
  await expect(page.getByText("This action is still awaiting confirmation.")).toBeVisible();
  await expect(page.getByRole("region", { name: "Action confirmation" })).toBeVisible();
  expect(resumes).toBe(1);
  await page.getByRole("button", { name: "Block card" }).click();
  await expect(page.getByText("Your card is now blocked.")).toBeVisible();
  expect(resumes).toBe(2);
});

test("retries an interrupted first reply in the same thread and replaces its partial text", async ({ page }) => {
  await signIn(page);
  let turnId: string | undefined;
  await page.route("**/api/chat/stream", async (route) => {
    const sent = route.request().postDataJSON();
    if (!turnId) {
      expect(sent.turn_id).toBeTruthy();
      turnId = sent.turn_id;
      await fulfillSse(route, [["thread", { thread_id: threadId }], ["token", { text: "Partial reply" }]]);
    } else {
      expect(sent).toEqual({ thread_id: threadId, turn_id: turnId, message: "Show my balance" });
      await fulfillSse(route, [["token", { text: "Recovered balance" }], ["done", { thread_id: threadId }]]);
    }
  });
  const composer = page.getByRole("textbox", { name: "Message support" });
  await composer.fill("Show my balance");
  await composer.press("Enter");
  await expect(page.getByText("Partial reply")).toBeVisible();
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("Recovered balance")).toBeVisible();
  await expect(page.getByText("Show my balance", { exact: true })).toHaveCount(1);
  await expect(page.getByText("Partial reply")).toHaveCount(0);
});

test("shows backend-down state when the stream connection fails", async ({ page }) => {
  await signIn(page);
  await page.route("**/api/chat/stream", (route) => route.abort("failed"));
  await page.getByRole("button", { name: "What is the card blocking policy?" }).click();
  await expect(page.getByText("Can’t reach the support service.", { exact: true })).toBeVisible();
});

test("redacts a synthetic passcode before sending and displaying a message", async ({ page }) => {
  await signIn(page);
  await page.route("**/api/chat/stream", async (route) => {
    expect(route.request().postDataJSON().message).toBe("My OTP [REDACTED]");
    await fulfillSse(route, [
      ["token", { text: "Please never share an OTP." }],
      ["done", { thread_id: threadId }],
    ]);
  });
  const input = page.getByRole("textbox", { name: "Message support" });
  await input.fill("My verification code is 123987");
  await input.press("Enter");
  const log = page.getByRole("log", { name: "Conversation messages" });
  await expect(log).toContainText("My OTP [REDACTED]");
  await expect(log).toContainText("Please never share an OTP.");
  await expect(log).not.toContainText("123987");
});

test("shows pending debits without a credit sign and resets only on confirmation", async ({ page }) => {
  const account = accountFixture({ status: "blocked" });
  Object.assign(account.recent_transactions[0], { status: "pending", debited: false });
  await signIn(page, account);
  const panel = page.getByRole("complementary", { name: "Account details" });
  await expect(panel.getByText("₹7,513.00")).toBeVisible();
  await expect(panel.getByText("₹1,299.00", { exact: true })).toBeVisible();
  await panel.getByText("Metro Foods", { exact: true }).click();
  await expect(panel.getByText(/Food & Dining · UPI/)).toBeVisible();
  await expect(panel.getByText("Blocked")).toBeVisible();
  let resets = 0;
  await page.route("**/api/session", async (route) => {
    expect(route.request().method()).toBe("PUT");
    resets++;
    account.cards[0].status = "active";
    await route.fulfill({ json: { authenticated: true } });
  });
  await panel.getByRole("button", { name: "Reset demo" }).click();
  await page.getByRole("button", { name: "Cancel" }).click();
  expect(resets).toBe(0);
  await panel.getByRole("button", { name: "Reset demo" }).click();
  await page.getByRole("button", { name: "Reset account" }).click();
  await expect(panel.getByText("Active")).toBeVisible();
  expect(resets).toBe(1);
});

test("shows salary as a credit in the mobile account panel", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 780 });
  const account = accountFixture();
  Object.assign(account.recent_transactions[0], {
    direction: "credit", category: "Income", payment_method: "bank_transfer", transaction_type: "salary",
    status: "success", debited: false, merchant: "Cedar Payroll", description: "Cedar Payroll · Salary",
  });
  await signIn(page, account);
  await page.getByRole("button", { name: "Account" }).click();
  const panel = page.getByRole("dialog", { name: "Account details" });
  await expect(panel.getByText("+₹1,299.00", { exact: true })).toBeVisible();
  await panel.getByText("Cedar Payroll", { exact: true }).click();
  await expect(panel.getByText(/Income · Bank transfer/)).toBeVisible();
  await panel.getByRole("button", { name: "Reset demo" }).click();
  await page.getByRole("button", { name: "Cancel" }).click();
  await expect(panel).toBeVisible();
});

test("shows the provider's safe retry guidance and offers a new chat for oversized requests", async ({ page }) => {
  await signIn(page);
  await page.route("**/api/chat/stream", async (route) => {
    const { message } = route.request().postDataJSON();
    const error = message === "busy"
      ? { code: "rate_limit", message: "The AI service is busy. Try again in 17 seconds." }
      : { code: "context_limit", message: "This request is too long. Try a shorter question in a new chat." };
    await fulfillSse(route, [["error", error]]);
  });
  const composer = page.getByRole("textbox", { name: "Message support" });
  await composer.fill("busy");
  await composer.press("Enter");
  await expect(page.getByText(/Try again in 17 seconds/).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
  await composer.fill("oversized");
  await composer.press("Enter");
  await expect(page.getByText(/This request is too long/).first()).toBeVisible();
  await page.getByRole("button", { name: "New chat" }).last().click();
  await expect(page.getByText(/This request is too long/)).toHaveCount(0);
});

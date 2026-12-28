import type { Page, Route } from "@playwright/test";

export const demoUser = {
  id: "08a5b66b-1eb0-4ed2-a747-69489e0f1b7c",
  name: "Aarav Mehta",
};

export const cardId = "e12cdb4b-2780-4a74-bae5-a61cb1d722b4";

export function accountFixture({ cards = true, transactions = true, status = "active" } = {}) {
  return {
    id: demoUser.id,
    name: demoUser.name,
    profile: "Salaried employee",
    balance_minor: 751300,
    cards: cards ? [{ id: cardId, last4: "1234", network: "Visa", status }] : [],
    recent_transactions: transactions ? [{
      id: "1f1955ed-1f5e-4d35-9baf-df52a71b33ac",
      reference_code: "TXN-DEMO-01",
      direction: "debit",
      category: "Food & Dining",
      payment_method: "UPI",
      transaction_type: "purchase",
      description: "Metro Foods · Purchase",
      merchant: "Metro Foods",
      amount_minor: 129900,
      currency: "INR",
      status: "reversed",
      debited: true,
      created_at: "2026-12-20T10:00:00+00:00",
    }] : [],
  };
}

export function sse(...events: Array<[string, unknown]>) {
  return events.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join("");
}

export async function installPickerMocks(page: Page) {
  await page.route("**/api/demo-users", (route) => route.fulfill({ json: [demoUser] }));
  await page.route("**/api/session", async (route) => {
    if (route.request().method() === "DELETE") {
      await route.fulfill({ json: { authenticated: false } });
      return;
    }
    await route.fulfill({
      status: 200,
      headers: { "Set-Cookie": "fintech_demo_session=mock-jwt-never-readable; HttpOnly; SameSite=Lax; Path=/" },
      json: { authenticated: true },
    });
  });
}

export async function signIn(page: Page, account: ReturnType<typeof accountFixture> | (() => ReturnType<typeof accountFixture>) = accountFixture()) {
  await installPickerMocks(page);
  await page.route("**/api/me", (route) => route.fulfill({ json: typeof account === "function" ? account() : account }));
  await page.goto("/");
  await page.getByRole("button", { name: /Aarav Mehta/ }).click();
  await page.waitForURL("**/chat");
}

export async function fulfillSse(route: Route, events: Array<[string, unknown]>) {
  await route.fulfill({
    status: 200,
    headers: { "Content-Type": "text/event-stream", "Cache-Control": "no-cache, no-transform" },
    body: sse(...events),
  });
}

import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/server/session", () => ({
  getSessionToken: vi.fn(),
}));

import { GET } from "@/app/api/me/route";
import { getSessionToken } from "@/lib/server/session";

const userId = "08a5b66b-1eb0-4ed2-a747-69489e0f1b7c";
const cardId = "e12cdb4b-2780-4a74-bae5-a61cb1d722b4";
const transactionId = "1f1955ed-1f5e-4d35-9baf-df52a71b33ac";

describe("account route", () => {
  beforeEach(() => {
    vi.mocked(getSessionToken).mockResolvedValue("mock-session-token");
    vi.stubEnv("BACKEND_URL", "http://backend.test:8000");
  });

  it("forwards the cookie token server-side and validates account data", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      Response.json({
        id: userId,
        name: "Aarav Mehta",
        profile: "Salaried employee",
        balance_minor: 751300,
        cards: [{ id: cardId, last4: "1234", network: "Visa", status: "active" }],
        recent_transactions: [{
          id: transactionId,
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
        }],
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const response = await GET();
    const body = await response.json();

    expect(response.status).toBe(200);
    expect(body.name).toBe("Aarav Mehta");
    expect(body.recent_transactions[0].amount_minor).toBe(129900);
    expect(fetchMock).toHaveBeenCalledWith("http://backend.test:8000/me", {
      headers: { Authorization: "Bearer mock-session-token" },
      cache: "no-store",
    });
  });

  it("returns 401 without calling the backend when no cookie exists", async () => {
    vi.mocked(getSessionToken).mockResolvedValue(null);
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    const response = await GET();

    expect(response.status).toBe(401);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

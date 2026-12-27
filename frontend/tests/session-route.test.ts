import { afterEach, describe, expect, it, vi } from "vitest";
import { PUT, POST } from "@/app/api/session/route";
import { GET } from "@/app/api/demo-users/route";

vi.mock("@/lib/server/session", () => ({
  getSessionToken: async () => "private-demo-cookie",
  SESSION_COOKIE: "fintech_demo_session",
}));

const userId = "08a5b66b-1eb0-4ed2-a747-69489e0f1b7c";
const accessToken = "mock-backend-jwt-that-must-stay-in-the-cookie";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe("demo session routes", () => {
  it("validates and returns demo users from a mocked backend", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      Response.json([{ id: userId, name: "Aarav Mehta" }]),
    );
    vi.stubGlobal("fetch", fetchMock);
    vi.stubEnv("BACKEND_URL", "http://backend.test:8000");

    const response = await GET();

    expect(response.status).toBe(200);
    expect(await response.json()).toEqual([{ id: userId, name: "Aarav Mehta" }]);
    expect(fetchMock).toHaveBeenCalledWith("http://backend.test:8000/demo-users", {
      cache: "no-store",
    });
  });

  it("stores the JWT in an httpOnly cookie and omits it from the response body", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      Response.json({ access_token: accessToken, token_type: "bearer", expires_in: 3600 }),
    );
    vi.stubGlobal("fetch", fetchMock);
    vi.stubEnv("BACKEND_URL", "http://backend.test:8000");
    vi.stubEnv("NODE_ENV", "test");

    const request = new Request("http://localhost/api/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ user_id: userId }),
    });
    const response = await POST(request);
    const body = await response.text();
    const cookie = response.headers.get("set-cookie") ?? "";

    expect(response.status).toBe(200);
    expect(body).toBe('{"authenticated":true}');
    expect(body).not.toContain(accessToken);
    expect(cookie).toContain(`fintech_demo_session=${accessToken}`);
    expect(cookie.toLowerCase()).toContain("httponly");
    expect(cookie.toLowerCase()).toContain("samesite=lax");
    expect(cookie).toContain("Max-Age=3600");
    expect(fetchMock).toHaveBeenCalledWith(
      "http://backend.test:8000/auth/demo-login",
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("rotates the httpOnly cookie on authenticated reset", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      Response.json({ access_token: accessToken, token_type: "bearer", expires_in: 3600 }),
    );
    vi.stubGlobal("fetch", fetchMock);
    vi.stubEnv("BACKEND_URL", "http://backend.test:8000");
    const response = await PUT();
    expect(await response.json()).toEqual({ authenticated: true });
    expect(response.headers.get("set-cookie")).toContain(accessToken);
    expect(fetchMock).toHaveBeenCalledWith("http://backend.test:8000/auth/demo-reset", {
      method: "POST", headers: { Authorization: "Bearer private-demo-cookie" }, cache: "no-store",
    });
  });

  it("rejects invalid customer IDs without calling the backend", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    const response = await POST(
      new Request("http://localhost/api/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: "not-a-uuid" }),
      }),
    );

    expect(response.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

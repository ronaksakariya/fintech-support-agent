import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/server/session", () => ({ getSessionToken: vi.fn() }));

import { POST as streamPost } from "@/app/api/chat/stream/route";
import { POST as resumePost } from "@/app/api/chat/resume/route";
import { getSessionToken } from "@/lib/server/session";

const threadId = "08a5b66b-1eb0-4ed2-a747-69489e0f1b7c:9d63cb1d-225f-4f9b-9757-cf00937926c1";

function jsonRequest(path: string, body: unknown) {
  return new Request(`http://localhost${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

describe("chat proxy routes", () => {
  beforeEach(() => {
    vi.mocked(getSessionToken).mockResolvedValue("mock-session-token");
    vi.stubEnv("BACKEND_URL", "http://backend.test:8000");
  });

  it("forwards a chat request server-side and preserves the SSE stream headers", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(
      'event: token\ndata: {"text":"Hello"}\n\n',
      { headers: { "Content-Type": "text/event-stream" } },
    ));
    vi.stubGlobal("fetch", fetchMock);

    const response = await streamPost(jsonRequest("/api/chat/stream", { message: "Hello" }));

    expect(response.headers.get("content-type")).toContain("text/event-stream");
    expect(response.headers.get("cache-control")).toBe("no-cache, no-transform");
    expect(await response.text()).toContain('data: {"text":"Hello"}');
    expect(fetchMock).toHaveBeenCalledWith(
      "http://backend.test:8000/chat/stream",
      expect.objectContaining({
        headers: expect.objectContaining({ Authorization: "Bearer mock-session-token" }),
      }),
    );
  });

  it("forwards Retry-After on HTTP 429", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(
      new Response(null, { status: 429, headers: { "Retry-After": "42" } }),
    ));

    const response = await streamPost(jsonRequest("/api/chat/stream", { message: "Ask again" }));

    expect(response.status).toBe(429);
    expect(response.headers.get("Retry-After")).toBe("42");
  });

  it("proxies resume decisions without adding an approval value", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(
      'event: done\ndata: {"thread_id":"user:thread"}\n\n',
      { headers: { "Content-Type": "text/event-stream" } },
    ));
    vi.stubGlobal("fetch", fetchMock);

    const response = await resumePost(jsonRequest("/api/chat/resume", { thread_id: threadId, confirmation_id: "b732fbb8-ca4b-4916-a154-0d406376cda9", approved: false }));

    expect(response.status).toBe(200);
    expect(fetchMock).toHaveBeenCalledWith(
      "http://backend.test:8000/chat/resume",
      expect.objectContaining({ body: JSON.stringify({ thread_id: threadId, confirmation_id: "b732fbb8-ca4b-4916-a154-0d406376cda9", approved: false }) }),
    );
  });
});

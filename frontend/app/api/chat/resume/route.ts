import { NextResponse } from "next/server";
import { chatResumeRequestSchema } from "@/lib/schemas";
import { backendUrl, unavailableResponse } from "@/lib/server/backend";
import { getSessionToken } from "@/lib/server/session";

export async function POST(request: Request) {
  const token = await getSessionToken();
  if (!token) return NextResponse.json({ error: "Your demo session ended." }, { status: 401 });

  const parsed = chatResumeRequestSchema.safeParse(await request.json().catch(() => null));
  if (!parsed.success) return NextResponse.json({ error: "This confirmation could not be submitted." }, { status: 400 });

  try {
    const upstream = await fetch(backendUrl("/chat/resume"), {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
        Accept: "text/event-stream",
      },
      body: JSON.stringify(parsed.data),
      cache: "no-store",
      signal: request.signal,
    });

    if (!upstream.ok) {
      const retryAfter = upstream.headers.get("Retry-After");
      return NextResponse.json(
        { error: "The support service could not process that confirmation." },
        { status: upstream.status, headers: retryAfter ? { "Retry-After": retryAfter } : undefined },
      );
    }
    return new Response(upstream.body, {
      status: upstream.status,
      headers: {
        "Content-Type": "text/event-stream; charset=utf-8",
        "Cache-Control": "no-cache, no-transform",
        "X-Accel-Buffering": "no",
      },
    });
  } catch {
    return unavailableResponse();
  }
}

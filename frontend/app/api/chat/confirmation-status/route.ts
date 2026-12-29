import { NextResponse } from "next/server";
import { chatConfirmationRequestSchema } from "@/lib/schemas";
import { backendUrl, unavailableResponse } from "@/lib/server/backend";
import { getSessionToken } from "@/lib/server/session";

export async function POST(request: Request) {
  const token = await getSessionToken();
  if (!token) return NextResponse.json({ error: "Your demo session ended." }, { status: 401 });

  const parsed = chatConfirmationRequestSchema.safeParse(await request.json().catch(() => null));
  if (!parsed.success) return NextResponse.json({ error: "This confirmation could not be checked." }, { status: 400 });

  try {
    const result = await fetch(backendUrl("/chat/confirmation-status"), {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify(parsed.data),
      cache: "no-store",
      signal: request.signal,
    });
    if (!result.ok) {
      return NextResponse.json(
        { error: "The support service could not check that confirmation." },
        { status: result.status },
      );
    }
    return NextResponse.json(await result.json(), { headers: { "Cache-Control": "no-store" } });
  } catch {
    return unavailableResponse();
  }
}

import { NextResponse } from "next/server";
import { meResponseSchema } from "@/lib/schemas";
import { backendUrl, unavailableResponse } from "@/lib/server/backend";
import { getSessionToken } from "@/lib/server/session";

export async function GET() {
  const token = await getSessionToken();
  if (!token) {
    return NextResponse.json({ error: "Your demo session ended. Choose a customer again." }, { status: 401 });
  }

  try {
    const upstream = await fetch(backendUrl("/me"), {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
    });
    if (!upstream.ok) {
      return NextResponse.json(
        { error: upstream.status === 401 ? "Your demo session ended. Choose a customer again." : "Couldn’t load account details." },
        { status: upstream.status },
      );
    }

    const parsed = meResponseSchema.safeParse(await upstream.json());
    if (!parsed.success) {
      return NextResponse.json({ error: "The support service returned invalid account data." }, { status: 502 });
    }
    return NextResponse.json(parsed.data, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return unavailableResponse();
  }
}

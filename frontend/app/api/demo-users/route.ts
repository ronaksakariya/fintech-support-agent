import { NextResponse } from "next/server";
import { demoUsersSchema } from "@/lib/schemas";
import { backendUrl, unavailableResponse } from "@/lib/server/backend";

export async function GET() {
  try {
    const upstream = await fetch(backendUrl("/demo-users"), { cache: "no-store" });
    if (!upstream.ok) {
      return NextResponse.json(
        { error: "Demo customers are unavailable right now." },
        { status: upstream.status },
      );
    }

    const parsed = demoUsersSchema.safeParse(await upstream.json());
    if (!parsed.success) {
      return NextResponse.json({ error: "The support service returned invalid data." }, { status: 502 });
    }
    return NextResponse.json(parsed.data, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return unavailableResponse();
  }
}

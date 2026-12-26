import { NextResponse } from "next/server";
import { demoLoginRequestSchema, tokenResponseSchema } from "@/lib/schemas";
import { backendUrl, unavailableResponse } from "@/lib/server/backend";
import { SESSION_COOKIE } from "@/lib/server/session";

export async function POST(request: Request) {
  let input: unknown;
  try {
    input = await request.json();
  } catch {
    return NextResponse.json({ error: "Choose a valid demo customer." }, { status: 400 });
  }

  const parsedInput = demoLoginRequestSchema.safeParse(input);
  if (!parsedInput.success) {
    return NextResponse.json({ error: "Choose a valid demo customer." }, { status: 400 });
  }

  try {
    const upstream = await fetch(backendUrl("/auth/demo-login"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(parsedInput.data),
      cache: "no-store",
    });
    if (!upstream.ok) {
      return NextResponse.json(
        { error: "Could not start a demo session. Try choosing that customer again." },
        { status: upstream.status },
      );
    }

    const parsedToken = tokenResponseSchema.safeParse(await upstream.json());
    if (!parsedToken.success) {
      return NextResponse.json({ error: "The support service returned invalid session data." }, { status: 502 });
    }

    const response = NextResponse.json({ authenticated: true });
    response.cookies.set(SESSION_COOKIE, parsedToken.data.access_token, {
      httpOnly: true,
      sameSite: "lax",
      secure: process.env.NODE_ENV === "production",
      path: "/",
      maxAge: parsedToken.data.expires_in,
    });
    return response;
  } catch {
    return unavailableResponse();
  }
}

export async function DELETE() {
  const response = NextResponse.json({ authenticated: false });
  response.cookies.set(SESSION_COOKIE, "", {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge: 0,
  });
  return response;
}

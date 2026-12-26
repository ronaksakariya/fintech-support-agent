import { cookies } from "next/headers";

export const SESSION_COOKIE = "fintech_demo_session";

export async function getSessionToken(): Promise<string | null> {
  return (await cookies()).get(SESSION_COOKIE)?.value ?? null;
}

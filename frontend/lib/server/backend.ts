const DEFAULT_BACKEND_URL = "http://localhost:8000";

export function backendUrl(path: string): string {
  const baseUrl = process.env.BACKEND_URL ?? DEFAULT_BACKEND_URL;
  return new URL(path, `${baseUrl.replace(/\/$/, "")}/`).toString();
}

export function unavailableResponse(): Response {
  return Response.json(
    { error: "Can’t reach the support service." },
    { status: 502 },
  );
}

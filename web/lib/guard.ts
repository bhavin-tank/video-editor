// The UI is for this Mac only. Refuse requests that come from another site or another host name.
const LOCAL = /^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/;

export function guard(req: Request): Response | null {
  const host = req.headers.get("host") || "";
  const origin = req.headers.get("origin");
  if (!LOCAL.test(host)) return Response.json({ error: "Open the UI at http://localhost on this Mac." }, { status: 403 });
  if (origin && new URL(origin).host !== host) return Response.json({ error: "Request from another site refused." }, { status: 403 });
  return null;
}

export function fail(e: unknown, status = 400): Response {
  return Response.json({ error: e instanceof Error ? e.message : String(e) }, { status });
}

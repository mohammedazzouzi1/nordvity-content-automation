/**
 * Server-only helper used exclusively by Next.js Route Handlers under
 * src/app/api/** to proxy requests to the FastAPI backend.
 *
 * This is what lets the browser talk to the dashboard same-origin (no
 * CORS needed): the browser calls /api/... on the Next.js server, and
 * this function makes the real server-to-server call to FastAPI, which
 * is never subject to browser CORS rules. Every route handler that uses
 * this proxies to an endpoint that already exists on the backend -- no
 * new backend capability is invented here, only a same-origin relay.
 *
 * Response status codes and JSON bodies are forwarded through exactly as
 * FastAPI returned them (this matters: e.g. POST /videos/{id}/download
 * distinguishes 200 vs 202, and error responses carry FastAPI's
 * {"detail": "..."} shape) -- nothing is reinterpreted here.
 */
const BACKEND_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export async function proxyToBackend(path: string, init?: RequestInit): Promise<Response> {
  let upstream: Response;
  try {
    upstream = await fetch(`${BACKEND_URL}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
      cache: "no-store",
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Could not reach the backend";
    return Response.json({ detail: message }, { status: 502 });
  }

  const body = await upstream.text();
  return new Response(body, {
    status: upstream.status,
    headers: { "Content-Type": upstream.headers.get("Content-Type") ?? "application/json" },
  });
}

/**
 * Like proxyToBackend, but for binary responses (video file bytes) --
 * `.text()` would corrupt them via UTF-8 decode/re-encode. Streams
 * `upstream.body` straight through instead, and forwards the incoming
 * request's `Range` header so the dashboard's <video> element can
 * seek/scrub (the backend's FileResponse supports Range natively and
 * replies 206 with Content-Range).
 */
export async function proxyBinaryToBackend(path: string, req: Request): Promise<Response> {
  const range = req.headers.get("range");
  let upstream: Response;
  try {
    upstream = await fetch(`${BACKEND_URL}${path}`, {
      cache: "no-store",
      headers: range ? { Range: range } : undefined,
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Could not reach the backend";
    return Response.json({ detail: message }, { status: 502 });
  }

  if (!upstream.ok) {
    // Error responses are still small JSON ({"detail": ...}) -- safe to
    // buffer as text, same as the non-binary path above.
    const body = await upstream.text();
    return new Response(body, {
      status: upstream.status,
      headers: { "Content-Type": upstream.headers.get("Content-Type") ?? "application/json" },
    });
  }

  const headers = new Headers();
  for (const key of [
    "content-type",
    "content-length",
    "content-range",
    "accept-ranges",
    "last-modified",
    "etag",
  ]) {
    const value = upstream.headers.get(key);
    if (value) headers.set(key, value);
  }

  return new Response(upstream.body, { status: upstream.status, headers });
}

import type { NextRequest } from "next/server";
import { auth, authUserId, isAuthEnabled } from "@/auth";
import { internalApiSecret, internalAuthHeaders } from "@/lib/internal-auth";

/**
 * Authenticated proxy: browser -> /api/proxy/<path> -> /api/py/<path> (Python function),
 * adding X-Auth-User + X-Internal-Auth per docs/internal-auth.md. Only active with
 * AUTH_ENABLED=true; otherwise the browser calls /api/py/* directly and this answers 404.
 */

// A run can take as long as the Python function's maxDuration (vercel.json); leave headroom.
export const maxDuration = 90;

const SEGMENT = /^[A-Za-z0-9._~-]+$/;
const FORWARD_REQUEST_HEADERS = ["accept", "content-type"];
const FORWARD_RESPONSE_HEADERS = ["content-type", "retry-after"];

type Ctx = { params: Promise<{ path: string[] }> };

function detail(status: number, message: string, headers?: HeadersInit): Response {
  return Response.json({ detail: message }, { status, headers: { "Cache-Control": "no-store", ...headers } });
}

/** Where the Python function is reachable from this server. */
function upstreamOrigin(req: NextRequest): string {
  if (process.env.PY_API_ORIGIN) return process.env.PY_API_ORIGIN.replace(/\/+$/, "");
  if (process.env.NODE_ENV === "development") return "http://127.0.0.1:8000";
  return req.nextUrl.origin;
}

async function handle(req: NextRequest, ctx: Ctx): Promise<Response> {
  if (!isAuthEnabled()) return detail(404, "Not found");

  const session = await auth();
  const user = authUserId(session?.user);
  if (!user) {
    return detail(401, "Your session has expired. Please sign in again.", {
      "WWW-Authenticate": 'Bearer realm="trajectory-eval"',
    });
  }

  const { path } = await ctx.params;
  // Only plain segments: no traversal, no percent-encoding ambiguity between what we sign and
  // what FastAPI sees as request.url.path.
  if (!path.length || path.some((s) => !SEGMENT.test(s) || s === "." || s === "..")) {
    return detail(400, "Invalid API path.");
  }
  if (!/^[\x21-\x7e]+$/.test(user)) return detail(400, "Unsupported user identifier.");

  let secret: string;
  try {
    secret = internalApiSecret();
  } catch (e) {
    console.error("[api/proxy]", (e as Error).message);
    return detail(500, "Server misconfigured: internal API secret missing.");
  }

  const pyPath = `/api/py/${path.join("/")}`;
  const method = req.method.toUpperCase();
  const headers = new Headers();
  for (const h of FORWARD_REQUEST_HEADERS) {
    const v = req.headers.get(h);
    if (v) headers.set(h, v);
  }
  const signed = internalAuthHeaders({ secret, timestamp: Math.floor(Date.now() / 1000), method, path: pyPath, user });
  for (const [k, v] of Object.entries(signed)) headers.set(k, v);
  // Self-calls on a Vercel deployment with Deployment Protection need the automation bypass.
  if (process.env.VERCEL_AUTOMATION_BYPASS_SECRET) {
    headers.set("x-vercel-protection-bypass", process.env.VERCEL_AUTOMATION_BYPASS_SECRET);
  }

  const body = method === "GET" || method === "HEAD" ? undefined : await req.arrayBuffer();
  let upstream: Response;
  try {
    upstream = await fetch(`${upstreamOrigin(req)}${pyPath}${req.nextUrl.search}`, {
      method,
      headers,
      body: body && body.byteLength ? body : undefined,
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout((maxDuration - 5) * 1000),
    });
  } catch (e) {
    const timedOut = e instanceof Error && e.name === "TimeoutError";
    console.error("[api/proxy] upstream fetch failed:", e);
    return detail(timedOut ? 504 : 502, timedOut ? "The backend timed out." : "The backend is unreachable.");
  }

  if (upstream.status === 401) {
    // The user has a valid session, so a 401 here means the internal signature was rejected
    // (INTERNAL_API_SECRET mismatch or clock skew). Don't tell the browser to sign in again.
    console.error("[api/proxy] backend rejected X-Internal-Auth for", method, pyPath);
    return detail(502, "The backend rejected the internal authentication. Check INTERNAL_API_SECRET on both sides.");
  }

  const out = new Headers({ "Cache-Control": "no-store" });
  for (const h of FORWARD_RESPONSE_HEADERS) {
    const v = upstream.headers.get(h);
    if (v) out.set(h, v);
  }
  const noBody = method === "HEAD" || [204, 205, 304].includes(upstream.status);
  return new Response(noBody ? null : await upstream.arrayBuffer(), { status: upstream.status, headers: out });
}

export const GET = handle;
export const POST = handle;
export const PUT = handle;
export const PATCH = handle;
export const DELETE = handle;

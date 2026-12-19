import { NextResponse, type NextFetchEvent, type NextMiddleware, type NextRequest } from "next/server";
import { auth, isAuthEnabled } from "@/auth";

/**
 * With AUTH_ENABLED=true every page requires a session: unauthenticated visitors are
 * redirected to /signin. API routes are not redirected here: /api/auth/* is Auth.js itself
 * and /api/proxy/* answers 401 JSON on its own. With auth off this is a pass-through.
 */
const requireSession = auth((req) => {
  if (req.auth) return NextResponse.next();
  const { pathname, search } = req.nextUrl;
  if (pathname === "/signin" || pathname.startsWith("/api/")) return NextResponse.next();
  const url = new URL("/signin", req.nextUrl.origin);
  url.searchParams.set("callbackUrl", `${pathname}${search}`);
  return NextResponse.redirect(url);
}) as unknown as NextMiddleware; // auth()'s overloads resolve to the route-handler signature here

export function proxy(req: NextRequest, event: NextFetchEvent) {
  if (!isAuthEnabled()) return NextResponse.next();
  return requireSession(req, event);
}

export const config = {
  // Skip static assets and the Python function; pages and /api/proxy go through the session check.
  matcher: ["/((?!_next/static|_next/image|favicon.ico|robots.txt|api/py/|api/auth/).*)"],
};

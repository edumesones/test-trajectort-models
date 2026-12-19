import type { NextConfig } from "next";

const isDev = process.env.NODE_ENV === "development";
// Where the local FastAPI dev server (npm run dev:api) listens.
const devApiOrigin = process.env.PY_API_ORIGIN ?? "http://127.0.0.1:8000";
const authEnabled = process.env.AUTH_ENABLED === "true";
// Vercel preview deployments inject the Vercel Toolbar (comments/feedback) from vercel.live.
const isVercelPreview = process.env.VERCEL_ENV === "preview";
const onVercel = Boolean(process.env.VERCEL);

/**
 * Content Security Policy. Static (set here, not per request) so pages stay statically
 * rendered and CDN-cacheable; the cost is 'unsafe-inline' for scripts, which the App Router
 * needs for its inline bootstrap/RSC payload scripts without nonces. Everything else is
 * locked to same origin: no third-party scripts, the browser only talks to this origin
 * (/api/py or /api/proxy), and the app cannot be framed.
 */
function contentSecurityPolicy(): string {
  const toolbar = isVercelPreview ? ["https://vercel.live"] : [];
  const directives: Record<string, string[]> = {
    "default-src": ["'self'"],
    "script-src": ["'self'", "'unsafe-inline'", ...(isDev ? ["'unsafe-eval'"] : []), ...toolbar],
    "style-src": ["'self'", "'unsafe-inline'", ...toolbar],
    "img-src": ["'self'", "data:", "blob:", ...(isVercelPreview ? ["https://vercel.live", "https://vercel.com"] : [])],
    "font-src": ["'self'", ...(isVercelPreview ? ["https://vercel.live", "https://assets.vercel.com"] : [])],
    "connect-src": ["'self'", ...(isVercelPreview ? ["https://vercel.live", "wss://ws-us3.pusher.com"] : [])],
    "frame-src": isVercelPreview ? ["https://vercel.live"] : ["'none'"],
    "object-src": ["'none'"],
    "base-uri": ["'self'"],
    // Sign-in forms may redirect to the identity providers.
    "form-action": ["'self'", ...(authEnabled ? ["https://github.com", "https://login.microsoftonline.com"] : [])],
    "frame-ancestors": ["'none'"],
  };
  const policy = Object.entries(directives).map(([k, v]) => `${k} ${v.join(" ")}`);
  // Only where the site is served over HTTPS (would break `next start` on http://localhost).
  if (onVercel) policy.push("upgrade-insecure-requests");
  return policy.join("; ");
}

const securityHeaders = [
  { key: "Content-Security-Policy", value: contentSecurityPolicy() },
  { key: "Strict-Transport-Security", value: "max-age=63072000; includeSubDomains" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  {
    key: "Permissions-Policy",
    value: "camera=(), microphone=(), geolocation=(), payment=(), usb=(), browsing-topics=()",
  },
];

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  // Allow opening the dev server as 127.0.0.1 as well as localhost.
  allowedDevOrigins: ["127.0.0.1"],
  // Don't auto-generate AGENTS.md on `next dev`.
  agentRules: false,
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
  async rewrites() {
    // In production Vercel routes /api/py/* to the Python function (api/index.py),
    // so no rewrite is needed. In development proxy to uvicorn.
    if (!isDev) return [];
    return [
      {
        source: "/api/py/:path*",
        destination: `${devApiOrigin}/api/py/:path*`,
      },
    ];
  },
};

export default nextConfig;

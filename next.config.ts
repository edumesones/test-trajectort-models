import type { NextConfig } from "next";

const isDev = process.env.NODE_ENV === "development";
// Where the local FastAPI dev server (npm run dev:api) listens.
const devApiOrigin = process.env.PY_API_ORIGIN ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Allow opening the dev server as 127.0.0.1 as well as localhost.
  allowedDevOrigins: ["127.0.0.1"],
  // Don't auto-generate AGENTS.md on `next dev`.
  agentRules: false,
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

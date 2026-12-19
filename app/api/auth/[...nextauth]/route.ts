import type { NextRequest } from "next/server";
import { handlers, isAuthEnabled } from "@/auth";

const notFound = () => Response.json({ detail: "Not found" }, { status: 404 });

export function GET(req: NextRequest) {
  return isAuthEnabled() ? handlers.GET(req) : notFound();
}

export function POST(req: NextRequest) {
  return isAuthEnabled() ? handlers.POST(req) : notFound();
}

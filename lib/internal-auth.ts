import "server-only";
import { createHmac } from "node:crypto";

/**
 * Signing side of the internal auth contract (docs/internal-auth.md):
 * Next.js (/api/proxy/*) -> Python function (/api/py/*).
 *
 *   X-Auth-User:     <user>
 *   X-Internal-Auth: v1.<unix_ts>.<hex>
 *   hex = HMAC-SHA256(key = INTERNAL_API_SECRET, msg = `${unix_ts}.${METHOD}.${path}.${user}`)
 *
 * `path` starts with /api/py and has no query string; METHOD is upper-case.
 */

export interface InternalAuthInput {
  secret: string;
  /** Unix time in seconds. */
  timestamp: number;
  method: string;
  /** URL path starting with /api/py, without query string. */
  path: string;
  user: string;
}

/** Pure function: the hex HMAC for the given input. */
export function internalAuthSignature({ secret, timestamp, method, path, user }: InternalAuthInput): string {
  const message = `${Math.floor(timestamp)}.${method.toUpperCase()}.${path}.${user}`;
  return createHmac("sha256", Buffer.from(secret, "utf8")).update(message, "utf8").digest("hex");
}

/** Pure function: the full `X-Auth-User` / `X-Internal-Auth` header pair. */
export function internalAuthHeaders(input: InternalAuthInput): Record<"X-Auth-User" | "X-Internal-Auth", string> {
  return {
    "X-Auth-User": input.user,
    "X-Internal-Auth": `v1.${Math.floor(input.timestamp)}.${internalAuthSignature(input)}`,
  };
}

/** Reads INTERNAL_API_SECRET; throws if it is missing so the proxy fails closed. */
export function internalApiSecret(): string {
  const secret = process.env.INTERNAL_API_SECRET;
  if (!secret) throw new Error("INTERNAL_API_SECRET is not set (required when AUTH_ENABLED=true).");
  return secret;
}

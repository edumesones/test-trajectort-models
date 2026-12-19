// Run with: npm run test:auth
// (node --test with --conditions=react-server so `import "server-only"` resolves to a no-op)
import assert from "node:assert/strict";
import { test } from "node:test";
import { internalAuthHeaders, internalAuthSignature } from "./internal-auth.ts";

// Shared test vector: the Python verifier must compute the same hex.
const vector = {
  secret: "test-secret",
  timestamp: 1700000000,
  method: "POST",
  path: "/api/py/runs",
  user: "ana@example.com",
};
const expected = "6bf488cdcdb0b58f6291c6670df8b584325774b2a919cc7fa096a00646d332c0";

test("signature matches the shared test vector", () => {
  assert.equal(internalAuthSignature(vector), expected);
});

test("method is upper-cased before signing", () => {
  assert.equal(internalAuthSignature({ ...vector, method: "post" }), expected);
});

test("headers follow the v1.<ts>.<hex> format", () => {
  assert.deepEqual(internalAuthHeaders(vector), {
    "X-Auth-User": "ana@example.com",
    "X-Internal-Auth": `v1.1700000000.${expected}`,
  });
});

test("any field change changes the signature", () => {
  for (const change of [{ path: "/api/py/runs/x" }, { user: "bob@example.com" }, { timestamp: 1700000001 }, { secret: "x" }]) {
    assert.notEqual(internalAuthSignature({ ...vector, ...change }), expected);
  }
});

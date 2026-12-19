"""Internal request signing between the Next.js proxy and this API (docs/internal-auth.md).

Pure functions, no framework imports, so the TypeScript side can be cross-checked
against the same test vectors.

Header format: ``X-Internal-Auth: v1.<unix_ts>.<hex>`` where ``<hex>`` is
HMAC-SHA256(key=secret, msg=f"{unix_ts}.{METHOD}.{path}.{user}"), all UTF-8.
"""

from __future__ import annotations

import hashlib
import hmac

SCHEME = "v1"
MAX_SKEW_S = 300
_HEX = frozenset("0123456789abcdefABCDEF")


class AuthError(Exception):
    """The request is not authenticated. The message is safe to log, never to return."""


def sign(secret: str, ts: int, method: str, path: str, user: str) -> str:
    """Hex HMAC-SHA256 of ``f"{ts}.{METHOD}.{path}.{user}"`` keyed with ``secret``."""
    message = f"{ts}.{method.upper()}.{path}.{user}"
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def make_header(secret: str, ts: int, method: str, path: str, user: str) -> str:
    """The ``X-Internal-Auth`` value (used by tests and any Python client)."""
    return f"{SCHEME}.{ts}.{sign(secret, ts, method, path, user)}"


def verify(
    header: str | None,
    *,
    secret: str,
    method: str,
    path: str,
    user: str | None,
    now: float,
    max_skew_s: int = MAX_SKEW_S,
) -> str:
    """Check an ``X-Internal-Auth`` header; return the authenticated user or raise `AuthError`.

    The signature is compared in constant time. ``secret`` must be non-empty: an empty
    key would make signatures forgeable, so the caller must fail closed before this.
    """
    if not secret:
        raise ValueError("secret must not be empty")
    if not header:
        raise AuthError("missing X-Internal-Auth header")
    if not user:
        raise AuthError("missing X-Auth-User header")
    parts = header.split(".")
    if len(parts) != 3 or parts[0] != SCHEME:
        raise AuthError("malformed X-Internal-Auth header")
    _, ts_raw, signature = parts
    if not (ts_raw.isascii() and ts_raw.isdigit()):
        raise AuthError("malformed timestamp")
    if len(signature) != 64 or not all(c in _HEX for c in signature):
        raise AuthError("malformed signature")
    ts = int(ts_raw)
    if abs(now - ts) > max_skew_s:
        raise AuthError("timestamp outside the allowed window")
    expected = sign(secret, ts, method, path, user)
    if not hmac.compare_digest(expected, signature.lower()):
        raise AuthError("bad signature")
    return user

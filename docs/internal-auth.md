# Internal auth contract (Next.js → Python function)

Login is optional and off by default (`AUTH_ENABLED=false`): the demo works without it.

When `AUTH_ENABLED=true`:

1. The browser never calls `/api/py/*` directly. It calls the Next.js route handler
   `/api/proxy/<path>` which requires an Auth.js session (Microsoft Entra ID or GitHub).
2. The route handler forwards the request to `/api/py/<path>` on the same deployment,
   adding these headers:

   | Header | Value |
   |---|---|
   | `X-Auth-User` | the signed-in user's email (or provider id if no email) |
   | `X-Internal-Auth` | `v1.<unix_ts>.<hex>` |

   `<hex>` = HMAC-SHA256 with key `INTERNAL_API_SECRET` (UTF-8) over the UTF-8 string
   `f"{unix_ts}.{METHOD}.{path}.{user}"`, where `METHOD` is upper-case, `path` is the
   URL path starting with `/api/py` (no query string), and `user` is `X-Auth-User`.
3. FastAPI rejects every `/api/py/*` request except `GET /api/py/health` with **401**
   when the header is missing, malformed, the signature is wrong (constant-time compare),
   or `|now - unix_ts| > 300` seconds.
4. With auth on, rate limiting is keyed by user instead of IP (the daily budget stays global),
   and runs store `user_id` (the `X-Auth-User` value).

Both sides read `AUTH_ENABLED` and `INTERNAL_API_SECRET` from the environment.
`INTERNAL_API_SECRET` must be a long random value (e.g. `openssl rand -hex 32`).

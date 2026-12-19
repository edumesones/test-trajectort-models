# API contract additions

Extensions to [`api-contract.md`](api-contract.md), implemented in `api/index.py`.

| Method | Path | Body | Response |
|---|---|---|---|
| POST | `/api/py/runs/{id}/evaluations` | optional `{"judge_model": str \| null}` | `RunRecord` (201) with the new evaluation. Re-judges the stored trajectory without re-running the agent; `judge_model` overrides the configured judge for this call. 404 unknown run, 409 run has no trajectory (agent crashed), 429 rate limit. |

Notes on existing routes:

- `GET /api/py/runs?limit=` accepts `1 <= limit <= 200` (422 otherwise).
- 429 responses carry `Retry-After: 3600`. The limit is `RATE_LIMIT_PER_HOUR` runs per client
  IP per rolling hour (0 disables it), counted in the database, so it holds across serverless
  instances. Client IPs are stored only as `sha256(IP_HASH_SALT + ip)`.
- `RunRecord.evaluation` / `RunSummary.verdict` reflect the run's **latest** evaluation attempt.
  If that attempt failed, `evaluation` is `null` and `error` is `"Judge failed: <reason>"`.
  An agent failure takes precedence in `error` (`"Agent failed: ..."` or
  `"Agent stopped with an error: ..."`); errored trajectories are still judged.
- OpenAPI docs: `GET /api/py/docs`, schema at `GET /api/py/openapi.json`.


## Interactive docs

`/api/py/docs` and `/api/py/openapi.json` return 404 when `AUTH_ENABLED=true` or `EXPOSE_DOCS=false`; they are public only in open-demo mode.

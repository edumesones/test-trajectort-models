# API contract

FastAPI lives in `api/index.py`; every route is prefixed with `/api/py`.
In production Vercel serves it as a Python Function; in local dev Next.js rewrites
`/api/py/:path*` to `http://127.0.0.1:8000/api/py/:path*` (uvicorn).

JSON bodies are the Pydantic models in `src/trajectory_eval/schemas.py`.

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/api/py/health` | – | `{"status": "ok"}` |
| GET | `/api/py/agents` | – | `{"agents": ["react_demo", ...]}` |
| POST | `/api/py/runs` | `RunRequest` | `RunRecord` (201). Synchronous: runs agent, then judge, then persists. |
| GET | `/api/py/runs?limit=50` | – | `{"runs": RunSummary[]}` newest first |
| GET | `/api/py/runs/{id}` | – | `RunRecord` or 404 |

Errors: `{"detail": str}` with 400 (unknown agent), 404, 422 (validation), 429 (rate limit, per client IP).

A run whose agent or judge failed is still persisted and returned with `error` set;
`trajectory` / `evaluation` are present when they were produced.

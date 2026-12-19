"""Fire the same load at a deployed API to compare Fluid on/off in the Vercel Usage dashboard.

    uv run python -m benchmarks.fluid_cost.load https://<deployment>.vercel.app \
        --requests 50 --concurrency 5 --out load_fluid_on.json

Sends N `POST /api/py/runs` with a bounded concurrency and records per-request latency and
status. Every request runs the real agent + judge: it spends real tokens. The API rate-limits
per client IP (RATE_LIMIT_PER_HOUR, default 20/h): raise it on the deployment under test first.
If the API requires the internal HMAC auth (INTERNAL_API_SECRET, see docs/internal-auth.md),
either disable it on the throwaway test deployments or pass the headers with --header.
If the deployment has Vercel Deployment Protection on, pass a bypass token with
--protection-bypass (sent as the x-vercel-protection-bypass header).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import fmean, quantiles

import httpx

from benchmarks.fluid_cost.measure import DEFAULT_TASK


@dataclass
class RequestResult:
    index: int
    started_at: float  # seconds since the load started
    latency_s: float
    status: int | None
    error: str | None = None


async def _one(
    client: httpx.AsyncClient, sem: asyncio.Semaphore, i: int, t0: float, task: str
) -> RequestResult:
    async with sem:
        start = time.perf_counter()
        try:
            resp = await client.post("/api/py/runs", json={"task": task, "agent": "react_demo"})
            status, error = resp.status_code, None if resp.is_success else resp.text[:200]
        except httpx.HTTPError as exc:
            status, error = None, f"{type(exc).__name__}: {exc}"[:200]
        end = time.perf_counter()
    return RequestResult(i, start - t0, end - start, status, error)


async def run_load(
    base_url: str,
    *,
    requests: int,
    concurrency: int,
    task: str = DEFAULT_TASK,
    timeout_s: float = 90.0,
    headers: dict[str, str] | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> list[RequestResult]:
    sem = asyncio.Semaphore(concurrency)
    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    async with httpx.AsyncClient(
        base_url=base_url.rstrip("/"),
        timeout=timeout_s,
        limits=limits,
        headers=headers,
        transport=transport,
    ) as client:
        t0 = time.perf_counter()
        return list(
            await asyncio.gather(*(_one(client, sem, i, t0, task) for i in range(requests)))
        )


def summarize(results: list[RequestResult]) -> str:
    ok = [r.latency_s for r in results if r.status is not None and 200 <= r.status < 300]
    lines = [f"requests: {len(results)}, ok: {len(ok)}, failed: {len(results) - len(ok)}"]
    if len(ok) >= 2:
        q = quantiles(ok, n=100, method="inclusive")
        lines.append(f"latency s: mean {fmean(ok):.2f}  p50 {q[49]:.2f}  p95 {q[94]:.2f}")
    statuses: dict[str, int] = {}
    for r in results:
        statuses[str(r.status)] = statuses.get(str(r.status), 0) + 1
    lines.append(f"status codes: {statuses}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="POST N runs to a deployed trajectory-eval API.")
    p.add_argument("base_url", help="e.g. https://my-app.vercel.app")
    p.add_argument("--requests", type=int, default=20)
    p.add_argument("--concurrency", type=int, default=5)
    p.add_argument("--task", default=DEFAULT_TASK)
    p.add_argument("--timeout", type=float, default=90.0)
    p.add_argument("--protection-bypass", default=None)
    p.add_argument(
        "--header",
        action="append",
        default=[],
        metavar="NAME:VALUE",
        help="extra request header (repeatable), e.g. for the API's internal auth",
    )
    p.add_argument("--out", type=Path, default=None, help="write per-request JSON here")
    args = p.parse_args(argv)
    headers = dict(h.split(":", 1) for h in args.header)
    headers = {k.strip(): v.strip() for k, v in headers.items()}
    if args.protection_bypass:
        headers["x-vercel-protection-bypass"] = args.protection_bypass
    t0 = time.perf_counter()
    results = asyncio.run(
        run_load(
            args.base_url,
            requests=args.requests,
            concurrency=args.concurrency,
            task=args.task,
            timeout_s=args.timeout,
            headers=headers or None,
        )
    )
    print(summarize(results))
    print(f"total wall: {time.perf_counter() - t0:.1f} s", file=sys.stderr)
    if args.out:
        args.out.write_text(json.dumps([asdict(r) for r in results], indent=2))


if __name__ == "__main__":
    main()

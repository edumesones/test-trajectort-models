"""Smoke test: the simulated pipeline runs the real agent + judge code and waits are not CPU."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from benchmarks.fluid_cost.cost_model import PRICE_PRESETS
from benchmarks.fluid_cost.measure import MeasurementSet, run_measurements, write_outputs
from benchmarks.fluid_cost.report import build_report


def test_simulated_runs_are_mostly_waiting(tmp_path: Path) -> None:
    ms = run_measurements(runs=2, warmup=1, llm_latency_s=0.05, judge_latency_s=0.1, progress=False)
    measured = ms.measured
    assert len(measured) == 2
    for r in measured:
        assert r.error is None
        assert r.llm_calls == 3 and r.stop_reason == "final_answer" and r.verdict == "pass"
        assert r.wall_s >= 3 * 0.05 + 0.1
        assert r.cpu_process_s < r.wall_s

    out = tmp_path / "m.json"
    write_outputs(ms, out, tmp_path / "m.csv")
    again = MeasurementSet.from_json(json.loads(out.read_text()))
    assert [r.wall_s for r in again.runs] == [r.wall_s for r in ms.runs]

    args = argparse.Namespace(
        runs_per_day=200,
        days_per_month=30,
        window_hours=24,
        cpu_scale=1.0,
        max_concurrency=None,
        idle_tail_s=0.0,
        legacy_price_per_gb_hour=None,
        legacy_memory_gb=2.0,
        fluid_memory_gb=2.0,
        sensitivity=[200, 2000],
        preset="docs",
    )
    md = build_report(again, args, PRICE_PRESETS["docs"])
    assert "ESTIMATE" in md and "break-even" in md


def test_load_against_mock_transport() -> None:
    import asyncio

    import httpx

    from benchmarks.fluid_cost.load import run_load, summarize

    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(201, json={"id": "x"})

    results = asyncio.run(
        run_load(
            "https://api.test",
            requests=5,
            concurrency=2,
            transport=httpx.MockTransport(handler),
        )
    )
    assert seen == ["/api/py/runs"] * 5
    assert all(r.status == 201 for r in results)
    assert "ok: 5" in summarize(results)

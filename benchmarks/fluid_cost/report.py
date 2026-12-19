"""Measure (simulated by default) -> cost model -> table on stdout + results.md.

    uv run python -m benchmarks.fluid_cost.report                 # simulated upstream
    uv run python -m benchmarks.fluid_cost.report --real          # real keys, real latency
    uv run python -m benchmarks.fluid_cost.report --from-json path/to/measurements.json

The output is an ESTIMATE from a cost model fed with local measurements, not a measurement
of Vercel billing. See README.md for how to validate it on a real deployment.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path
from statistics import fmean, quantiles

from benchmarks.fluid_cost.cost_model import (
    PRICE_PRESETS,
    PRICING_NOTE,
    FluidPrices,
    Workload,
    break_even_legacy_price,
    fluid_monthly_cost,
    legacy_gb_hours,
    legacy_monthly_cost,
    workload_from_samples,
)
from benchmarks.fluid_cost.measure import (
    HERE,
    MeasurementSet,
    add_measure_args,
    run_measurements,
    write_outputs,
)


def _p(values: list[float], q: int) -> float:
    """q-th percentile (inclusive method); falls back to the value for tiny samples."""
    if len(values) < 2:
        return values[0]
    return quantiles(values, n=100, method="inclusive")[q - 1]


def _usd(x: float | None) -> str:
    if x is None:
        return "n/a"
    return f"${x:,.2f}" if x >= 1 else f"${x:.4f}"


def _table(header: list[str], rows: list[list[str]]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(out)


def build_report(ms: MeasurementSet, args: argparse.Namespace, prices: FluidPrices) -> str:
    runs = [r for r in ms.measured if r.error is None] or ms.measured
    if not runs:
        raise SystemExit("no measured runs")
    wall = [r.wall_s for r in runs]
    cpu = [r.cpu_process_s for r in runs]
    cpu_thread = [r.cpu_thread_s for r in runs]
    warm = [r for r in ms.runs if r.warmup]
    w = workload_from_samples(
        wall,
        cpu,
        runs_per_day=args.runs_per_day,
        days_per_month=args.days_per_month,
        window_hours=args.window_hours,
        cpu_scale=args.cpu_scale,
    )
    kw = {"max_concurrency": args.max_concurrency, "idle_tail_s": args.idle_tail_s}
    legacy_price: float | None = args.legacy_price_per_gb_hour

    def scenario(wl: Workload) -> list[str]:
        gbh = legacy_gb_hours(wl, args.legacy_memory_gb)
        leg = (
            None
            if legacy_price is None
            else legacy_monthly_cost(wl, args.legacy_memory_gb, legacy_price)
        )
        worst = fluid_monthly_cost(wl, prices, memory_gb=args.fluid_memory_gb, sharing=False, **kw)
        best = fluid_monthly_cost(wl, prices, memory_gb=args.fluid_memory_gb, sharing=True, **kw)
        be_worst = break_even_legacy_price(worst.total_usd, wl, args.legacy_memory_gb)
        be_best = break_even_legacy_price(best.total_usd, wl, args.legacy_memory_gb)
        ratio = (
            "n/a (set legacy price)"
            if leg is None
            else f"{leg / worst.total_usd:.1f}x / {leg / best.total_usd:.1f}x"
        )
        return [
            f"{wl.runs_per_day:,.0f}",
            f"{gbh:,.1f}",
            _usd(leg),
            f"{_usd(worst.total_usd)} (cpu {_usd(worst.cpu_usd)})",
            f"{_usd(best.total_usd)} (cpu {_usd(best.cpu_usd)})",
            f"${be_worst:.4f} / ${be_best:.4f}",
            ratio,
        ]

    per_run = _table(
        ["metric", "mean", "p50", "p95"],
        [
            ["wall-clock per run (s)"]
            + [f"{v:.2f}" for v in (fmean(wall), _p(wall, 50), _p(wall, 95))],
            ["CPU per run, process_time (ms)"]
            + [f"{v * 1000:.1f}" for v in (fmean(cpu), _p(cpu, 50), _p(cpu, 95))],
            ["CPU per run, thread_time (ms)"]
            + [
                f"{v * 1000:.1f}"
                for v in (fmean(cpu_thread), _p(cpu_thread, 50), _p(cpu_thread, 95))
            ],
            ["CPU-active % (cpu / wall)"]
            + [
                f"{v:.2%}"
                for v in (
                    fmean(r.cpu_active_fraction for r in runs),
                    _p([r.cpu_active_fraction for r in runs], 50),
                    _p([r.cpu_active_fraction for r in runs], 95),
                )
            ],
        ],
    )
    cost_header = [
        "runs/day",
        "legacy GB-h/month",
        "legacy $/month",
        "Fluid $/month, no sharing (worst)",
        "Fluid $/month, full sharing (best)",
        "break-even legacy $/GB-h (worst / best)",
        "legacy / Fluid (worst / best)",
    ]
    main_table = _table(cost_header, [scenario(w)])
    sens_rows = [scenario(w.with_runs_per_day(n)) for n in args.sensitivity]
    sens_table = _table(cost_header, sens_rows)

    # Per-run decomposition: Fluid (no sharing) beats legacy iff
    #   p_legacy * M_l * W  >  p_mem * M_f * W + p_cpu * C
    cpu_term = prices.cpu_per_hour * w.cpu_s / (w.wall_s * args.legacy_memory_gb)
    mem_term = prices.memory_per_gb_hour * args.fluid_memory_gb / args.legacy_memory_gb
    multiples = [1, 2, 5, 10]
    mult_rows = []
    for k in multiples:
        p_leg = k * prices.memory_per_gb_hour
        leg = legacy_monthly_cost(w, args.legacy_memory_gb, p_leg)
        worst = fluid_monthly_cost(w, prices, memory_gb=args.fluid_memory_gb, sharing=False, **kw)
        mult_rows.append(
            [f"{k}x Fluid memory rate = ${p_leg:.4f}", _usd(leg), f"{leg / worst.total_usd:.2f}x"]
        )
    mult_table = _table(
        ["hypothetical legacy $/GB-h", "legacy $/month", "legacy / Fluid (worst)"], mult_rows
    )

    cfg = ms.config
    if ms.mode == "simulated":
        upstream = (
            f"simulated upstream (httpx.MockTransport): LLM {cfg['llm_latency_s']} s/call "
            f"x 3 calls (tool, tool, answer), Raven judge {cfg['judge_latency_s']} s"
        )
    else:
        upstream = f"REAL upstream: agent {cfg.get('agent_model')}, judge {cfg.get('judge_model')}"
    errors = sum(1 for r in ms.measured if r.error)
    warm_txt = (
        f"{len(warm)} warm-up run(s) excluded: wall {fmean(r.wall_s for r in warm):.2f} s, "
        f"CPU {fmean(r.cpu_process_s for r in warm) * 1000:.0f} ms (imports, first-use init)"
        if warm
        else "no warm-up run"
    )
    legacy_txt = (
        f"${legacy_price}/GB-h (user-supplied; verify)"
        if legacy_price is not None
        else "NOT SET (pass --legacy-price-per-gb-hour; look it up, it is not assumed here)"
    )
    conc = "unlimited" if args.max_concurrency is None else str(args.max_concurrency)
    return f"""# Fluid compute vs legacy serverless: cost estimate for one agent run + judge

> ESTIMATE, not a measurement of Vercel billing. Local CPU/wall measurements are fed into a
> cost model with list prices. {PRICING_NOTE}

## Measurement ({ms.mode}, {len(runs)} runs{f", {errors} with errors" if errors else ""})

- Workload: `ReactDemoAgent.run()` + `RavenJudge.evaluate()`, in-process, sequential.
- Upstream: {upstream}.
- Task: "{cfg["task"]}"
- {warm_txt}.
- CPU clock: `time.process_time()` (user+sys, all threads); `thread_time()` shown as cross-check.
- Python {cfg["python"]} on {cfg["platform"]}; peak RSS {cfg.get("peak_rss_mb", "?")} MB.

{per_run}

## Monthly cost ({args.days_per_month:g} days/month)

{main_table}

Sensitivity to traffic (same per-run measurements):

{sens_table}

How to read it:
- **no sharing (worst)**: every run keeps its own instance alive for its whole wall time, so
  Fluid memory-hours equal legacy GB-hours; Fluid only wins on the price per GB-h, minus CPU.
- **full sharing (best)**: Poisson arrivals over a {args.window_hours:g} h/day window, one
  instance absorbs all overlapping runs (concurrency cap: {conc}); memory is billed only while
  >= 1 run is in flight. At low traffic runs rarely overlap, so best ~= worst; sharing matters
  as runs/day x wall-time grows.
- **break-even**: the legacy $/GB-h above which Fluid is cheaper. Per run, with no sharing:
  legacy wins only if p_legacy < p_mem x (M_fluid/M_legacy) + p_cpu x (CPU/wall) / M_legacy
  = {mem_term:.4f} + {cpu_term:.5f} = **${mem_term + cpu_term:.4f}/GB-h**. The CPU term is tiny
  because the run is CPU-active only {w.cpu_active_fraction:.2%} of the time.

Legacy price scenarios (multiples of the Fluid memory rate, NOT real prices):

{mult_table}

## Assumptions and parameters

- Runs/day {args.runs_per_day:g}; {args.days_per_month:g} days/month; arrival window
  {args.window_hours:g} h/day (Poisson).
- Legacy: {args.legacy_memory_gb:g} GB x wall-clock; price {legacy_txt}.
- Fluid prices preset `{args.preset}`: CPU ${prices.cpu_per_hour}/h, memory
  ${prices.memory_per_gb_hour}/GB-h ({prices.source}); provisioned memory
  {args.fluid_memory_gb:g} GB (Standard).
- CPU scale factor local -> Vercel vCPU: {args.cpu_scale:g}. Idle tail billed after the last
  request: {args.idle_tail_s:g} s (unverified, default 0).
- Not modelled (same or similar in both models, or unknown): invocation fees, data transfer,
  cold starts, billing granularity/minimums, Postgres write time (extra I/O wait, which favours
  Fluid), FastAPI overhead, TLS/socket CPU in simulated mode (use `--real`).
- Python on Fluid shares one instance across concurrent requests (FastAPI sync endpoints run in
  a thread pool); CPU-bound bits serialize on the GIL, irrelevant at a few % CPU.
"""


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Legacy vs Fluid cost estimate for this workload.")
    add_measure_args(p)
    p.add_argument("--from-json", type=Path, help="reuse measurements instead of measuring")
    p.add_argument("--measurements-out", type=Path, default=HERE / "measurements.json")
    p.add_argument("--out-md", type=Path, default=HERE / "results.md")
    p.add_argument("--runs-per-day", type=float, default=200)
    p.add_argument("--days-per-month", type=float, default=30)
    p.add_argument("--window-hours", type=float, default=24, help="daily arrival window (h)")
    p.add_argument(
        "--sensitivity",
        type=lambda s: [float(x) for x in s.split(",")],
        default=[200, 2_000, 20_000, 200_000],
        help="comma-separated runs/day for the sensitivity table",
    )
    p.add_argument("--legacy-memory-gb", type=float, default=2.0)
    p.add_argument("--fluid-memory-gb", type=float, default=2.0)
    p.add_argument(
        "--legacy-price-per-gb-hour",
        type=float,
        default=None,
        help="legacy $/GB-h; no default on purpose: verify it in Vercel's pricing docs",
    )
    p.add_argument("--preset", choices=sorted(PRICE_PRESETS), default="docs")
    p.add_argument("--cpu-price-per-hour", type=float, help="override the preset CPU price")
    p.add_argument("--memory-price-per-gb-hour", type=float, help="override preset memory price")
    p.add_argument("--max-concurrency", type=int, default=None, help="per-instance cap")
    p.add_argument("--idle-tail-s", type=float, default=0.0)
    p.add_argument("--cpu-scale", type=float, default=1.0)
    args = p.parse_args(argv)

    prices = PRICE_PRESETS[args.preset]
    if args.cpu_price_per_hour is not None:
        prices = replace(prices, cpu_per_hour=args.cpu_price_per_hour, source="user-supplied")
    if args.memory_price_per_gb_hour is not None:
        prices = replace(
            prices, memory_per_gb_hour=args.memory_price_per_gb_hour, source="user-supplied"
        )

    if args.from_json:
        ms = MeasurementSet.from_json(json.loads(args.from_json.read_text()))
    else:
        ms = run_measurements(
            runs=args.runs,
            warmup=args.warmup,
            real=args.real,
            llm_latency_s=args.llm_latency,
            judge_latency_s=args.judge_latency,
            task=args.task,
        )
        write_outputs(ms, args.measurements_out, None)

    md = build_report(ms, args, prices)
    args.out_md.write_text(md)
    print(md)
    print(f"wrote {args.out_md}", file=sys.stderr)


if __name__ == "__main__":
    main()

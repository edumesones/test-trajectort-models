# Fluid compute vs legacy serverless: cost estimate for one agent run + judge

> ESTIMATE, not a measurement of Vercel billing. Local CPU/wall measurements are fed into a
> cost model with list prices. Prices are labelled defaults from Vercel docs/blog (they conflict and vary by region); verify at vercel.com/docs/fluid-compute/pricing.

## Measurement (simulated, 10 runs)

- Workload: `ReactDemoAgent.run()` + `RavenJudge.evaluate()`, in-process, sequential.
- Upstream: simulated upstream (httpx.MockTransport): LLM 1.2 s/call x 3 calls (tool, tool, answer), Raven judge 2.0 s.
- Task: "How much does the Team plan cost per year for 5 users if we pay annually? Show the calculation."
- 1 warm-up run(s) excluded: wall 5.62 s, CPU 20 ms (imports, first-use init).
- CPU clock: `time.process_time()` (user+sys, all threads); `thread_time()` shown as cross-check.
- Python 3.13.18 on Linux-6.18.44-fc-v3140-x86_64-with-glibc2.39; peak RSS 58.2 MB.

| metric | mean | p50 | p95 |
|---|---|---|---|
| wall-clock per run (s) | 5.61 | 5.61 | 5.61 |
| CPU per run, process_time (ms) | 5.8 | 5.5 | 7.2 |
| CPU per run, thread_time (ms) | 5.8 | 5.5 | 7.2 |
| CPU-active % (cpu / wall) | 0.10% | 0.10% | 0.13% |

## Monthly cost (30 days/month)

| runs/day | legacy GB-h/month | legacy $/month | Fluid $/month, no sharing (worst) | Fluid $/month, full sharing (best) | break-even legacy $/GB-h (worst / best) | legacy / Fluid (worst / best) |
|---|---|---|---|---|---|---|
| 200 | 18.7 | $3.36 | $0.3441 (cpu $0.0021) | $0.3419 (cpu $0.0021) | $0.0184 / $0.0183 | 9.8x / 9.8x |

Sensitivity to traffic (same per-run measurements):

| runs/day | legacy GB-h/month | legacy $/month | Fluid $/month, no sharing (worst) | Fluid $/month, full sharing (best) | break-even legacy $/GB-h (worst / best) | legacy / Fluid (worst / best) |
|---|---|---|---|---|---|---|
| 200 | 18.7 | $3.36 | $0.3441 (cpu $0.0021) | $0.3419 (cpu $0.0021) | $0.0184 / $0.0183 | 9.8x / 9.8x |
| 2,000 | 186.9 | $33.64 | $3.44 (cpu $0.0213) | $3.23 (cpu $0.0213) | $0.0184 / $0.0173 | 9.8x / 10.4x |
| 20,000 | 1,868.7 | $336.37 | $34.41 (cpu $0.2134) | $19.37 (cpu $0.2134) | $0.0184 / $0.0104 | 9.8x / 17.4x |
| 200,000 | 18,687.3 | $3,363.71 | $344.11 (cpu $2.13) | $28.49 (cpu $2.13) | $0.0184 / $0.0015 | 9.8x / 118.1x |

How to read it:
- **no sharing (worst)**: every run keeps its own instance alive for its whole wall time, so
  Fluid memory-hours equal legacy GB-hours; Fluid only wins on the price per GB-h, minus CPU.
- **full sharing (best)**: Poisson arrivals over a 24 h/day window, one
  instance absorbs all overlapping runs (concurrency cap: unlimited); memory is billed only while
  >= 1 run is in flight. At low traffic runs rarely overlap, so best ~= worst; sharing matters
  as runs/day x wall-time grows.
- **break-even**: the legacy $/GB-h above which Fluid is cheaper. Per run, with no sharing:
  legacy wins only if p_legacy < p_mem x (M_fluid/M_legacy) + p_cpu x (CPU/wall) / M_legacy
  = 0.0183 + 0.00011 = **$0.0184/GB-h**. The CPU term is tiny
  because the run is CPU-active only 0.10% of the time.

Legacy price scenarios (multiples of the Fluid memory rate, NOT real prices):

| hypothetical legacy $/GB-h | legacy $/month | legacy / Fluid (worst) |
|---|---|---|
| 1x Fluid memory rate = $0.0183 | $0.3420 | 0.99x |
| 2x Fluid memory rate = $0.0366 | $0.6840 | 1.99x |
| 5x Fluid memory rate = $0.0915 | $1.71 | 4.97x |
| 10x Fluid memory rate = $0.1830 | $3.42 | 9.94x |

## Assumptions and parameters

- Runs/day 200; 30 days/month; arrival window
  24 h/day (Poisson).
- Legacy: 2 GB x wall-clock; price $0.18/GB-h (user-supplied; verify).
- Fluid prices preset `docs`: CPU $0.221/h, memory
  $0.0183/GB-h (Vercel Fluid pricing docs worked example (verify; region-dependent)); provisioned memory
  2 GB (Standard).
- CPU scale factor local -> Vercel vCPU: 1. Idle tail billed after the last
  request: 0 s (unverified, default 0).
- Not modelled (same or similar in both models, or unknown): invocation fees, data transfer,
  cold starts, billing granularity/minimums, Postgres write time (extra I/O wait, which favours
  Fluid), FastAPI overhead, TLS/socket CPU in simulated mode (use `--real`).
- Python on Fluid shares one instance across concurrent requests (FastAPI sync endpoints run in
  a thread pool); CPU-bound bits serialize on the GIL, irrelevant at a few % CPU.

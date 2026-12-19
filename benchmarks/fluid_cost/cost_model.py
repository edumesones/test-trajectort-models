"""Pure cost model: legacy serverless (GB x wall-clock) vs Vercel Fluid compute (Active CPU).

Every price is a parameter. The defaults are the figures found in Vercel's docs/blog, which
conflict with each other and vary by region: VERIFY at
https://vercel.com/docs/fluid-compute/pricing before quoting any number.

Billing models (per month):

* Legacy:  memory_GB x wall_clock_hours x legacy_price_per_GB_hour
  (each invocation owns its instance for its whole wall-clock time, waits included).
* Fluid:   active_CPU_hours x cpu_price_per_hour
         + provisioned_memory_GB x instance_alive_hours x memory_price_per_GB_hour
  (CPU is not billed while the code waits on I/O; one instance serves concurrent requests,
  so memory-hours are shared by overlapping runs).

Instance alive time (the only part that depends on traffic shape) is reported as two bounds:

* ``no_sharing`` (worst case): every run keeps one instance alive for its whole wall time,
  i.e. alive_hours = N x W. This is also exactly the legacy billing basis.
* ``full_sharing`` (best case for the given arrival pattern): runs arrive as a Poisson process
  spread over an active window of ``window_hours`` per day and one instance absorbs every
  overlapping run. Memory is then billed only while at least one run is in flight. For an
  M/G/inf system the number of runs in flight L is Poisson(lambda x W) at any instant
  (insensitive to the wall-time distribution, only its mean matters), so the alive fraction is
  P(L >= 1) = 1 - exp(-lambda x W). With a per-instance concurrency cap ``c`` the expected
  number of alive instances is E[ceil(L / c)] (perfect packing, no scale-up delays).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace
from statistics import fmean

__all__ = [
    "PRICE_PRESETS",
    "PRICING_NOTE",
    "CostBreakdown",
    "FluidPrices",
    "Workload",
    "break_even_legacy_price",
    "expected_alive_instances",
    "fluid_monthly_cost",
    "instance_alive_hours_per_day",
    "legacy_gb_hours",
    "legacy_monthly_cost",
    "workload_from_samples",
]

PRICING_NOTE = (
    "Prices are labelled defaults from Vercel docs/blog (they conflict and vary by region); "
    "verify at vercel.com/docs/fluid-compute/pricing."
)


@dataclass(frozen=True)
class FluidPrices:
    """Fluid compute unit prices (USD). ``source`` says where the figure came from."""

    cpu_per_hour: float
    memory_per_gb_hour: float
    source: str


# Two presets, both from Vercel material found while preparing this benchmark:
# - "docs": the worked example in the Fluid pricing docs (CPU $0.221/h, memory $0.0183/GB-h).
# - "blog": Vercel blog, memory $0.0106/GB-h and "Standard machine (1 vCPU, 2 GB) at 100%
#   active CPU ~= $0.149/h". The CPU-only rate is DERIVED here by assuming that $0.149/h
#   includes the 2 GB of memory: 0.149 - 2 x 0.0106 = 0.1278 $/h. That is an inference.
PRICE_PRESETS: dict[str, FluidPrices] = {
    "docs": FluidPrices(
        cpu_per_hour=0.221,
        memory_per_gb_hour=0.0183,
        source="Vercel Fluid pricing docs worked example (verify; region-dependent)",
    ),
    "blog": FluidPrices(
        cpu_per_hour=round(0.149 - 2 * 0.0106, 4),
        memory_per_gb_hour=0.0106,
        source="Vercel blog: $0.0106/GB-h; CPU derived from $0.149/h Standard 1 vCPU/2 GB (verify)",
    ),
}


@dataclass(frozen=True)
class Workload:
    """Per-run resource usage plus traffic. Times are seconds per run (means)."""

    wall_s: float
    cpu_s: float
    runs_per_day: float = 200.0
    days_per_month: float = 30.0
    window_hours: float = 24.0  # runs arrive uniformly at random within this daily window

    def __post_init__(self) -> None:
        if self.wall_s <= 0 or self.cpu_s < 0:
            raise ValueError("wall_s must be > 0 and cpu_s >= 0")
        if self.runs_per_day < 0 or self.days_per_month <= 0:
            raise ValueError("runs_per_day must be >= 0 and days_per_month > 0")
        if not 0 < self.window_hours <= 24:
            raise ValueError("window_hours must be in (0, 24]")

    @property
    def runs_per_month(self) -> float:
        return self.runs_per_day * self.days_per_month

    @property
    def cpu_active_fraction(self) -> float:
        return self.cpu_s / self.wall_s

    def with_runs_per_day(self, runs_per_day: float) -> Workload:
        return replace(self, runs_per_day=runs_per_day)


def workload_from_samples(
    wall_s: Sequence[float],
    cpu_s: Sequence[float],
    *,
    runs_per_day: float = 200.0,
    days_per_month: float = 30.0,
    window_hours: float = 24.0,
    cpu_scale: float = 1.0,
) -> Workload:
    """Build a `Workload` from measured per-run samples (means; costs are linear in them).

    ``cpu_scale`` rescales locally measured CPU to Vercel's vCPU (e.g. 1.5 if you believe a
    Vercel vCPU is 1.5x slower than your laptop core). It is a guess knob, default 1.
    """
    if not wall_s or len(wall_s) != len(cpu_s):
        raise ValueError("need the same, non-zero number of wall and CPU samples")
    return Workload(
        wall_s=fmean(wall_s),
        cpu_s=fmean(cpu_s) * cpu_scale,
        runs_per_day=runs_per_day,
        days_per_month=days_per_month,
        window_hours=window_hours,
    )


# --------------------------------------------------------------------------- legacy


def legacy_gb_hours(w: Workload, memory_gb: float) -> float:
    """Monthly GB-hours under the legacy model (price-independent)."""
    return memory_gb * w.runs_per_month * w.wall_s / 3600.0


def legacy_monthly_cost(w: Workload, memory_gb: float, price_per_gb_hour: float) -> float:
    return legacy_gb_hours(w, memory_gb) * price_per_gb_hour


# --------------------------------------------------------------------------- fluid


def expected_alive_instances(mean_in_flight: float, max_concurrency: int | None = None) -> float:
    """E[ceil(L / c)] for L ~ Poisson(mean_in_flight); c=None means unlimited (= P(L >= 1))."""
    if mean_in_flight < 0:
        raise ValueError("mean_in_flight must be >= 0")
    if mean_in_flight == 0:
        return 0.0
    if max_concurrency is None:
        return -math.expm1(-mean_in_flight)
    if max_concurrency < 1:
        raise ValueError("max_concurrency must be >= 1")
    if max_concurrency == 1:
        return mean_in_flight
    # Sum the Poisson pmf until the tail is negligible.
    upper = int(mean_in_flight + 12 * math.sqrt(mean_in_flight) + 20)
    pmf = math.exp(-mean_in_flight)
    total = 0.0
    for k in range(1, upper + 1):
        pmf *= mean_in_flight / k
        total += math.ceil(k / max_concurrency) * pmf
    return total


def instance_alive_hours_per_day(
    w: Workload,
    *,
    sharing: bool,
    max_concurrency: int | None = None,
    idle_tail_s: float = 0.0,
) -> float:
    """Instance-hours per day that are billed for provisioned memory.

    ``idle_tail_s`` models time an instance stays alive (and billed) after its last request;
    whether/how Vercel bills that is not confirmed, so it defaults to 0 (verify).
    """
    hold_s = w.wall_s + idle_tail_s
    if not sharing:
        return w.runs_per_day * hold_s / 3600.0
    window_s = w.window_hours * 3600.0
    arrival_rate = w.runs_per_day / window_s  # runs per second inside the window
    return w.window_hours * expected_alive_instances(arrival_rate * hold_s, max_concurrency)


@dataclass(frozen=True)
class CostBreakdown:
    cpu_usd: float
    memory_usd: float
    alive_hours: float
    cpu_hours: float

    @property
    def total_usd(self) -> float:
        return self.cpu_usd + self.memory_usd


def fluid_monthly_cost(
    w: Workload,
    prices: FluidPrices,
    *,
    memory_gb: float = 2.0,
    sharing: bool,
    max_concurrency: int | None = None,
    idle_tail_s: float = 0.0,
) -> CostBreakdown:
    cpu_hours = w.runs_per_month * w.cpu_s / 3600.0
    alive_hours = (
        instance_alive_hours_per_day(
            w, sharing=sharing, max_concurrency=max_concurrency, idle_tail_s=idle_tail_s
        )
        * w.days_per_month
    )
    return CostBreakdown(
        cpu_usd=cpu_hours * prices.cpu_per_hour,
        memory_usd=memory_gb * alive_hours * prices.memory_per_gb_hour,
        alive_hours=alive_hours,
        cpu_hours=cpu_hours,
    )


def break_even_legacy_price(fluid_cost_usd: float, w: Workload, legacy_memory_gb: float) -> float:
    """Legacy $/GB-h at which legacy costs exactly ``fluid_cost_usd``.

    Fluid is cheaper whenever the real legacy GB-hour price is above this value.
    """
    gbh = legacy_gb_hours(w, legacy_memory_gb)
    if gbh == 0:
        return math.inf
    return fluid_cost_usd / gbh

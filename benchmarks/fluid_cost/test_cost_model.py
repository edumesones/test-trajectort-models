"""Unit tests for the pure cost model (no network, no Vercel)."""

from __future__ import annotations

import math
import random

import pytest

from benchmarks.fluid_cost.cost_model import (
    PRICE_PRESETS,
    FluidPrices,
    Workload,
    break_even_legacy_price,
    expected_alive_instances,
    fluid_monthly_cost,
    instance_alive_hours_per_day,
    legacy_gb_hours,
    legacy_monthly_cost,
    workload_from_samples,
)

PRICES = FluidPrices(cpu_per_hour=0.2, memory_per_gb_hour=0.01, source="test")


def test_legacy_matches_vercel_docs_example() -> None:
    # Vercel legacy docs: 1M invocations x 1 s at "1.7 GB" ~= 479.87 GB-h. The exact figure
    # comes out with 1769 MB (= 1.7275 GiB), i.e. the docs round the memory size in prose.
    w = Workload(wall_s=1.0, cpu_s=0.0, runs_per_day=1_000_000, days_per_month=1)
    assert legacy_gb_hours(w, 1769 / 1024) == pytest.approx(479.87, abs=0.01)


def test_legacy_cost_is_linear() -> None:
    w = Workload(wall_s=6.0, cpu_s=0.01, runs_per_day=200, days_per_month=30)
    # 6000 runs x 6 s = 10 h, x 2 GB = 20 GB-h
    assert legacy_gb_hours(w, 2.0) == pytest.approx(20.0)
    assert legacy_monthly_cost(w, 2.0, 0.5) == pytest.approx(10.0)


def test_fluid_no_sharing_hand_computed() -> None:
    w = Workload(wall_s=6.0, cpu_s=0.06, runs_per_day=200, days_per_month=30)
    c = fluid_monthly_cost(w, PRICES, memory_gb=2.0, sharing=False)
    assert c.cpu_hours == pytest.approx(6000 * 0.06 / 3600)  # 0.1 h
    assert c.cpu_usd == pytest.approx(0.1 * 0.2)
    assert c.alive_hours == pytest.approx(10.0)
    assert c.memory_usd == pytest.approx(2.0 * 10.0 * 0.01)
    assert c.total_usd == pytest.approx(0.02 + 0.2)


def test_sharing_never_costs_more_and_converges_at_low_traffic() -> None:
    w = Workload(wall_s=6.0, cpu_s=0.01, runs_per_day=200)
    worst = instance_alive_hours_per_day(w, sharing=False)
    best = instance_alive_hours_per_day(w, sharing=True)
    assert best <= worst
    # lambda*W = 200/86400*6 ~= 0.014: overlaps are rare, so best ~= worst (within 1%).
    assert best == pytest.approx(worst, rel=0.01)


def test_sharing_saturates_at_window_length_with_unlimited_concurrency() -> None:
    w = Workload(wall_s=6.0, cpu_s=0.0, runs_per_day=1_000_000, window_hours=8)
    assert instance_alive_hours_per_day(w, sharing=True) == pytest.approx(8.0)


def test_cpu_cost_independent_of_sharing() -> None:
    w = Workload(wall_s=5.0, cpu_s=0.05, runs_per_day=50_000)
    a = fluid_monthly_cost(w, PRICES, sharing=False)
    b = fluid_monthly_cost(w, PRICES, sharing=True)
    assert a.cpu_usd == pytest.approx(b.cpu_usd)
    assert b.memory_usd < a.memory_usd


@pytest.mark.parametrize("mean", [0.0, 0.01, 0.5, 3.0, 40.0])
def test_expected_alive_instances_limits(mean: float) -> None:
    unlimited = expected_alive_instances(mean)
    assert unlimited == pytest.approx(1 - math.exp(-mean))
    assert expected_alive_instances(mean, 1) == pytest.approx(mean)  # no sharing
    # Huge cap behaves like unlimited; a cap in between is bracketed by the two.
    assert expected_alive_instances(mean, 10_000) == pytest.approx(unlimited, abs=1e-9)
    mid = expected_alive_instances(mean, 4)
    assert unlimited - 1e-12 <= mid <= mean + 1e-12


def test_expected_alive_instances_matches_monte_carlo() -> None:
    rng = random.Random(0)
    mean, cap, n = 6.0, 4, 50_000

    def poisson(lam: float) -> int:  # Knuth; fine for small lambda
        limit, k, p = math.exp(-lam), 0, 1.0
        while True:
            p *= rng.random()
            if p <= limit:
                return k
            k += 1

    mc = sum(math.ceil(poisson(mean) / cap) for _ in range(n)) / n
    assert expected_alive_instances(mean, cap) == pytest.approx(mc, rel=0.02)


def test_idle_tail_increases_alive_time() -> None:
    w = Workload(wall_s=6.0, cpu_s=0.0, runs_per_day=200)
    base = instance_alive_hours_per_day(w, sharing=False)
    tail = instance_alive_hours_per_day(w, sharing=False, idle_tail_s=6.0)
    assert tail == pytest.approx(2 * base)


def test_break_even_price_equalises_costs() -> None:
    w = Workload(wall_s=6.0, cpu_s=0.06, runs_per_day=200)
    fluid = fluid_monthly_cost(w, PRICES, memory_gb=2.0, sharing=False).total_usd
    p = break_even_legacy_price(fluid, w, 2.0)
    assert legacy_monthly_cost(w, 2.0, p) == pytest.approx(fluid)
    # Same memory size, no sharing: break-even = memory rate + CPU rate x CPU fraction / GB.
    assert p == pytest.approx(0.01 + 0.2 * 0.01 / 2.0)


def test_workload_from_samples_means_and_scale() -> None:
    w = workload_from_samples([4.0, 6.0], [0.01, 0.03], cpu_scale=2.0, runs_per_day=10)
    assert w.wall_s == pytest.approx(5.0)
    assert w.cpu_s == pytest.approx(0.04)
    assert w.cpu_active_fraction == pytest.approx(0.008)
    with pytest.raises(ValueError):
        workload_from_samples([], [])


def test_workload_validation() -> None:
    with pytest.raises(ValueError):
        Workload(wall_s=0, cpu_s=0)
    with pytest.raises(ValueError):
        Workload(wall_s=1, cpu_s=0, window_hours=25)


def test_presets_are_labelled() -> None:
    assert PRICE_PRESETS["docs"].cpu_per_hour == 0.221
    assert PRICE_PRESETS["docs"].memory_per_gb_hour == 0.0183
    assert PRICE_PRESETS["blog"].memory_per_gb_hour == 0.0106
    assert PRICE_PRESETS["blog"].cpu_per_hour == pytest.approx(0.149 - 2 * 0.0106)
    assert all("verify" in p.source for p in PRICE_PRESETS.values())

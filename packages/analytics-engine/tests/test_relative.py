from datetime import date, timedelta

import pytest
from analytics_engine.calculators.relative import relative_performance


def _daily(start: date, days: int, annual: float, base: float = 100.0):
    dates = [start + timedelta(days=i) for i in range(days)]
    navs = [base * (1 + annual) ** (i / 365.25) for i in range(days)]
    return dates, navs


def test_fund_beating_benchmark():
    fd, fn = _daily(date(2020, 1, 1), 1100, 0.12)
    bd, bn = _daily(date(2020, 1, 1), 1100, 0.10)
    r = relative_performance(fd, fn, bd, bn)
    assert r is not None
    assert r.fund_cagr == pytest.approx(0.12)
    assert r.benchmark_cagr == pytest.approx(0.10)
    assert r.excess_return == pytest.approx(0.02)
    assert r.beat_benchmark is True
    assert r.observations == 1100


def test_fund_trailing_benchmark():
    fd, fn = _daily(date(2020, 1, 1), 1100, 0.08)
    bd, bn = _daily(date(2020, 1, 1), 1100, 0.10)
    r = relative_performance(fd, fn, bd, bn)
    assert r is not None
    assert r.excess_return == pytest.approx(-0.02)
    assert r.beat_benchmark is False


def test_only_the_common_period_is_compared():
    # The fund doubles during 2020 and then goes flat. The benchmark only starts in 2021.
    start = date(2020, 1, 1)
    fund_dates = [start + timedelta(days=i) for i in range(1096)]
    fund_navs = [
        100 + i * (100 / 366) if fund_dates[i] < date(2021, 1, 1) else 200.0
        for i in range(1096)
    ]
    bench_dates, bench_navs = _daily(date(2021, 1, 1), 730, 0.10)
    r = relative_performance(fund_dates, fund_navs, bench_dates, bench_navs)
    assert r is not None
    assert r.start_date == date(2021, 1, 1)
    assert r.fund_cagr == pytest.approx(0.0, abs=1e-9)
    assert r.benchmark_cagr == pytest.approx(0.10, abs=1e-9)
    assert r.excess_return == pytest.approx(-0.10, abs=1e-9)


def test_benchmark_missing_some_dates_uses_shared_dates_only():
    fd, fn = _daily(date(2020, 1, 1), 800, 0.12)
    bd, bn = _daily(date(2020, 1, 1), 800, 0.10)
    keep = [i for i in range(800) if i % 3 != 0 or i == 0 or i == 799]
    bd = [bd[i] for i in keep]
    bn = [bn[i] for i in keep]
    r = relative_performance(fd, fn, bd, bn)
    assert r is not None
    assert r.observations == len(keep)
    assert r.excess_return == pytest.approx(0.02)


def test_common_period_too_short_gives_none():
    fd, fn = _daily(date(2020, 1, 1), 100, 0.12)
    bd, bn = _daily(date(2020, 1, 1), 100, 0.10)
    assert relative_performance(fd, fn, bd, bn) is None


def test_no_overlap_gives_none():
    fd, fn = _daily(date(2018, 1, 1), 500, 0.12)
    bd, bn = _daily(date(2022, 1, 1), 500, 0.10)
    assert relative_performance(fd, fn, bd, bn) is None


def test_min_days_can_be_lowered():
    fd, fn = _daily(date(2020, 1, 1), 100, 0.12)
    bd, bn = _daily(date(2020, 1, 1), 100, 0.10)
    assert relative_performance(fd, fn, bd, bn, min_days=30) is not None


def test_relative_performance_validates_inputs():
    fd, fn = _daily(date(2020, 1, 1), 400, 0.12)
    with pytest.raises(ValueError, match="same length"):
        relative_performance(fd, fn[:-1], fd, fn)
    with pytest.raises(ValueError, match="positive"):
        relative_performance(fd, fn, fd, [0.0] + fn[1:])

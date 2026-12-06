"""Fund return compared with a benchmark over the same period."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from analytics_engine.calculators._common import validate_dated_series
from analytics_engine.calculators.cagr import cagr


@dataclass(frozen=True)
class RelativePerformance:
    start_date: date  # first date both series have data
    end_date: date  # last date both series have data
    years: float
    fund_cagr: float  # decimal
    benchmark_cagr: float  # decimal
    excess_return: float  # fund_cagr - benchmark_cagr, in decimal (0.02 = 2 points a year)
    observations: int  # number of dates both series share

    @property
    def beat_benchmark(self) -> bool:
        return self.excess_return > 0


def relative_performance(
    fund_dates: list[date],
    fund_navs: list[float],
    benchmark_dates: list[date],
    benchmark_navs: list[float],
    min_days: int = 360,
) -> RelativePerformance | None:
    """
    Compare a fund with a benchmark on their common period.

    Only dates present in both series are used. Both CAGRs run from the first
    shared date to the last shared date, so the two numbers always describe the
    same stretch of time.

    Args:
        fund_dates, fund_navs: The fund's NAV history (dates strictly increasing).
        benchmark_dates, benchmark_navs: The benchmark's NAV or index history.
        min_days: Shortest common period, in days, worth annualizing. Default 360,
            about one year.

    Returns:
        A RelativePerformance, or None if there are fewer than two shared dates or
        the common period is shorter than min_days.

    Raises:
        ValueError: If either series is inconsistent.
    """
    validate_dated_series(fund_dates, fund_navs)
    validate_dated_series(benchmark_dates, benchmark_navs)

    benchmark_by_date = dict(zip(benchmark_dates, benchmark_navs))
    common = [
        (d, n, benchmark_by_date[d])
        for d, n in zip(fund_dates, fund_navs)
        if d in benchmark_by_date
    ]
    if len(common) < 2:
        return None

    start_date, fund_start, bench_start = common[0]
    end_date, fund_end, bench_end = common[-1]
    span_days = (end_date - start_date).days
    if span_days < min_days:
        return None

    years = span_days / 365.25
    fund_cagr = cagr(fund_start, fund_end, years)
    benchmark_cagr = cagr(bench_start, bench_end, years)

    return RelativePerformance(
        start_date=start_date,
        end_date=end_date,
        years=years,
        fund_cagr=fund_cagr,
        benchmark_cagr=benchmark_cagr,
        excess_return=fund_cagr - benchmark_cagr,
        observations=len(common),
    )

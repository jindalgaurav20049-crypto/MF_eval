"""Benchmark choice per fund category (see docs/benchmarks.md).

We do not have index values yet, so an index fund that tracks the same index stands
in as a PROXY. The API always says when a proxy is used. Categories without an entry
(debt, hybrid and others) get no benchmark: the app shows "not available" and never
substitutes a different one silently.
"""

from __future__ import annotations

from dataclasses import dataclass

from analytics_engine import RelativePerformance, relative_performance
from sqlalchemy.orm import Session

from app.db.models import Scheme
from app.services.fund_metrics import NavPoint, load_nav_series


@dataclass(frozen=True)
class BenchmarkChoice:
    label: str  # name shown to users
    proxy_scheme_code: str  # AMFI code of the index fund used as a stand-in
    kind: str  # "tier1" (the category's standard benchmark) or "additional"

    @property
    def note(self) -> str:
        if self.kind == "tier1":
            return (
                f"Compared with an index fund that tracks the {self.label}. "
                "It trails the index slightly because of its own costs."
            )
        return (
            "No index fund is loaded yet for this category's standard benchmark. "
            f"Compared with an index fund that tracks the {self.label}, "
            "which AMFI lists as an additional benchmark for equity funds."
        )


_NIFTY_50 = BenchmarkChoice("Nifty 50 TRI (additional benchmark)", "120716", "additional")

BENCHMARK_BY_CATEGORY: dict[str, BenchmarkChoice] = {
    "Large Cap": _NIFTY_50,
    "Flexi Cap": _NIFTY_50,
    "ELSS": _NIFTY_50,
    "Multi Cap": _NIFTY_50,
    "Large & Mid Cap": BenchmarkChoice("Nifty LargeMidcap 250 TRI", "152976", "tier1"),
    "Mid Cap": BenchmarkChoice("Nifty Midcap 150 TRI", "153401", "tier1"),
    "Small Cap": BenchmarkChoice("Nifty Smallcap 250 TRI", "148519", "tier1"),
}


def benchmark_for_category(category: str | None) -> BenchmarkChoice | None:
    return BENCHMARK_BY_CATEGORY.get(category or "")


def load_benchmark(
    db: Session, category: str | None
) -> tuple[BenchmarkChoice, list[NavPoint]] | None:
    """The benchmark choice and its NAV history, or None if there is none we can use."""
    choice = benchmark_for_category(category)
    if choice is None:
        return None
    proxy = db.query(Scheme).filter_by(amfi_scheme_code=choice.proxy_scheme_code).one_or_none()
    if proxy is None:
        return None
    series = load_nav_series(db, proxy.id)
    if len(series) < 2:
        return None
    return choice, series


def excess_vs_benchmark(
    fund_window: list[NavPoint], benchmark_series: list[NavPoint]
) -> RelativePerformance | None:
    """Fund versus benchmark over the dates both have, or None if too little overlap."""
    return relative_performance(
        [p.nav_date for p in fund_window],
        [p.nav for p in fund_window],
        [p.nav_date for p in benchmark_series],
        [p.nav for p in benchmark_series],
    )

"""
Real fund metrics — computed live from real ingested NAV data.

Shared by funds.py (search/summary) and, later, compare.py — one place
for this logic rather than duplicating it per-endpoint. Uses the actual
analytics_engine package (same code from Session 1 / demo_metrics.py),
nothing reimplemented here.

Deliberately independent of PR #2 (copilot/implement-phase-2-application)
per the decision in learning.md Session 4 — e.g. no unreviewed math is bolted on here: every metric comes from
analytics_engine, and anything it cannot compute is returned as None
rather than guessed.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, timedelta

from analytics_engine import (
    annualized_volatility,
    drawdown_details,
    max_drawdown,
    sharpe_ratio,
    sortino_ratio,
)
from analytics_engine.calculators.cagr import cagr_from_nav_series
from sqlalchemy.orm import Session

from app.db.models import NAVHistoryDaily


@dataclass
class NavPoint:
    nav_date: date
    nav: float


def load_nav_series(db: Session, scheme_id: int) -> list[NavPoint]:
    rows = (
        db.query(NAVHistoryDaily.nav_date, NAVHistoryDaily.nav)
        .filter_by(scheme_id=scheme_id)
        .order_by(NAVHistoryDaily.nav_date)
        .all()
    )
    return [NavPoint(nav_date=row.nav_date, nav=float(row.nav)) for row in rows]


def _daily_returns(navs: list[float]) -> list[float]:
    return [(navs[i] / navs[i - 1]) - 1 for i in range(1, len(navs))]


# Periods the API understands (see docs/contracts.md, section 5). ALL means full history.
PERIOD_YEARS: dict[str, float | None] = {
    "1M": 1 / 12,
    "3M": 0.25,
    "6M": 0.5,
    "1Y": 1.0,
    "3Y": 3.0,
    "5Y": 5.0,
    "ALL": None,
}
# Only these report an annualized return (CAGR). Shorter periods report the plain gain.
ANNUALIZED_PERIODS = {"1Y", "3Y", "5Y", "ALL"}
MAX_START_GAP_DAYS = 7
MIN_DAYS_TO_ANNUALIZE = 360


def window_series(
    series: list[NavPoint], years: float, max_gap_days: int = MAX_START_GAP_DAYS
) -> list[NavPoint] | None:
    """The last `years` of the series, or None if the fund has not been around that long.

    The window starts at the last NAV on or before the intended start date (so weekends
    and holidays are fine). If the nearest earlier NAV is more than `max_gap_days` before
    the intended start, the data is too patchy there and the answer is None.
    A fund with 2 years of history asked for a 5 year window gets None, never a
    2 year number labelled as 5 years.
    """
    if len(series) < 2:
        return None
    window_days = int(years * 365.25)
    target = series[-1].nav_date - timedelta(days=window_days)
    if target < series[0].nav_date:
        return None
    dates = [p.nav_date for p in series]
    start = bisect_right(dates, target) - 1
    if (target - dates[start]).days > max_gap_days:
        return None
    return series[start:]


def period_series(series: list[NavPoint], label: str) -> list[NavPoint] | None:
    """The part of the series covered by a period label such as "3Y" or "ALL"."""
    years = PERIOD_YEARS[label]
    if years is None:
        return series if len(series) >= 2 else None
    return window_series(series, years)


@dataclass
class DrawdownInfo:
    peak_date: date | None
    trough_date: date | None
    recovery_date: date | None
    recovered: bool
    fall_days: int | None
    recovery_days: int | None
    current_drawdown_pct: float


@dataclass
class ComputedMetrics:
    years_covered: float
    cagr_pct: float | None
    sharpe_ratio: float | None
    max_drawdown_pct: float | None
    std_dev_annualized_pct: float | None
    sortino_ratio: float | None = None
    absolute_return_pct: float | None = None
    drawdown: DrawdownInfo | None = None


def compute_metrics(series: list[NavPoint]) -> ComputedMetrics:
    """Compute return, risk and drawdown metrics for a NAV series. Returns None
    for any metric that can't be computed responsibly (too few data points)
    rather than a fabricated number. Every formula lives in analytics_engine."""
    if len(series) < 2:
        return ComputedMetrics(0.0, None, None, None, None)

    navs = [p.nav for p in series]
    years = (series[-1].nav_date - series[0].nav_date).days / 365.25
    returns = _daily_returns(navs)

    fund_cagr = cagr_from_nav_series(navs, years=years) if years > 0 else None
    fund_sharpe = sharpe_ratio(returns, periods_per_year=252)
    fund_sortino = sortino_ratio(returns, periods_per_year=252)
    fund_dd = max_drawdown(navs)

    volatility = annualized_volatility(returns, periods_per_year=252)
    std_dev_annualized = volatility * 100 if volatility is not None else None

    details = drawdown_details(navs)

    def _date_at(index: int | None) -> date | None:
        return series[index].nav_date if index is not None else None

    peak, trough, recovery = (
        _date_at(details.peak_index),
        _date_at(details.trough_index),
        _date_at(details.recovery_index),
    )
    drawdown = DrawdownInfo(
        peak_date=peak,
        trough_date=trough,
        recovery_date=recovery,
        recovered=details.is_recovered,
        fall_days=(trough - peak).days if peak and trough else None,
        recovery_days=(recovery - trough).days if trough and recovery else None,
        current_drawdown_pct=details.current_drawdown * 100,
    )

    return ComputedMetrics(
        years_covered=years,
        cagr_pct=fund_cagr * 100 if fund_cagr is not None else None,
        sharpe_ratio=fund_sharpe,
        max_drawdown_pct=fund_dd * 100 if fund_dd is not None else None,
        std_dev_annualized_pct=std_dev_annualized,
        sortino_ratio=fund_sortino,
        absolute_return_pct=(navs[-1] / navs[0] - 1) * 100,
        drawdown=drawdown,
    )


def period_metrics(series: list[NavPoint], label: str) -> ComputedMetrics | None:
    """Metrics for one period label, or None if the fund does not cover that period.

    Periods shorter than a year report the plain gain only, never an annualized figure,
    because annualizing a short period exaggerates it (see docs/contracts.md).
    """
    window = period_series(series, label)
    if window is None:
        return None
    metrics = compute_metrics(window)
    span_days = (window[-1].nav_date - window[0].nav_date).days
    annualize = label in ANNUALIZED_PERIODS and (label != "ALL" or span_days >= MIN_DAYS_TO_ANNUALIZE)
    if not annualize:
        metrics.cagr_pct = None
    return metrics


def simple_health_score(metrics: ComputedMetrics) -> tuple[float | None, str]:
    """A DELIBERATELY simple, transparent placeholder health score — not
    a validated methodology. Real health scoring (portfolio quality,
    governance, cost efficiency — see FundHealthScore's other fields)
    needs data we don't have yet (holdings, expense ratios, manager
    tenure). This only uses Sharpe + CAGR, scaled naively, and reports
    "low" confidence honestly rather than presenting a fake-precise number.
    Flagged here as a known placeholder, not hidden as if it were real.
    """
    if metrics.sharpe_ratio is None or metrics.cagr_pct is None:
        return None, "low"
    # Naive scaling: Sharpe of 1.0+ and CAGR of 15%+ -> high score.
    # This is NOT a validated formula — just a directional placeholder.
    sharpe_component = min(max(metrics.sharpe_ratio, 0), 2) / 2 * 50
    cagr_component = min(max(metrics.cagr_pct, 0), 25) / 25 * 50
    score = sharpe_component + cagr_component
    return round(score, 1), "low"

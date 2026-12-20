"""
Fund endpoints, reading from the database.

Known gaps, flagged rather than hidden:
  - sub_category, option, aum_cr, expense_ratio_pct: not ingested yet, so they are
    defaulted or None rather than faked.
  - Benchmarks: no index values are ingested, so an index fund stands in as a labelled
    PROXY (see app/services/benchmarks.py and docs/benchmarks.md). Beta and capture
    ratios still need real benchmark history and stay None.
  - fund_health_score: a DELIBERATELY simple placeholder formula (see
    app/services/fund_metrics.py), not a validated methodology.
  - A period the fund has not lived through (for example 5Y for a 2 year old fund)
    is None, never a shorter period under the wrong label.
"""

from __future__ import annotations

from datetime import date

import structlog
from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db.base import get_db
from app.db.models import AMC, NAVHistoryDaily, Scheme
from app.errors import ApiError
from app.models.contracts import SCHEME_ID_PATTERN, ErrorCode
from app.models.schemas import (
    AdvancedSummary,
    AnalysisMode,
    BeginnerSummary,
    DrawdownDetails,
    FundHealthScore,
    FundSearchResponse,
    FundSearchResult,
    ReturnMetrics,
    RiskMetrics,
)
from app.services.benchmarks import excess_vs_benchmark, load_benchmark
from app.services.daily_refresh import get_today, is_stale
from app.services.fund_metrics import (
    PERIOD_YEARS,
    compute_metrics,
    load_nav_series_with_notes,
    period_metrics,
    period_series,
    simple_health_score,
)

router = APIRouter(prefix="/funds", tags=["funds"])
logger = structlog.get_logger(__name__)


def _latest_nav(db: Session, scheme_id: int) -> float | None:
    row = (
        db.query(NAVHistoryDaily.nav)
        .filter_by(scheme_id=scheme_id)
        .order_by(NAVHistoryDaily.nav_date.desc())
        .first()
    )
    return float(row.nav) if row else None


def _to_search_result(db: Session, scheme: Scheme) -> FundSearchResult:
    return FundSearchResult(
        scheme_id=scheme.amfi_scheme_code,
        scheme_name=scheme.scheme_name,
        amc_name=scheme.amc.name,
        category=scheme.sebi_category or "Unknown",
        # Not ingested yet — ingest_nav_data.py only populates sebi_category
        sub_category=scheme.sebi_sub_category or "",
        plan=scheme.plan or "Direct",
        # Not ingested yet — every curated fund was confirmed as Growth
        # option during Session 6, but this isn't stored per-scheme, so
        # it's an assumption, not verified data. Flag, don't hide.
        option=scheme.option or "Growth",
        nav=_latest_nav(db, scheme.id),
        nav_date=scheme.latest_nav_date.isoformat() if scheme.latest_nav_date else None,
        aum_cr=None,  # not ingested — no data source wired for this yet
    )


# ── Routes ────────────────────────────────────────────────────────────────────


@router.get("/search", response_model=FundSearchResponse)
async def search_funds(
    q: str = Query(..., min_length=1, description="Search query (scheme name, AMC, category)"),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> FundSearchResponse:
    """Search mutual fund schemes by name, AMC, or category — real DB query."""
    logger.info("fund_search", query=q, limit=limit)

    pattern = f"%{q}%"
    schemes = (
        db.query(Scheme)
        .join(AMC)
        .filter(
            or_(
                Scheme.scheme_name.ilike(pattern),
                AMC.name.ilike(pattern),
                Scheme.sebi_category.ilike(pattern),
            )
        )
        .limit(limit)
        .all()
    )

    results = [_to_search_result(db, s) for s in schemes]
    return FundSearchResponse(query=q, total=len(results), results=results)


@router.get("/{scheme_id}/summary")
async def get_fund_summary(
    scheme_id: str = Path(..., pattern=SCHEME_ID_PATTERN, description="AMFI scheme code"),
    mode: AnalysisMode = Query(AnalysisMode.BEGINNER, description="Analysis mode: beginner | advanced"),
    db: Session = Depends(get_db),
    today: date = Depends(get_today),
) -> BeginnerSummary | AdvancedSummary:
    """
    Return fund summary computed live from real NAV data.

    - **beginner**: plain-language labels, core metrics, verdict chip
    - **advanced**: returns for 1M to ALL, risk metrics, drawdown details, benchmark
    """
    logger.info("fund_summary_requested", scheme_id=scheme_id, mode=mode)

    # scheme_id in the API is the AMFI code (a string), not the internal integer PK.
    scheme = db.query(Scheme).filter_by(amfi_scheme_code=scheme_id).one_or_none()
    if scheme is None:
        raise ApiError(
            ErrorCode.SCHEME_NOT_FOUND,
            "We could not find that fund.",
            {"scheme_id": scheme_id},
        )

    series, data_notes = load_nav_series_with_notes(db, scheme.id)
    full = compute_metrics(series)
    health_score, confidence = simple_health_score(full)
    latest_date = series[-1].nav_date if series else None
    freshness = {
        "data_as_of": latest_date.isoformat() if latest_date else None,
        "is_stale": is_stale(latest_date, today),
        "data_notes": data_notes,
    }

    health = FundHealthScore(
        overall=health_score,
        # Sub-components need data we don't have yet (holdings quality,
        # governance, cost) — None rather than fabricated.
        returns_consistency=None,
        risk_containment=None,
        risk_adjusted_efficiency=None,
        portfolio_quality=None,
        stability_governance=None,
        cost_efficiency=None,
        confidence=confidence,
    )
    benchmark = load_benchmark(db, scheme.sebi_category)

    if mode == AnalysisMode.BEGINNER:
        metrics_3y = period_metrics(series, "3Y")
        window_3y = period_series(series, "3Y")
        beat_index: bool | None = None
        if benchmark and window_3y:
            relative = excess_vs_benchmark(window_3y, benchmark[1])
            beat_index = relative.beat_benchmark if relative else None
        return BeginnerSummary(
            scheme_id=scheme_id,
            scheme_name=scheme.scheme_name,
            mode=AnalysisMode.BEGINNER,
            fund_health_score=health,
            yearly_growth_rate_3y=metrics_3y.cagr_pct if metrics_3y else None,
            did_it_beat_index_3y=beat_index,
            risk_level=_risk_level_label(full.std_dev_annualized_pct),
            expense_ratio_pct=None,  # not ingested yet
            fund_age_years=full.years_covered,
            verdict=_verdict_label(full),
            sip_note="Suitable for long-term wealth creation (5+ years horizon)"
            if full.years_covered >= 5
            else "Limited history available — review carefully before investing",
            **freshness,
        )

    # Advanced mode: every period the fund has lived through
    return_metrics = []
    for label in PERIOD_YEARS:
        window = period_series(series, label)
        metrics = period_metrics(series, label)
        vs_benchmark = None
        if benchmark and window:
            relative = excess_vs_benchmark(window, benchmark[1])
            vs_benchmark = relative.excess_return * 100 if relative else None
        return_metrics.append(
            ReturnMetrics(
                period=label,
                absolute_return_pct=metrics.absolute_return_pct if metrics else None,
                cagr_pct=metrics.cagr_pct if metrics else None,
                vs_benchmark_pct=vs_benchmark,
                vs_category_avg_pct=None,  # needs category-average computation
                category_percentile=None,  # needs all-funds-in-category ranking
            )
        )

    drawdown = None
    if full.drawdown is not None:
        d = full.drawdown
        drawdown = DrawdownDetails(
            peak_date=d.peak_date.isoformat() if d.peak_date else None,
            trough_date=d.trough_date.isoformat() if d.trough_date else None,
            recovery_date=d.recovery_date.isoformat() if d.recovery_date else None,
            recovered=d.recovered,
            fall_days=d.fall_days,
            recovery_days=d.recovery_days,
            current_drawdown_pct=d.current_drawdown_pct,
        )

    return AdvancedSummary(
        scheme_id=scheme_id,
        scheme_name=scheme.scheme_name,
        mode=AnalysisMode.ADVANCED,
        fund_health_score=health,
        return_metrics=return_metrics,
        risk_metrics=RiskMetrics(
            std_dev_annualized=full.std_dev_annualized_pct,
            beta=None,  # needs real benchmark history
            max_drawdown_pct=full.max_drawdown_pct,
            downside_capture_ratio=None,  # needs real benchmark history
            upside_capture_ratio=None,  # needs real benchmark history
            sharpe_ratio=full.sharpe_ratio,
            sortino_ratio=full.sortino_ratio,
            drawdown=drawdown,
        ),
        expense_ratio_pct=None,
        aum_cr=None,
        fund_age_years=full.years_covered,
        fund_manager=None,  # not ingested
        manager_tenure_years=None,  # not ingested
        benchmark=benchmark[0].label if benchmark else None,
        benchmark_is_proxy=True if benchmark else None,
        benchmark_note=benchmark[0].note if benchmark else None,
        sebi_category=scheme.sebi_category,
        **freshness,
    )


def _risk_level_label(std_dev: float | None) -> str | None:
    """Rough, transparent bucketing — not a validated risk methodology."""
    if std_dev is None:
        return None
    if std_dev < 5:
        return "Low"
    if std_dev < 12:
        return "Moderate"
    if std_dev < 20:
        return "Moderately High"
    return "High"


def _verdict_label(metrics) -> str:
    """Rough, transparent bucketing — not a validated verdict methodology."""
    if metrics.cagr_pct is None or metrics.sharpe_ratio is None:
        return "Insufficient Data"
    if metrics.cagr_pct >= 15 and metrics.sharpe_ratio >= 0.8:
        return "Strong"
    if metrics.cagr_pct >= 8 and metrics.sharpe_ratio >= 0.4:
        return "Average"
    return "Weak"

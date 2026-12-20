"""Pydantic schemas for API request/response models."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class AnalysisMode(str, Enum):
    BEGINNER = "beginner"
    ADVANCED = "advanced"


# ── Health ────────────────────────────────────────────────────────────────────

class HealthResponse(BaseModel):
    status: str
    version: str
    environment: str


# ── Fund Search ───────────────────────────────────────────────────────────────

class FundSearchResult(BaseModel):
    scheme_id: str
    scheme_name: str
    amc_name: str
    category: str
    sub_category: str
    plan: str  # "Direct" | "Regular"
    option: str  # "Growth" | "IDCW"
    nav: float | None = None
    nav_date: str | None = None  # YYYY-MM-DD, the date of that NAV
    aum_cr: float | None = None  # AUM in crores


class FundSearchResponse(BaseModel):
    query: str
    total: int
    results: list[FundSearchResult]


# ── Fund Summary ──────────────────────────────────────────────────────────────

class ReturnMetrics(BaseModel):
    period: str
    absolute_return_pct: float | None = None
    cagr_pct: float | None = None
    vs_benchmark_pct: float | None = None
    vs_category_avg_pct: float | None = None
    category_percentile: int | None = None  # 1–100, lower = better


class DrawdownDetails(BaseModel):
    """The deepest fall in the fund's history and how long it took to recover."""

    peak_date: str | None = None  # YYYY-MM-DD, the high before the fall
    trough_date: str | None = None  # YYYY-MM-DD, the low point
    recovery_date: str | None = None  # YYYY-MM-DD, back at the old high; null if not yet
    recovered: bool | None = None  # false means the fund is still below its old high
    fall_days: int | None = None  # calendar days from peak to trough
    recovery_days: int | None = None  # calendar days from trough to recovery
    current_drawdown_pct: float | None = None  # how far below its all-time high today (<= 0)


class RiskMetrics(BaseModel):
    std_dev_annualized: float | None = None
    beta: float | None = None
    max_drawdown_pct: float | None = None
    downside_capture_ratio: float | None = None
    upside_capture_ratio: float | None = None
    sharpe_ratio: float | None = None
    sortino_ratio: float | None = None
    drawdown: DrawdownDetails | None = None


class FundHealthScore(BaseModel):
    overall: float | None = None  # 0–100
    returns_consistency: float | None = None
    risk_containment: float | None = None
    risk_adjusted_efficiency: float | None = None
    portfolio_quality: float | None = None
    stability_governance: float | None = None
    cost_efficiency: float | None = None
    confidence: str | None = None  # "high" | "medium" | "low"


class DataQualityFields(BaseModel):
    """Every response that shows prices says how old they are and whether they were adjusted
    (docs/contracts.md sections 12 and 13)."""

    data_as_of: str | None = None  # YYYY-MM-DD, date of the newest price used
    is_stale: bool = False  # true if that price is old (or missing), so the app must warn
    data_notes: list[str] = Field(default_factory=list)  # plain-language notes about adjustments


class BeginnerSummary(DataQualityFields):
    """Simplified summary for beginner mode — plain language labels."""

    scheme_id: str
    scheme_name: str
    mode: AnalysisMode = AnalysisMode.BEGINNER
    fund_health_score: FundHealthScore
    yearly_growth_rate_3y: float | None = None  # CAGR 3Y label for beginners
    did_it_beat_index_3y: bool | None = None
    risk_level: str | None = None  # "Low" | "Moderate" | "High" | "Very High"
    expense_ratio_pct: float | None = None
    fund_age_years: float | None = None
    verdict: str | None = None  # "Strong" | "Average" | "Weak" | "Insufficient Data"
    sip_note: str | None = None


class AdvancedSummary(DataQualityFields):
    """Full metric suite for advanced mode."""

    scheme_id: str
    scheme_name: str
    mode: AnalysisMode = AnalysisMode.ADVANCED
    fund_health_score: FundHealthScore
    return_metrics: list[ReturnMetrics] = Field(default_factory=list)
    risk_metrics: RiskMetrics | None = None
    expense_ratio_pct: float | None = None
    aum_cr: float | None = None
    fund_age_years: float | None = None
    fund_manager: str | None = None
    manager_tenure_years: float | None = None
    benchmark: str | None = None
    benchmark_is_proxy: bool | None = None  # true when an index fund stands in for the index
    benchmark_note: str | None = None
    sebi_category: str | None = None


FundSummaryResponse = BeginnerSummary | AdvancedSummary


# ── Compare ───────────────────────────────────────────────────────────────────

class CompareSchemeSlot(DataQualityFields):
    scheme_id: str
    scheme_name: str
    category: str
    expense_ratio_pct: float | None = None
    nav: float | None = None
    return_1y_pct: float | None = None
    return_3y_cagr_pct: float | None = None
    return_5y_cagr_pct: float | None = None
    std_dev_3y: float | None = None
    sharpe_3y: float | None = None
    max_drawdown_pct: float | None = None
    fund_health_score: float | None = None


class CompareResponse(BaseModel):
    mode: AnalysisMode
    schemes: list[CompareSchemeSlot]
    note: str | None = None


class DataStatusResponse(BaseModel):
    status: str  # "fresh" | "stale" | "unknown"
    data_as_of: str | None = None  # YYYY-MM-DD, newest price we hold for any active fund
    last_refresh_at: str | None = None  # ISO 8601 UTC, end of the newest successful refresh
    last_refresh_status: str | None = None  # status of the most recent run
    active_funds: int = 0
    funds_with_history: int = 0
    stale_funds: int = 0
    message: str = ""  # a sentence that is safe to show to a user

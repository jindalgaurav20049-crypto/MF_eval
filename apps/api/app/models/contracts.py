"""Shared product contracts (Phase 0). Human-readable spec: docs/contracts.md.

These types define the shapes shared by the API, the personalization layer and
the mobile app. The TypeScript mirror lives in apps/mobile/src/types/contracts.ts.
Keep the two files in sync.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Any

from pydantic import BaseModel, Field, StringConstraints, field_validator

from app.models.schemas import AnalysisMode

# ── scheme_id ─────────────────────────────────────────────────────────────────
# Canonical fund identifier: the AMFI scheme code as a string of digits.
# It maps to the amfi_scheme_code column, never to the integer primary key.
SCHEME_ID_PATTERN = r"^\d{4,8}$"
SchemeId = Annotated[str, StringConstraints(pattern=SCHEME_ID_PATTERN)]


# ── Periods ───────────────────────────────────────────────────────────────────
class Period(str, Enum):
    ONE_MONTH = "1M"
    THREE_MONTHS = "3M"
    SIX_MONTHS = "6M"
    ONE_YEAR = "1Y"
    THREE_YEARS = "3Y"
    FIVE_YEARS = "5Y"
    ALL = "ALL"


# ── UserContext (onboarding answers) ──────────────────────────────────────────
class Goal(str, Enum):
    WEALTH_GROWTH = "wealth_growth"
    BUY_HOME = "buy_home"
    EDUCATION = "education"
    RETIREMENT = "retirement"
    SAFETY = "safety"
    REGULAR_INCOME = "regular_income"
    TAX_PLANNING = "tax_planning"
    NOT_SURE = "not_sure"


class Horizon(str, Enum):
    UNDER_1Y = "lt_1y"
    ONE_TO_3Y = "1_3y"
    THREE_TO_5Y = "3_5y"
    FIVE_TO_10Y = "5_10y"
    TEN_PLUS_Y = "10y_plus"


class InvestmentStyle(str, Enum):
    MONTHLY_SIP = "monthly_sip"
    ONE_TIME = "one_time"
    BOTH = "both"
    OCCASIONALLY = "occasionally"
    JUST_EXPLORING = "just_exploring"


class AmountBand(str, Enum):
    UNDER_5K = "lt_5k"
    FIVE_TO_10K = "5k_10k"
    TEN_TO_25K = "10k_25k"
    TWENTYFIVE_TO_50K = "25k_50k"
    OVER_50K = "50k_plus"
    PREFER_NOT_TO_SAY = "prefer_not_to_say"


class Knowledge(str, Enum):
    NEW = "new"
    COMFORTABLE = "comfortable"
    DETAILED = "detailed"


class Priority(str, Enum):
    GROWTH = "growth"
    LOWER_VOLATILITY = "lower_volatility"
    PROTECTING_CAPITAL = "protecting_capital"
    LOW_COST = "low_cost"
    INCOME = "income"
    TAX_EFFICIENCY = "tax_efficiency"
    DIVERSIFICATION = "diversification"


class UserContext(BaseModel):
    """What the user told us in onboarding. Stored on the device in v1.

    A user who taps "Just explore" has no UserContext (None), not an empty one.
    """

    schema_version: int = 1
    goal: Goal
    horizon: Horizon
    investment_style: InvestmentStyle
    amount_band: AmountBand | None = None
    knowledge: Knowledge
    priorities: list[Priority] = Field(default_factory=list, max_length=3)

    @field_validator("priorities")
    @classmethod
    def _no_duplicate_priorities(cls, value: list[Priority]) -> list[Priority]:
        if len(set(value)) != len(value):
            raise ValueError("priorities must not contain duplicates")
        return value


# ── PresentationProfile (how to present, derived from UserContext) ────────────
class ExplanationDepth(str, Enum):
    SIMPLE = "simple"
    STANDARD = "standard"
    DETAILED = "detailed"


class PriorityMetric(str, Enum):
    GOAL_FIT = "goal_fit"
    DOWNSIDE = "downside"
    LONG_TERM_RETURN = "long_term_return"
    CONSISTENCY = "consistency"
    COST = "cost"


class ChartKey(str, Enum):
    GROWTH_OF_10000 = "growth_of_10000"
    DRAWDOWN = "drawdown"
    ROLLING_RETURNS = "rolling_returns"


class PresentationProfile(BaseModel):
    """Ordering and depth of what the UI shows. Never changes financial values."""

    mode: AnalysisMode = AnalysisMode.BEGINNER
    priority_metrics: list[PriorityMetric] = Field(
        default_factory=lambda: [
            PriorityMetric.GOAL_FIT,
            PriorityMetric.DOWNSIDE,
            PriorityMetric.LONG_TERM_RETURN,
            PriorityMetric.CONSISTENCY,
            PriorityMetric.COST,
        ]
    )
    explanation_depth: ExplanationDepth = ExplanationDepth.SIMPLE
    default_chart: ChartKey = ChartKey.GROWTH_OF_10000
    show_advanced_toggle: bool = True


# Used when the user taps "Just explore" and has no UserContext.
DEFAULT_PRESENTATION_PROFILE = PresentationProfile()

# Initial mode and explanation depth from the Knowledge answer.
# Proposed in docs/contracts.md. Confirm with Gaurav before building on it.
INITIAL_PRESENTATION_BY_KNOWLEDGE: dict[Knowledge, tuple[AnalysisMode, ExplanationDepth]] = {
    Knowledge.NEW: (AnalysisMode.BEGINNER, ExplanationDepth.SIMPLE),
    Knowledge.COMFORTABLE: (AnalysisMode.BEGINNER, ExplanationDepth.STANDARD),
    Knowledge.DETAILED: (AnalysisMode.ADVANCED, ExplanationDepth.DETAILED),
}


# ── Error model ───────────────────────────────────────────────────────────────
class ErrorCode(str, Enum):
    VALIDATION_ERROR = "validation_error"
    NOT_FOUND = "not_found"
    INVALID_SCHEME_ID = "invalid_scheme_id"
    SCHEME_NOT_FOUND = "scheme_not_found"
    INVALID_MODE = "invalid_mode"
    INVALID_PERIOD = "invalid_period"
    INSUFFICIENT_HISTORY = "insufficient_history"
    DATA_UNAVAILABLE = "data_unavailable"
    INTERNAL_ERROR = "internal_error"


# HTTP status used for each error code.
ERROR_HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.VALIDATION_ERROR: 422,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.INVALID_SCHEME_ID: 400,
    ErrorCode.SCHEME_NOT_FOUND: 404,
    ErrorCode.INVALID_MODE: 422,
    ErrorCode.INVALID_PERIOD: 422,
    ErrorCode.INSUFFICIENT_HISTORY: 422,
    ErrorCode.DATA_UNAVAILABLE: 503,
    ErrorCode.INTERNAL_ERROR: 500,
}


class ErrorBody(BaseModel):
    code: ErrorCode
    message: str  # safe to show to a user, no stack traces or SQL
    details: dict[str, Any] | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody

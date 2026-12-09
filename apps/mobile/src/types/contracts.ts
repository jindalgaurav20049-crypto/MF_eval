// Shared product contracts (Phase 0). Mirror of apps/api/app/models/contracts.py.
// Human-readable spec: docs/contracts.md. Keep both files in sync.

export type SchemeId = string; // AMFI scheme code, digits only, e.g. "118778"

export type AnalysisMode = "beginner" | "advanced";

export type Period = "1M" | "3M" | "6M" | "1Y" | "3Y" | "5Y" | "ALL";

// ── UserContext (onboarding answers, stored on the device in v1) ─────────────
export type Goal =
  | "wealth_growth"
  | "buy_home"
  | "education"
  | "retirement"
  | "safety"
  | "regular_income"
  | "tax_planning"
  | "not_sure";

export type Horizon = "lt_1y" | "1_3y" | "3_5y" | "5_10y" | "10y_plus";

export type InvestmentStyle =
  | "monthly_sip"
  | "one_time"
  | "both"
  | "occasionally"
  | "just_exploring";

export type AmountBand =
  | "lt_5k"
  | "5k_10k"
  | "10k_25k"
  | "25k_50k"
  | "50k_plus"
  | "prefer_not_to_say";

export type Knowledge = "new" | "comfortable" | "detailed";

export type Priority =
  | "growth"
  | "lower_volatility"
  | "protecting_capital"
  | "low_cost"
  | "income"
  | "tax_efficiency"
  | "diversification";

export interface UserContext {
  schema_version: number;
  goal: Goal;
  horizon: Horizon;
  investment_style: InvestmentStyle;
  amount_band?: AmountBand | null;
  knowledge: Knowledge;
  priorities: Priority[]; // 0 to 3, no duplicates
}

// A user who taps "Just explore" has no UserContext at all.
export type StoredUserContext = UserContext | null;

// ── PresentationProfile (ordering and depth of what the UI shows) ────────────
export type ExplanationDepth = "simple" | "standard" | "detailed";

export type PriorityMetric =
  | "goal_fit"
  | "downside"
  | "long_term_return"
  | "consistency"
  | "cost";

export type ChartKey = "growth_of_10000" | "drawdown" | "rolling_returns";

export interface PresentationProfile {
  mode: AnalysisMode;
  priority_metrics: PriorityMetric[];
  explanation_depth: ExplanationDepth;
  default_chart: ChartKey;
  show_advanced_toggle: boolean;
}

export const DEFAULT_PRESENTATION_PROFILE: PresentationProfile = {
  mode: "beginner",
  priority_metrics: [
    "goal_fit",
    "downside",
    "long_term_return",
    "consistency",
    "cost",
  ],
  explanation_depth: "simple",
  default_chart: "growth_of_10000",
  show_advanced_toggle: true,
};

// ── Errors ───────────────────────────────────────────────────────────────────
export type ErrorCode =
  | "validation_error"
  | "not_found"
  | "invalid_scheme_id"
  | "scheme_not_found"
  | "invalid_mode"
  | "invalid_period"
  | "insufficient_history"
  | "data_unavailable"
  | "internal_error";

export interface ApiErrorBody {
  code: ErrorCode;
  message: string; // safe to show to a user
  details?: Record<string, unknown> | null;
}

export interface ApiErrorResponse {
  error: ApiErrorBody;
}

export function isApiErrorResponse(value: unknown): value is ApiErrorResponse {
  if (typeof value !== "object" || value === null) return false;
  const error = (value as { error?: unknown }).error;
  if (typeof error !== "object" || error === null) return false;
  const body = error as { code?: unknown; message?: unknown };
  return typeof body.code === "string" && typeof body.message === "string";
}

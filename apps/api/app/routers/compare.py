"""
Compare endpoint — real implementation, reusing app/services/fund_metrics.py
(same computation used by funds.py's summary endpoint — one source of truth).
"""

from __future__ import annotations

import re
from datetime import date

import structlog
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db.base import get_db
from app.db.models import Scheme
from app.errors import ApiError
from app.models.contracts import SCHEME_ID_PATTERN, ErrorCode
from app.models.schemas import AnalysisMode, CompareResponse, CompareSchemeSlot
from app.services.daily_refresh import get_today, is_stale
from app.services.fund_metrics import (
    compute_metrics,
    load_nav_series,
    period_metrics,
    simple_health_score,
)

MIN_FUNDS = 2
MAX_FUNDS = 5

router = APIRouter(prefix="/compare", tags=["compare"])
logger = structlog.get_logger(__name__)


def _build_slot(db: Session, scheme: Scheme, today: date) -> CompareSchemeSlot:
    series = load_nav_series(db, scheme.id)
    full = compute_metrics(series)
    health_score, _ = simple_health_score(full)
    latest_nav = float(series[-1].nav) if series else None
    latest_date = series[-1].nav_date if series else None

    # A period the fund has not lived through is None, not a shorter period in disguise.
    metrics_1y = period_metrics(series, "1Y")
    metrics_3y = period_metrics(series, "3Y")
    metrics_5y = period_metrics(series, "5Y")

    return CompareSchemeSlot(
        scheme_id=scheme.amfi_scheme_code,
        scheme_name=scheme.scheme_name,
        category=scheme.sebi_category or "Unknown",
        expense_ratio_pct=None,  # not ingested yet
        nav=latest_nav,
        return_1y_pct=metrics_1y.absolute_return_pct if metrics_1y else None,
        return_3y_cagr_pct=metrics_3y.cagr_pct if metrics_3y else None,
        return_5y_cagr_pct=metrics_5y.cagr_pct if metrics_5y else None,
        # These fields are named "_3y" in the schema — use the 3Y window's
        # values, not full-history (caught while fixing return_3y_cagr_pct
        # above; same underlying oversight).
        std_dev_3y=metrics_3y.std_dev_annualized_pct if metrics_3y else None,
        sharpe_3y=metrics_3y.sharpe_ratio if metrics_3y else None,
        max_drawdown_pct=full.max_drawdown_pct,  # this one IS meant to be full-history
        fund_health_score=health_score,
        data_as_of=latest_date.isoformat() if latest_date else None,
        is_stale=is_stale(latest_date, today),
    )


def _parse_scheme_ids(raw: str) -> list[str]:
    """Split, check and de-duplicate the comma-separated fund codes."""
    ids = list(dict.fromkeys(part.strip() for part in raw.split(",") if part.strip()))
    bad = [i for i in ids if not re.match(SCHEME_ID_PATTERN, i)]
    if bad:
        raise ApiError(
            ErrorCode.INVALID_SCHEME_ID, "One or more fund codes are not valid.", {"invalid": bad}
        )
    if not MIN_FUNDS <= len(ids) <= MAX_FUNDS:
        raise ApiError(
            ErrorCode.VALIDATION_ERROR,
            f"Pick between {MIN_FUNDS} and {MAX_FUNDS} different funds to compare.",
            {"received": len(ids)},
        )
    return ids


@router.get("", response_model=CompareResponse)
async def compare_funds(
    scheme_ids: str = Query(..., description="Comma-separated scheme IDs (2–5 funds)"),
    mode: AnalysisMode = Query(AnalysisMode.BEGINNER),
    db: Session = Depends(get_db),
    today: date = Depends(get_today),
) -> CompareResponse:
    """Compare up to 5 mutual fund schemes side by side — real DB query."""
    ids = _parse_scheme_ids(scheme_ids)
    logger.info("compare_funds_requested", scheme_ids=ids, mode=mode)

    schemes = db.query(Scheme).filter(Scheme.amfi_scheme_code.in_(ids)).all()
    by_code = {s.amfi_scheme_code: s for s in schemes}
    missing = [sid for sid in ids if sid not in by_code]
    if missing:
        raise ApiError(
            ErrorCode.SCHEME_NOT_FOUND,
            "We could not find one or more of those funds.",
            {"missing": missing},
        )
    slots = [_build_slot(db, by_code[sid], today) for sid in ids]

    note = None
    if mode == AnalysisMode.BEGINNER and len(slots) > 2:
        note = "Beginner mode shows up to 2 funds side-by-side for clarity."
        slots = slots[:2]

    return CompareResponse(mode=mode, schemes=slots, note=note)

"""Daily refresh and data freshness (Day 8).

Two jobs live here:

1. run_daily_refresh() re-reads AMFI's NAV file, adds the newest price for every supported
   fund, creates funds that are new, switches off funds AMFI no longer lists, and loads history
   for a few new funds. It is safe to run any number of times a day. Every run leaves a row in
   refresh_run, so there is always a record of what happened.

2. get_data_status() and is_stale() answer "how old is our data?" so the API never shows old
   prices as if they were current.

Why a script and not a Celery task: this is one short job a day. A scheduler (cron today, the
hosting platform's scheduler after deployment) can run `python scripts/daily_refresh.py` with no
worker, beat or Redis to keep alive. See docs/operations.md.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models import RefreshRun, Scheme
from app.services.nav_history import TigzigFetcher, ingest_schemes, pending_schemes
from app.services.scheme_master import (
    apply_scheme_master,
    download_navall,
    parse_navall,
    split_supported,
)

logger = structlog.get_logger(__name__)

IST = ZoneInfo("Asia/Kolkata")

# A price older than this many days is "stale". Five covers a weekend plus two market holidays.
STALE_AFTER_DAYS = 5
# Safety checks before a refresh is allowed to change anything.
MIN_SUPPORTED_FUNDS = 1000  # AMFI's real file has about 3,500. Far fewer means a broken file.
MAX_DEACTIVATE_FRACTION = 0.02  # never switch off more than 2% of funds in one run...
DEACTIVATE_FLOOR = 5  # ...unless it is only a handful


def today_ist() -> date:
    return datetime.now(IST).date()


def get_today() -> date:
    """FastAPI dependency, so tests can pin "today"."""
    return today_ist()


def is_stale(latest_nav_date: date | None, today: date, days: int = STALE_AFTER_DAYS) -> bool:
    """True if a fund has no price at all, or its newest price is more than `days` old."""
    if latest_nav_date is None:
        return True
    return (today - latest_nav_date).days > days


# ── Freshness for the API ─────────────────────────────────────────────────────


@dataclass
class DataStatus:
    status: str  # "fresh" | "stale" | "unknown"
    data_as_of: date | None
    last_refresh_at: datetime | None  # when the newest successful refresh finished
    last_refresh_status: str | None  # status of the most recent run, whatever it was
    active_funds: int
    funds_with_history: int
    stale_funds: int
    message: str


def describe_status(status: str, data_as_of: date | None) -> str:
    if status == "unknown" or data_as_of is None:
        return "We have no price data yet."
    when = f"{data_as_of.day} {data_as_of:%b %Y}"
    if status == "stale":
        return f"Prices may be out of date. The latest data we have is from {when}."
    return f"Prices are up to date as of {when}."


def get_data_status(db: Session, today: date) -> DataStatus:
    active = Scheme.is_active.is_(True)
    data_as_of = db.query(func.max(Scheme.latest_nav_date)).filter(active).scalar()
    active_funds = db.query(func.count()).select_from(Scheme).filter(active).scalar() or 0
    with_history = (
        db.query(func.count())
        .select_from(Scheme)
        .filter(active, Scheme.history_status == "loaded")
        .scalar()
        or 0
    )
    cutoff = today - timedelta(days=STALE_AFTER_DAYS)
    stale_funds = (
        db.query(func.count())
        .select_from(Scheme)
        .filter(active, Scheme.latest_nav_date < cutoff)
        .scalar()
        or 0
    )
    last_success = (
        db.query(RefreshRun)
        .filter(RefreshRun.status == "success")
        .order_by(RefreshRun.finished_at.desc())
        .first()
    )
    last_run = db.query(RefreshRun).order_by(RefreshRun.id.desc()).first()

    if data_as_of is None:
        status = "unknown"
    else:
        status = "stale" if is_stale(data_as_of, today) else "fresh"
    return DataStatus(
        status=status,
        data_as_of=data_as_of,
        last_refresh_at=last_success.finished_at if last_success else None,
        last_refresh_status=last_run.status if last_run else None,
        active_funds=active_funds,
        funds_with_history=with_history,
        stale_funds=stale_funds,
        message=describe_status(status, data_as_of),
    )


# ── The refresh itself ────────────────────────────────────────────────────────


class RefreshError(Exception):
    """The refresh stopped on purpose because something looked wrong. Nothing was changed."""


def _deactivate_missing(
    db: Session, run_started: datetime, max_fraction: float, floor: int
) -> tuple[int, str | None]:
    """Switch off funds that AMFI's file no longer lists. Returns (count, warning)."""
    confirmed = Scheme.master_synced_at.is_not(None)
    missing = (
        db.query(Scheme)
        .filter(Scheme.is_active.is_(True), confirmed, Scheme.master_synced_at < run_started)
        .all()
    )
    if not missing:
        return 0, None
    active_confirmed = (
        db.query(func.count()).select_from(Scheme).filter(Scheme.is_active.is_(True), confirmed)
    ).scalar() or 0
    allowed = max(floor, int(max_fraction * active_confirmed))
    if len(missing) > allowed:
        return 0, (
            f"{len(missing)} funds are missing from AMFI's file, more than the {allowed} "
            "we allow in one run, so none were switched off (is the file incomplete?)"
        )
    for scheme in missing:
        scheme.is_active = False
    return len(missing), None


def run_daily_refresh(
    db: Session,
    *,
    text: str | None = None,
    download: Callable[[], str] = download_navall,
    history_limit: int = 50,
    fetcher: TigzigFetcher | None = None,
    min_supported: int = MIN_SUPPORTED_FUNDS,
    max_deactivate_fraction: float = MAX_DEACTIVATE_FRACTION,
    deactivate_floor: int = DEACTIVATE_FLOOR,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> RefreshRun:
    """Run one refresh and return its refresh_run record (status success, skipped or failed)."""
    started = now()
    run = RefreshRun(started_at=started, status="running")
    db.add(run)
    db.commit()
    run_id = run.id
    notes: list[str] = []

    try:
        raw = text if text is not None else download()
        result = parse_navall(raw)  # raises ValueError if AMFI changed the layout
        supported, _ = split_supported(result)
        if len(supported) < min_supported:
            raise RefreshError(
                f"AMFI's file has only {len(supported)} supported funds "
                f"(expected at least {min_supported}). Nothing was changed."
            )

        run.source_date = result.latest_nav_date
        newest_held = db.query(func.max(Scheme.latest_nav_date)).scalar()
        if newest_held and result.latest_nav_date and result.latest_nav_date < newest_held:
            run.status = "skipped"
            run.note = (
                f"AMFI's file is dated {result.latest_nav_date}, older than the data we "
                f"already hold ({newest_held}). Nothing was changed."
            )
            run.finished_at = now()
            db.commit()
            return run

        report = apply_scheme_master(db, supported, synced_at=started)
        run.schemes_created = report.schemes_created
        run.schemes_updated = report.schemes_updated
        run.nav_rows_added = report.nav_rows_added

        deactivated, warning = _deactivate_missing(
            db, started, max_deactivate_fraction, deactivate_floor
        )
        run.schemes_deactivated = deactivated
        if warning:
            notes.append(warning)
        db.commit()  # keep the counts even if the optional history step below goes wrong

        # Prices are in. Loading history for new funds is a bonus: if it fails, the refresh
        # still counts, and the funds are simply retried tomorrow.
        if history_limit > 0:
            try:
                pending = pending_schemes(db, limit=history_limit)
                if pending:
                    outcome = ingest_schemes(
                        db, fetcher or TigzigFetcher(), pending, workers=2, progress=lambda _: None
                    )
                    run.history_loaded = outcome.loaded
                    if outcome.failed or outcome.not_found:
                        notes.append(
                            f"history: {len(outcome.failed)} failed, "
                            f"{len(outcome.not_found)} not found"
                        )
            except Exception as exc:  # noqa: BLE001
                db.rollback()
                notes.append(f"history step failed: {type(exc).__name__}: {exc}"[:300])
                run = db.get(RefreshRun, run_id)

        run.status = "success"
        run.finished_at = now()
        run.note = "; ".join(notes) or None
        db.commit()
    except Exception as exc:  # noqa: BLE001 - always leave a record, then let the caller decide
        db.rollback()
        run = db.get(RefreshRun, run_id)
        run.status = "failed"
        run.finished_at = now()
        run.note = f"{type(exc).__name__}: {exc}"[:500]
        db.commit()
        logger.error("daily_refresh_failed", error=str(exc))
    return run

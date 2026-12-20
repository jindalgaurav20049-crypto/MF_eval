"""Loading price history for every supported fund (Day 7).

Pieces, from the outside in:
  - TigzigFetcher        gets history from Tigzig's batch NAV API with retries, and splits a
                         failing batch into smaller ones so one bad fund cannot block the rest.
  - parse_history        turns an API payload into clean (date, NAV) rows and counts everything
                         it had to drop. Nothing is dropped silently.
  - store_history        inserts rows, skipping dates already in the database (safe to repeat).
  - ingest_schemes       runs the whole thing in chunks, saves progress after every chunk, and
                         records a status per scheme so a stopped run can resume.

Statuses written to scheme.history_status:
  loaded     history stored
  not_found  the API has no data for this fund
  failed     the API kept failing (timeouts, errors); retry later
  too_short  fewer than 2 usable prices
NULL means "not attempted yet".
"""

from __future__ import annotations

import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

import requests
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.models import NAVHistoryDaily, Scheme
from app.services.benchmarks import BENCHMARK_BY_CATEGORY
from app.services.fund_metrics import unit_factor

LOADED = "loaded"
NOT_FOUND = "not_found"
FAILED = "failed"
TOO_SHORT = "too_short"

TIGZIG_NAV_URL = "https://api.tigzig.com/mf/v1/nav"
ANOMALY_JUMP = Decimal("0.40")  # a one-day move bigger than 40% is flagged for a human to look at
MAX_ANOMALIES_KEPT = 5
INSERT_CHUNK = 2000

# Categories whose history we want first: the ones the benchmark comparison and the first
# recommendations depend on. Everything else follows.
PRIORITY_CATEGORIES = [
    "Large Cap",
    "Flexi Cap",
    "Mid Cap",
    "Small Cap",
    "Large & Mid Cap",
    "Multi Cap",
    "ELSS",
    "Focused",
    "Value",
    "Contra",
    "Dividend Yield",
    "Index Fund",
    "Hybrid - Balanced Advantage",
    "Hybrid - Aggressive Hybrid",
    "Debt Short Duration",
    "Debt Corporate Bond",
    "Debt Liquid",
]
BENCHMARK_PROXY_CODES = {choice.proxy_scheme_code for choice in BENCHMARK_BY_CATEGORY.values()}


# ── Parsing and validating ────────────────────────────────────────────────────


@dataclass
class ParsedHistory:
    points: list[tuple[date, Decimal]] = field(default_factory=list)  # oldest first
    invalid_rows: int = 0  # unreadable date, or NAV that is not a positive number
    duplicate_dates: int = 0
    future_dates: int = 0
    anomalies: list[str] = field(default_factory=list)  # kept in the data, flagged for review


def _parse_date(raw: object) -> date | None:
    text = str(raw).strip()[:10]
    for pattern in ("%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return None


def _parse_nav(raw: object) -> Decimal | None:
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        return None
    if not value.is_finite():
        return None
    value = value.quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN)
    return value if value > 0 else None


def parse_history(payload: object, today: date | None = None) -> ParsedHistory:
    """Clean one scheme's API payload: {"data": [{"date": ..., "nav": ...}, ...]} (or the list)."""
    today = today or datetime.now(timezone.utc).date()
    rows = payload.get("data") if isinstance(payload, dict) else payload
    result = ParsedHistory()
    if not isinstance(rows, list):
        return result

    by_date: dict[date, Decimal] = {}
    for row in rows:
        if not isinstance(row, dict):
            result.invalid_rows += 1
            continue
        nav_date = _parse_date(row.get("date"))
        nav = _parse_nav(row.get("nav"))
        if nav_date is None or nav is None:
            result.invalid_rows += 1
            continue
        if nav_date > today + timedelta(days=1):
            result.future_dates += 1
            continue
        if nav_date in by_date:
            result.duplicate_dates += 1
        by_date[nav_date] = nav  # the last one wins

    result.points = sorted(by_date.items())
    for (d1, n1), (d2, n2) in zip(result.points, result.points[1:]):
        change = (n2 - n1) / n1
        if abs(change) > ANOMALY_JUMP and len(result.anomalies) < MAX_ANOMALIES_KEPT:
            text = f"{d2}: NAV moved {change * 100:+.1f}% in one day ({n1} to {n2})"
            if unit_factor(float(n2 / n1)) is not None:
                text += " (looks like a unit change, rescaled when read)"
            result.anomalies.append(text)
    return result


# ── Storing ───────────────────────────────────────────────────────────────────


def store_history(db: Session, scheme_id: int, points: list[tuple[date, Decimal]]) -> int:
    """Insert rows for dates we do not have yet. Returns how many were new."""
    def count() -> int:
        return (
            db.query(func.count())
            .select_from(NAVHistoryDaily)
            .filter_by(scheme_id=scheme_id)
            .scalar()
        )

    before = count()
    for start in range(0, len(points), INSERT_CHUNK):
        rows = [
            {"scheme_id": scheme_id, "nav_date": d, "nav": n}
            for d, n in points[start : start + INSERT_CHUNK]
        ]
        db.execute(
            pg_insert(NAVHistoryDaily)
            .values(rows)
            .on_conflict_do_nothing(index_elements=["scheme_id", "nav_date"])
        )
    return count() - before


# ── Fetching ──────────────────────────────────────────────────────────────────


@dataclass
class FetchResult:
    payloads: dict[str, object] = field(default_factory=dict)  # code -> API payload
    not_found: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)  # code -> reason


class TigzigFetcher:
    """Tigzig's batch NAV endpoint: GET /mf/v1/nav?schemes=code1,code2,...

    Batches of 6 were reliable for full history in earlier sessions (50 timed out).
    A batch that keeps failing is split in two, down to single funds, so one misbehaving
    fund only costs itself.
    """

    def __init__(
        self,
        url: str = TIGZIG_NAV_URL,
        timeout: int = 45,
        retries: int = 2,
        backoff: tuple[float, ...] = (2.0, 5.0, 10.0),
        http_get: Callable | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.url = url
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self.http_get = http_get or requests.get
        self.sleep = sleep

    def fetch(self, codes: list[str]) -> FetchResult:
        try:
            data = self._get_with_retries(codes)
        except Exception as exc:  # noqa: BLE001 - every failure leads to the same fallback
            if len(codes) == 1:
                return FetchResult(failed={codes[0]: str(exc)[:300]})
            middle = len(codes) // 2
            merged = FetchResult()
            for part in (codes[:middle], codes[middle:]):
                sub = self.fetch(part)
                merged.payloads.update(sub.payloads)
                merged.not_found.extend(sub.not_found)
                merged.failed.update(sub.failed)
            return merged
        return self._normalize(codes, data)

    def _get_with_retries(self, codes: list[str]) -> object:
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            wait = 0.0
            try:
                response = self.http_get(
                    self.url, params={"schemes": ",".join(codes)}, timeout=self.timeout
                )
                if response.status_code == 429:
                    wait = float(response.headers.get("Retry-After", 0) or 0)
                    raise RuntimeError("rate limited (HTTP 429)")
                response.raise_for_status()
                return response.json()
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                if attempt < self.retries:
                    delay = self.backoff[min(attempt, len(self.backoff) - 1)]
                    self.sleep(max(delay, wait))
        raise RuntimeError(f"{type(last_error).__name__}: {last_error}")

    @staticmethod
    def _normalize(codes: list[str], data: object) -> FetchResult:
        not_found: list[str] = []
        if isinstance(data, dict) and "schemes" in data:
            raw = data["schemes"]
            not_found = [str(c) for c in data.get("not_found", [])]
        elif isinstance(data, list):
            raw = data
        else:
            raw = [data]
        if isinstance(raw, dict):
            by_code = {str(k): v for k, v in raw.items()}
        else:
            by_code = {str(item.get("scheme_code")): item for item in raw if isinstance(item, dict)}

        result = FetchResult()
        for code in codes:
            if code in by_code:
                result.payloads[code] = by_code[code]
            elif code in not_found:
                result.not_found.append(code)
            else:
                result.not_found.append(code)  # the API said nothing about it: treat as no data
        return result


# ── Choosing what to load ─────────────────────────────────────────────────────


def _priority(scheme: Scheme) -> tuple[int, int, str, str]:
    if scheme.amfi_scheme_code in BENCHMARK_PROXY_CODES:
        return (-1, 0, "", scheme.scheme_name)  # the benchmark funds come first of all
    category = scheme.sebi_category or ""
    rank = PRIORITY_CATEGORIES.index(category) if category in PRIORITY_CATEGORIES else 999
    return (0, rank, category, scheme.scheme_name)


def pending_schemes(
    db: Session,
    *,
    retry_failed: bool = False,
    force: bool = False,
    category: str | None = None,
    codes: list[str] | None = None,
    limit: int | None = None,
) -> list[Scheme]:
    """Schemes still to load, in priority order.

    Default: never attempted. retry_failed also includes failed and not_found.
    force includes everything (history that exists is kept, only new dates are added).
    """
    query = db.query(Scheme).filter(Scheme.is_active.is_(True))
    if codes:
        query = query.filter(Scheme.amfi_scheme_code.in_(codes))
    if category:
        query = query.filter(Scheme.sebi_category == category)
    if not force:
        condition = Scheme.history_status.is_(None)
        if retry_failed:
            condition = condition | Scheme.history_status.in_([FAILED, NOT_FOUND, TOO_SHORT])
        query = query.filter(condition)
    schemes = sorted(query.all(), key=_priority)
    return schemes[:limit] if limit else schemes


# ── Running it ────────────────────────────────────────────────────────────────


@dataclass
class IngestReport:
    attempted: int = 0
    loaded: int = 0
    rows_inserted: int = 0
    not_found: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    too_short: list[str] = field(default_factory=list)
    anomalies: dict[str, list[str]] = field(default_factory=dict)
    dropped: Counter = field(default_factory=Counter)  # invalid / duplicate / future rows


def _chunks(items: list, size: int) -> list[list]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def _record(db: Session, scheme: Scheme, status: str, note: str | None) -> None:
    scheme.history_status = status
    scheme.history_synced_at = datetime.now(timezone.utc)
    scheme.history_note = note


def ingest_schemes(
    db: Session,
    fetcher: TigzigFetcher,
    schemes: list[Scheme],
    *,
    chunk_size: int = 6,
    workers: int = 3,
    progress: Callable[[str], None] = print,
    today: date | None = None,
) -> IngestReport:
    """Fetch and store history for these schemes. Progress is saved after every chunk."""
    report = IngestReport(attempted=len(schemes))
    # Read everything we need from the ORM objects NOW, in this thread. Committing expires
    # them, and worker threads must never touch them: reloading an expired object from
    # another thread uses the shared session at the same time as this thread, which
    # SQLAlchemy forbids ("concurrent operations are not permitted").
    targets = [(scheme, scheme.amfi_scheme_code, scheme.id) for scheme in schemes]
    batches = _chunks(targets, chunk_size)

    def fetch_batch(codes: list[str]) -> FetchResult:
        try:
            return fetcher.fetch(codes)  # plain strings in, plain data out: no database here
        except Exception as exc:  # noqa: BLE001 - never let one batch stop the run
            return FetchResult(failed={c: f"{type(exc).__name__}: {exc}"[:300] for c in codes})

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {
            pool.submit(fetch_batch, [code for _, code, _ in batch]): batch for batch in batches
        }
        done = 0
        for future in as_completed(futures):
            batch = futures[future]
            result = future.result()
            rows_in_chunk = 0
            for scheme, code, scheme_id in batch:
                if code in result.failed:
                    _record(db, scheme, FAILED, result.failed[code])
                    report.failed[code] = result.failed[code]
                    continue
                if code in result.not_found or code not in result.payloads:
                    _record(db, scheme, NOT_FOUND, "the data API has no history for this fund")
                    report.not_found.append(code)
                    continue

                parsed = parse_history(result.payloads[code], today)
                report.dropped["invalid rows"] += parsed.invalid_rows
                report.dropped["duplicate dates"] += parsed.duplicate_dates
                report.dropped["future dates"] += parsed.future_dates
                if len(parsed.points) < 2:
                    _record(db, scheme, TOO_SHORT, f"{len(parsed.points)} usable prices")
                    report.too_short.append(code)
                    continue

                inserted = store_history(db, scheme_id, parsed.points)
                newest = parsed.points[-1][0]
                if scheme.latest_nav_date is None or newest > scheme.latest_nav_date:
                    scheme.latest_nav_date = newest
                rows_in_chunk += inserted
                report.rows_inserted += inserted
                report.loaded += 1
                note = "; ".join(parsed.anomalies) if parsed.anomalies else None
                if parsed.anomalies:
                    report.anomalies[code] = parsed.anomalies
                _record(db, scheme, LOADED, note)
            db.commit()  # progress is saved chunk by chunk, so a stopped run can resume
            done += 1
            progress(
                f"[{done}/{len(batches)}] +{rows_in_chunk:,} rows"
                f"  (loaded {report.loaded}, not found {len(report.not_found)},"
                f" failed {len(report.failed)})"
            )

    return report


def status_summary(db: Session) -> list[tuple[str, str, int]]:
    """(category, status, count) for every active scheme. Status 'not attempted' for NULL."""
    rows = (
        db.query(Scheme.sebi_category, Scheme.history_status, func.count())
        .filter(Scheme.is_active.is_(True))
        .group_by(Scheme.sebi_category, Scheme.history_status)
        .all()
    )
    return [(cat or "Unknown", status or "not attempted", n) for cat, status, n in rows]


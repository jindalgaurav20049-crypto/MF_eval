"""The scheme master: which funds exist, read from AMFI's official NAV file.

AMFI publishes one text file with every scheme and its latest NAV
(https://www.amfiindia.com/spages/NAVAll.txt). Its layout is:

    Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Plan;Option;Net Asset Value;Date

    Open Ended Schemes(Debt Scheme - Banking and PSU Fund)      <- category header

    Axis Mutual Fund                                           <- fund house header

    135759;INF846K01WJ1;-;Axis Children's Fund;Regular Plan;Growth Option;27.7502;09-Dec-2026

Category and fund house are headers that apply to the data lines below them.
This module only parses and filters (pure functions, easy to test) and applies the
result to the database. See docs/data-sources.md for the rules and their reasons.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

import requests
from sqlalchemy.orm import Session

from app.db.models import AMC, NAVHistoryDaily, Scheme

EXPECTED_COLUMNS = [
    "Scheme Code",
    "ISIN Div Payout/ ISIN Growth",
    "ISIN Div Reinvestment",
    "Scheme Name",
    "Plan",
    "Option",
    "Net Asset Value",
    "Date",
]

_CATEGORY_HEADER = re.compile(
    r"^(Open Ended Schemes|Close Ended Schemes|Interval Fund Schemes)\s*\((.+)\)\s*$"
)
# The plain Growth option, nothing else. Rejects share classes such as "Retail Plan Growth",
# "Institutional Growth" or "Investment Provident Fund and Trust-Growth".
_GROWTH_OPTION = re.compile(r"^(direct |regular )?growth( option| plan)?$")
_EXCLUDED_NAME_WORDS = ("segregated", "unclaimed")
AMFI_URLS = [
    "https://www.amfiindia.com/spages/NAVAll.txt",
    "https://portal.amfiindia.com/spages/NAVAll.txt",
]
ACTIVE_WITHIN_DAYS = 7  # a scheme whose last NAV is older than this (vs the file) is not active


@dataclass(frozen=True)
class ParsedScheme:
    scheme_code: str
    isin: str | None
    name: str
    plan: str
    option: str
    nav: Decimal | None
    nav_date: date | None
    amc: str | None
    fund_type: str | None  # "Open Ended Schemes", ...
    category_raw: str | None  # text inside the brackets of the category header


@dataclass
class ParseResult:
    schemes: list[ParsedScheme] = field(default_factory=list)
    malformed_lines: int = 0
    latest_nav_date: date | None = None


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _parse_nav(raw: str) -> Decimal | None:
    try:
        value = Decimal(raw.strip())
    except (InvalidOperation, AttributeError):
        return None
    return value


def _parse_date(raw: str) -> date | None:
    try:
        return datetime.strptime(raw.strip(), "%d-%b-%Y").date()
    except ValueError:
        return None


def _isin(raw: str) -> str | None:
    raw = raw.strip()
    return raw if raw and raw != "-" else None


def parse_navall(text: str) -> ParseResult:
    """Parse AMFI's NAVAll.txt. Raises ValueError if the column layout has changed."""
    result = ParseResult()
    columns: list[str] | None = None
    fund_type: str | None = None
    category_raw: str | None = None
    amc: str | None = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        if line.startswith("Scheme Code;"):
            columns = [c.strip() for c in line.split(";")]
            if columns != EXPECTED_COLUMNS:
                raise ValueError(
                    "AMFI changed the NAV file layout. Expected columns "
                    f"{EXPECTED_COLUMNS}, got {columns}. Update scheme_master.py."
                )
            continue

        header = _CATEGORY_HEADER.match(line)
        if header:
            fund_type, category_raw = header.group(1), _clean(header.group(2))
            amc = None  # the fund house line comes after each category header
            continue

        if ";" not in line:
            amc = _clean(line)
            continue

        if columns is None:
            raise ValueError("Found data before the column header line. Is this the AMFI file?")

        parts = line.split(";")
        if len(parts) != len(columns) or not parts[0].strip().isdigit():
            result.malformed_lines += 1
            continue

        nav_date = _parse_date(parts[7])
        scheme = ParsedScheme(
            scheme_code=parts[0].strip(),
            isin=_isin(parts[1]) or _isin(parts[2]),
            name=_clean(parts[3]),
            plan=_clean(parts[4]),
            option=_clean(parts[5]),
            nav=_parse_nav(parts[6]),
            nav_date=nav_date,
            amc=amc,
            fund_type=fund_type,
            category_raw=category_raw,
        )
        result.schemes.append(scheme)
        if nav_date and (result.latest_nav_date is None or nav_date > result.latest_nav_date):
            result.latest_nav_date = nav_date

    if columns is None:
        raise ValueError("No column header line found. Is this the AMFI NAV file?")
    return result


def download_navall(urls: list[str] | None = None, timeout: int = 90) -> str:
    """Download AMFI's NAV file. Raises RuntimeError if no address gives a usable file."""
    last_error: Exception | None = None
    for url in urls or AMFI_URLS:
        try:
            response = requests.get(url, timeout=timeout, headers={"User-Agent": "FundLens/0.1"})
            response.raise_for_status()
            # AMFI sends UTF-8 without saying so, and requests would guess Latin-1,
            # which turns apostrophes into garbage. Decode the bytes ourselves.
            text = response.content.decode("utf-8", errors="replace")
            if not text.lstrip().startswith("Scheme Code;"):
                raise ValueError("response does not look like the AMFI NAV file")
            return text
        except Exception as exc:  # noqa: BLE001 - try the next address
            last_error = exc
    raise RuntimeError(f"Could not download the AMFI file: {last_error}")


# ── Which funds we support (docs/contracts.md section 9) ──────────────────────


def exclusion_reason(scheme: ParsedScheme, reference_date: date | None) -> str | None:
    """Why a scheme is outside the v1 scope, or None if it is supported.

    v1 scope: open-ended, Direct or Regular plan, plain Growth option, still active.
    """
    if scheme.fund_type != "Open Ended Schemes":
        return "not open ended"
    if scheme.amc is None:
        return "no fund house listed"
    if scheme.plan.lower() not in ("direct plan", "regular plan"):
        return "plan not Direct or Regular"
    if not _GROWTH_OPTION.match(scheme.option.lower()):
        return "not the plain Growth option"
    lowered = scheme.name.lower()
    if any(word in lowered for word in _EXCLUDED_NAME_WORDS):
        return "segregated or unclaimed portfolio"
    if scheme.nav is None or scheme.nav <= 0 or scheme.nav_date is None:
        return "no valid NAV"
    if reference_date is not None and scheme.nav_date < reference_date - timedelta(
        days=ACTIVE_WITHIN_DAYS
    ):
        return "no recent NAV (inactive)"
    return None


def split_supported(
    result: ParseResult,
) -> tuple[list[ParsedScheme], Counter[str]]:
    """Supported schemes, plus a count of why the others were left out.

    If a scheme code appears more than once, the entry with the newest NAV date is kept.
    """
    supported: list[ParsedScheme] = []
    excluded: Counter[str] = Counter()
    position: dict[str, int] = {}
    for scheme in result.schemes:
        reason = exclusion_reason(scheme, result.latest_nav_date)
        if reason is not None:
            excluded[reason] += 1
            continue
        earlier = position.get(scheme.scheme_code)
        if earlier is None:
            position[scheme.scheme_code] = len(supported)
            supported.append(scheme)
        else:
            excluded["duplicate scheme code"] += 1
            if (scheme.nav_date or date.min) > (supported[earlier].nav_date or date.min):
                supported[earlier] = scheme
    return supported, excluded


# ── Turning AMFI's wording into our category labels ───────────────────────────


def _strip_fund_suffix(text: str) -> str:
    return re.sub(r"\s+Funds?$", "", text.strip(), flags=re.IGNORECASE)


# AMFI's file uses several naming styles for the same categories (for example
# "Equity Scheme" and "Equity Schemes"). Everything below maps them to one label.
_EQUITY_ALIASES = {
    "ELSS- Tax Saver": "ELSS",
    "Sectoral": "Sectoral/Thematic",
    "Thematic": "Sectoral/Thematic",
    "Sectoral/ Thematic": "Sectoral/Thematic",
}
_DEBT_ALIASES = {  # older AMFI names -> the SEBI names used by the newer headers
    "Banking and PSU Debt": "Banking and PSU",
    "Short Term": "Short Duration",
    "Ultra Short Term": "Ultra Short Duration",
    "Medium Term": "Medium Duration",
    "Medium to Long Term": "Medium to Long Duration",
    "Long Term": "Long Duration",
    "Floating Interest Rates": "Floater",
    "10-year Constant Maturity Gilt": "Gilt with 10 year Constant Maturity",
}


def _group_key(group: str) -> str:
    """"Equity Schemes", "Equity Scheme" and "Solution Oriented Schemes **" compare equal."""
    key = re.sub(r"[*]+", "", group).lower()
    key = re.sub(r"\bschemes\b", "scheme", key)
    return re.sub(r"\s+", " ", key).strip()


def normalize_category(category_raw: str | None) -> tuple[str, str]:
    """AMFI's bracket text -> (our category label, AMFI sub-category).

    "Equity Scheme - Large Cap Fund" and "Equity Schemes - Large Cap Fund"
                                          -> ("Large Cap", "Large Cap Fund")
    "Debt Scheme - Short Duration Fund" and "Income/Debt Oriented Schemes - Short Term Fund"
                                          -> ("Debt Short Duration", ...)
    "Hybrid Scheme - Dynamic Asset Allocation or Balanced Advantage"
                                          -> ("Hybrid - Balanced Advantage", ...)
    "Other Scheme - Index Funds" and "Index Funds - Equity Funds" -> ("Index Fund", ...)
    These labels match the ones already used for the first 22 curated funds.
    """
    if not category_raw:
        return "Unknown", ""
    group, _, sub = category_raw.partition(" - ")
    group, sub = group.strip(), sub.strip()
    key = _group_key(group)
    label = _strip_fund_suffix(sub) if sub else _strip_fund_suffix(group)
    label = label.replace("\u2019", "'")

    if key == "equity scheme":
        label = _EQUITY_ALIASES.get(label, label)
    elif key in ("debt scheme", "income/debt oriented scheme"):
        label = f"Debt {_DEBT_ALIASES.get(label, label)}"
    elif key == "hybrid scheme":
        if "Balanced Advantage" in label or "Dynamic Asset Allocation" in label:
            label = "Balanced Advantage"
        label = f"Hybrid - {label}"
    elif key == "solution oriented scheme" or key.startswith("children"):
        label = f"Solution - {re.sub(r"Children(s'|'s)?", "Children", label)}"
    elif key == "index funds" or (key == "other scheme" and label == "Index"):
        label = "Index Fund"
    elif key in ("fund of funds scheme (domestic)",) or (
        key == "other scheme" and label == "FoF Domestic"
    ):
        label = "FoF Domestic"
    elif key == "overseas fund of funds" or (key == "other scheme" and label == "FoF Overseas"):
        label = "FoF Overseas"
    elif key == "life cycle funds":
        label = "Life Cycle"
    elif label in ("Other ETFs", "Other ETF"):
        label = "Other ETF"
    return label, sub


def display_name(scheme: ParsedScheme) -> str:
    """AMFI's new file splits plan and option from the name. Put them back, in the same
    style as the funds already in the database: "Axis Large Cap Fund - Direct Plan - Growth"."""
    plan = "Direct Plan" if scheme.plan.lower() == "direct plan" else "Regular Plan"
    return f"{scheme.name} - {plan} - Growth"


# ── Writing to the database ───────────────────────────────────────────────────


@dataclass
class ApplyReport:
    amcs_created: int = 0
    schemes_created: int = 0
    schemes_updated: int = 0
    nav_rows_added: int = 0
    category_differences: list[tuple[str, str, str]] = field(default_factory=list)


def _amc_key(name: str) -> str:
    return _clean(name).casefold()


def _amc_code(session: Session, name: str, taken: set[str]) -> str:
    """Same stub as scripts/ingest_nav_data.py, made unique if two names collide."""
    base = name.lower().replace(" ", "-")[:20]
    code, n = base, 1
    while code in taken:
        n += 1
        code = f"{base[:16]}-{n}"
    taken.add(code)
    return code


def apply_scheme_master(
    db: Session, schemes: list[ParsedScheme], synced_at: datetime | None = None
) -> ApplyReport:
    """Create or update AMCs and schemes, and add each scheme's latest NAV.

    Safe to run again: existing rows are updated, never duplicated. For funds already in
    the database the curated category label is kept (differences are reported, not
    applied), and the existing name and NAV history are never overwritten.
    """
    synced_at = synced_at or datetime.now(timezone.utc)
    report = ApplyReport()

    amcs = {_amc_key(a.name): a for a in db.query(AMC).all()}
    taken_codes = {a.amfi_code for a in amcs.values()}
    existing = {s.amfi_scheme_code: s for s in db.query(Scheme).all()}

    for parsed in schemes:
        assert parsed.amc is not None  # guaranteed by exclusion_reason
        key = _amc_key(parsed.amc)
        amc = amcs.get(key)
        if amc is None:
            amc = AMC(amfi_code=_amc_code(db, parsed.amc, taken_codes), name=_clean(parsed.amc))
            db.add(amc)
            db.flush()
            amcs[key] = amc
            report.amcs_created += 1

        category, sub_category = normalize_category(parsed.category_raw)
        plan = "Direct" if parsed.plan.lower() == "direct plan" else "Regular"

        scheme = existing.get(parsed.scheme_code)
        if scheme is None:
            scheme = Scheme(
                amfi_scheme_code=parsed.scheme_code,
                amc_id=amc.id,
                scheme_name=display_name(parsed),
                sebi_category=category,
                sebi_sub_category=sub_category,
                plan=plan,
                option="Growth",
                isin=parsed.isin,
                is_active=True,
                master_synced_at=synced_at,
                latest_nav_date=parsed.nav_date,
            )
            db.add(scheme)
            db.flush()
            existing[parsed.scheme_code] = scheme
            report.schemes_created += 1
        else:
            if scheme.sebi_category and scheme.sebi_category != category:
                report.category_differences.append(
                    (parsed.scheme_code, scheme.sebi_category, category)
                )
            elif not scheme.sebi_category:
                scheme.sebi_category = category
            scheme.sebi_sub_category = sub_category
            scheme.plan = plan
            scheme.option = "Growth"
            scheme.isin = parsed.isin or scheme.isin
            scheme.is_active = True
            scheme.master_synced_at = synced_at
            if parsed.nav_date and (
                scheme.latest_nav_date is None or parsed.nav_date > scheme.latest_nav_date
            ):
                scheme.latest_nav_date = parsed.nav_date
            report.schemes_updated += 1

    # Latest NAV for every scheme, skipping dates we already have.
    dates = {s.nav_date for s in schemes if s.nav_date}
    have: set[tuple[int, date]] = set()
    if dates:
        have = {
            (row.scheme_id, row.nav_date)
            for row in db.query(NAVHistoryDaily.scheme_id, NAVHistoryDaily.nav_date).filter(
                NAVHistoryDaily.nav_date.in_(dates)
            )
        }
    new_rows = []
    for parsed in schemes:
        scheme = existing[parsed.scheme_code]
        if (scheme.id, parsed.nav_date) in have or parsed.nav_date is None or parsed.nav is None:
            continue
        new_rows.append({"scheme_id": scheme.id, "nav_date": parsed.nav_date, "nav": parsed.nav})
        have.add((scheme.id, parsed.nav_date))
    if new_rows:
        db.bulk_insert_mappings(NAVHistoryDaily, new_rows)
    report.nav_rows_added = len(new_rows)

    db.commit()
    return report

"""Scheme master: parsing AMFI's file, the v1 scope rules, and writing to the database."""

import re
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.db.models import AMC, NAVHistoryDaily, Scheme
from app.services.scheme_master import (
    EXPECTED_COLUMNS,
    ParsedScheme,
    apply_scheme_master,
    display_name,
    exclusion_reason,
    normalize_category,
    parse_navall,
    split_supported,
)

SAMPLE = (Path(__file__).parent / "fixtures" / "navall_sample.txt").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def parsed():
    return parse_navall(SAMPLE)


@pytest.fixture(scope="module")
def by_code(parsed):
    return {s.scheme_code: s for s in parsed.schemes}


# ── Parsing ───────────────────────────────────────────────────────────────────


def test_reads_every_data_row_and_counts_unreadable_ones(parsed):
    data_rows = sum(1 for line in SAMPLE.splitlines() if re.match(r"^\d+;", line.strip()))
    assert len(parsed.schemes) == data_rows == 31
    assert parsed.malformed_lines == 1  # the "this line is not a data line" row


def test_latest_nav_date_is_the_newest_date_in_the_file(parsed):
    assert parsed.latest_nav_date == date(2026, 12, 9)


def test_category_and_fund_house_headers_apply_to_the_rows_below(by_code):
    axis = by_code["120465"]
    assert axis.amc == "Axis Mutual Fund"
    assert axis.fund_type == "Open Ended Schemes"
    assert axis.category_raw == "Equity Scheme - Large Cap Fund"
    assert by_code["170001"].fund_type == "Close Ended Schemes"


def test_fund_house_resets_after_a_category_header(by_code):
    # In the real file a category sometimes starts with rows and no fund house line.
    assert by_code["118554"].amc is None


def test_names_are_cleaned_and_fields_parsed(by_code):
    gilt = by_code["118464"]
    assert gilt.name == "Bandhan Gilt Fund"  # AMFI has extra spaces in it
    assert gilt.plan == "Direct Plan" and gilt.option == "Growth"
    assert gilt.nav == Decimal("41.2569")
    assert gilt.nav_date == date(2026, 12, 9)
    assert gilt.isin == "INF194K01Q29"


def test_isin_falls_back_to_the_second_isin_column(by_code):
    assert by_code["108557"].isin == "INF194K01EH8"  # first column present
    assert by_code["100999"].isin is None  # both are "-"


def test_a_scheme_without_a_valid_nav_has_none(by_code):
    assert by_code["100999"].nav is None


def test_layout_change_is_a_loud_error():
    changed = SAMPLE.replace("Plan;Option;", "Option;Plan;", 1)
    with pytest.raises(ValueError, match="changed the NAV file layout"):
        parse_navall(changed)


def test_old_six_column_layout_is_rejected():
    old = "Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Net Asset Value;Date\n"
    with pytest.raises(ValueError, match="changed the NAV file layout"):
        parse_navall(old)


def test_text_that_is_not_the_amfi_file_is_rejected():
    with pytest.raises(ValueError):
        parse_navall("<html>Service unavailable</html>")


def test_expected_columns_match_the_real_header():
    assert SAMPLE.splitlines()[0].split(";") == EXPECTED_COLUMNS


# ── v1 scope: open-ended, Direct or Regular, plain Growth, active ─────────────


@pytest.mark.parametrize(
    "code, reason",
    [
        ("135762", None),  # Direct, Growth Option
        ("135759", None),  # Regular, Growth Option
        ("129008", None),  # Direct, "Growth"
        ("138472", None),  # "Direct Growth"
        ("138470", None),  # "Regular Growth"
        ("120465", None),
        ("135765", "not the plain Growth option"),  # IDCW
        ("123689", "not the plain Growth option"),  # Annual Dividend
        ("119757", "not the plain Growth option"),  # Provident Fund and Trust-Growth
        ("109717", "not the plain Growth option"),  # Institutional Plan-Growth
        ("118506", "not the plain Growth option"),  # Retail Plan Growth
        ("130947", "plan not Direct or Regular"),  # old row with no plan
        ("148304", "segregated or unclaimed portfolio"),
        ("100999", "no valid NAV"),  # N.A.
        ("119097", "no recent NAV (inactive)"),  # last NAV in 2022
        ("118554", "no fund house listed"),
        ("170001", "not open ended"),
    ],
)
def test_exclusion_reasons(by_code, parsed, code, reason):
    assert exclusion_reason(by_code[code], parsed.latest_nav_date) == reason


def test_zero_nav_is_excluded_even_if_the_name_is_fine():
    scheme = ParsedScheme(
        "1", None, "Some Fund", "Direct Plan", "Growth", Decimal("0"), date(2026, 12, 9),
        "Some Mutual Fund", "Open Ended Schemes", "Equity Scheme - Large Cap Fund",
    )
    assert exclusion_reason(scheme, date(2026, 12, 9)) == "no valid NAV"


def test_split_supported_totals_add_up(parsed):
    supported, excluded = split_supported(parsed)
    assert len(supported) + sum(excluded.values()) == len(parsed.schemes)
    assert {s.scheme_code for s in supported} >= {"135762", "129008", "120465", "112277"}
    assert all(s.plan in ("Direct Plan", "Regular Plan") for s in supported)


def test_a_week_old_nav_is_still_active_but_eight_days_is_not(by_code):
    scheme = by_code["120465"]
    assert exclusion_reason(scheme, date(2026, 12, 16)) is None
    assert exclusion_reason(scheme, date(2026, 12, 17)) == "no recent NAV (inactive)"


# ── Category labels ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Equity Scheme - Large Cap Fund", ("Large Cap", "Large Cap Fund")),
        ("Equity Scheme - Mid Cap Fund", ("Mid Cap", "Mid Cap Fund")),
        ("Equity Scheme - Large & Mid Cap Fund", ("Large & Mid Cap", "Large & Mid Cap Fund")),
        ("Equity Scheme - ELSS", ("ELSS", "ELSS")),
        ("Debt Scheme - Short Duration Fund", ("Debt Short Duration", "Short Duration Fund")),
        ("Debt Scheme - Dynamic Bond", ("Debt Dynamic Bond", "Dynamic Bond")),
        (
            "Hybrid Scheme - Dynamic Asset Allocation or Balanced Advantage",
            ("Hybrid - Balanced Advantage", "Dynamic Asset Allocation or Balanced Advantage"),
        ),
        ("Hybrid Scheme - Aggressive Hybrid Fund", ("Hybrid - Aggressive Hybrid", "Aggressive Hybrid Fund")),
        ("Other Scheme - Index Funds", ("Index Fund", "Index Funds")),
        ("Children’s Fund - Childrens' Fund", ("Solution - Children", "Childrens' Fund")),
        (None, ("Unknown", "")),
    ],
)
def test_category_labels_match_the_ones_already_in_the_database(raw, expected):
    assert normalize_category(raw) == expected


def test_display_name_follows_the_existing_style(by_code):
    assert display_name(by_code["120465"]) == "Axis Large Cap Fund - Direct Plan - Growth"
    assert display_name(by_code["112277"]) == "Axis Large Cap Fund - Regular Plan - Growth"


# ── Writing to the database ───────────────────────────────────────────────────


@pytest.fixture()
def db(test_engine):
    """A session whose changes are rolled back, so these tests leave no trace."""
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    yield session
    session.close()
    transaction.rollback()
    connection.close()


@pytest.fixture()
def supported(parsed):
    return split_supported(parsed)[0]


def test_creates_fund_houses_schemes_and_latest_nav(db, supported):
    report = apply_scheme_master(db, supported)
    # Code 120716 already exists in the seeded test data, so it is updated, not created.
    assert report.schemes_created + report.schemes_updated == len(supported)
    assert report.schemes_updated == 1
    assert report.amcs_created >= 5

    scheme = db.query(Scheme).filter_by(amfi_scheme_code="120465").one()
    assert scheme.scheme_name == "Axis Large Cap Fund - Direct Plan - Growth"
    assert (scheme.plan, scheme.option) == ("Direct", "Growth")
    assert scheme.sebi_category == "Large Cap"
    assert scheme.sebi_sub_category == "Large Cap Fund"
    assert scheme.isin == "INF846K01EW2"
    assert scheme.is_active is True
    assert scheme.master_synced_at is not None

    nav = db.query(NAVHistoryDaily).filter_by(scheme_id=scheme.id).one()
    assert (nav.nav_date, float(nav.nav)) == (date(2026, 12, 9), 71.2345)
    assert report.nav_rows_added >= len(supported) - 1


def test_regular_and_direct_plans_are_separate_schemes(db, supported):
    apply_scheme_master(db, supported)
    plans = {
        s.amfi_scheme_code: s.plan
        for s in db.query(Scheme).filter(Scheme.amfi_scheme_code.in_(["120465", "112277"]))
    }
    assert plans == {"120465": "Direct", "112277": "Regular"}


def test_running_twice_changes_nothing(db, supported):
    apply_scheme_master(db, supported)
    second = apply_scheme_master(db, supported)
    assert second.schemes_created == 0
    assert second.amcs_created == 0
    assert second.schemes_updated == len(supported)
    assert second.nav_rows_added == 0
    assert db.query(Scheme).filter_by(amfi_scheme_code="120465").count() == 1


def test_funds_already_in_the_database_keep_their_curated_name_and_category(db, supported):
    amc = AMC(amfi_code="franklin-templeton", name="Franklin  Templeton Mutual Fund")
    db.add(amc)
    db.flush()
    db.add(
        Scheme(
            amfi_scheme_code="129008",
            amc_id=amc.id,
            scheme_name="Curated Franklin Name",
            sebi_category="Curated Label",
            plan="Direct",
            is_active=True,
        )
    )
    db.flush()

    report = apply_scheme_master(db, supported)

    scheme = db.query(Scheme).filter_by(amfi_scheme_code="129008").one()
    assert scheme.scheme_name == "Curated Franklin Name"
    assert scheme.sebi_category == "Curated Label"
    assert scheme.isin == "INF090I01KR8"  # new facts are still filled in
    assert ("129008", "Curated Label", "Debt Banking and PSU") in report.category_differences
    assert report.schemes_updated >= 1
    # The fund house matched despite different spacing, so no duplicate was created.
    assert db.query(AMC).filter(AMC.name.ilike("%franklin%")).count() == 1


def test_existing_price_history_is_not_touched(db, supported):
    apply_scheme_master(db, supported)
    scheme = db.query(Scheme).filter_by(amfi_scheme_code="120465").one()
    db.add(NAVHistoryDaily(scheme_id=scheme.id, nav_date=date(2026, 12, 8), nav=Decimal("70.0000")))
    db.flush()

    second = apply_scheme_master(db, supported)

    rows = db.query(NAVHistoryDaily).filter_by(scheme_id=scheme.id).order_by(NAVHistoryDaily.nav_date)
    assert [(r.nav_date, float(r.nav)) for r in rows] == [
        (date(2026, 12, 8), 70.0),
        (date(2026, 12, 9), 71.2345),
    ]
    assert second.nav_rows_added == 0


def test_fund_house_codes_stay_unique_when_names_start_the_same(db):
    def scheme(code, amc):
        return ParsedScheme(
            code, None, "A Fund", "Direct Plan", "Growth", Decimal("10"), date(2026, 12, 9),
            amc, "Open Ended Schemes", "Equity Scheme - Large Cap Fund",
        )

    apply_scheme_master(
        db,
        [
            scheme("900001", "Aditya Birla Sun Life Mutual Fund"),
            scheme("900002", "Aditya Birla Sun Life Alternate Fund"),
        ],
        synced_at=datetime(2026, 12, 10, tzinfo=timezone.utc),
    )
    codes = [a.amfi_code for a in db.query(AMC).filter(AMC.name.ilike("Aditya Birla%"))]
    assert len(codes) == 2 and len(set(codes)) == 2


# ── The real category names seen in AMFI's file (Dec 2026) ────────────────────

REAL_CATEGORIES = (Path(__file__).parent / "fixtures" / "amfi_categories.txt").read_text(
    encoding="utf-8"
).splitlines()


def test_every_real_category_gets_a_clean_label():
    for raw in REAL_CATEGORIES:
        label, _ = normalize_category(raw)
        assert label and label != "Unknown", raw
        assert "Scheme" not in label, (raw, label)
        assert "  " not in label, (raw, label)
        assert label == "Index Fund" or not label.endswith(" Fund"), (raw, label)
        assert "â" not in label and "\u2019" not in label, (raw, label)


@pytest.mark.parametrize(
    "styles, label",
    [
        (("Equity Scheme - Large Cap Fund", "Equity Schemes - Large Cap Fund"), "Large Cap"),
        (("Equity Scheme - Mid Cap Fund", "Equity Schemes - Mid Cap Fund"), "Mid Cap"),
        (("Equity Scheme - Small Cap Fund", "Equity Schemes - Small Cap Fund"), "Small Cap"),
        (("Equity Scheme - Flexi Cap Fund", "Equity Schemes - Flexi Cap Fund"), "Flexi Cap"),
        (("Equity Scheme - Multi Cap Fund", "Equity Schemes - Multi Cap Fund"), "Multi Cap"),
        (
            ("Equity Scheme - Large & Mid Cap Fund", "Equity Schemes - Large & Mid Cap Fund"),
            "Large & Mid Cap",
        ),
        (("Equity Scheme - ELSS", "Equity Schemes - ELSS- Tax Saver Fund"), "ELSS"),
        (
            (
                "Equity Scheme - Sectoral/ Thematic",
                "Equity Schemes - Sectoral Fund",
                "Equity Schemes - Thematic Fund",
            ),
            "Sectoral/Thematic",
        ),
        (
            ("Debt Scheme - Short Duration Fund", "Income/Debt Oriented Schemes - Short Term Fund"),
            "Debt Short Duration",
        ),
        (
            ("Debt Scheme - Liquid Fund", "Income/Debt Oriented Schemes - Liquid Fund"),
            "Debt Liquid",
        ),
        (
            (
                "Debt Scheme - Banking and PSU Fund",
                "Income/Debt Oriented Schemes - Banking and PSU Debt Fund",
            ),
            "Debt Banking and PSU",
        ),
        (
            (
                "Hybrid Scheme - Dynamic Asset Allocation or Balanced Advantage",
                "Hybrid Schemes - Balanced Advantage Fund/ Dynamic Asset Allocation",
            ),
            "Hybrid - Balanced Advantage",
        ),
        (
            ("Hybrid Scheme - Arbitrage Fund", "Hybrid Schemes - Arbitrage Fund"),
            "Hybrid - Arbitrage",
        ),
        (
            (
                "Other Scheme - Index Funds",
                "Index Funds - Equity Funds",
                "Index Funds - Debt Funds",
                "Index Funds - Hybrid Fund",
            ),
            "Index Fund",
        ),
        (
            (
                "Other Scheme - FoF Domestic",
                "Fund of Funds Scheme (Domestic) - Fund of Funds Scheme (Domestic)",
            ),
            "FoF Domestic",
        ),
        (
            ("Other Scheme - FoF Overseas", "Overseas Fund of Funds - Fund of Funds investing overseas"),
            "FoF Overseas",
        ),
        (
            (
                "Solution Oriented Scheme - Retirement Fund",
                "Solution Oriented Schemes ** - Retirement Fund",
            ),
            "Solution - Retirement",
        ),
        (
            (
                "Solution Oriented Scheme - Children’s Fund",
                "Children’s Fund - Childrens' Fund",
            ),
            "Solution - Children",
        ),
        (("Other Scheme - Gold ETF", "Exchange Traded Funds (ETFs) - Gold ETF"), "Gold ETF"),
        (("Other Scheme - Other ETFs", "Exchange Traded Funds (ETFs) - Other ETF"), "Other ETF"),
    ],
)
def test_different_naming_styles_map_to_one_label(styles, label):
    assert {normalize_category(raw)[0] for raw in styles} == {label}


def test_the_labels_the_benchmark_map_relies_on_exist():
    from app.services.benchmarks import BENCHMARK_BY_CATEGORY

    labels = {normalize_category(raw)[0] for raw in REAL_CATEGORIES}
    assert set(BENCHMARK_BY_CATEGORY) <= labels


# ── Encoding and duplicates ───────────────────────────────────────────────────


def test_curly_apostrophes_survive_parsing():
    text = SAMPLE.replace("Axis Children's Fund", "Axis Children’s Fund", 1)
    first = next(s for s in parse_navall(text).schemes if s.scheme_code == "135762")
    assert first.name == "Axis Children’s Fund"


def test_a_repeated_scheme_code_is_kept_once_with_the_newest_nav():
    older = SAMPLE + "\nOpen Ended Schemes(Equity Scheme - Large Cap Fund)\n\nAxis Mutual Fund\n\n"
    older += "120465;INF846K01EW2;-;Axis Large Cap Fund;Direct Plan;Growth Option;70.0000;08-Dec-2026\n"
    supported, excluded = split_supported(parse_navall(older))
    matches = [s for s in supported if s.scheme_code == "120465"]
    assert len(matches) == 1
    assert matches[0].nav == Decimal("71.2345")  # the 9 Dec entry wins
    assert excluded["duplicate scheme code"] == 1

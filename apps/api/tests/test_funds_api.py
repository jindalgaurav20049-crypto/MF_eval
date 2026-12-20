"""API tests against the small seeded test database (see conftest.py)."""

from datetime import date, timedelta

import pytest
from sqlalchemy import text

from tests.conftest import TEST_TODAY  # noqa: E402

PERIODS = ["1M", "3M", "6M", "1Y", "3Y", "5Y", "ALL"]


def _advanced(client, code):
    resp = client.get(f"/funds/{code}/summary?mode=advanced")
    assert resp.status_code == 200
    return resp.json()


def _returns_by_period(data):
    return {rm["period"]: rm for rm in data["return_metrics"]}


# ── Search ────────────────────────────────────────────────────────────────────


def test_search_by_name(client):
    data = client.get("/funds/search?q=Test").json()
    assert data["total"] == 9
    assert {r["scheme_id"] for r in data["results"]} >= {"100001", "100002", "100003"}


def test_search_by_category(client):
    data = client.get("/funds/search?q=Mid Cap").json()
    assert [r["scheme_id"] for r in data["results"]] == ["100002"]


def test_search_no_results(client):
    resp = client.get("/funds/search?q=xyznonexistent999")
    assert resp.status_code == 200
    assert resp.json()["total"] == 0


# ── Data freshness ────────────────────────────────────────────────────────────


def test_a_fund_with_recent_prices_says_how_old_they_are(client):
    data = client.get("/funds/100001/summary?mode=beginner").json()
    assert data["data_as_of"] == "2025-06-30"
    assert data["is_stale"] is False
    assert _advanced(client, "100001")["data_as_of"] == "2025-06-30"


def test_a_fund_whose_prices_stopped_is_marked_stale(client):
    for mode in ("beginner", "advanced"):
        data = client.get(f"/funds/100005/summary?mode={mode}").json()
        assert data["data_as_of"] == "2025-05-02"
        assert data["is_stale"] is True


def test_search_results_include_the_price_date(client):
    results = client.get("/funds/search?q=Lagging").json()["results"]
    assert results[0]["nav_date"] == "2025-05-02"


def test_compare_marks_each_fund_fresh_or_stale(client):
    schemes = client.get("/compare?scheme_ids=100001,100005&mode=advanced").json()["schemes"]
    assert [(s["data_as_of"], s["is_stale"]) for s in schemes] == [
        ("2025-06-30", False),
        ("2025-05-02", True),
    ]


def test_everything_is_stale_when_today_is_far_past_the_data(client):
    from app.main import app
    from app.services.daily_refresh import get_today

    app.dependency_overrides[get_today] = lambda: date(2025, 12, 1)
    try:
        assert client.get("/funds/100001/summary?mode=beginner").json()["is_stale"] is True
    finally:
        app.dependency_overrides[get_today] = lambda: TEST_TODAY


def test_data_status_reports_fresh_data(client):
    data = client.get("/data/status").json()
    assert data["status"] == "fresh"
    assert data["data_as_of"] == "2025-06-30"
    assert data["stale_funds"] == 1  # the lagging fund
    assert data["active_funds"] >= 7
    assert "up to date as of 30 Jun 2025" in data["message"]


def test_data_status_reports_stale_data(client):
    from app.main import app
    from app.services.daily_refresh import get_today

    app.dependency_overrides[get_today] = lambda: date(2025, 12, 1)
    try:
        data = client.get("/data/status").json()
    finally:
        app.dependency_overrides[get_today] = lambda: TEST_TODAY
    assert data["status"] == "stale"
    assert "may be out of date" in data["message"] and "30 Jun 2025" in data["message"]


# ── Unit changes ──────────────────────────────────────────────────────────────


def test_a_fund_that_changed_its_unit_size_has_sane_risk_numbers_and_says_so(client):
    data = _advanced(client, "100006")
    risk = data["risk_metrics"]
    # Without the correction this fund would show an absurd volatility from one +9,900% day.
    assert risk["std_dev_annualized"] < 2
    assert risk["max_drawdown_pct"] > -5
    assert len(data["data_notes"]) == 1
    assert "multiplied by 100" in data["data_notes"][0]
    assert "15 Mar 2022" in data["data_notes"][0]


def test_a_normal_fund_has_no_data_notes(client):
    assert _advanced(client, "100001")["data_notes"] == []
    assert client.get("/funds/100001/summary?mode=beginner").json()["data_notes"] == []


def test_the_latest_price_of_a_rebased_fund_is_what_amfi_published(client):
    results = client.get("/funds/search?q=Rebased").json()["results"]
    assert results[0]["nav"] > 1000  # current units, not rescaled


# ── Large moves that are kept ─────────────────────────────────────────────────


def test_a_lasting_crash_is_kept_in_the_risk_figures_and_explained(client):
    data = _advanced(client, "100007")
    assert data["risk_metrics"]["max_drawdown_pct"] < -45  # the halving is included, not hidden
    assert len(data["data_notes"]) == 1
    note = data["data_notes"][0]
    assert "-50% on 15 Mar 2023" in note
    assert "included in the risk figures" in note


# ── Beginner summary ──────────────────────────────────────────────────────────


def test_beginner_summary_for_a_long_history_fund(client):
    data = client.get("/funds/100001/summary?mode=beginner").json()
    assert data["scheme_id"] == "100001"
    assert data["mode"] == "beginner"
    assert data["yearly_growth_rate_3y"] is not None
    assert data["risk_level"] is not None
    assert isinstance(data["did_it_beat_index_3y"], bool)
    assert data["verdict"] in {"Strong", "Average", "Weak"}


def test_beginner_summary_for_a_new_fund_says_insufficient_data(client):
    data = client.get("/funds/100003/summary?mode=beginner").json()
    assert data["yearly_growth_rate_3y"] is None
    assert data["did_it_beat_index_3y"] is None
    assert data["verdict"] == "Insufficient Data"


# ── Advanced summary ──────────────────────────────────────────────────────────


def test_advanced_summary_lists_every_period_in_order(client):
    data = _advanced(client, "100001")
    assert [rm["period"] for rm in data["return_metrics"]] == PERIODS


def test_long_history_fund_has_every_period(client):
    returns = _returns_by_period(_advanced(client, "100001"))
    for period in PERIODS:
        assert returns[period]["absolute_return_pct"] is not None, period
    for period in ["1Y", "3Y", "5Y", "ALL"]:
        assert returns[period]["cagr_pct"] is not None, period


def test_periods_under_a_year_report_the_plain_gain_only(client):
    returns = _returns_by_period(_advanced(client, "100001"))
    for period in ["1M", "3M", "6M"]:
        assert returns[period]["cagr_pct"] is None
        assert returns[period]["absolute_return_pct"] is not None
        assert returns[period]["vs_benchmark_pct"] is None


def test_one_year_return_matches_a_hand_calculation(client, test_engine):
    with test_engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT n.nav_date, n.nav FROM nav_history_daily n "
                "JOIN scheme s ON s.id = n.scheme_id "
                "WHERE s.amfi_scheme_code = '100001' ORDER BY n.nav_date"
            )
        ).all()
    end_date, end_nav = rows[-1]
    target = end_date - timedelta(days=365)
    start_nav = [float(nav) for d, nav in rows if d <= target][-1]
    expected = (float(end_nav) / start_nav - 1) * 100

    returns = _returns_by_period(_advanced(client, "100001"))
    assert returns["1Y"]["absolute_return_pct"] == pytest.approx(expected, rel=1e-6)


def test_risk_metrics_and_drawdown_details(client):
    risk = _advanced(client, "100001")["risk_metrics"]
    assert risk["std_dev_annualized"] > 0
    assert risk["sharpe_ratio"] is not None
    assert risk["sortino_ratio"] is not None
    assert risk["max_drawdown_pct"] < 0

    dd = risk["drawdown"]
    assert dd["peak_date"] < dd["trough_date"]
    assert dd["fall_days"] > 0
    assert isinstance(dd["recovered"], bool)
    if dd["recovered"]:
        assert dd["trough_date"] < dd["recovery_date"]
        assert dd["recovery_days"] > 0
    else:
        assert dd["recovery_date"] is None
    assert dd["current_drawdown_pct"] <= 0


def test_new_fund_has_none_instead_of_made_up_numbers(client):
    data = _advanced(client, "100003")
    returns = _returns_by_period(data)
    for period in ["6M", "1Y", "3Y", "5Y"]:
        assert returns[period]["absolute_return_pct"] is None, period
        assert returns[period]["cagr_pct"] is None, period
    assert returns["1M"]["absolute_return_pct"] is not None
    assert returns["3M"]["absolute_return_pct"] is not None
    assert returns["ALL"]["absolute_return_pct"] is not None
    assert returns["ALL"]["cagr_pct"] is None  # under a year, never annualized

    risk = data["risk_metrics"]
    assert risk["std_dev_annualized"] is None
    assert risk["sharpe_ratio"] is None
    assert risk["sortino_ratio"] is None


# ── Benchmarks ────────────────────────────────────────────────────────────────


def test_mid_cap_fund_uses_its_tier_one_benchmark_via_a_proxy(client):
    data = _advanced(client, "100002")
    assert data["benchmark"] == "Nifty Midcap 150 TRI"
    assert data["benchmark_is_proxy"] is True
    assert "index fund that tracks the Nifty Midcap 150 TRI" in data["benchmark_note"]
    assert _returns_by_period(data)["3Y"]["vs_benchmark_pct"] is not None


def test_large_cap_fund_uses_the_additional_benchmark_and_says_so(client):
    data = _advanced(client, "100001")
    assert data["benchmark"] == "Nifty 50 TRI (additional benchmark)"
    assert "additional benchmark" in data["benchmark_note"]


def test_new_fund_has_no_benchmark_comparison_for_periods_it_lacks(client):
    returns = _returns_by_period(_advanced(client, "100003"))
    assert all(rm["vs_benchmark_pct"] is None for rm in returns.values())


def test_debt_fund_has_no_benchmark(client):
    data = _advanced(client, "100004")
    assert data["benchmark"] is None
    assert data["benchmark_is_proxy"] is None
    assert all(rm["vs_benchmark_pct"] is None for rm in data["return_metrics"])


def test_index_fund_itself_has_no_benchmark(client):
    assert _advanced(client, "120716")["benchmark"] is None


# ── Errors ────────────────────────────────────────────────────────────────────


def _assert_error(resp, status, code):
    assert resp.status_code == status
    body = resp.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    return body["error"]


def test_bad_fund_code_format(client):
    _assert_error(client.get("/funds/abc/summary"), 400, "invalid_scheme_id")


def test_unknown_fund(client):
    err = _assert_error(client.get("/funds/999999/summary"), 404, "scheme_not_found")
    assert err["details"] == {"scheme_id": "999999"}


def test_bad_mode(client):
    _assert_error(client.get("/funds/100001/summary?mode=expert"), 422, "invalid_mode")


def test_unknown_route(client):
    _assert_error(client.get("/nothing-here"), 404, "not_found")


def test_search_without_query_is_a_validation_error(client):
    _assert_error(client.get("/funds/search"), 422, "validation_error")


# ── Compare ───────────────────────────────────────────────────────────────────


def test_compare_two_funds(client):
    resp = client.get("/compare?scheme_ids=100001,100002&mode=advanced")
    assert resp.status_code == 200
    schemes = resp.json()["schemes"]
    assert [s["scheme_id"] for s in schemes] == ["100001", "100002"]
    assert schemes[0]["return_5y_cagr_pct"] is not None


def test_compare_gives_none_for_periods_a_fund_has_not_lived_through(client):
    schemes = client.get("/compare?scheme_ids=100001,100003&mode=advanced").json()["schemes"]
    old, new = schemes
    assert old["return_3y_cagr_pct"] is not None
    assert new["return_1y_pct"] is None
    assert new["return_3y_cagr_pct"] is None
    assert new["return_5y_cagr_pct"] is None
    assert new["std_dev_3y"] is None


def test_compare_beginner_mode_keeps_two_funds(client):
    data = client.get("/compare?scheme_ids=100001,100002,100004&mode=beginner").json()
    assert len(data["schemes"]) == 2
    assert data["note"]


def test_compare_needs_two_funds(client):
    _assert_error(client.get("/compare?scheme_ids=100001"), 422, "validation_error")


def test_compare_same_fund_twice_counts_once(client):
    _assert_error(client.get("/compare?scheme_ids=100001,100001"), 422, "validation_error")


def test_compare_too_many_funds(client):
    ids = "100001,100002,100003,100004,120716,153401"
    _assert_error(client.get(f"/compare?scheme_ids={ids}"), 422, "validation_error")


def test_compare_unknown_fund_lists_what_is_missing(client):
    err = _assert_error(client.get("/compare?scheme_ids=100001,999999"), 404, "scheme_not_found")
    assert err["details"] == {"missing": ["999999"]}


def test_compare_bad_code_format(client):
    _assert_error(client.get("/compare?scheme_ids=100001,abc"), 400, "invalid_scheme_id")

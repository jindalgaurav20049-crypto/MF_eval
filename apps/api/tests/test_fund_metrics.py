"""Pure tests for the period windows (no database needed)."""

from datetime import date, timedelta

import pytest

from app.services.fund_metrics import NavPoint, period_metrics, period_series, window_series

START = date(2020, 1, 1)


def _series(days: int, annual: float = 0.10, skip_weekends: bool = False) -> list[NavPoint]:
    points = []
    for i in range(days):
        d = START + timedelta(days=i)
        if skip_weekends and d.weekday() >= 5:
            continue
        points.append(NavPoint(d, 100 * (1 + annual) ** (i / 365.25)))
    return points


def test_window_starts_on_the_intended_day():
    series = _series(1200)
    window = window_series(series, 1)
    assert window is not None
    assert window[-1].nav_date - window[0].nav_date == timedelta(days=365)


def test_window_longer_than_history_is_none():
    assert window_series(_series(800), 5) is None


def test_window_with_a_stale_start_is_none():
    # One lone early NAV, then a two month gap. The one year window ends 2021-01-25, so its
    # intended start (2020-01-26) falls inside the gap, 25 days after the last earlier NAV.
    series = [NavPoint(START, 100.0)] + [
        NavPoint(date(2020, 3, 1) + timedelta(days=i), 101.0 + i * 0.01) for i in range(330)
    ]
    assert window_series(series, 1) is None
    assert window_series(series, 1, max_gap_days=30) is not None


def test_weekends_missing_still_gives_a_window():
    assert window_series(_series(1200, skip_weekends=True), 1) is not None


def test_all_needs_two_points():
    assert period_series(_series(1), "ALL") is None
    assert period_series(_series(2), "ALL") is not None


def test_one_year_cagr_matches_the_growth_rate():
    metrics = period_metrics(_series(1200), "1Y")
    assert metrics is not None
    assert metrics.cagr_pct == pytest.approx(10.0)
    # The window is 365 days, a hair under a year, so the plain gain is a hair under 10%.
    assert metrics.absolute_return_pct == pytest.approx((1.1 ** (365 / 365.25) - 1) * 100)


def test_three_year_cagr_differs_from_the_absolute_return():
    metrics = period_metrics(_series(1500), "3Y")
    assert metrics is not None
    assert metrics.cagr_pct == pytest.approx(10.0)
    assert metrics.absolute_return_pct == pytest.approx((1.1 ** (1095 / 365.25) - 1) * 100)


def test_short_periods_never_annualize():
    metrics = period_metrics(_series(400), "3M")
    assert metrics is not None
    assert metrics.cagr_pct is None
    assert metrics.absolute_return_pct == pytest.approx((1.1 ** (91 / 365.25) - 1) * 100)


def test_all_under_a_year_is_not_annualized():
    metrics = period_metrics(_series(200), "ALL")
    assert metrics is not None
    assert metrics.cagr_pct is None
    assert metrics.absolute_return_pct is not None


def test_period_the_fund_has_not_lived_through_is_none():
    assert period_metrics(_series(400), "3Y") is None


# ── Unit changes and data errors in price history ─────────────────────────────

from app.services.fund_metrics import (  # noqa: E402
    compute_metrics,
    describe_large_moves,
    normalize_nav_series,
    unit_factor,
)


def points(*navs, start=date(2020, 1, 1)):
    return [NavPoint(start + timedelta(days=i), float(n)) for i, n in enumerate(navs)]


def values(series):
    return [round(p.nav, 4) for p in series]


@pytest.mark.parametrize(
    "ratio, expected",
    [
        (10.0, 10.0), (100.04, 100.0), (9.6, 10.0), (10.5, 10.0), (1000.0, 1000.0),
        (0.1, 0.1), (0.0099, 0.01), (1.0, None), (2.0, None), (0.4, None), (30.0, None),
        (11.5, None), (0.5, None),
    ],
)
def test_unit_factor(ratio, expected):
    result = unit_factor(ratio)
    assert (result is None) if expected is None else result == pytest.approx(expected)


def test_a_normal_series_is_returned_untouched():
    series = points(10, 10.1, 10.05, 10.2)
    cleaned, notes = normalize_nav_series(series)
    assert cleaned is series and notes == []


def test_a_unit_change_up_rescales_all_earlier_prices():
    cleaned, notes = normalize_nav_series(points(10, 10.1, 10.2, 1020, 1030, 1040))
    assert values(cleaned) == [1000, 1010, 1020, 1020, 1030, 1040]
    assert len(notes) == 1
    assert "multiplied by 100" in notes[0] and "4 Jan 2020" in notes[0]


def test_a_unit_change_down_divides_earlier_prices():
    cleaned, notes = normalize_nav_series(points(1000, 1010, 101, 102))
    assert values(cleaned) == [100, 101, 101, 102]
    assert "divided by 10" in notes[0]


def test_the_days_real_market_move_rides_on_top_of_the_unit_change():
    cleaned, _ = normalize_nav_series(points(10, 10, 103.5, 103.6))
    # Earlier prices are scaled by exactly 10, so the 3.5% rise on that day stays a real return.
    assert values(cleaned) == [100, 100, 103.5, 103.6]


def test_two_unit_changes_compound():
    cleaned, notes = normalize_nav_series(points(10, 10, 100, 100, 1000, 1000))
    assert values(cleaned) == [1000, 1000, 1000, 1000, 1000, 1000]
    assert len(notes) == 2


def test_a_spike_that_reverts_is_a_data_error_and_is_dropped():
    cleaned, notes = normalize_nav_series(points(10, 10.1, 1010, 10.2, 10.3))
    assert values(cleaned) == [10, 10.1, 10.2, 10.3]
    assert "1 price(s)" in notes[0] and "ignored" in notes[0]


def test_a_bad_stretch_of_three_prices_is_dropped():
    cleaned, notes = normalize_nav_series(points(10, 10.1, 1010, 1011, 1012, 10.2, 10.3))
    assert values(cleaned) == [10, 10.1, 10.2, 10.3]
    assert "3 price(s)" in notes[0]


def test_a_jump_on_the_very_last_price_is_treated_as_a_unit_change():
    cleaned, _ = normalize_nav_series(points(10, 10.1, 101))
    assert values(cleaned) == [100, 101, 101]
    # If tomorrow's price reverts, the raw data is re-read and the error is dropped instead.
    cleaned, notes = normalize_nav_series(points(10, 10.1, 101, 10.2))
    assert values(cleaned) == [10, 10.1, 10.2] and "ignored" in notes[0]


def test_a_real_crash_that_is_not_a_power_of_ten_is_left_alone():
    series = points(100, 101, 40, 41, 42)  # -60%, a credit event for example
    cleaned, notes = normalize_nav_series(series)
    assert cleaned is series and notes == []


def test_normalizing_twice_changes_nothing_more():
    once, _ = normalize_nav_series(points(10, 10.1, 1010, 1020))
    twice, notes = normalize_nav_series(once)
    assert values(twice) == values(once) and notes == []


def test_short_series_are_returned_as_they_are():
    for series in (points(), points(5)):
        assert normalize_nav_series(series) == (series, [])


def test_metrics_are_sane_after_a_unit_change_and_absurd_before():
    base = [100 * (1.0002**i) for i in range(500)]
    raw = [n if i < 250 else n * 100 for i, n in enumerate(base)]
    start = date(2020, 1, 1)
    raw_series = [NavPoint(start + timedelta(days=i), n) for i, n in enumerate(raw)]
    cleaned, _ = normalize_nav_series(raw_series)

    broken = compute_metrics(raw_series)
    fixed = compute_metrics(cleaned)
    assert broken.std_dev_annualized_pct > 100  # one +9,900% day wrecks volatility
    assert fixed.std_dev_annualized_pct < 1  # a steady fund is steady
    assert fixed.max_drawdown_pct == pytest.approx(0.0, abs=1e-9)


# ── One-off spikes that are not a power of ten ────────────────────────────────


def test_a_big_spike_that_comes_straight_back_is_a_data_error():
    cleaned, notes = normalize_nav_series(points(10, 10.1, 29.5, 10.15, 10.2))  # +192%, then -66%
    assert values(cleaned) == [10, 10.1, 10.15, 10.2]
    assert "1 price(s)" in notes[0]


def test_a_dip_that_recovers_at_once_is_a_data_error():
    cleaned, _ = normalize_nav_series(points(10, 10.1, 5.25, 10.12, 10.2))  # -48%, then +93%
    assert values(cleaned) == [10, 10.1, 10.12, 10.2]


def test_a_spike_lasting_three_prices_is_dropped():
    cleaned, notes = normalize_nav_series(points(10, 10.1, 25, 25.5, 24, 10.2, 10.3))
    assert values(cleaned) == [10, 10.1, 10.2, 10.3]
    assert "3 price(s)" in notes[0]


def test_a_big_move_that_stays_is_left_alone_even_if_it_is_large():
    series = points(10, 10.1, 14.6, 14.7, 14.8)  # +45% and it holds
    cleaned, notes = normalize_nav_series(series)
    assert cleaned is series and notes == []


def test_a_crash_followed_by_only_a_partial_recovery_is_left_alone():
    series = points(100, 101, 40, 70, 72)  # -60%, then back to 70: not undone
    cleaned, notes = normalize_nav_series(series)
    assert cleaned is series and notes == []


def test_a_spike_and_a_unit_change_in_one_series():
    cleaned, notes = normalize_nav_series(points(10, 10.1, 29.5, 10.15, 1015, 1016))
    assert values(cleaned) == [1000, 1010, 1015, 1015, 1016]
    assert len(notes) == 2


def test_a_move_just_under_the_threshold_is_not_touched():
    series = points(10, 10.1, 14.0, 10.2)  # +38.6%: big, but under 40%
    cleaned, notes = normalize_nav_series(series)
    assert cleaned is series and notes == []


# ── Telling users about big moves that were kept ──────────────────────────────


def test_no_note_when_there_are_no_large_moves():
    assert describe_large_moves(points(10, 10.1, 10.2, 9.9)) == []


def test_a_kept_crash_gets_a_plain_note():
    notes = describe_large_moves(points(100, 101, 40, 41))
    assert len(notes) == 1
    assert "-60% on 3 Jan 2020" in notes[0]
    assert "included in the risk figures" in notes[0]


def test_the_two_biggest_moves_are_named_and_the_rest_counted():
    series = points(100, 150, 150, 60, 60, 20, 20, 40)  # +50%, -60%, -67%, +100%
    note = describe_large_moves(series)[0]
    assert "-67% on 6 Jan 2020" in note and "+100% on 8 Jan 2020" in note
    assert "(4 in total)" in note
    assert "+50%" not in note

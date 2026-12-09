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

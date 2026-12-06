from datetime import date, timedelta

import pytest
from analytics_engine.calculators.rolling import (
    RollingReturnPoint,
    rolling_returns,
    summarize_rolling_returns,
)

START = date(2020, 1, 1)


def _series(days: int, annual: float = 0.10, weekdays_only: bool = False):
    dates, navs = [], []
    for i in range(days):
        d = START + timedelta(days=i)
        if weekdays_only and d.weekday() >= 5:
            continue
        dates.append(d)
        navs.append(100 * (1 + annual) ** (i / 365.25))
    return dates, navs


def test_constant_growth_gives_constant_rolling_return():
    dates, navs = _series(1100)
    points = rolling_returns(dates, navs, window_years=1)
    assert points
    assert all(p.annualized_return == pytest.approx(0.10, abs=1e-9) for p in points)


def test_three_year_window_matches_growth_rate():
    dates, navs = _series(1500)
    points = rolling_returns(dates, navs, window_years=3)
    assert points
    assert all(p.annualized_return == pytest.approx(0.10, abs=1e-9) for p in points)


def test_number_of_windows_is_dates_with_a_full_window_behind_them():
    dates, navs = _series(1100)
    points = rolling_returns(dates, navs, window_years=1)
    expected = sum(1 for d in dates if d >= dates[0] + timedelta(days=365))
    assert len(points) == expected
    assert points[0].end_date == dates[0] + timedelta(days=365)


def test_weekends_missing_still_gives_the_same_return():
    dates, navs = _series(1100, weekdays_only=True)
    points = rolling_returns(dates, navs, window_years=1)
    assert points
    assert all(p.annualized_return == pytest.approx(0.10, abs=1e-9) for p in points)


def test_history_shorter_than_window_gives_empty_list():
    dates, navs = _series(200)
    assert rolling_returns(dates, navs, window_years=1) == []


def test_stale_start_nav_skips_the_window():
    # One lone early NAV, then a gap of two months, then daily data.
    early = [date(2020, 1, 1)]
    dates = early + [date(2020, 3, 1) + timedelta(days=i) for i in range(500)]
    navs = [100.0 * 1.1 ** ((d - early[0]).days / 365.25) for d in dates]

    strict = rolling_returns(dates, navs, window_years=1, max_gap_days=7)
    assert not any(date(2021, 1, 9) <= p.end_date <= date(2021, 2, 28) for p in strict)
    assert any(p.end_date >= date(2021, 3, 1) for p in strict)

    relaxed = rolling_returns(dates, navs, window_years=1, max_gap_days=100)
    assert any(date(2021, 1, 9) <= p.end_date <= date(2021, 2, 28) for p in relaxed)


def test_rolling_returns_validates_inputs():
    dates, navs = _series(400)
    with pytest.raises(ValueError, match="window_years"):
        rolling_returns(dates, navs, window_years=0)
    with pytest.raises(ValueError, match="same length"):
        rolling_returns(dates, navs[:-1], window_years=1)
    with pytest.raises(ValueError, match="positive"):
        rolling_returns(dates, [0.0] + navs[1:], window_years=1)
    with pytest.raises(ValueError, match="strictly increasing"):
        rolling_returns(list(reversed(dates)), navs, window_years=1)


def test_summary_hand_calculated():
    values = [-0.1, 0.0, 0.1, 0.2]
    points = [RollingReturnPoint(date(2023, 1, i + 1), v) for i, v in enumerate(values)]
    s = summarize_rolling_returns(points)
    assert s is not None
    assert s.count == 4
    assert s.minimum == -0.1
    assert s.maximum == 0.2
    assert s.median == pytest.approx(0.05)
    assert s.fraction_positive == 0.5  # zero does not count as positive


def test_summary_of_nothing_is_none():
    assert summarize_rolling_returns([]) is None

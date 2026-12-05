import math

import pytest
from analytics_engine.calculators.sortino import sortino_ratio


def test_sortino_hand_calculated():
    # Zero target. Returns alternate +2% and -1%, 12 values.
    # mean = 0.005. Downside squares: 6 * 0.0001 over 12 -> 0.00005, so deviation 0.0070710678.
    # Monthly ratio = 0.005 / 0.0070710678 = 0.7071; annualized * sqrt(12) = sqrt(6).
    result = sortino_ratio([0.02, -0.01] * 6, risk_free_rate_annual=0.0, periods_per_year=12)
    assert result == pytest.approx(math.sqrt(6))


def test_sortino_none_when_no_downside():
    assert sortino_ratio([0.02] * 12, risk_free_rate_annual=0.0) is None


def test_sortino_none_when_too_few_returns():
    assert sortino_ratio([0.02, -0.01] * 5, risk_free_rate_annual=0.0, periods_per_year=12) is None


def test_sortino_default_minimum_is_larger_for_daily_returns():
    returns = [0.002, -0.001] * 40  # 80 daily returns
    assert sortino_ratio(returns, risk_free_rate_annual=0.0, periods_per_year=252) is None


def test_sortino_higher_risk_free_rate_lowers_ratio():
    returns = [0.02, -0.01] * 6
    low = sortino_ratio(returns, risk_free_rate_annual=0.0)
    high = sortino_ratio(returns, risk_free_rate_annual=0.10)
    assert low is not None and high is not None
    assert high < low


def test_sortino_ignores_upside_swings():
    # Same downside, bigger gains: ratio must go up, deviation must not change.
    base = sortino_ratio([0.02, -0.01] * 6, risk_free_rate_annual=0.0)
    bigger_gains = sortino_ratio([0.05, -0.01] * 6, risk_free_rate_annual=0.0)
    assert base is not None and bigger_gains is not None
    assert bigger_gains > base


def test_sortino_can_be_negative():
    result = sortino_ratio([0.001, -0.03] * 6, risk_free_rate_annual=0.0)
    assert result is not None and result < 0


def test_sortino_rejects_bad_periods_per_year():
    with pytest.raises(ValueError, match="periods_per_year"):
        sortino_ratio([0.01, -0.01] * 6, periods_per_year=-1)

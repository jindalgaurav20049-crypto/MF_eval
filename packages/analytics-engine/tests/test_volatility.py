import math

import pytest
from analytics_engine.calculators.volatility import annualized_volatility


def test_volatility_hand_calculated():
    # Returns 0.01 and 0.03: mean 0.02, sample variance 0.0002, std 0.0141421...
    # Annualized with 12 periods: sqrt(0.0002 * 12) = 0.0489897...
    result = annualized_volatility([0.01, 0.03], periods_per_year=12, min_observations=2)
    assert result == pytest.approx(math.sqrt(0.0002 * 12))


def test_volatility_constant_returns_is_zero_not_none():
    result = annualized_volatility([0.001] * 200, periods_per_year=252)
    assert result == pytest.approx(0.0, abs=1e-12)


def test_volatility_scales_with_square_root_of_periods():
    returns = [0.01, -0.02, 0.015, -0.005] * 40
    daily = annualized_volatility(returns, periods_per_year=252)
    monthly = annualized_volatility(returns, periods_per_year=12)
    assert daily / monthly == pytest.approx(math.sqrt(252 / 12))


def test_volatility_none_below_default_minimum_for_daily():
    assert annualized_volatility([0.01, -0.01] * 30, periods_per_year=252) is None  # 60 < 126


def test_volatility_available_at_default_minimum_for_daily():
    assert annualized_volatility([0.01, -0.01] * 63, periods_per_year=252) is not None  # 126


def test_volatility_none_below_default_minimum_for_monthly():
    assert annualized_volatility([0.01, -0.01] * 5, periods_per_year=12) is None  # 10 < 12


def test_volatility_needs_at_least_two_returns_even_if_minimum_is_lower():
    assert annualized_volatility([0.01], periods_per_year=12, min_observations=1) is None


def test_volatility_empty_returns_none():
    assert annualized_volatility([]) is None


def test_volatility_rejects_bad_periods_per_year():
    with pytest.raises(ValueError, match="periods_per_year"):
        annualized_volatility([0.01, 0.02], periods_per_year=0)

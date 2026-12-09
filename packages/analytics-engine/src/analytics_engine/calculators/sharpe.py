"""Sharpe Ratio calculator."""

from __future__ import annotations

import math
import statistics

from analytics_engine.calculators._common import default_min_observations


def sharpe_ratio(
    returns: list[float],
    risk_free_rate_annual: float = 0.065,
    periods_per_year: int = 12,
    min_observations: int | None = None,
) -> float | None:
    """
    Compute the annualized Sharpe Ratio from a series of periodic returns.

    Returns None instead of raising when the result would be meaningless
    (insufficient data or zero standard deviation), so callers can safely
    display "N/A" in the UI rather than crashing.

    Formula:
        Sharpe = (mean_excess_return / std_dev_returns) * sqrt(periods_per_year)

    Args:
        returns: Periodic returns as decimals (e.g., monthly: [0.01, -0.02, ...]).
        risk_free_rate_annual: Annual risk-free rate as a decimal (default 6.5%, ~India T-bill).
        periods_per_year: Number of periods in a year (12 for monthly, 252 for daily).
        min_observations: Fewest returns that make the result meaningful. Defaults to
            about half a year (12 for monthly returns, 126 for daily returns).

    Returns:
        Annualized Sharpe Ratio, or None if computation is not meaningful.

    Examples:
        >>> result = sharpe_ratio([0.01, 0.02, -0.005, 0.015, 0.008] * 3)
        >>> result is not None
        True
    """
    minimum = (
        default_min_observations(periods_per_year)
        if min_observations is None
        else max(2, min_observations)
    )
    if len(returns) < minimum:
        return None

    risk_free_per_period = (1 + risk_free_rate_annual) ** (1.0 / periods_per_year) - 1
    excess_returns = [r - risk_free_per_period for r in returns]

    mean_excess = statistics.mean(excess_returns)

    try:
        std_dev = statistics.stdev(excess_returns)
    except statistics.StatisticsError:
        return None

    if std_dev == 0.0:
        return None

    return (mean_excess / std_dev) * math.sqrt(periods_per_year)

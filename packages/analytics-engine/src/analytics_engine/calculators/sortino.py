"""Sortino Ratio calculator."""

from __future__ import annotations

import math
import statistics

from analytics_engine.calculators._common import default_min_observations


def sortino_ratio(
    returns: list[float],
    risk_free_rate_annual: float = 0.065,
    periods_per_year: int = 12,
    min_observations: int | None = None,
) -> float | None:
    """
    Compute the annualized Sortino Ratio from a series of periodic returns.

    Sortino is like Sharpe, but it only counts downside moves as risk. A fund that
    swings up a lot is not penalized for it.

    Formula:
        target             = (1 + risk_free_rate_annual) ** (1 / periods_per_year) - 1
        downside_deviation = sqrt(mean(min(0, return - target) ** 2))   over ALL returns
        Sortino            = (mean(return) - target) / downside_deviation * sqrt(periods_per_year)

    The mean in the downside deviation divides by the total number of returns,
    not only the number of bad periods. This is the standard definition.

    Args:
        returns: Periodic returns as decimals.
        risk_free_rate_annual: Annual risk-free rate as a decimal (default 6.5%).
        periods_per_year: 252 for daily returns, 12 for monthly.
        min_observations: Fewest returns that make the result meaningful.
            Defaults to about half a year (see default_min_observations).

    Returns:
        Annualized Sortino Ratio, or None if there are too few returns or no
        return fell below the target (downside deviation of zero).

    Raises:
        ValueError: If periods_per_year is not positive.

    Examples:
        >>> round(sortino_ratio([0.02, -0.01] * 6, risk_free_rate_annual=0.0), 6)
        2.44949
    """
    if periods_per_year <= 0:
        raise ValueError(f"periods_per_year must be > 0, got {periods_per_year}")

    minimum = (
        default_min_observations(periods_per_year)
        if min_observations is None
        else max(2, min_observations)
    )
    if len(returns) < minimum:
        return None

    target = (1 + risk_free_rate_annual) ** (1.0 / periods_per_year) - 1
    mean_excess = statistics.mean(returns) - target

    downside_squares = [min(0.0, r - target) ** 2 for r in returns]
    downside_deviation = math.sqrt(sum(downside_squares) / len(returns))

    if downside_deviation == 0.0:
        return None

    return (mean_excess / downside_deviation) * math.sqrt(periods_per_year)

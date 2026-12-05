"""Annualized volatility calculator."""

from __future__ import annotations

import math
import statistics

from analytics_engine.calculators._common import default_min_observations


def annualized_volatility(
    returns: list[float],
    periods_per_year: int = 252,
    min_observations: int | None = None,
) -> float | None:
    """
    Compute annualized volatility (standard deviation of returns) as a decimal.

    Formula:
        volatility = sample_std_dev(returns) * sqrt(periods_per_year)

    The sample standard deviation divides by (n - 1). A fund whose returns never
    change has a volatility of 0.0, which is a real value and not "unavailable".

    Args:
        returns: Periodic returns as decimals (daily: [0.001, -0.002, ...]).
        periods_per_year: 252 for daily returns, 12 for monthly.
        min_observations: Fewest returns that make the result meaningful.
            Defaults to about half a year (see default_min_observations).

    Returns:
        Annualized volatility as a decimal (0.18 means 18%), or None if there
        are too few returns.

    Raises:
        ValueError: If periods_per_year is not positive.

    Examples:
        >>> round(annualized_volatility([0.01, 0.03], periods_per_year=12, min_observations=2), 6)
        0.04899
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

    return statistics.stdev(returns) * math.sqrt(periods_per_year)

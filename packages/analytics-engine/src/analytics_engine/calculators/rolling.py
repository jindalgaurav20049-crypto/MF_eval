"""Rolling returns: how a fund did over every window of a given length."""

from __future__ import annotations

import statistics
from bisect import bisect_right
from dataclasses import dataclass
from datetime import date, timedelta

from analytics_engine.calculators._common import validate_dated_series
from analytics_engine.calculators.cagr import cagr


@dataclass(frozen=True)
class RollingReturnPoint:
    end_date: date  # the day the window ends
    annualized_return: float  # decimal, e.g. 0.12 for 12% a year


@dataclass(frozen=True)
class RollingSummary:
    count: int  # number of windows
    minimum: float  # worst window
    maximum: float  # best window
    median: float
    fraction_positive: float  # share of windows with a return above 0, between 0 and 1


def rolling_returns(
    dates: list[date],
    navs: list[float],
    window_years: float,
    max_gap_days: int = 7,
) -> list[RollingReturnPoint]:
    """
    Annualized return of every window of `window_years` that ends on a NAV date.

    For each NAV date, the window starts `int(window_years * 365.25)` days earlier.
    The start NAV is the last one on or before that day, so weekends and holidays
    are handled. A window is skipped when the nearest earlier NAV is more than
    `max_gap_days` before the intended start, because the data there is missing.

    The return is annualized using the real number of days between the two NAV
    dates, the same convention as CAGR elsewhere. For a one-year window this equals
    the plain one-year return.

    Args:
        dates: NAV dates, strictly increasing (oldest first).
        navs: NAV values on those dates. Must be positive.
        window_years: Window length in years, e.g. 1, 3 or 5. Must be > 0.
        max_gap_days: Largest allowed gap between the intended start and the NAV used.

    Returns:
        One point per window, oldest first. Empty if the history is shorter than
        the window.

    Raises:
        ValueError: If inputs are inconsistent or window_years is not positive.

    Examples:
        >>> from datetime import date, timedelta
        >>> d0 = date(2020, 1, 1)
        >>> dates = [d0 + timedelta(days=i) for i in range(800)]
        >>> navs = [100 * 1.1 ** (i / 365.25) for i in range(800)]
        >>> points = rolling_returns(dates, navs, window_years=1)
        >>> round(points[0].annualized_return, 6)
        0.1
    """
    if window_years <= 0:
        raise ValueError(f"window_years must be > 0, got {window_years}")
    validate_dated_series(dates, navs)

    window_days = int(window_years * 365.25)
    points: list[RollingReturnPoint] = []

    for i, end_date in enumerate(dates):
        target = end_date - timedelta(days=window_days)
        if target < dates[0]:
            continue
        start_idx = bisect_right(dates, target) - 1
        if (target - dates[start_idx]).days > max_gap_days:
            continue
        elapsed_days = (end_date - dates[start_idx]).days
        if elapsed_days <= 0:
            continue
        value = cagr(navs[start_idx], navs[i], elapsed_days / 365.25)
        points.append(RollingReturnPoint(end_date=end_date, annualized_return=value))

    return points


def summarize_rolling_returns(points: list[RollingReturnPoint]) -> RollingSummary | None:
    """
    Summarize rolling windows: worst, best, median and the share that made money.

    Returns None when there are no windows, so the app can say "not enough history".
    """
    if not points:
        return None
    values = [p.annualized_return for p in points]
    return RollingSummary(
        count=len(values),
        minimum=min(values),
        maximum=max(values),
        median=statistics.median(values),
        fraction_positive=sum(1 for v in values if v > 0) / len(values),
    )

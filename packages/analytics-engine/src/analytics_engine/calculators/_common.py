"""Shared helpers for the calculators."""

from __future__ import annotations


def default_min_observations(periods_per_year: int) -> int:
    """Smallest sample we treat as meaningful: about half a year of data, never below 12.

    Monthly returns (12 per year) need 12 observations. Daily returns (252 per year)
    need 126. A fund with less history than this gets None, shown in the app as
    "not enough data", instead of a number built from a handful of points.
    """
    return max(12, periods_per_year // 2)


def validate_dated_series(dates: list, navs: list[float]) -> None:
    """Check that dates and NAVs line up, dates strictly increase and NAVs are positive."""
    if len(dates) != len(navs):
        raise ValueError(
            f"dates and navs must have the same length, got {len(dates)} and {len(navs)}"
        )
    if any(v <= 0 for v in navs):
        raise ValueError("All NAV values must be positive")
    if any(later <= earlier for earlier, later in zip(dates, dates[1:])):
        raise ValueError("dates must be strictly increasing (oldest first, no duplicates)")

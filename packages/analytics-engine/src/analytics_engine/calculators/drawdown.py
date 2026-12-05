"""Max Drawdown calculator."""

from __future__ import annotations

from dataclasses import dataclass


def max_drawdown(nav_series: list[float]) -> float:
    """
    Compute the maximum peak-to-trough drawdown from a NAV series.

    The result is a negative decimal (or 0.0 if no drawdown occurred),
    e.g., -0.285 for a 28.5% drawdown.

    Args:
        nav_series: Ordered list of NAV values (oldest first). Must be non-empty.

    Returns:
        Maximum drawdown as a negative decimal (0.0 if no drawdown).

    Raises:
        ValueError: If nav_series is empty or contains non-positive values.

    Examples:
        >>> max_drawdown([100, 120, 90, 110, 80, 130])
        -0.3333333333333333
    """
    if not nav_series:
        raise ValueError("nav_series must not be empty")
    if any(v <= 0 for v in nav_series):
        raise ValueError("All NAV values must be positive")

    peak = nav_series[0]
    max_dd = 0.0

    for nav in nav_series:
        if nav > peak:
            peak = nav
        drawdown = (nav - peak) / peak
        if drawdown < max_dd:
            max_dd = drawdown

    return max_dd


@dataclass(frozen=True)
class DrawdownDetails:
    """The deepest fall in a NAV series, and how long it took to fall and recover.

    Indices point into the NAV series you passed in, so the caller can map them
    to dates. For a series with no fall at all, peak, trough and recovery are None
    and is_recovered is True.
    """

    max_drawdown: float  # negative decimal, 0.0 if no fall
    peak_index: int | None  # where the NAV peaked before the deepest fall
    trough_index: int | None  # the lowest point of the deepest fall
    recovery_index: int | None  # first point back at or above the old peak
    is_recovered: bool  # False if the NAV has not yet returned to the old peak
    current_drawdown: float  # how far the last NAV is below its all-time high (<= 0)

    @property
    def fall_periods(self) -> int | None:
        """Number of periods from the peak down to the trough."""
        if self.peak_index is None or self.trough_index is None:
            return None
        return self.trough_index - self.peak_index

    @property
    def recovery_periods(self) -> int | None:
        """Number of periods from the trough back to the old peak, None if not recovered."""
        if self.trough_index is None or self.recovery_index is None:
            return None
        return self.recovery_index - self.trough_index


def drawdown_details(nav_series: list[float]) -> DrawdownDetails:
    """
    Find the maximum drawdown together with its peak, trough and recovery points.

    Recovery means the first period after the trough where the NAV is back at or
    above the peak level. If that never happens, the fund is still underwater and
    recovery_index is None.

    The maximum drawdown here always equals max_drawdown(nav_series). If two
    falls are equally deep, the earlier one is reported.

    Args:
        nav_series: Ordered list of NAV values (oldest first). Must be non-empty.

    Returns:
        A DrawdownDetails. Convert periods to time yourself: with daily data one
        period is one trading day, so use the dates at each index for calendar time.

    Raises:
        ValueError: If nav_series is empty or contains non-positive values.

    Examples:
        >>> d = drawdown_details([100, 120, 90, 110, 80, 130])
        >>> (d.peak_index, d.trough_index, d.recovery_index)
        (1, 4, 5)
    """
    if not nav_series:
        raise ValueError("nav_series must not be empty")
    if any(v <= 0 for v in nav_series):
        raise ValueError("All NAV values must be positive")

    running_peak_index = 0
    max_dd = 0.0
    peak_index: int | None = None
    trough_index: int | None = None

    for i, nav in enumerate(nav_series):
        if nav > nav_series[running_peak_index]:
            running_peak_index = i
        drawdown = (nav - nav_series[running_peak_index]) / nav_series[running_peak_index]
        if drawdown < max_dd:
            max_dd = drawdown
            peak_index = running_peak_index
            trough_index = i

    recovery_index: int | None = None
    if peak_index is not None and trough_index is not None:
        peak_value = nav_series[peak_index]
        for j in range(trough_index + 1, len(nav_series)):
            if nav_series[j] >= peak_value:
                recovery_index = j
                break

    all_time_high = max(nav_series)
    current = (nav_series[-1] - all_time_high) / all_time_high

    return DrawdownDetails(
        max_drawdown=max_dd,
        peak_index=peak_index,
        trough_index=trough_index,
        recovery_index=recovery_index,
        is_recovered=(peak_index is None) or (recovery_index is not None),
        current_drawdown=current,
    )

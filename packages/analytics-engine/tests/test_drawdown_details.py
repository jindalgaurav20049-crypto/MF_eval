import random

import pytest
from analytics_engine.calculators.drawdown import drawdown_details, max_drawdown


def test_details_simple_recovered():
    d = drawdown_details([100, 120, 90, 110, 80, 130])
    assert d.max_drawdown == pytest.approx(-1 / 3)
    assert (d.peak_index, d.trough_index, d.recovery_index) == (1, 4, 5)
    assert d.is_recovered is True
    assert d.fall_periods == 3
    assert d.recovery_periods == 1
    assert d.current_drawdown == 0.0  # 130 is a new high


def test_details_not_yet_recovered():
    d = drawdown_details([100, 120, 90, 100])
    assert d.max_drawdown == pytest.approx(-0.25)
    assert (d.peak_index, d.trough_index) == (1, 2)
    assert d.recovery_index is None
    assert d.is_recovered is False
    assert d.recovery_periods is None
    assert d.current_drawdown == pytest.approx(-20 / 120)


def test_details_no_drawdown():
    d = drawdown_details([100, 110, 120])
    assert d.max_drawdown == 0.0
    assert d.peak_index is None and d.trough_index is None and d.recovery_index is None
    assert d.is_recovered is True
    assert d.fall_periods is None and d.recovery_periods is None
    assert d.current_drawdown == 0.0


def test_details_single_value():
    d = drawdown_details([100.0])
    assert d.max_drawdown == 0.0
    assert d.is_recovered is True


def test_details_recovery_counts_at_exactly_the_old_peak():
    d = drawdown_details([100, 50, 100])
    assert d.recovery_index == 2


def test_details_picks_the_deepest_fall_not_the_first():
    d = drawdown_details([100, 90, 100, 150, 75, 150])
    assert d.max_drawdown == pytest.approx(-0.5)
    assert (d.peak_index, d.trough_index, d.recovery_index) == (3, 4, 5)


def test_details_equal_depth_reports_the_earlier_fall():
    d = drawdown_details([100, 80, 100, 80])
    assert d.max_drawdown == pytest.approx(-0.2)
    assert d.trough_index == 1


def test_details_current_drawdown_uses_all_time_high():
    d = drawdown_details([100, 200, 150, 160])
    assert d.current_drawdown == pytest.approx(-40 / 200)


def test_details_always_matches_max_drawdown():
    rng = random.Random(42)
    for _ in range(50):
        navs = [100.0]
        for _ in range(300):
            navs.append(navs[-1] * (1 + rng.uniform(-0.03, 0.03)))
        assert drawdown_details(navs).max_drawdown == pytest.approx(max_drawdown(navs))


def test_details_raises_on_empty():
    with pytest.raises(ValueError, match="must not be empty"):
        drawdown_details([])


def test_details_raises_on_non_positive_nav():
    with pytest.raises(ValueError, match="positive"):
        drawdown_details([100, 0, 50])

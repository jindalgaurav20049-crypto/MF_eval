"""FundLens Analytics Engine — metric computation for Indian mutual funds."""

__version__ = "0.1.0"

from analytics_engine.calculators.cagr import cagr
from analytics_engine.calculators.drawdown import DrawdownDetails, drawdown_details, max_drawdown
from analytics_engine.calculators.relative import RelativePerformance, relative_performance
from analytics_engine.calculators.rolling import (
    RollingReturnPoint,
    RollingSummary,
    rolling_returns,
    summarize_rolling_returns,
)
from analytics_engine.calculators.sharpe import sharpe_ratio
from analytics_engine.calculators.sortino import sortino_ratio
from analytics_engine.calculators.volatility import annualized_volatility

__all__ = [
    "DrawdownDetails",
    "RelativePerformance",
    "RollingReturnPoint",
    "RollingSummary",
    "annualized_volatility",
    "cagr",
    "drawdown_details",
    "max_drawdown",
    "relative_performance",
    "rolling_returns",
    "sharpe_ratio",
    "sortino_ratio",
    "summarize_rolling_returns",
]

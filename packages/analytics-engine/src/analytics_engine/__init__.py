"""FundLens Analytics Engine — metric computation for Indian mutual funds."""

__version__ = "0.1.0"

from analytics_engine.calculators.cagr import cagr
from analytics_engine.calculators.drawdown import DrawdownDetails, drawdown_details, max_drawdown
from analytics_engine.calculators.sharpe import sharpe_ratio
from analytics_engine.calculators.sortino import sortino_ratio
from analytics_engine.calculators.volatility import annualized_volatility

__all__ = [
    "DrawdownDetails",
    "annualized_volatility",
    "cagr",
    "drawdown_details",
    "max_drawdown",
    "sharpe_ratio",
    "sortino_ratio",
]

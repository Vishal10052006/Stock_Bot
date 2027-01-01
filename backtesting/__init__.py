"""Deterministic Backtesting, Verification and Scenario Analysis Package."""

from .costs import CostBreakdown, CostConfig, TransactionCostModel
from .engine import (
    BacktestConfig,
    BacktestResult,
    BacktestStep,
    HistoricalBacktestEngine,
)
from .fills import FillConfig, FillModel
from .metrics import BacktestMetrics, calculate_metrics
from .monte_carlo import (
    DistributionPercentiles,
    MonteCarloConfig,
    MonteCarloResult,
    run_monte_carlo_simulation,
    simulate_backtest_result,
)
from .reports import BacktestReport, build_report

BacktestEngine = HistoricalBacktestEngine

__all__ = [
    "BacktestConfig",
    "BacktestEngine",
    "BacktestMetrics",
    "BacktestReport",
    "BacktestResult",
    "BacktestStep",
    "CostBreakdown",
    "CostConfig",
    "DistributionPercentiles",
    "FillConfig",
    "FillModel",
    "HistoricalBacktestEngine",
    "MonteCarloConfig",
    "MonteCarloResult",
    "TransactionCostModel",
    "build_report",
    "calculate_metrics",
    "run_monte_carlo_simulation",
    "simulate_backtest_result",
]

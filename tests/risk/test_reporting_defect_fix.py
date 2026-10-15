"""Tests for reporting defect fix in Phase 11.2A candidate backtest runner.

Verifies that compute_drawdown_pct and build_candidate_performance_dict correctly
derive maximum_drawdown_pct and win_rate_pct from BacktestMetrics without raising
AttributeError: 'BacktestMetrics' object has no attribute 'maximum_drawdown_pct'.
"""

from __future__ import annotations

import pytest

from backtesting.metrics import BacktestMetrics
from scripts.trading.run_resized_candidate_backtest import (
    build_candidate_performance_dict,
    compute_drawdown_pct,
)


@pytest.fixture
def sample_metrics() -> BacktestMetrics:
    """Provide a mock BacktestMetrics instance matching real simulation structure."""
    return BacktestMetrics(
        trade_count=146,
        winning_trades=65,
        losing_trades=81,
        gross_pnl=-911.53,
        net_pnl=-10914.81,
        total_fees=2858.37,
        total_slippage=7145.91,
        win_rate=0.4452054794520548,
        average_win=542.11,
        average_loss=-445.67,
        profit_factor=0.659,
        expectancy=-74.76,
        maximum_drawdown=14624.06,
        sharpe_ratio=-0.45,
        sortino_ratio=-0.62,
        exposure_minutes=4320.0,
        turnover=1429185.0,
    )


def test_compute_drawdown_pct_normal():
    """Verify drawdown pct calculation under standard starting equity."""
    dd_pct = compute_drawdown_pct(14624.06, 100000.0)
    assert pytest.approx(dd_pct, rel=1e-5) == 14.62406


def test_compute_drawdown_pct_edge_cases():
    """Verify safe fallback to 0.0 on invalid or non-positive equity."""
    assert compute_drawdown_pct(14624.06, 0.0) == 0.0
    assert compute_drawdown_pct(14624.06, -50000.0) == 0.0
    assert compute_drawdown_pct(14624.06, None) == 0.0  # type: ignore[arg-type]


def test_build_candidate_performance_dict_no_attribute_error(sample_metrics: BacktestMetrics):
    """Verify that build_candidate_performance_dict does not access missing attributes on BacktestMetrics."""
    starting_equity = 100_000.0
    completed_trades = 146

    # This call must NOT raise AttributeError: 'BacktestMetrics' object has no attribute 'maximum_drawdown_pct'
    perf = build_candidate_performance_dict(
        metrics=sample_metrics,
        starting_equity=starting_equity,
        completed_trades=completed_trades,
    )

    assert isinstance(perf, dict)
    assert perf["maximum_drawdown"] == 14624.06
    assert pytest.approx(perf["maximum_drawdown_pct"], rel=1e-5) == 14.62406
    assert pytest.approx(perf["win_rate_pct"], rel=1e-5) == 44.520548
    assert perf["trade_count"] == 146
    assert perf["net_pnl"] == -10914.81
    assert perf["profit_factor"] == 0.659


def test_acceptance_criteria_drawdown_evaluation(sample_metrics: BacktestMetrics):
    """Verify that acceptance criteria evaluation works correctly with computed drawdown percentage."""
    perf = build_candidate_performance_dict(
        metrics=sample_metrics,
        starting_equity=100_000.0,
        completed_trades=146,
    )
    cand_max_dd_pct = float(perf["maximum_drawdown_pct"])

    # Baseline drawdown was 14,624.06 (14.62%). Bounded limit is 15,000 INR and 15%.
    c3_passed = sample_metrics.maximum_drawdown <= 15000.0 and cand_max_dd_pct <= 15.0
    assert c3_passed is True

    # If drawdown exceeds limit, criterion evaluates to False correctly
    large_dd_metrics = BacktestMetrics(
        trade_count=10,
        winning_trades=2,
        losing_trades=8,
        gross_pnl=-20000.0,
        net_pnl=-25000.0,
        total_fees=2500.0,
        total_slippage=2500.0,
        win_rate=0.2,
        average_win=100.0,
        average_loss=-500.0,
        profit_factor=0.25,
        expectancy=-250.0,
        maximum_drawdown=20000.0,
        sharpe_ratio=-1.0,
        sortino_ratio=-1.0,
        exposure_minutes=100.0,
        turnover=50000.0,
    )
    perf_large = build_candidate_performance_dict(
        metrics=large_dd_metrics,
        starting_equity=100_000.0,
        completed_trades=10,
    )
    cand_large_dd_pct = float(perf_large["maximum_drawdown_pct"])
    c3_large_passed = large_dd_metrics.maximum_drawdown <= 15000.0 and cand_large_dd_pct <= 15.0
    assert c3_large_passed is False

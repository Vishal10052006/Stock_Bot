"""Tests for AB-42 Monte Carlo trade-sequence scenario analysis."""

from __future__ import annotations

import json
import time

import numpy as np
import pandas as pd
import pytest

from backtesting.monte_carlo import (
    DistributionPercentiles,
    MonteCarloConfig,
    MonteCarloResult,
    run_monte_carlo_simulation,
    simulate_backtest_result,
)
from trading.paper.lifecycle import TradeOutcome
from trading.strategy.models import StrategyDirection


def _make_trade(pnl: float, gross: float | None = None) -> TradeOutcome:
    """Helper to create a valid TradeOutcome with deterministic timestamps."""
    gross_val = gross if gross is not None else pnl
    fee_val = max(0.0, gross_val - pnl)
    return TradeOutcome(
        symbol="ITC",
        direction=StrategyDirection.LONG,
        entry_time=pd.Timestamp("2026-01-01 09:15:00+05:30"),
        exit_time=pd.Timestamp("2026-01-01 09:30:00+05:30"),
        entry_price=100.0,
        exit_price=100.0 + gross_val,
        quantity=1.0,
        gross_pnl=gross_val,
        fees=fee_val,
        slippage_cost=0.0,
        net_pnl=pnl,
        holding_minutes=15.0,
        mae=min(pnl, 0.0),
        mfe=max(pnl, 0.0),
    )


class TestMonteCarloConfigValidation:
    """Validation test suite for MonteCarloConfig."""

    def test_default_config_is_valid(self) -> None:
        cfg = MonteCarloConfig()
        assert cfg.num_simulations == 10_000
        assert cfg.initial_equity == 100_000.0
        assert cfg.ruin_equity_threshold == 80_000.0
        assert cfg.seed == 42
        assert cfg.cost_basis == "net"

    @pytest.mark.parametrize("invalid_sims", [0, -10, "1000", None])
    def test_invalid_num_simulations_raises(self, invalid_sims: object) -> None:
        with pytest.raises(ValueError, match="num_simulations must be a positive integer"):
            MonteCarloConfig(num_simulations=invalid_sims)  # type: ignore[arg-type]

    @pytest.mark.parametrize("invalid_eq", [0.0, -1000.0, float("nan"), float("inf")])
    def test_invalid_initial_equity_raises(self, invalid_eq: float) -> None:
        with pytest.raises(ValueError, match="initial_equity must be positive and finite"):
            MonteCarloConfig(initial_equity=invalid_eq)

    @pytest.mark.parametrize("invalid_ruin", [-10.0, float("nan"), float("inf")])
    def test_invalid_ruin_threshold_raises(self, invalid_ruin: float) -> None:
        with pytest.raises(ValueError, match="ruin_equity_threshold must be non-negative and finite"):
            MonteCarloConfig(ruin_equity_threshold=invalid_ruin)

    def test_ruin_threshold_greater_than_initial_equity_raises(self) -> None:
        with pytest.raises(ValueError, match="ruin_equity_threshold must be strictly less than initial_equity"):
            MonteCarloConfig(initial_equity=100_000.0, ruin_equity_threshold=100_000.0)

        with pytest.raises(ValueError, match="ruin_equity_threshold must be strictly less than initial_equity"):
            MonteCarloConfig(initial_equity=100_000.0, ruin_equity_threshold=110_000.0)

    @pytest.mark.parametrize("invalid_conf", [0.0, 1.0, -0.5, 1.5, float("nan")])
    def test_invalid_confidence_level_raises(self, invalid_conf: float) -> None:
        with pytest.raises(ValueError, match="confidence_level must be in the open interval"):
            MonteCarloConfig(confidence_level=invalid_conf)

    def test_invalid_cost_basis_raises(self) -> None:
        with pytest.raises(ValueError, match="cost_basis must be 'net' or 'gross'"):
            MonteCarloConfig(cost_basis="unsupported")

    def test_invalid_sample_curves_count_raises(self) -> None:
        with pytest.raises(ValueError, match="sample_curves_count must be a non-negative integer"):
            MonteCarloConfig(sample_curves_count=-1)


class TestMonteCarloInputValidation:
    """Validation test suite for simulation inputs."""

    def test_empty_trades_raises_error(self) -> None:
        with pytest.raises(ValueError, match="trade outcomes or returns cannot be empty"):
            run_monte_carlo_simulation([])

        with pytest.raises(ValueError, match="trade outcomes or returns cannot be empty"):
            run_monte_carlo_simulation(())

    @pytest.mark.parametrize("nan_input", [
        [10.0, float("nan"), 5.0],
        [float("inf"), 1.0],
        [-float("inf"), 2.0],
    ])
    def test_non_finite_trade_values_raise_error(self, nan_input: list[float]) -> None:
        with pytest.raises(ValueError, match="trade values must be finite numbers"):
            run_monte_carlo_simulation(nan_input)

    def test_invalid_data_types_raise_error(self) -> None:
        with pytest.raises(ValueError, match="trades must contain numbers or TradeOutcome"):
            run_monte_carlo_simulation(["invalid_str", 12.0])  # type: ignore[list-item]


class TestMonteCarloDeterminismAndInvariants:
    """Test suite for numerical invariants, determinism, and reproducibility."""

    def test_deterministic_reproducibility(self) -> None:
        pnls = [120.0, -80.0, 45.0, -30.0, 200.0, -110.0, 60.0]
        cfg = MonteCarloConfig(num_simulations=500, seed=42)

        res1 = run_monte_carlo_simulation(pnls, config=cfg)
        res2 = run_monte_carlo_simulation(pnls, config=cfg)

        assert res1.terminal_equity.mean == res2.terminal_equity.mean
        assert res1.max_drawdown_amount.median == res2.max_drawdown_amount.median
        assert res1.ruin_probability == res2.ruin_probability
        assert res1.recovery_rate == res2.recovery_rate
        assert res1.sample_equity_curves == res2.sample_equity_curves

    def test_seed_variation_produces_distinct_paths(self) -> None:
        pnls = [100.0, -50.0, 75.0, -40.0]
        res1 = run_monte_carlo_simulation(pnls, config=MonteCarloConfig(num_simulations=500, seed=42))
        res2 = run_monte_carlo_simulation(pnls, config=MonteCarloConfig(num_simulations=500, seed=999))

        # Different seeds should produce distinct sampled equity paths
        assert res1.sample_equity_curves != res2.sample_equity_curves

    def test_pure_winning_trades_invariants(self) -> None:
        pnls = [50.0, 100.0, 75.0, 25.0]
        cfg = MonteCarloConfig(initial_equity=10_000.0, ruin_equity_threshold=8_000.0, seed=42)
        res = run_monte_carlo_simulation(pnls, config=cfg)

        assert res.max_drawdown_amount.max == 0.0
        assert res.max_drawdown_pct.max == 0.0
        assert res.longest_drawdown_trades.max == 0.0
        assert res.ruin_probability == 0.0
        assert res.recovery_rate == 1.0
        assert res.positive_terminal_rate == 1.0
        assert res.terminal_equity.min >= 10_000.0 + sum(pnls[:1])  # Min is strictly greater than initial equity

    def test_pure_losing_trades_invariants(self) -> None:
        pnls = [-500.0, -600.0, -400.0, -700.0]
        # Initial equity: 2000, ruin threshold: 1000. 4 trades will drop equity by ~2200, guaranteeing ruin.
        cfg = MonteCarloConfig(initial_equity=2_000.0, ruin_equity_threshold=1_000.0, num_simulations=500, seed=42)
        res = run_monte_carlo_simulation(pnls, config=cfg)

        assert res.positive_terminal_rate == 0.0
        assert res.ruin_probability == 1.0
        assert res.terminal_equity.mean < 2_000.0
        assert res.max_drawdown_amount.mean > 0.0

    def test_statistical_expectation_convergence(self) -> None:
        # Expected value of bootstrap sum: E[Sum] = N * mean(trade)
        pnls = np.array([200.0, -100.0, 150.0, -50.0, 100.0])
        trade_mean = float(np.mean(pnls))  # (200 - 100 + 150 - 50 + 100)/5 = 300/5 = 60.0
        n_trades = len(pnls)
        init_equity = 100_000.0

        cfg = MonteCarloConfig(num_simulations=20_000, initial_equity=init_equity, seed=42)
        res = run_monte_carlo_simulation(pnls, config=cfg)

        expected_terminal = init_equity + n_trades * trade_mean
        simulated_mean = res.terminal_equity.mean

        # Law of large numbers: 20,000 simulations should match within 0.5% standard error
        assert abs(simulated_mean - expected_terminal) / expected_terminal < 0.005

    def test_single_trade_input(self) -> None:
        res = run_monte_carlo_simulation([100.0], config=MonteCarloConfig(num_simulations=100, seed=42))
        assert res.sample_size == 1
        assert res.terminal_equity.mean == 100_100.0
        assert res.terminal_equity.std == 0.0
        assert res.max_drawdown_amount.mean == 0.0


class TestTradeOutcomeIntegration:
    """Test suite integrating TradeOutcome lifecycle objects with Indian fee structures."""

    def test_net_vs_gross_cost_basis(self) -> None:
        # Gross = 100.0, Net = 86.0 (14.0 bps transaction cost deduction)
        trade1 = _make_trade(pnl=86.0, gross=100.0)
        # Gross = -50.0, Net = -64.0
        trade2 = _make_trade(pnl=-64.0, gross=-50.0)
        trades = [trade1, trade2]

        cfg_net = MonteCarloConfig(cost_basis="net", num_simulations=1000, seed=42)
        res_net = run_monte_carlo_simulation(trades, config=cfg_net)

        cfg_gross = MonteCarloConfig(cost_basis="gross", num_simulations=1000, seed=42)
        res_gross = run_monte_carlo_simulation(trades, config=cfg_gross)

        # Gross terminal equity must be strictly greater than net terminal equity
        assert res_gross.terminal_equity.mean > res_net.terminal_equity.mean
        assert res_net.terminal_equity.mean < 100_000.0 + (100.0 - 50.0)

    def test_simulate_backtest_result_adapter(self) -> None:
        class MockBacktestResult:
            def __init__(self, outcomes: tuple[TradeOutcome, ...]) -> None:
                self.outcomes = outcomes

        trades = (_make_trade(10.0), _make_trade(-5.0))
        mock_result = MockBacktestResult(trades)

        res = simulate_backtest_result(mock_result, config=MonteCarloConfig(num_simulations=100, seed=42))
        assert res.sample_size == 2
        assert res.num_simulations == 100
        assert isinstance(res, MonteCarloResult)

    def test_simulate_backtest_result_rejects_invalid_type(self) -> None:
        with pytest.raises(ValueError, match="result object must have an 'outcomes' attribute"):
            simulate_backtest_result("not_a_result")


class TestMonteCarloSerializationAndReporting:
    """Test suite for JSON-safe serialization and reporting schema."""

    def test_to_dict_is_json_serializable(self) -> None:
        pnls = [15.0, -10.0, 25.0, -5.0, 30.0]
        cfg = MonteCarloConfig(num_simulations=500, sample_curves_count=5, seed=42)
        res = run_monte_carlo_simulation(pnls, config=cfg)

        d = res.to_dict()
        assert isinstance(d, dict)
        assert d["sample_size"] == 5
        assert d["num_simulations"] == 500
        assert "p05" in d["terminal_equity"]
        assert "p95" in d["max_drawdown_amount"]
        assert len(d["sample_equity_curves"]) == 5
        assert "p50" in d["percentile_curves"]

        # Ensure json.dumps passes without TypeError
        serialized = json.dumps(d)
        assert len(serialized) > 0
        parsed = json.loads(serialized)
        assert parsed["config"]["initial_equity"] == 100_000.0


class TestMonteCarloPerformanceBenchmark:
    """Performance verification ensuring vectorized execution speed."""

    def test_10k_simulation_performance(self) -> None:
        # Generate 100 realistic trades
        rng = np.random.default_rng(1234)
        trades = rng.normal(loc=25.0, scale=150.0, size=100).tolist()

        cfg = MonteCarloConfig(num_simulations=10_000, seed=42)
        t0 = time.perf_counter()
        res = run_monte_carlo_simulation(trades, config=cfg)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        assert res.num_simulations == 10_000
        assert res.sample_size == 100
        # Must execute within benchmark threshold (generous 500ms ceiling for CI/container jitter)
        assert elapsed_ms < 500.0, f"Monte Carlo simulation took {elapsed_ms:.2f}ms (threshold: 500ms)"

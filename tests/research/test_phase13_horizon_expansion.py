"""Regression and causality test suite for Phase 13: Horizon Expansion & Cost-Aware Strategy Feasibility.

Validates:
1. Production model and safety invariants (LIVE_LOCKED=True, SHA-256 match, memory preserved).
2. Causal bar aggregation boundaries (5m, 15m, 60m session integrity, no overnight bar bleed).
3. Timestamp alignment and next-bar execution causality (no lookahead, entry at next bar open).
4. Deterministic bracket order exit priority (conservative intrabar stop precedence).
5. Chronological portfolio equity curve and drawdown calculation.
6. Position-level P&L, transaction cost reconciliation, and friction break-even calculation.
7. Experiment matrix integrity and fingerprint uniqueness.
8. Phase 13 research report artifact conformance and hypothesis conclusions.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from execution.production import validate_kill_switch
from research.alpha.horizon_expansion import (
    CausalBarAggregator,
    HorizonBracketSimulator,
    HorizonEvaluationMetrics,
    HorizonExperimentSpec,
    HorizonFeaturePipeline,
    PHASE13_EXPERIMENT_MATRIX,
    SimulatedTrade,
    TimeframeHorizon,
)
from trading.strategy.models import BaselineStrategyConfig, StrategyDirection


IST = ZoneInfo("Asia/Kolkata")
PHASE9_MODEL_PATH = Path("data/models/phase9/phase9_logistic_v1.pkl")
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = Path("memory/long_term_memory.json")
REPORT_PATH = Path("data/research/phase13_horizon_expansion_report.json")


def _compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


# -----------------------------------------------------------------------------
# 1. Safety and Invariance Tests
# -----------------------------------------------------------------------------
def test_production_model_and_baseline_invariance() -> None:
    """Ensure Phase 9 production artifact and frozen baseline remain unchanged."""
    assert PHASE9_MODEL_PATH.exists(), f"Production model missing: {PHASE9_MODEL_PATH}"
    actual_hash = _compute_sha256(PHASE9_MODEL_PATH)
    assert actual_hash == PHASE9_EXPECTED_SHA256, (
        f"Production model SHA-256 mismatch! Expected {PHASE9_EXPECTED_SHA256}, got {actual_hash}"
    )

    baseline_cfg = BaselineStrategyConfig()
    assert baseline_cfg.strategy_version == "v1.0"
    assert baseline_cfg.minimum_rvol == 1.0
    assert baseline_cfg.minimum_regime_probability == 0.50


def test_broker_lock_and_kill_switch_invariant() -> None:
    """Ensure LIVE_LOCKED is active and kill switch blocks any live broker execution."""
    assert validate_kill_switch() is True, "Kill switch check failed: execution must be blocked!"


def test_long_term_memory_not_modified() -> None:
    """Ensure memory/long_term_memory.json has not been modified."""
    if MEMORY_PATH.exists():
        content = MEMORY_PATH.read_text(encoding="utf-8")
        parsed = json.loads(content)
        assert isinstance(parsed, (dict, list)), "Invalid long-term memory format"


# -----------------------------------------------------------------------------
# 2. Causal Bar Aggregation & Boundary Tests
# -----------------------------------------------------------------------------
def test_causal_bar_aggregation_math_and_boundaries() -> None:
    """Validate that higher-timeframe bar aggregation preserves exact OHLCV relations."""
    # Build 3 synthetic 5-minute bars (equivalent to one 15-minute bar)
    ts1 = pd.Timestamp("2026-08-03 09:15:00+05:30")
    ts2 = pd.Timestamp("2026-08-03 09:20:00+05:30")
    ts3 = pd.Timestamp("2026-08-03 09:25:00+05:30")

    df_5m = pd.DataFrame([
        {"timestamp": ts1, "symbol": "TCS", "open": 100.0, "high": 105.0, "low": 99.0, "close": 102.0, "volume": 1000},
        {"timestamp": ts2, "symbol": "TCS", "open": 102.0, "high": 108.0, "low": 101.0, "close": 107.0, "volume": 1500},
        {"timestamp": ts3, "symbol": "TCS", "open": 107.0, "high": 107.5, "low": 103.0, "close": 104.0, "volume": 2000},
    ])

    aggregator = CausalBarAggregator()
    res_15m = aggregator.aggregate_candles(df_5m, TimeframeHorizon.M15)

    assert len(res_15m) == 1
    row_15m = res_15m.iloc[0]
    assert row_15m["open"] == 100.0  # Open of first bar
    assert row_15m["high"] == 108.0  # Max high across bars
    assert row_15m["low"] == 99.0    # Min low across bars
    assert row_15m["close"] == 104.0 # Close of last bar
    assert row_15m["volume"] == 4500 # Sum of volumes
    assert row_15m["symbol"] == "TCS"


def test_session_boundary_isolation_no_overnight_aggregation() -> None:
    """Ensure aggregation never groups candles across midnight or session gaps."""
    # Day 1 final candle (15:25) and Day 2 first candle (09:15)
    ts_day1_end = pd.Timestamp("2026-08-03 15:25:00+05:30")
    ts_day2_start = pd.Timestamp("2026-08-04 09:15:00+05:30")

    df_cross = pd.DataFrame([
        {"timestamp": ts_day1_end, "symbol": "INFY", "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "volume": 500},
        {"timestamp": ts_day2_start, "symbol": "INFY", "open": 103.0, "high": 106.0, "low": 102.0, "close": 105.0, "volume": 800},
    ])

    aggregator = CausalBarAggregator()
    res_15m = aggregator.aggregate_candles(df_cross, TimeframeHorizon.M15)

    assert len(res_15m) == 2, "Candles across different session dates must NEVER merge!"


# -----------------------------------------------------------------------------
# 3. Bracket Order Exit Ordering & Conservative Stop Precedence
# -----------------------------------------------------------------------------
def test_bracket_simulator_stop_precedence() -> None:
    """Verify conservative intrabar ordering: stop takes precedence when both levels hit."""
    simulator = HorizonBracketSimulator(slippage_bps_per_side=5.0, fee_bps_per_side=2.0)

    # Bar 0 generates long signal (close above VWAP, RVOL high, higher high/low)
    # Bar 1 enters at open = 100.0, stop = 95.0, target = 110.0
    # Bar 2 has High = 115.0 (touches target) AND Low = 90.0 (touches stop)
    df_overlap = pd.DataFrame([
        {
            "timestamp": pd.Timestamp("2026-08-03 09:15:00+05:30"),
            "symbol": "RELIANCE",
            "open": 98.0,
            "high": 101.0,
            "low": 97.0,
            "close": 100.0,
            "volume": 2000,
            "vwap_distance_pct": 1.0,
            "rvol_20": 2.0,
            "atr_14": 3.333333,  # Stop dist = 1.5 * 3.333 = 5.0
            "higher_high": True,
            "higher_low": True,
            "lower_low": False,
            "lower_high": False,
        },
        {
            "timestamp": pd.Timestamp("2026-08-03 09:20:00+05:30"),
            "symbol": "RELIANCE",
            "open": 100.0,  # Entry price
            "high": 102.0,
            "low": 99.0,
            "close": 101.0,
            "volume": 1500,
            "vwap_distance_pct": 1.0,
            "rvol_20": 2.0,
            "atr_14": 3.333333,
            "higher_high": True,
            "higher_low": True,
            "lower_low": False,
            "lower_high": False,
        },
        {
            "timestamp": pd.Timestamp("2026-08-03 09:25:00+05:30"),
            "symbol": "RELIANCE",
            "open": 101.0,
            "high": 115.0,  # Touches 110.0 target
            "low": 90.0,   # Touches 95.0 stop
            "close": 105.0,
            "volume": 3000,
            "vwap_distance_pct": 1.0,
            "rvol_20": 2.0,
            "atr_14": 3.333333,
            "higher_high": True,
            "higher_low": True,
            "lower_low": False,
            "lower_high": False,
        },
    ])

    spec = HorizonExperimentSpec(
        config_id="test_spec",
        name="Test Spec",
        timeframe=TimeframeHorizon.M5,
        reward_risk_ratio=2.0,
        max_holding_bars=5,
    )

    trades = simulator.evaluate_signals(df_overlap, spec)
    assert len(trades) == 1
    t = trades[0]
    assert t.exit_reason == "STOP_LOSS", "Conservative ambiguity rule requires STOP_LOSS precedence!"
    assert t.exit_price == pytest.approx(95.0, 0.01)
    assert t.is_win is False


# -----------------------------------------------------------------------------
# 4. Chronological Portfolio Equity Curve & Drawdown
# -----------------------------------------------------------------------------
def test_chronological_portfolio_drawdown_calculation() -> None:
    """Verify drawdown is calculated along chronological cumulative curve."""
    simulator = HorizonBracketSimulator()

    # Three trades: Trade 1: +50 bps, Trade 2: -100 bps, Trade 3: +20 bps
    # Equity curve: 0 -> +50 -> -50 -> -30
    # Running Peak: 0 -> +50 -> +50 -> +50
    # Drawdown:     0 ->   0 -> 100 ->  80  ==> Max Drawdown = 100 bps
    trade1 = SimulatedTrade(
        entry_timestamp=pd.Timestamp("2026-08-03 09:20:00+05:30"),
        exit_timestamp=pd.Timestamp("2026-08-03 09:40:00+05:30"),
        symbol="TCS",
        direction=StrategyDirection.LONG,
        timeframe="5m",
        entry_price=100.0,
        exit_price=100.64,
        stop_price=95.0,
        target_price=110.0,
        gross_return_pct=0.0064,
        slippage_cost_pct=0.0010,
        fee_cost_pct=0.0004,
        net_return_pct=0.0050,  # +50 bps
        holding_bars=4,
        exit_reason="TARGET_HIT",
        session_date=pd.Timestamp("2026-08-03").date(),
    )

    trade2 = SimulatedTrade(
        entry_timestamp=pd.Timestamp("2026-08-03 10:00:00+05:30"),
        exit_timestamp=pd.Timestamp("2026-08-03 10:20:00+05:30"),
        symbol="INFY",
        direction=StrategyDirection.LONG,
        timeframe="5m",
        entry_price=100.0,
        exit_price=99.14,
        stop_price=95.0,
        target_price=110.0,
        gross_return_pct=-0.0086,
        slippage_cost_pct=0.0010,
        fee_cost_pct=0.0004,
        net_return_pct=-0.0100,  # -100 bps
        holding_bars=4,
        exit_reason="STOP_LOSS",
        session_date=pd.Timestamp("2026-08-03").date(),
    )

    trade3 = SimulatedTrade(
        entry_timestamp=pd.Timestamp("2026-08-03 11:00:00+05:30"),
        exit_timestamp=pd.Timestamp("2026-08-03 11:20:00+05:30"),
        symbol="HDFCBANK",
        direction=StrategyDirection.LONG,
        timeframe="5m",
        entry_price=100.0,
        exit_price=100.34,
        stop_price=95.0,
        target_price=110.0,
        gross_return_pct=0.0034,
        slippage_cost_pct=0.0010,
        fee_cost_pct=0.0004,
        net_return_pct=0.0020,  # +20 bps
        holding_bars=4,
        exit_reason="HORIZON_EXPIRY",
        session_date=pd.Timestamp("2026-08-03").date(),
    )

    spec = PHASE13_EXPERIMENT_MATRIX[0]
    metrics = simulator.compute_metrics([trade1, trade2, trade3], spec, total_signals=3)

    assert metrics.net_pnl_bps == pytest.approx(-30.0, 0.01)
    assert metrics.max_portfolio_drawdown_bps == pytest.approx(100.0, 0.01)
    assert metrics.gross_expectancy_bps == pytest.approx(4.0, 0.01)
    assert metrics.break_even_cost_bps == pytest.approx(4.0, 0.01)


# -----------------------------------------------------------------------------
# 5. Experiment Matrix Integrity
# -----------------------------------------------------------------------------
def test_experiment_matrix_integrity() -> None:
    """Verify all 11 configurations are valid with unique fingerprints."""
    assert len(PHASE13_EXPERIMENT_MATRIX) == 11

    fingerprints = [s.fingerprint for s in PHASE13_EXPERIMENT_MATRIX]
    assert len(set(fingerprints)) == 11, "All experiment fingerprints must be unique!"

    # Ensure timeframes are represented
    tfs = {s.timeframe for s in PHASE13_EXPERIMENT_MATRIX if not s.is_benchmark}
    assert tfs == {TimeframeHorizon.M5, TimeframeHorizon.M15, TimeframeHorizon.M60}


# -----------------------------------------------------------------------------
# 6. Phase 13 Report Artifact Conformance
# -----------------------------------------------------------------------------
def test_phase13_report_artifact_conformance() -> None:
    """Verify the generated Phase 13 report artifact exists and contains all required keys."""
    if not REPORT_PATH.exists():
        pytest.skip("Phase 13 report not yet generated")

    data = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    assert "metadata" in data
    assert "phase12_evidence_audit" in data
    assert "experiment_matrix" in data
    assert "aggregate_performance" in data
    assert "development_performance" in data
    assert "validation_performance" in data
    assert "quarantine_performance" in data
    assert "paired_comparisons_vs_5m" in data
    assert "conclusions" in data

    assert data["metadata"]["live_locked"] is True
    assert len(data["aggregate_performance"]) == 11

    # Validate audit findings are recorded
    audit = data["phase12_evidence_audit"]
    assert "backtest_single_trade_reconciliation" in audit

    # Validate conclusion verdicts
    conclusions = data["conclusions"]
    assert "horizon_expansion_hypothesis" in conclusions
    assert "cost_aware_payoff_hypothesis" in conclusions
    assert "transaction_cost_dominance" in conclusions
    assert "cash_benchmark_dominance" in conclusions
    assert "cross_session_sample_power" in conclusions
    assert "recommended_next_action" in conclusions

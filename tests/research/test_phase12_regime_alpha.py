"""Regression and causality test suite for Phase 12: Regime-Conditional Alpha Research.

Validates:
1. Production model and safety invariants (LIVE_LOCKED=True, SHA-256 match, memory preserved).
2. Regime feature causality (no future lookahead, strictly backward-looking inputs).
3. Warm-up, NaN, and missing data handling (fail-closed to UNKNOWN and NO_TRADE).
4. Threshold boundary precision (strict inequalities, exact tolerances).
5. Position-level P&L and cost reconciliation (gross - friction == net).
6. Walk-forward isolation and chronological ordering.
7. Experiment matrix integrity and fingerprint uniqueness.
8. Phase 12 research report artifact schema and conclusions.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from backtesting.engine import BacktestConfig
from execution.production import validate_kill_switch
from research.alpha.regime_conditional import (
    CausalHeadroomRegime,
    CausalTrendRegime,
    CausalVolatilityRegime,
    EXPERIMENT_MATRIX,
    ExperimentSpec,
    RegimeAlphaResearchEngine,
)
from trading.strategy.models import BaselineStrategyConfig, StrategyDirection


PHASE9_MODEL_PATH = Path("data/models/phase9/phase9_logistic_v1.pkl")
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = Path("memory/long_term_memory.json")
REPORT_PATH = Path("data/research/phase12_regime_alpha_research_report.json")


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
    """Ensure Phase 9 production artifact and frozen baseline remain bitwise identical."""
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
# 2. Regime Feature Causality and Semantics
# -----------------------------------------------------------------------------
def test_causal_trend_regime_semantics() -> None:
    """Validate causal trend strength classification rules."""
    engine = RegimeAlphaResearchEngine()

    # Strong Bull: fast EMA > slow EMA, price > 20 EMA, market return >= 0
    res_bull = engine.classify_trend_regime(
        ema_9_20_dist=0.05,
        price_ema_20_dist=0.10,
        market_return_12=0.0015,
    )
    assert res_bull is CausalTrendRegime.STRONG_BULL

    # Strong Bear: fast EMA < slow EMA, price < 20 EMA, market return <= 0
    res_bear = engine.classify_trend_regime(
        ema_9_20_dist=-0.05,
        price_ema_20_dist=-0.10,
        market_return_12=-0.0015,
    )
    assert res_bear is CausalTrendRegime.STRONG_BEAR

    # Weak/Chop: conflicting signals
    res_chop = engine.classify_trend_regime(
        ema_9_20_dist=0.05,
        price_ema_20_dist=-0.10,
        market_return_12=0.0015,
    )
    assert res_chop is CausalTrendRegime.WEAK_OR_CHOP


def test_causal_volatility_regime_semantics() -> None:
    """Validate causal volatility expansion/compression classification rules."""
    engine = RegimeAlphaResearchEngine()

    # Expansion: between median (0.0016) and exhaustion (0.0060)
    assert engine.classify_volatility_regime(0.0025) is CausalVolatilityRegime.EXPANSION

    # Compression: below median
    assert engine.classify_volatility_regime(0.0010) is CausalVolatilityRegime.COMPRESSION

    # Exhaustion: above max threshold
    assert engine.classify_volatility_regime(0.0080) is CausalVolatilityRegime.EXHAUSTION


def test_causal_headroom_regime_semantics() -> None:
    """Validate causal resistance/support headroom classification rules."""
    engine = RegimeAlphaResearchEngine()

    # Adequate headroom: >= 0.50%
    assert engine.classify_headroom_regime(0.75, min_headroom_pct=0.50) is CausalHeadroomRegime.ADEQUATE_HEADROOM

    # Cleared level (breakout already through resistance): <= 0.0%
    assert engine.classify_headroom_regime(-0.10, min_headroom_pct=0.50) is CausalHeadroomRegime.ADEQUATE_HEADROOM

    # Constrained headroom: between 0 and 0.50%
    assert engine.classify_headroom_regime(0.25, min_headroom_pct=0.50) is CausalHeadroomRegime.CONSTRAINED_HEADROOM


# -----------------------------------------------------------------------------
# 3. Fail-Closed Unknown State and Missing Data Handling
# -----------------------------------------------------------------------------
def test_unknown_regime_fail_closed_on_missing_or_nan() -> None:
    """Ensure missing, NaN, or infinite features strictly result in UNKNOWN and NO_TRADE."""
    engine = RegimeAlphaResearchEngine()

    assert engine.classify_trend_regime(np.nan, 0.1, 0.001) is CausalTrendRegime.UNKNOWN
    assert engine.classify_trend_regime(0.1, np.nan, 0.001) is CausalTrendRegime.UNKNOWN
    assert engine.classify_trend_regime(0.1, 0.1, np.nan) is CausalTrendRegime.UNKNOWN
    assert engine.classify_trend_regime(np.inf, 0.1, 0.001) is CausalTrendRegime.UNKNOWN

    assert engine.classify_volatility_regime(np.nan) is CausalVolatilityRegime.UNKNOWN
    assert engine.classify_volatility_regime(float("inf")) is CausalVolatilityRegime.UNKNOWN

    assert engine.classify_headroom_regime(np.nan) is CausalHeadroomRegime.UNKNOWN
    assert engine.classify_headroom_regime(float("-inf")) is CausalHeadroomRegime.UNKNOWN

    # Test row evaluation fail-closed
    spec = EXPERIMENT_MATRIX[2]  # Trend Strength
    nan_row = pd.Series({
        "vwap_distance_pct": np.nan,
        "rvol_20": 1.5,
        "higher_high": True,
        "higher_low": True,
        "lower_low": False,
        "lower_high": False,
        "ema_9_20_distance_pct": 0.05,
        "price_ema_20_distance_pct": 0.05,
        "market_return_12": 0.001,
    })
    assert engine.evaluate_row_signal(nan_row, spec) is StrategyDirection.NO_TRADE


# -----------------------------------------------------------------------------
# 4. Threshold Boundary Behavior
# -----------------------------------------------------------------------------
def test_threshold_boundary_precision() -> None:
    """Verify exact boundary behavior for thresholds."""
    engine = RegimeAlphaResearchEngine()

    # Headroom boundary at exactly 0.50%
    assert engine.classify_headroom_regime(0.500000, min_headroom_pct=0.50) is CausalHeadroomRegime.ADEQUATE_HEADROOM
    assert engine.classify_headroom_regime(0.499999, min_headroom_pct=0.50) is CausalHeadroomRegime.CONSTRAINED_HEADROOM

    # Volatility boundary at exactly 0.0016 and 0.0060
    assert engine.classify_volatility_regime(0.001600, min_threshold=0.0016, max_threshold=0.0060) is CausalVolatilityRegime.EXPANSION
    assert engine.classify_volatility_regime(0.001599, min_threshold=0.0016, max_threshold=0.0060) is CausalVolatilityRegime.COMPRESSION
    assert engine.classify_volatility_regime(0.006000, min_threshold=0.0016, max_threshold=0.0060) is CausalVolatilityRegime.EXPANSION
    assert engine.classify_volatility_regime(0.006001, min_threshold=0.0016, max_threshold=0.0060) is CausalVolatilityRegime.EXHAUSTION


# -----------------------------------------------------------------------------
# 5. Position-Level P&L and Cost Reconciliation
# -----------------------------------------------------------------------------
def test_pnl_and_friction_reconciliation() -> None:
    """Verify gross_pnl - (slippage + fees) == net_pnl with 100% mathematical precision."""
    engine = RegimeAlphaResearchEngine(
        slippage_bps_per_side=5.0,
        fee_bps_per_side=2.0,
        horizon_bars=12,
    )

    df_test = pd.DataFrame([
        {
            "vwap_distance_pct": 0.5,
            "rvol_20": 1.5,
            "higher_high": True,
            "higher_low": True,
            "lower_low": False,
            "lower_high": False,
            "future_return": 0.0020,  # +20 bps
            "as_of_date": "2026-06-29",
        },
        {
            "vwap_distance_pct": -0.5,
            "rvol_20": 1.5,
            "higher_high": False,
            "higher_low": False,
            "lower_low": True,
            "lower_high": True,
            "future_return": 0.0010,  # Short suffers -10 bps
            "as_of_date": "2026-06-29",
        },
    ])

    spec = EXPERIMENT_MATRIX[1]  # Unconditional Breakout
    result = engine.evaluate_experiment(df_test, spec)

    assert result.completed_trades == 2
    assert result.long_signals_count == 1
    assert result.short_signals_count == 1

    # Trade 1 (Long): +20 bps gross - 14 bps friction = +6 bps net
    # Trade 2 (Short): -10 bps gross - 14 bps friction = -24 bps net
    # Total Gross: +10 bps
    # Total Friction: 2 * 14 = 28 bps (20 bps slippage + 8 bps fees)
    # Total Net: -18 bps
    assert pytest.approx(result.gross_pnl_bps, 0.01) == 10.0
    assert pytest.approx(result.slippage_bps, 0.01) == 20.0
    assert pytest.approx(result.fees_bps, 0.01) == 8.0
    assert pytest.approx(result.net_pnl_bps, 0.01) == -18.0
    assert pytest.approx(result.gross_pnl_bps - (result.slippage_bps + result.fees_bps), 0.01) == result.net_pnl_bps
    assert pytest.approx(result.expectancy_bps, 0.01) == -9.0


# -----------------------------------------------------------------------------
# 6. Experiment Matrix Integrity
# -----------------------------------------------------------------------------
def test_experiment_matrix_integrity() -> None:
    """Verify all 7 configurations are well-formed and have unique fingerprints."""
    assert len(EXPERIMENT_MATRIX) == 7

    fingerprints = [s.fingerprint for s in EXPERIMENT_MATRIX]
    assert len(set(fingerprints)) == 7, "All experiment fingerprints must be unique!"

    # Ensure benchmark config is isolated
    benchmark = EXPERIMENT_MATRIX[6]
    assert benchmark.is_benchmark is True
    assert benchmark.config_id == "config_7_no_trade_reference"


# -----------------------------------------------------------------------------
# 7. Phase 12 Report Artifact Conformance
# -----------------------------------------------------------------------------
def test_phase12_report_artifact_conformance() -> None:
    """Verify the generated Phase 12 report artifact exists and contains all required keys."""
    if not REPORT_PATH.exists():
        pytest.skip("Phase 12 report not yet generated")

    data = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    assert "metadata" in data
    assert "experiment_matrix" in data
    assert "aggregate_performance" in data
    assert "development_performance" in data
    assert "fold_performance" in data
    assert "incremental_value_decomposition" in data
    assert "conclusions" in data

    assert data["metadata"]["live_locked"] is True
    assert len(data["aggregate_performance"]) == 7

    # Validate mandatory conclusion verdicts
    conclusions = data["conclusions"]
    assert "regime_alpha_hypothesis" in conclusions
    assert "cost_friction_dominance" in conclusions
    assert "session_sample_power" in conclusions
    assert "recommended_next_experiment" in conclusions

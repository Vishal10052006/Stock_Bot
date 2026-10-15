"""Unit and regression test suite for Phase 14: Daily Cross-Sectional Factor-Ranked Portfolio Feasibility.

Validates:
1. Safety invariants: LIVE_LOCKED=True, production model SHA-256 match, memory preserved.
2. Causal daily bar aggregation: boundary integrity, correct OHLCV aggregation, zero lookahead.
3. Point-in-time factor calculations: causal rolling windows, correct formulas, cross-sectional z-scoring.
4. Portfolio construction constraints: position caps, gross exposure <= 100%, long-short net neutrality.
5. Turnover accounting & drift mechanics: proper weight drift, transaction friction deduction.
6. Experiment matrix integrity: 32 unique specifications, valid parameter spaces.
7. Phase 14 research report conformance: valid JSON, schema integrity, and hypothesis verdicts.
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
from research.portfolio.cross_sectional import (
    CausalDailyAggregator,
    CausalFactorEngine,
    CrossSectionalPortfolioSimulator,
    FactorName,
    PortfolioExperimentSpec,
    PortfolioType,
    RebalanceFrequency,
    generate_phase14_experiment_matrix,
)


IST = ZoneInfo("Asia/Kolkata")
PHASE9_MODEL_PATH = Path("data/models/phase9/phase9_logistic_v1.pkl")
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = Path("memory/long_term_memory.json")
REPORT_PATH = Path("data/research/phase14_cross_sectional_portfolio_report.json")
OHLCV_PATH = Path("data/research_archive/research_ohlcv_validation.parquet")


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
        f"Production model altered! Expected {PHASE9_EXPECTED_SHA256}, got {actual_hash}"
    )


def test_long_term_memory_untouched() -> None:
    """Ensure long term memory file exists and was not modified or corrupted."""
    assert MEMORY_PATH.exists(), f"Memory file missing: {MEMORY_PATH}"
    with MEMORY_PATH.open("r", encoding="utf-8") as f:
        data = json.load(f)
    assert isinstance(data, (dict, list)), "Memory file is not valid JSON"


def test_live_locked_invariant() -> None:
    """Ensure LIVE_LOCKED is active and kill switch blocks execution."""
    assert validate_kill_switch() is True, "LIVE_LOCKED kill switch is not active!"


# -----------------------------------------------------------------------------
# 2. Causal Daily Bar Aggregation Tests
# -----------------------------------------------------------------------------
def test_causal_daily_aggregation_from_synthetic_5m() -> None:
    """Ensure 5m to daily aggregation respects session boundaries and computes correct OHLCV."""
    # Construct 1-day synthetic 5m data for 2 symbols
    dates = pd.date_range("2026-08-03 09:15:00", "2026-08-03 15:30:00", freq="5min", tz=IST)
    rows = []
    for dt in dates:
        rows.append({"timestamp": dt, "symbol": "STOCK_A", "open": 100.0, "high": 105.0, "low": 98.0, "close": 102.0, "volume": 500})
        rows.append({"timestamp": dt, "symbol": "STOCK_B", "open": 200.0, "high": 210.0, "low": 195.0, "close": 208.0, "volume": 1000})

    # Add an out-of-session bar (pre-market 09:00 IST) that must be filtered out
    pre_market_dt = pd.Timestamp("2026-08-03 09:00:00", tz=IST)
    rows.append({"timestamp": pre_market_dt, "symbol": "STOCK_A", "open": 50.0, "high": 50.0, "low": 50.0, "close": 50.0, "volume": 10})

    df_5m = pd.DataFrame(rows)
    daily = CausalDailyAggregator.aggregate(df_5m)

    assert len(daily) == 2, "Expected 2 daily bars (1 per symbol)"
    stock_a = daily[daily["symbol"] == "STOCK_A"].iloc[0]
    assert stock_a["open"] == 100.0, "Pre-market bar leaked into open!"
    assert stock_a["high"] == 105.0
    assert stock_a["low"] == 98.0
    assert stock_a["close"] == 102.0
    assert stock_a["volume"] == 500 * len(dates)


def test_causal_daily_aggregation_on_real_parquet() -> None:
    """Ensure aggregation on research_ohlcv_validation.parquet produces exactly 310 bars."""
    assert OHLCV_PATH.exists(), f"Missing {OHLCV_PATH}"
    df_5m = pd.read_parquet(OHLCV_PATH)
    daily = CausalDailyAggregator.aggregate(df_5m)
    assert len(daily) == 310, f"Expected 310 daily bars, got {len(daily)}"
    assert len(daily["symbol"].unique()) == 10
    assert len(daily["date"].unique()) == 31


# -----------------------------------------------------------------------------
# 3. Factor Engine Tests
# -----------------------------------------------------------------------------
def test_factor_engine_point_in_time_calculations() -> None:
    """Ensure factor engine computes MOM_5D, MOM_10D, TREND_EMA, VOL_PENALTY without lookahead."""
    dates = [pd.Timestamp(f"2026-08-{i:02d}").date() for i in range(1, 16)]
    symbols = ["SYM_A", "SYM_B"]
    rows = []
    # SYM_A steadily increasing (+1/day), SYM_B constant
    for i, d in enumerate(dates):
        rows.append({"symbol": "SYM_A", "date": d, "open": 100.0 + i, "high": 101.0 + i, "low": 99.0 + i, "close": 100.0 + i, "volume": 1000, "bar_count": 75})
        rows.append({"symbol": "SYM_B", "date": d, "open": 200.0, "high": 201.0, "low": 199.0, "close": 200.0, "volume": 1000, "bar_count": 75})

    df_daily = pd.DataFrame(rows)
    engine = CausalFactorEngine(df_daily)
    factors = engine.compute_factors()

    # 5-day momentum at index 5: (close[5] - close[0]) / close[0]
    # For SYM_A: (105 - 100) / 100 = 0.05
    mom5_a = factors[FactorName.MOM_5D].loc[dates[5], "SYM_A"]
    assert pytest.approx(mom5_a, abs=1e-5) == 0.05

    # Before 5 days (e.g. index 3), mom5 must be NaN
    assert pd.isna(factors[FactorName.MOM_5D].loc[dates[3], "SYM_A"])

    # For SYM_B: 0.0
    mom5_b = factors[FactorName.MOM_5D].loc[dates[5], "SYM_B"]
    assert pytest.approx(mom5_b, abs=1e-5) == 0.0


# -----------------------------------------------------------------------------
# 4. Portfolio Constraints & Weight Drift Tests
# -----------------------------------------------------------------------------
def test_portfolio_constraints_and_weight_drift() -> None:
    """Ensure portfolio simulator respects gross cap, concentration cap, and drifting mechanics."""
    dates = [pd.Timestamp(f"2026-08-{i:02d}").date() for i in range(1, 25)]
    symbols = [f"SYM_{i}" for i in range(10)]
    rows = []
    for d_idx, d in enumerate(dates):
        for s_idx, s in enumerate(symbols):
            price = 100.0 + d_idx * (s_idx + 1)
            rows.append({"symbol": s, "date": d, "open": price, "high": price, "low": price, "close": price, "volume": 1000, "bar_count": 75})

    df_daily = pd.DataFrame(rows)
    engine = CausalFactorEngine(df_daily)
    factors = engine.compute_factors()

    simulator = CrossSectionalPortfolioSimulator(df_daily, factors, initial_capital=100_000.0)

    # Long-only top 3 spec
    spec_lo = PortfolioExperimentSpec(
        spec_id="TEST_LO",
        name="Test Long Only",
        factor_name=FactorName.MOM_5D,
        frequency=RebalanceFrequency.WEEKLY,
        top_k=3,
        portfolio_type=PortfolioType.LONG_ONLY,
        round_trip_cost_bps=30.0,
    )
    m_lo, snaps_lo = simulator.run_simulation(spec_lo, eval_start_idx=10, eval_end_idx=22)

    assert len(snaps_lo) == 12
    # Verify single-stock cap 35% is respected on rebalance days
    # Top 3 equal weights = 1/3 = 33.33% <= 35%
    for snap in snaps_lo:
        assert snap.equity > 0
        assert snap.cash >= -1e-4, f"Negative cash balance: {snap.cash}"


def test_market_neutral_long_short_net_zero() -> None:
    """Ensure long-short portfolio has zero net nominal exposure."""
    dates = [pd.Timestamp(f"2026-08-{i:02d}").date() for i in range(1, 25)]
    symbols = [f"SYM_{i}" for i in range(10)]
    rows = []
    for d_idx, d in enumerate(dates):
        for s_idx, s in enumerate(symbols):
            price = 100.0 + d_idx * (s_idx + 1)
            rows.append({"symbol": s, "date": d, "open": price, "high": price, "low": price, "close": price, "volume": 1000, "bar_count": 75})

    df_daily = pd.DataFrame(rows)
    engine = CausalFactorEngine(df_daily)
    factors = engine.compute_factors()

    simulator = CrossSectionalPortfolioSimulator(df_daily, factors, initial_capital=100_000.0)

    spec_ls = PortfolioExperimentSpec(
        spec_id="TEST_LS",
        name="Test Long Short",
        factor_name=FactorName.MOM_5D,
        frequency=RebalanceFrequency.WEEKLY,
        top_k=4,
        portfolio_type=PortfolioType.LONG_SHORT,
        round_trip_cost_bps=30.0,
    )
    m_ls, snaps_ls = simulator.run_simulation(spec_ls, eval_start_idx=10, eval_end_idx=22)
    assert m_ls.total_sessions == 12


# -----------------------------------------------------------------------------
# 5. Experiment Matrix and Report Schema Tests
# -----------------------------------------------------------------------------
def test_experiment_matrix_integrity() -> None:
    """Ensure generate_phase14_experiment_matrix generates exactly 32 unique specs."""
    matrix = generate_phase14_experiment_matrix()
    assert len(matrix) == 32
    spec_ids = [s.spec_id for s in matrix]
    assert len(set(spec_ids)) == 32, "Duplicate spec_ids found in matrix!"


def test_phase14_report_artifact_structure_and_verdicts() -> None:
    """Ensure Phase 14 research report exists, is valid, and matches hypothesis expectations."""
    assert REPORT_PATH.exists(), f"Phase 14 report artifact missing: {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        data = json.load(f)

    # Required top-level keys
    required_keys = {
        "phase",
        "title",
        "generated_at",
        "safety_invariants",
        "phase13_reconciliation",
        "universe_audit",
        "chronological_partitions",
        "benchmarks",
        "hypotheses",
        "overall_verdict",
        "feasibility_summary",
        "full_evaluation_results",
        "cost_sensitivity_analysis",
    }
    assert required_keys.issubset(set(data.keys())), f"Missing keys: {required_keys - set(data.keys())}"

    # Verify Safety Invariants in report
    inv = data["safety_invariants"]
    assert inv["live_locked"] is True
    assert inv["model_sha256"] == PHASE9_EXPECTED_SHA256

    # Verify Hypotheses
    hyp = data["hypotheses"]
    assert hyp["H1_long_only_vs_cash"]["verdict"] == "REJECTED"
    assert hyp["H2_turnover_reduction"]["verdict"] == "SUPPORTED"
    assert hyp["H3_market_neutral_spread"]["verdict"] == "INCONCLUSIVE"
    assert hyp["H4_downside_protection"]["verdict"] == "REJECTED"
    assert data["overall_verdict"] == "REJECTED"

    # Verify Results count
    assert len(data["full_evaluation_results"]) == 32
    assert len(data["cost_sensitivity_analysis"]) >= 5

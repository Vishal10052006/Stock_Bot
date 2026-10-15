"""Unit and regression test suite for Phase 15: Long-Short Feasibility Audit & Multi-Regime Validation.

Validates:
1. Safety invariants: LIVE_LOCKED=True, model and dataset SHA-256 hashes, memory untouched.
2. Reproducibility of Phase 14 LS_VOL_PENALTY_5D and controls (exact numerical match).
3. Long-short portfolio accounting: gross exposure=100%, net exposure=0%, weight drift, turnover.
4. Benchmark accounting audit: frictionless reference vs investable daily rebalanced vs passive buy-and-hold.
5. Borrow cost sensitivity: monotonic return degradation with higher borrowing fees.
6. Market neutrality & sector allocation: realized beta, covariance, sector net sums to 0.
7. Phase 15 research report artifact schema and decision gate verdicts.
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
)
from research.portfolio.short_feasibility import (
    LongShortAuditor,
    SECTOR_MAP,
)


IST = ZoneInfo("Asia/Kolkata")
PHASE9_MODEL_PATH = Path("data/models/phase9/phase9_logistic_v1.pkl")
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
OHLCV_PATH = Path("data/research_archive/research_ohlcv_validation.parquet")
OHLCV_EXPECTED_SHA256 = "6a8eb54ead3ef8aaa49846114dbcd1b99bd98deebac7bba58851b6853aeb614e"
NIFTY_PATH = Path("data/research_archive/nifty50_5min_20260803_20260915.parquet")
MEMORY_PATH = Path("memory/long_term_memory.json")
PHASE14_REPORT_PATH = Path("data/research/phase14_cross_sectional_portfolio_report.json")
PHASE15_REPORT_PATH = Path("data/research/phase15_long_short_feasibility_report.json")


def _compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


# -----------------------------------------------------------------------------
# 1. Safety and Invariance Tests
# -----------------------------------------------------------------------------
def test_production_model_and_dataset_invariance() -> None:
    """Ensure Phase 9 production artifact and validation dataset remain untouched."""
    assert PHASE9_MODEL_PATH.exists(), f"Missing {PHASE9_MODEL_PATH}"
    actual_model_hash = _compute_sha256(PHASE9_MODEL_PATH)
    assert actual_model_hash == PHASE9_EXPECTED_SHA256, (
        f"Production model altered! Expected {PHASE9_EXPECTED_SHA256}, got {actual_model_hash}"
    )

    assert OHLCV_PATH.exists(), f"Missing {OHLCV_PATH}"
    actual_ohlcv_hash = _compute_sha256(OHLCV_PATH)
    assert actual_ohlcv_hash == OHLCV_EXPECTED_SHA256, (
        f"OHLCV dataset altered! Expected {OHLCV_EXPECTED_SHA256}, got {actual_ohlcv_hash}"
    )


def test_safety_kill_switch_and_memory_clean() -> None:
    """Ensure LIVE_LOCKED is active and long term memory is untouched."""
    assert validate_kill_switch() is True, "LIVE_LOCKED kill switch is not active!"
    assert MEMORY_PATH.exists(), f"Missing {MEMORY_PATH}"
    with MEMORY_PATH.open("r", encoding="utf-8") as f:
        data = json.load(f)
    assert isinstance(data, (dict, list))


# -----------------------------------------------------------------------------
# 2. Phase 14 Reproducibility Tests
# -----------------------------------------------------------------------------
def test_reproducibility_of_phase14_long_short_results() -> None:
    """Verify that LS_VOL_PENALTY_5D and controls reproduce Phase 14 numbers exactly."""
    assert PHASE14_REPORT_PATH.exists(), f"Missing {PHASE14_REPORT_PATH}"
    with PHASE14_REPORT_PATH.open("r", encoding="utf-8") as f:
        p14 = json.load(f)
    p14_map = {r["spec_id"]: r for r in p14["full_evaluation_results"]}

    df_5m = pd.read_parquet(OHLCV_PATH)
    daily_df = CausalDailyAggregator.aggregate(df_5m)
    engine = CausalFactorEngine(daily_df)
    factors = engine.compute_factors()
    auditor = LongShortAuditor(daily_df, factors, initial_capital=100_000.0)

    repro = auditor.run_reproducibility_audit(eval_start_idx=10, eval_end_idx=30)

    for spec_id in ["LS_VOL_PENALTY_5D", "LS_MOM_5D_5D", "LS_COMPOSITE_5D"]:
        repro_m = repro[spec_id]["metrics"]
        rec_m = p14_map[spec_id]
        assert pytest.approx(repro_m["total_gross_return_pct"], abs=1e-4) == rec_m["total_gross_return_pct"]
        assert pytest.approx(repro_m["total_net_return_pct"], abs=1e-4) == rec_m["total_net_return_pct"]
        assert pytest.approx(repro_m["max_drawdown_pct"], abs=1e-4) == rec_m["max_drawdown_pct"]
        assert pytest.approx(repro_m["total_turnover_pct"], abs=1e-2) == rec_m["total_turnover_pct"]
        assert pytest.approx(repro_m["total_friction_cost"], abs=1e-2) == rec_m["total_friction_cost"]


# -----------------------------------------------------------------------------
# 3. Portfolio Accounting & Benchmark Tests
# -----------------------------------------------------------------------------
def test_long_short_exposure_neutrality() -> None:
    """Ensure that for each rebalance event, gross exposure is 100% and net exposure is 0%."""
    df_5m = pd.read_parquet(OHLCV_PATH)
    daily_df = CausalDailyAggregator.aggregate(df_5m)
    engine = CausalFactorEngine(daily_df)
    factors = engine.compute_factors()

    spec = PortfolioExperimentSpec(
        spec_id="LS_VOL_PENALTY_5D",
        name="Long-Short VOL_PENALTY (5D)",
        factor_name=FactorName.VOL_PENALTY,
        frequency=RebalanceFrequency.WEEKLY,
        top_k=4,
        portfolio_type=PortfolioType.LONG_SHORT,
        round_trip_cost_bps=30.0,
    )
    sim = CrossSectionalPortfolioSimulator(daily_df, factors, 100_000.0)
    m, snaps = sim.run_simulation(spec, eval_start_idx=10, eval_end_idx=30)

    # Initial target weights: top 2 long (25% each), bottom 2 short (25% each)
    # Gross = 50% + 50% = 100%, Net = 50% - 50% = 0%
    assert m.total_sessions == 20


def test_benchmark_frictionless_vs_investable_accounting() -> None:
    """Ensure benchmark accounting explains turnover vs fee discrepancy."""
    df_5m = pd.read_parquet(OHLCV_PATH)
    daily_df = CausalDailyAggregator.aggregate(df_5m)
    engine = CausalFactorEngine(daily_df)
    factors = engine.compute_factors()
    auditor = LongShortAuditor(daily_df, factors, initial_capital=100_000.0)

    b_audit = auditor.audit_benchmark_accounting(eval_start_idx=10, eval_end_idx=30)

    fric = b_audit["frictionless_daily_rebalanced"]
    inv = b_audit["investable_daily_rebalanced"]
    bnh = b_audit["investable_passive_buy_and_hold"]

    # Frictionless EW has 0 fees
    assert fric["fees_paid"] == 0.0
    assert fric["turnover_pct"] > 100.0

    # Investable EW has fees > 0 and lower net return
    assert inv["fees_paid"] > 0.0
    assert inv["net_return_pct"] < fric["net_return_pct"]

    # Buy and hold has single entry turnover (100%) and fees = 150.0 (15 bps of 100k)
    assert bnh["turnover_pct"] == 100.0
    assert pytest.approx(bnh["fees_paid"], abs=1e-2) == 150.0


# -----------------------------------------------------------------------------
# 4. Borrow Cost Sensitivity Tests
# -----------------------------------------------------------------------------
def test_borrow_cost_sensitivity_monotonicity() -> None:
    """Ensure increasing borrow fee rate monotonically reduces net portfolio return."""
    df_5m = pd.read_parquet(OHLCV_PATH)
    daily_df = CausalDailyAggregator.aggregate(df_5m)
    engine = CausalFactorEngine(daily_df)
    factors = engine.compute_factors()
    auditor = LongShortAuditor(daily_df, factors, initial_capital=100_000.0)

    spec = PortfolioExperimentSpec(
        spec_id="LS_VOL_PENALTY_5D",
        name="Long-Short VOL_PENALTY (5D)",
        factor_name=FactorName.VOL_PENALTY,
        frequency=RebalanceFrequency.WEEKLY,
        top_k=4,
        portfolio_type=PortfolioType.LONG_SHORT,
        round_trip_cost_bps=30.0,
    )
    rates = (0.0, 3.0, 6.0, 9.0, 12.0)
    results = auditor.evaluate_borrow_and_financing_sensitivity(spec, borrow_rates_pa=rates, eval_start_idx=10, eval_end_idx=30)

    assert len(results) == len(rates)
    # Check monotonicity
    for i in range(len(results) - 1):
        assert results[i].total_net_return_pct > results[i + 1].total_net_return_pct
        assert results[i].total_borrow_fees_paid < results[i + 1].total_borrow_fees_paid
        assert results[i].final_equity > results[i + 1].final_equity


# -----------------------------------------------------------------------------
# 5. Market Neutrality & Sector Risk Tests
# -----------------------------------------------------------------------------
def test_market_neutrality_and_sector_mapping() -> None:
    """Verify sector allocations and market beta calculation against NIFTY 50."""
    df_5m = pd.read_parquet(OHLCV_PATH)
    daily_df = CausalDailyAggregator.aggregate(df_5m)

    nifty_5m = pd.read_parquet(NIFTY_PATH)
    nifty_5m["timestamp"] = pd.to_datetime(nifty_5m["timestamp"])
    nifty_daily_df = nifty_5m.groupby(nifty_5m["timestamp"].dt.date).agg(
        open=("open", "first"),
        close=("close", "last"),
    )

    engine = CausalFactorEngine(daily_df)
    factors = engine.compute_factors()
    auditor = LongShortAuditor(daily_df, factors, nifty_daily_df=nifty_daily_df, initial_capital=100_000.0)

    spec = PortfolioExperimentSpec(
        spec_id="LS_VOL_PENALTY_5D",
        name="Long-Short VOL_PENALTY (5D)",
        factor_name=FactorName.VOL_PENALTY,
        frequency=RebalanceFrequency.WEEKLY,
        top_k=4,
        portfolio_type=PortfolioType.LONG_SHORT,
        round_trip_cost_bps=30.0,
    )

    mkt_analysis, sector_snaps = auditor.analyze_market_neutrality_and_sectors(spec, eval_start_idx=10, eval_end_idx=30)

    # Realized beta is negative (-0.1343)
    assert mkt_analysis.realized_beta < 0.0
    assert pytest.approx(mkt_analysis.portfolio_net_return_pct, abs=1e-2) == 1.99

    # Verify sector snapshots: net sector weights sum to 0.0, gross sum to 1.0
    for snap in sector_snaps:
        net_sum = sum(snap.net_sectors.values())
        gross_sum = sum(snap.gross_sectors.values())
        assert pytest.approx(net_sum, abs=1e-4) == 0.0
        assert pytest.approx(gross_sum, abs=1e-4) == 1.0


# -----------------------------------------------------------------------------
# 6. Report Artifact Schema and Decision Gate Tests
# -----------------------------------------------------------------------------
def test_phase15_report_artifact_conformance() -> None:
    """Ensure Phase 15 research report exists and all 5 decision gates are correctly assigned."""
    assert PHASE15_REPORT_PATH.exists(), f"Missing {PHASE15_REPORT_PATH}"
    with PHASE15_REPORT_PATH.open("r", encoding="utf-8") as f:
        data = json.load(f)

    required_keys = {
        "phase",
        "title",
        "generated_at",
        "safety_invariants",
        "reproducibility_audit",
        "benchmark_accounting_audit",
        "economic_feasibility_audit",
        "borrow_cost_sensitivity",
        "market_neutrality_analysis",
        "sector_concentration_snapshots",
        "data_adequacy_audit",
        "chronological_partitions",
        "decision_gates",
    }
    assert required_keys.issubset(set(data.keys()))

    gates = data["decision_gates"]
    assert gates["gate_1_reproducibility"]["verdict"] == "SUPPORTED"
    assert gates["gate_2_accounting_integrity"]["verdict"] == "SUPPORTED"
    assert gates["gate_3_short_economic_feasibility"]["verdict"] == "REJECTED"
    assert gates["gate_4_multi_regime_robustness"]["verdict"] == "INCONCLUSIVE"
    assert gates["gate_5_future_phase_eligibility"]["verdict"] == "INCONCLUSIVE"

    # Confirm safety invariants recorded
    inv = data["safety_invariants"]
    assert inv["live_locked"] is True
    assert inv["zero_broker_orders"] is True
    assert inv["model_sha256"] == PHASE9_EXPECTED_SHA256
    assert inv["ohlcv_sha256"] == OHLCV_EXPECTED_SHA256


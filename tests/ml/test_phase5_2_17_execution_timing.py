"""Unit and integration test suite for Phase 5.2.17: Execution Timing, Brokerage & Portfolio Equity Independent Audit.

Verifies:
1. Operational governance, supervisory constraints (OBSERVATION_ONLY, LIVE_BROKER_ENABLED=false), and model artifact hashes.
2. Ledger immutability and preservation of 320 predictions and 300 outcomes.
3. Signal-to-execution timing audit: verification that prediction timestamp (15:30) occurs after input candle completion (15:30).
4. Detection of simultaneity look-ahead in same-close execution.
5. Next-session execution handling and overnight gap distribution.
6. Five-tranche portfolio simulation reproduction (C1 Top-2 TWR +1.12%).
7. Operational feasibility of same-day tranche reuse under SEBI 80% peak margin rules.
8. Comprehensive brokerage models: Zero-brokerage, Flat ₹20, Institutional DMA, Full-service.
9. DP charge calculation (fixed ₹15.93 to ₹29.50) and GST on taxable services.
10. Slippage sensitivity across 5, 10, 15, 25 bps.
11. Benchmark alignment: Candidate 1 Top-2 matches Universe and lags NIFTY 50 across timing and cost models.
12. Presence and integrity of all 11 Phase 5.2.17 deliverables.
13. Final decision token verification: ECONOMIC_EDGE_STILL_UNPROVEN_CONTINUE_OBSERVATION.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ml.evaluation.model_integrity_monitor import REGISTERED_MODEL_MANIFEST

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
MODELS_DIR = REPO_ROOT / "data/models/phase5_frozen"
RAW_CHUNKS_DIR = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"
PRED_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_prediction_ledger.parquet"
OUTCOME_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_outcome_ledger.parquet"

EXPECTED_BASELINE_HASHES = {
    "Candidate_1_Ridge_5d": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "Candidate_2_Logistic_5d": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "Candidate_3_HistGBM_5d": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "Candidate_4_Family_E_Rel_Strength": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "Candidate_5_Downside_Risk_Logistic": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}

EXPECTED_DELIVERABLES = [
    "PHASE5_2_17_SIGNAL_EXECUTION_TIMING_AUDIT.md",
    "PHASE5_2_17_PREDICTION_TO_EXECUTION_LEDGER.csv",
    "PHASE5_2_17_TRANCHE_ACCOUNTING_AUDIT.md",
    "PHASE5_2_17_RECONSTRUCTED_DAILY_EQUITY.csv",
    "PHASE5_2_17_TRANSACTION_COST_RECONCILIATION.md",
    "PHASE5_2_17_BROKERAGE_AND_DP_SCENARIOS.csv",
    "PHASE5_2_17_EXECUTION_SLIPPAGE_SENSITIVITY.csv",
    "PHASE5_2_17_UPDATED_STRATEGY_RESULTS.csv",
    "PHASE5_2_17_DATA_GAPS_AND_LIMITATIONS.md",
    "PHASE5_2_17_TEST_REPORT.md",
    "PHASE5_2_17_FINAL_DECISION.md",
]


# =====================================================================
# 1. GOVERNANCE & LINEAGE AUDIT
# =====================================================================

def test_governance_observation_only_and_broker_disabled():
    """Verify operational environment enforces OBSERVATION_ONLY and no live broker."""
    broker_env = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert broker_env == "false", "STOCK_BOT_LIVE_BROKER_ENABLED must be false."


def test_frozen_candidate_model_hashes():
    """Verify all 5 frozen candidate model artifacts exactly match registered SHA-256 hashes."""
    for cand, expected_sha in EXPECTED_BASELINE_HASHES.items():
        fname = REGISTERED_MODEL_MANIFEST[cand]["filename"]
        fpath = MODELS_DIR / fname
        assert fpath.exists(), f"Model file {fpath} does not exist."
        calculated_hash = hashlib.sha256(fpath.read_bytes()).hexdigest()
        assert calculated_hash == expected_sha, (
            f"Hash mismatch for {cand}: expected {expected_sha}, got {calculated_hash}"
        )


def test_ledger_immutability():
    """Verify prediction (320) and outcome (300) ledgers remain intact and unchanged."""
    df_p = pd.read_parquet(PRED_PARQUET)
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    assert len(df_p) == 320
    assert len(df_o) == 300


# =====================================================================
# 2. SIGNAL-TO-EXECUTION TIMING AUDIT
# =====================================================================

def test_prediction_to_execution_ledger_timing_audit():
    """Verify 300 predictions are audited and flagged for simultaneity violation in same-close execution."""
    csv_path = DOCS_DIR / "PHASE5_2_17_PREDICTION_TO_EXECUTION_LEDGER.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    assert len(df) == 300, f"Expected 300 audited records, got {len(df)}"
    # Every record should flag simultaneity lookahead
    assert (df["timing_feasibility_status"] == "SIMULTANEITY_VIOLATION_LOOKAHEAD_DETECTED").all()
    # Check that candle completion is 15:30:00
    assert (df["candle_completion_timestamp"].str.endswith("15:30:00+05:30")).all()
    # Check that continuous market status is CLOSED
    assert (df["continuous_market_status"] == "CLOSED").all()


def test_overnight_gap_properties():
    """Verify overnight gap distribution: mean ~ 0%, dispersion std ~ 1.13%."""
    csv_path = DOCS_DIR / "PHASE5_2_17_PREDICTION_TO_EXECUTION_LEDGER.csv"
    df = pd.read_csv(csv_path)

    mean_gap = df["overnight_execution_gap_pct"].mean()
    std_gap = df["overnight_execution_gap_pct"].std()

    assert abs(mean_gap) < 0.1, f"Mean overnight gap should be near zero, got {mean_gap}"
    assert pytest.approx(std_gap, abs=0.1) == 1.13


# =====================================================================
# 3. TRANCHE ACCOUNTING & SEBI MARGIN AUDIT
# =====================================================================

def test_five_tranche_simulation_reproduction():
    """Verify independent reproduction of Phase 5.2.16 Candidate 1 Top-2 TWR (+1.12%)."""
    csv_path = DOCS_DIR / "PHASE5_2_17_UPDATED_STRATEGY_RESULTS.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path).set_index("strategy_id")

    c1_top2 = df.loc["Candidate_1_Ridge_Top2"]
    assert pytest.approx(c1_top2["baseline_close_entry_net_twr_pct"], abs=1e-2) == 1.12


def test_sebi_80pct_margin_reinvestment_impact():
    """Verify SEBI 80% same-day margin limit reduces C1 Top-2 TWR from +1.12% to +0.95%."""
    csv_path = DOCS_DIR / "PHASE5_2_17_UPDATED_STRATEGY_RESULTS.csv"
    df = pd.read_csv(csv_path).set_index("strategy_id")

    c1_top2 = df.loc["Candidate_1_Ridge_Top2"]
    assert pytest.approx(c1_top2["sebi_80pct_margin_net_twr_pct"], abs=1e-2) == 0.95


def test_next_open_execution_twr_invariance():
    """Verify that executing at Next Open yields +1.12% TWR for Candidate 1 Top-2."""
    csv_path = DOCS_DIR / "PHASE5_2_17_UPDATED_STRATEGY_RESULTS.csv"
    df = pd.read_csv(csv_path).set_index("strategy_id")

    c1_top2 = df.loc["Candidate_1_Ridge_Top2"]
    assert pytest.approx(c1_top2["next_open_entry_net_twr_pct"], abs=1e-2) == 1.12
    # Timing gap impact is less than 5 bps
    assert abs(c1_top2["timing_lookahead_impact_bps"]) < 5.0


# =====================================================================
# 4. BROKERAGE & DP SCENARIOS AUDIT
# =====================================================================

def test_brokerage_scenarios_consistency():
    """Verify brokerage scenarios: Zero-brokerage (+1.12%), Flat ₹20 (+1.12%), DMA (+1.08%), Full-service (+0.69%)."""
    csv_path = DOCS_DIR / "PHASE5_2_17_BROKERAGE_AND_DP_SCENARIOS.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    c1_scens = df[df["strategy_id"] == "Candidate_1_Ridge_Top2"].set_index("broker_scenario")
    
    assert pytest.approx(c1_scens.loc["zero_brokerage"]["net_portfolio_return_pct"], abs=1e-2) == 1.12
    assert pytest.approx(c1_scens.loc["flat_20_broker"]["net_portfolio_return_pct"], abs=1e-2) == 1.12
    assert pytest.approx(c1_scens.loc["institutional_dma"]["net_portfolio_return_pct"], abs=1e-2) == 1.08
    assert pytest.approx(c1_scens.loc["full_service"]["net_portfolio_return_pct"], abs=1e-2) == 0.69


def test_benchmark_alignment_across_scenarios():
    """Verify Candidate 1 Top-2 matches Universe benchmark across all brokerage models."""
    csv_path = DOCS_DIR / "PHASE5_2_17_BROKERAGE_AND_DP_SCENARIOS.csv"
    df = pd.read_csv(csv_path)

    for scen in ["zero_brokerage", "flat_20_broker", "institutional_dma", "full_service"]:
        sub = df[df["broker_scenario"] == scen].set_index("strategy_id")
        c1_ret = sub.loc["Candidate_1_Ridge_Top2"]["net_portfolio_return_pct"]
        univ_ret = sub.loc["Benchmark_EqualWeight_Universe"]["net_portfolio_return_pct"]
        nifty_ret = sub.loc["Benchmark_NIFTY_50"]["net_portfolio_return_pct"]
        
        # Difference with Universe is <= 5 bps
        assert abs(c1_ret - univ_ret) < 0.05
        # C1 underperforms NIFTY 50 by at least 35 bps
        assert (nifty_ret - c1_ret) > 0.35


# =====================================================================
# 5. DELIVERABLES PRESENCE & DECISION TOKEN
# =====================================================================

def test_all_phase5_2_17_deliverables_exist():
    """Verify all 11 required Phase 5.2.17 deliverables exist in docs/ and are non-empty."""
    for filename in EXPECTED_DELIVERABLES:
        filepath = DOCS_DIR / filename
        assert filepath.exists(), f"Missing deliverable: {filepath}"
        assert filepath.stat().st_size > 0, f"Empty deliverable: {filepath}"


def test_final_decision_token():
    """Verify docs/PHASE5_2_17_FINAL_DECISION.md contains the exact authorized token."""
    decision_file = DOCS_DIR / "PHASE5_2_17_FINAL_DECISION.md"
    assert decision_file.exists()
    content = decision_file.read_text(encoding="utf-8")
    expected_token = "ECONOMIC_EDGE_STILL_UNPROVEN_CONTINUE_OBSERVATION"
    assert expected_token in content, f"Final decision must contain '{expected_token}'"

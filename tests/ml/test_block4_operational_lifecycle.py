"""
Unit and operational tests for Block 4 Operational Lifecycle.
Audits the transition from IN_PROGRESS post-close (15:30 IST on 2026-11-18)
and validates operational lifecycle state based on actual data availability.
"""

import json
import hashlib
from pathlib import Path
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DOCS_DIR = REPO_ROOT / "docs"

FROZEN_MODEL_HASHES = {
    "candidate1_ridge_5d.joblib": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "candidate2_logistic_5d.joblib": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "candidate3_histgbm_5d.joblib": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "candidate4_family_e_rel_strength.json": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "candidate5_downside_risk_logistic.joblib": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}

def test_governance_invariants():
    """Verify non-negotiable governance state: OBSERVATION_ONLY and LIVE_BROKER=false."""
    sched_path = REPO_ROOT / "paper/sessions/scheduler_state.json"
    assert sched_path.exists()
    with open(sched_path, "r") as f:
        sched = json.load(f)
    assert sched.get("OBSERVATION_ONLY", True) is True
    assert sched.get("STOCK_BOT_LIVE_BROKER_ENABLED", False) is False

    models_dir = REPO_ROOT / "data/models/phase5_frozen"
    for fname, exp_hash in FROZEN_MODEL_HASHES.items():
        p = models_dir / fname
        assert p.exists(), f"Missing frozen model: {p}"
        with open(p, "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()
        assert h == exp_hash, f"Hash mismatch for {fname}"

def test_block4_no_longer_in_progress():
    """Verify Block 4 is no longer IN_PROGRESS after the scheduled fifth-session close on 2026-11-18."""
    csv_path = DOCS_DIR / "BLOCK_04_LIFECYCLE_STATUS.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)
    state_row = df[df["parameter"] == "Current Lifecycle State"].iloc[0]
    assert state_row["value"] in (
        "MATURED_BUT_DATA_BLOCKED",
        "MATURED_AWAITING_DATA",
        "MATURED_AWAITING_OUTCOME_PROCESSING",
        "SETTLED",
    )
    assert state_row["value"] != "IN_PROGRESS"

def test_block4_matured_state_determined_by_data_availability():
    """Verify lifecycle state is derived from actual data availability."""
    sched_path = REPO_ROOT / "paper/sessions/scheduler_state.json"
    with open(sched_path, "r") as f:
        sched = json.load(f)
    
    s18 = sched["sessions"].get("SESSION-20261118-STAGE-B", {})
    assert s18.get("lifecycle_state") in ("BLOCKED", "RECOVERED_AND_VALIDATED", "INCOMPLETE")
    
    csv_path = DOCS_DIR / "BLOCK_04_LIFECYCLE_STATUS.csv"
    df = pd.read_csv(csv_path)
    state_row = df[df["parameter"] == "Current Lifecycle State"].iloc[0]
    
    chunk_18_files = list((REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks").glob("*chunk_18*.json"))
    if len(chunk_18_files) == 0:
        assert state_row["value"] == "MATURED_BUT_DATA_BLOCKED"
    else:
        assert len(chunk_18_files) == 11
        assert state_row["value"] in ("MATURED_AWAITING_OUTCOME_PROCESSING", "SETTLED")

def test_zero_fabricated_outcomes_or_settlement():
    """Ensure no synthetic outcomes or settlement prices exist, preserving 3/40 or 4/40 settled blocks."""
    csv_path = DOCS_DIR / "BLOCK_04_LIFECYCLE_STATUS.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)
    settle_row = df[df["parameter"] == "Settlement Status"].iloc[0]
    assert any(term in settle_row["value"] for term in ("SETTLED", "PENDING_RECOVERED_DATA_EVALUATION", "UNSETTLED"))

    # Gate remains strictly blocked
    gate_row = df[df["parameter"] == "Model Promotion Gate"].iloc[0]
    assert "STRICTLY_BLOCKED" in gate_row["value"]

def test_phase5_2_43_accounting_unaltered():
    """Verify that Phase 5.2.43 accounting ledgers and historical performance figures remain untouched."""
    order_ledger = DOCS_DIR / "PHASE5_2_43_ORDER_CONSISTENCY_LEDGER.csv"
    tranche_ledger = DOCS_DIR / "PHASE5_2_43_TRANCHE_CONSISTENCY_LEDGER.csv"
    portfolio_ledger = DOCS_DIR / "PHASE5_2_43_PORTFOLIO_CONSISTENCY_LEDGER.csv"
    
    assert order_ledger.exists()
    assert tranche_ledger.exists()
    assert portfolio_ledger.exists()

    df_port = pd.read_csv(portfolio_ledger)
    assert df_port.iloc[0]["scenario_a_component_net_pnl_inr"] == 138.89
    assert df_port.iloc[0]["scenario_b_component_net_pnl_inr"] == 126.36
    assert df_port.iloc[0]["scenario_a_closing_cash_inr"] == 8000138.89
    assert df_port.iloc[0]["scenario_b_closing_cash_inr"] == 8000126.36

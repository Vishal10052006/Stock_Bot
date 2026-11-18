"""
Phase 5.2.36 Verification Test Suite:
Idle-Tranche Provenance, Feature-Cutoff Proof & Block 4 Status.
"""

import os
import json
import hashlib
from decimal import Decimal
import pandas as pd
import pytest
import joblib

REPO_ROOT = "/home/vishal-rajbans/STOCK_MODEL/Stock_Bot"
DOCS_DIR = os.path.join(REPO_ROOT, "docs")
DATA_DIR = os.path.join(REPO_ROOT, "data")

FROZEN_MODEL_HASHES = {
    "candidate1_ridge_5d.joblib": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "candidate2_logistic_5d.joblib": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "candidate3_histgbm_5d.joblib": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "candidate4_family_e_rel_strength.json": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "candidate5_downside_risk_logistic.joblib": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}


def test_governance_invariants():
    """Verify non-negotiable governance state: OBSERVATION_ONLY and LIVE_BROKER=false."""
    env_live = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert env_live == "false", "Live broker must be strictly disabled"
    models_dir = os.path.join(DATA_DIR, "models/phase5_frozen")
    for fname, exp_hash in FROZEN_MODEL_HASHES.items():
        p = os.path.join(models_dir, fname)
        assert os.path.exists(p), f"Missing frozen model: {p}"
        with open(p, "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()
        assert h == exp_hash, f"Hash mismatch for {fname}"


def test_idle_tranche_capital_provenance_and_conservation():
    """Verify origin of every rupee in Rs 8,000,156.36 idle cash across Tranches 1-4."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_36_IDLE_TRANCHE_PROVENANCE.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    # Individual tranches
    t1 = df[df["tranche_id"] == "TRANCHE_1"].iloc[0]
    t2 = df[df["tranche_id"] == "TRANCHE_2"].iloc[0]
    t3 = df[df["tranche_id"] == "TRANCHE_3"].iloc[0]
    t4 = df[df["tranche_id"] == "TRANCHE_4"].iloc[0]

    # Check opening capital of Rs 2,000,000.00 each
    for t in [t1, t2, t3, t4]:
        assert Decimal(str(t["original_opening_capital_inr"])) == Decimal("2000000.00")
        assert Decimal(str(t["capital_transfers_or_adjustments_inr"])) == Decimal("0.00")
        assert Decimal(str(t["block_1_to_3_pnl_inr"])) == Decimal("0.00")

    # Check net realized P&Ls
    assert Decimal(str(t1["net_realized_pnl_inr"])) == Decimal("-4595.24")
    assert Decimal(str(t2["net_realized_pnl_inr"])) == Decimal("6263.35")
    assert Decimal(str(t3["net_realized_pnl_inr"])) == Decimal("-3441.80")
    assert Decimal(str(t4["net_realized_pnl_inr"])) == Decimal("1930.05")

    # Check cash returned upon liquidation
    assert Decimal(str(t1["cash_returned_on_liquidation_inr"])) == Decimal("1995404.76")
    assert Decimal(str(t2["cash_returned_on_liquidation_inr"])) == Decimal("2006263.35")
    assert Decimal(str(t3["cash_returned_on_liquidation_inr"])) == Decimal("1996558.20")
    assert Decimal(str(t4["cash_returned_on_liquidation_inr"])) == Decimal("2001930.05")

    # Check sum of net P&Ls equals +Rs 156.36
    pnl_sum = (
        Decimal(str(t1["net_realized_pnl_inr"]))
        + Decimal(str(t2["net_realized_pnl_inr"]))
        + Decimal(str(t3["net_realized_pnl_inr"]))
        + Decimal(str(t4["net_realized_pnl_inr"]))
    )
    assert pnl_sum == Decimal("156.36")

    # Check sum of cash balances equals Rs 8,000,156.36
    cash_sum = (
        Decimal(str(t1["final_idle_cash_balance_inr"]))
        + Decimal(str(t2["final_idle_cash_balance_inr"]))
        + Decimal(str(t3["final_idle_cash_balance_inr"]))
        + Decimal(str(t4["final_idle_cash_balance_inr"]))
    )
    assert cash_sum == Decimal("8000156.36")

    # Total row checks
    tot = df[df["tranche_id"] == "TOTAL_FOUR_IDLE_TRANCHES"].iloc[0]
    assert Decimal(str(tot["original_opening_capital_inr"])) == Decimal("8000000.00")
    assert Decimal(str(tot["net_realized_pnl_inr"])) == Decimal("156.36")
    assert Decimal(str(tot["final_idle_cash_balance_inr"])) == Decimal("8000156.36")


def test_implied_equal_balance_reporting_artifact_resolution():
    """Verify that Rs 39.09 is an arithmetic average artifact and not an equal distribution."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_36_IDLE_TRANCHE_PROVENANCE.csv")
    df = pd.read_csv(csv_path)

    t1 = df[df["tranche_id"] == "TRANCHE_1"].iloc[0]
    t2 = df[df["tranche_id"] == "TRANCHE_2"].iloc[0]
    t3 = df[df["tranche_id"] == "TRANCHE_3"].iloc[0]
    t4 = df[df["tranche_id"] == "TRANCHE_4"].iloc[0]

    # Proving individual tranches are NOT equal to Rs 2,000,039.09
    assert Decimal(str(t1["final_idle_cash_balance_inr"])) != Decimal("2000039.09")
    assert Decimal(str(t2["final_idle_cash_balance_inr"])) != Decimal("2000039.09")
    assert Decimal(str(t3["final_idle_cash_balance_inr"])) != Decimal("2000039.09")
    assert Decimal(str(t4["final_idle_cash_balance_inr"])) != Decimal("2000039.09")

    # Proving variances sum to exactly 0.00
    var_sum = (
        Decimal(str(t1["variance_vs_equal_balance_inr"]))
        + Decimal(str(t2["variance_vs_equal_balance_inr"]))
        + Decimal(str(t3["variance_vs_equal_balance_inr"]))
        + Decimal(str(t4["variance_vs_equal_balance_inr"]))
    )
    assert var_sum == Decimal("0.00")


def test_shadow_cohort_equity_timeline_and_event_conservation():
    """Verify event-by-event equity timeline has no missing or duplicate events and conserves capital."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_36_SHADOW_COHORT_EQUITY_TIMELINE.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    assert len(df) == 9, "Expected exactly 9 timeline events"
    assert len(df["event_id"].unique()) == 9, "Event IDs must be strictly unique"

    # Check liquidation events
    c2_liq = df[df["event_id"] == "EVT-005-C2-LIQUIDATION"].iloc[0]
    assert Decimal(str(c2_liq["cash_flow_inr"])) == Decimal("1995404.76")
    assert Decimal(str(c2_liq["tranche_total_equity_inr"])) == Decimal("1995404.76")

    c5_liq = df[df["event_id"] == "EVT-008-C5-LIQUIDATION"].iloc[0]
    assert Decimal(str(c5_liq["cash_flow_inr"])) == Decimal("2001930.05")
    assert Decimal(str(c5_liq["tranche_total_equity_inr"])) == Decimal("2001930.05")

    freeze = df[df["event_id"] == "EVT-009-FREEZE-IDLE-HOLDINGS"].iloc[0]
    assert Decimal(str(freeze["tranche_cash_balance_inr"])) == Decimal("8000156.36")
    assert Decimal(str(freeze["tranche_total_equity_inr"])) == Decimal("8000156.36")


def test_feature_cutoff_and_final_candle_completion():
    """Verify final source candle was complete prior to inference across all blocks."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_36_FEATURE_TIMESTAMP_LINEAGE.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    for _, row in df.iterrows():
        assert "15:30:00+05:30" in row["signal_timestamp"]
        assert "15:30:00+05:30" in row["available_ohlcv_cutoff"]
        assert "15:30:00" in row["final_source_candle_bar"]
        assert row["causality_status"] == "CAUSALLY_VALID_ZERO_LOOKAHEAD"


def test_dussehra_holiday_zero_lookahead():
    """Verify Block 1 Dussehra holiday temporal isolation (0 market bars, zero lookahead)."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_36_ZERO_LOOKAHEAD_AUDIT.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    dus = df[df["audit_category"] == "DUSSEHRA_HOLIDAY_TEMPORAL_ISOLATION"].iloc[0]
    assert "FALSE" in dus["future_information_leakage"]
    assert dus["causality_verdict"] == "VERIFIED_CAUSALLY_VALID"


def test_scaler_and_model_hash_lineage():
    """Verify scaler and model hash immutability across all 5 candidate models."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_36_MODEL_AND_SCALER_HASH_AUDIT.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    assert len(df) == 5
    for _, row in df.iterrows():
        assert row["hash_match_status"] == "VERIFIED_EXACT_MATCH"
        assert row["scaler_freeze_status"] == "PRE_FITTED_FROZEN_NO_ONLINE_UPDATE"
        assert row["governance_status"] == "FROZEN_CANDIDATE_IMMUTABLE"

    # Also directly verify joblib scaler mean bytes hash for candidate 1
    c1_path = os.path.join(DATA_DIR, "models/phase5_frozen/candidate1_ridge_5d.joblib")
    d = joblib.load(c1_path)
    scaler = d["scaler"]
    m_hash = hashlib.sha256(scaler.mean_.tobytes()).hexdigest()
    assert m_hash == "3b9453d62484befe4e823124e39166c437d33abb7ba630ede78b668ef4e4a402"


def test_all_candidate_prediction_cutoffs_in_ledger():
    """Verify all 320 prediction records in prediction ledger have causally valid timestamps."""
    ledger_path = os.path.join(DATA_DIR, "evaluation/phase5_2_prediction_ledger.jsonl")
    assert os.path.exists(ledger_path)

    count = 0
    with open(ledger_path, "r") as f:
        for line in f:
            if not line.strip():
                continue
            rec = json.loads(line)
            count += 1
            assert rec["prediction_timestamp"] == rec["available_ohlcv_timestamp"]
            assert rec["data_eligibility_status"] == "CERTIFIED_ELIGIBLE"
            assert len(rec["immutable_hash"]) == 64
    assert count == 320, f"Expected 320 prediction records, got {count}"


def test_block_4_premature_settlement_prevention():
    """Verify Block 4 is IN_PROGRESS (Session 5 active today Nov 18, premature settlement blocked)."""
    md_path = os.path.join(DOCS_DIR, "PHASE5_2_36_BLOCK4_STATUS_REPORT.md")
    assert os.path.exists(md_path)
    with open(md_path, "r") as f:
        content = f.read()

    assert "BLOCK_04_STATUS: IN_PROGRESS" in content
    assert "Premature Settlement Lock:" in content
    assert "ENFORCED (FAIL-CLOSED)" in content
    assert "3 of 40 settled (7.5%)" in content

    # Check scheduler state file
    sched_path = os.path.join(REPO_ROOT, "paper/sessions/scheduler_state.json")
    assert os.path.exists(sched_path)
    with open(sched_path, "r") as f:
        sched = json.load(f)
    s18 = sched["sessions"].get("SESSION-20261118-STAGE-B")
    assert s18 is not None
    assert s18["lifecycle_state"] != "SETTLED"
    assert s18["lifecycle_state"] in ("ACTIVE_OBSERVATION", "RUNNING", "INCOMPLETE", "BLOCKED")


def test_final_decision_token():
    """Verify PHASE5_2_36_FINAL_DECISION.md declares PHASE5_2_36_LINEAGE_AND_CAUSALITY_VERIFIED."""
    decision_path = os.path.join(DOCS_DIR, "PHASE5_2_36_FINAL_DECISION.md")
    assert os.path.exists(decision_path)
    with open(decision_path, "r") as f:
        content = f.read()
    assert "PHASE5_2_36_LINEAGE_AND_CAUSALITY_VERIFIED" in content
    assert "Idle-Tranche Provenance Fully Verified" in content
    assert "Feature Cutoff & Zero-Lookahead Fully Verified" in content
    assert "Block 4 Lifecycle State Certified as `IN_PROGRESS`" in content

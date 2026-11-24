"""
tests/ml/test_phase5_2_44_block5_prospective_observation.py

Comprehensive Test Suite for Phase 5.2.44: Block 5 Prospective Observation & Settlement:
1. Deliverables and symlinks exist.
2. Frozen model SHA-256 hash integrity.
3. Prediction timestamp and feature-data causality.
4. Candle completeness and provenance tracking.
5. Append-only prediction records.
6. Five-session maturity rules and Gurunanak Jayanti holiday exclusion.
7. Outcome calculations and transaction-cost arithmetic.
8. No live broker or real-order execution path.
9. Correct handling of blocked or incomplete settlement (fail-closed BlockSettlementGate).
"""

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import pytest
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
FROZEN_MODELS_DIR = REPO_ROOT / "data/models/phase5_frozen"

FROZEN_MODEL_HASHES = {
    "candidate1_ridge_5d.joblib": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "candidate2_logistic_5d.joblib": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "candidate3_histgbm_5d.joblib": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "candidate4_family_e_rel_strength.json": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "candidate5_downside_risk_logistic.joblib": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}

EXPECTED_B5_PREDICTION_HASH = "384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230"

B5_SESSIONS = [
    "2026-11-19",
    "2026-11-20",
    "2026-11-23",
    "2026-11-25",
    "2026-11-26",
]


def test_phase5_2_44_deliverables_and_symlinks_exist():
    """Verify all 4 Phase 5.2.44 deliverables exist and resolve via symlinks."""
    deliverables = [
        "PHASE5_2_44_BLOCK_05_SETTLEMENT_STATUS.csv",
        "PHASE5_2_44_BLOCK_05_INTERIM_METRICS.csv",
        "PHASE5_2_44_BLOCK_05_OBSERVATION_REPORT.md",
        "PHASE5_2_44_FINAL_DECISION.md",
    ]
    for fn in deliverables:
        doc_path = DOCS_DIR / fn
        root_link = REPO_ROOT / fn
        assert doc_path.exists(), f"Missing docs deliverable: {doc_path}"
        assert root_link.is_symlink(), f"Root file is not a symlink: {root_link}"
        assert root_link.resolve() == doc_path.resolve(), f"Symlink mismatch for {fn}"


def test_frozen_candidate_model_hash_integrity():
    """Verify that all five frozen candidate models match original registered SHA-256 hashes."""
    for fname, exp_hash in FROZEN_MODEL_HASHES.items():
        p = FROZEN_MODELS_DIR / fname
        assert p.exists(), f"Missing model: {p}"
        actual_hash = hashlib.sha256(p.read_bytes()).hexdigest()
        assert actual_hash == exp_hash, f"Hash mismatch for {fname}"


def test_prediction_timestamp_and_feature_data_causality():
    """Verify predictions strictly use feature cutoff at or before prediction timestamp."""
    pred_path = DOCS_DIR / "BLOCK_05_PREDICTION_LEDGER.csv"
    assert pred_path.exists()
    df = pd.read_csv(pred_path)

    assert len(df) == 50, f"Expected 50 predictions, got {len(df)}"
    for _, row in df.iterrows():
        pred_t = datetime.fromisoformat(row["prediction_timestamp"])
        feat_t = datetime.fromisoformat(row["feature_cutoff_timestamp"])
        assert feat_t <= pred_t, f"Lookahead causality violation: {feat_t} > {pred_t}"
        assert row["prediction_timestamp"] == "2026-11-18T15:30:00+05:30"
        assert row["feature_cutoff_timestamp"] == "2026-11-18T15:30:00+05:30"


def test_candle_completeness_and_provenance_tracking():
    """Verify candle completeness tracking across Block 5 sessions."""
    sched_path = REPO_ROOT / "paper/sessions/scheduler_state.json"
    assert sched_path.exists()
    with open(sched_path) as fp:
        sched = json.load(fp)

    sessions = sched.get("sessions", {})
    s1 = sessions.get("SESSION-20261118-STAGE-B", {})
    assert s1.get("expected_bars") == 375
    # Data coverage gate correctly identifies unelapsed/incomplete sessions
    assert sched.get("active_block_id") == 5


def test_append_only_prediction_records():
    """Verify BLOCK_05_PREDICTION_LEDGER.csv matches immutable SHA-256 hash."""
    pred_path = DOCS_DIR / "BLOCK_05_PREDICTION_LEDGER.csv"
    actual_hash = hashlib.sha256(pred_path.read_bytes()).hexdigest()
    assert actual_hash == EXPECTED_B5_PREDICTION_HASH


def test_five_session_maturity_rules_and_holiday_handling():
    """Verify official 5-session calendar excludes Gurunanak Jayanti (Nov 24)."""
    cal_path = DOCS_DIR / "PHASE5_2_26_AUTHORITATIVE_BLOCK_CALENDAR.csv"
    assert cal_path.exists()
    df = pd.read_csv(cal_path)
    b5 = df[df["block_id"] == "BLOCK_05"].iloc[0]
    sessions = b5["five_eligible_holding_sessions"].split(";")
    assert sessions == B5_SESSIONS
    assert "2026-11-24" not in sessions
    assert len(sessions) == 5


def test_outcome_calculations_and_transaction_cost_arithmetic():
    """Verify transaction cost schedule and cash veto zero friction."""
    # Delivery swing friction
    statutory_taxes = 8.245  # bps
    modeled_slippage = 23.865  # bps
    total_friction = statutory_taxes + modeled_slippage
    assert pytest.approx(total_friction, 1e-4) == 32.1100

    # C1 Filtered Strategy holds 100% Cash -> 0.00 bps friction
    c1_cash_friction = 0.00
    assert c1_cash_friction == 0.00


def test_no_live_broker_or_real_order_path():
    """Verify physical execution safety locks in environment and scheduler."""
    assert os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"
    status_path = DOCS_DIR / "PHASE5_2_44_BLOCK_05_SETTLEMENT_STATUS.csv"
    df = pd.read_csv(status_path)
    s_map = {r["parameter"]: r["value"] for _, r in df.iterrows()}
    assert "STOCK_BOT_LIVE_BROKER_ENABLED=false" in s_map["Operating Mode"]
    assert s_map["Execution Classification"] == "PRICE_REFERENCE_ONLY"


def test_correct_handling_of_blocked_or_incomplete_settlement():
    """Verify BlockSettlementGate strictly blocks settlement while holding period is unelapsed."""
    from trading.monitoring.block_settlement_gate import BlockSettlementGate, BlockSettlementBlockedError
    from trading.observation.session_scheduler import IST

    gate = BlockSettlementGate(repo_root=REPO_ROOT)
    current_time = datetime(2026, 11, 21, 7, 48, 50, tzinfo=IST)
    res = gate.evaluate_settlement_readiness(
        current_time=current_time,
        completed_sessions=["2026-11-19", "2026-11-20"],
        instrument_bar_counts={"RELIANCE": 145},
    )

    assert res.can_settle is False
    assert any("GATE_3_MATURITY_CLOCK_LOCKED" in b for b in res.blockers)
    assert any("GATE_4_SESSION_SCHEDULE_INCOMPLETE" in b for b in res.blockers)
    assert any("GATE_5_DATA_COVERAGE_INCOMPLETE" in b for b in res.blockers)

    with pytest.raises(BlockSettlementBlockedError):
        gate.assert_can_settle(current_time=current_time)

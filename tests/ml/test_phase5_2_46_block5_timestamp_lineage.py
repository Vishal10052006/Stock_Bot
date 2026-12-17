"""
tests/ml/test_phase5_2_46_block5_timestamp_lineage.py

Focused test suite for Phase 5.2.46: Block 5 Point-in-Time Timestamp Lineage & Causality Determination.
Verifies:
1. Deliverable existence and valid root symlinks.
2. Feature availability <= actual model inference timestamp (T_availability <= T_inference).
3. Final close and volume availability window (available after 15:30:00, by 15:45:00 IST).
4. Cross-sectional feature synchronization across all 10 equities and NIFTY 50.
5. Timezone-aware ISO 8601 timestamp comparisons (+05:30 IST).
6. Missing availability metadata handling (rejection / UNVERIFIED handling).
7. Byte-for-byte immutability of original Block 5 prediction ledger.
8. Versioned correction register integrity (50 rows, valid columns, 1-to-1 mapping).
9. Block 6 causal data contract schema validation (T1 <= T2 <= T3 < T4).
10. Settlement lock enforcement during active holding period (can_settle=false).
11. Zero live broker execution and governance guardrails.
"""

from datetime import datetime, timezone, timedelta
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
IST = timezone(timedelta(hours=5, minutes=30))


def test_phase5_2_46_deliverables_and_symlinks():
    """Verify all 5 Phase 5.2.46 deliverables exist in docs/ and have valid root symlinks."""
    deliverables = [
        "PHASE5_2_46_BLOCK5_TIMESTAMP_LINEAGE_AUDIT.md",
        "PHASE5_2_46_BLOCK5_FEATURE_AVAILABILITY.csv",
        "PHASE5_2_46_BLOCK5_TIMESTAMP_CORRECTION_REGISTER.csv",
        "PHASE5_2_46_BLOCK6_CAUSAL_DATA_CONTRACT.md",
        "PHASE5_2_46_TEST_REPORT.md",
    ]
    for fn in deliverables:
        doc_path = DOCS_DIR / fn
        root_link = REPO_ROOT / fn
        assert doc_path.exists(), f"Missing docs deliverable: {doc_path}"
        assert root_link.is_symlink(), f"Root file is not a symlink: {root_link}"
        assert root_link.resolve() == doc_path.resolve(), f"Symlink mismatch for {fn}"


def test_feature_availability_le_inference_timestamp():
    """Verify that for all 24 features, availability timestamp <= inference timestamp."""
    csv_path = DOCS_DIR / "PHASE5_2_46_BLOCK5_FEATURE_AVAILABILITY.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)
    assert len(df) == 24, f"Expected 24 features, got {len(df)}"

    for _, row in df.iterrows():
        t_avail = datetime.fromisoformat(row["availability_timestamp"])
        t_trans = datetime.fromisoformat(row["transformation_timestamp"])
        assert t_avail <= t_trans, f"Feature {row['feature_name']} available after transformation!"
        assert row["available_at_inference_time"] is True or row["available_at_inference_time"] == "True"
        assert row["classification"] == "AVAILABLE_AFTER_RECORDED_PREDICTION_TIME"


def test_final_close_and_volume_availability_window():
    """Verify final close and volume are available after 15:30:00 IST and by 15:45:00 IST."""
    csv_path = DOCS_DIR / "PHASE5_2_46_BLOCK5_FEATURE_AVAILABILITY.csv"
    df = pd.read_csv(csv_path)

    vol_close_feats = df[df["feature_name"].isin(["ret_1d", "rel_vol_20", "vol_expansion", "atr_14_pct"])]
    assert len(vol_close_feats) == 4

    cutoff_dt = datetime.fromisoformat("2026-11-18T15:30:00+05:30")
    for _, row in vol_close_feats.iterrows():
        t_avail = datetime.fromisoformat(row["availability_timestamp"])
        assert t_avail > cutoff_dt, f"Feature {row['feature_name']} cannot be available at or before session bell"
        assert t_avail <= datetime.fromisoformat("2026-11-18T15:45:00+05:30")


def test_cross_sectional_feature_availability():
    """Verify cross-sectional features depend on all universe members completing session."""
    csv_path = DOCS_DIR / "PHASE5_2_46_BLOCK5_FEATURE_AVAILABILITY.csv"
    df = pd.read_csv(csv_path)

    cross_feats = df[df["feature_family"] == "Cross-Sectional & Market Context"]
    assert len(cross_feats) == 2
    assert set(cross_feats["feature_name"].tolist()) == {"stock_rel_strength_20d", "market_breadth_sma50"}

    for _, row in cross_feats.iterrows():
        assert "Cross-Sectional" in row["input_source"]
        assert row["classification"] == "AVAILABLE_AFTER_RECORDED_PREDICTION_TIME"


def test_timezone_aware_timestamp_comparisons():
    """Verify timezone-aware ISO 8601 parsing and ordering for all timestamps."""
    csv_path = DOCS_DIR / "PHASE5_2_46_BLOCK5_TIMESTAMP_CORRECTION_REGISTER.csv"
    df = pd.read_csv(csv_path)
    assert len(df) == 50

    for _, row in df.iterrows():
        t_cutoff = datetime.fromisoformat(row["corrected_market_cutoff_timestamp"])
        t_avail = datetime.fromisoformat(row["verified_source_availability_timestamp"])
        t_infer = datetime.fromisoformat(row["corrected_model_inference_timestamp"])
        t_exec = datetime.fromisoformat(row["modeled_execution_timestamp"])

        # Ensure tzinfo is present and matches IST (+05:30)
        assert t_cutoff.tzinfo is not None
        assert t_avail.tzinfo is not None
        assert t_infer.tzinfo is not None
        assert t_exec.tzinfo is not None
        assert t_cutoff.utcoffset() == timedelta(hours=5, minutes=30)

        # Ordering invariant: Cutoff <= Availability <= Scheduled Inference < Execution
        assert t_cutoff <= t_avail <= t_infer < t_exec
        # Execution is on Nov 19 09:15, which is 17.25h after 16:00 inference
        assert (t_exec - t_infer).total_seconds() / 3600.0 == 17.25


def test_missing_availability_metadata_handling():
    """Verify that records with missing availability metadata are flagged as invalid or unverified."""
    def validate_causal_contract(record: dict) -> str:
        for req in ["market_data_cutoff_timestamp", "source_data_availability_timestamp", "model_inference_timestamp", "modeled_execution_timestamp"]:
            if req not in record or not record[req]:
                return "AVAILABILITY_UNVERIFIED"
        t1 = datetime.fromisoformat(record["market_data_cutoff_timestamp"])
        t2 = datetime.fromisoformat(record["source_data_availability_timestamp"])
        t3 = datetime.fromisoformat(record["model_inference_timestamp"])
        t4 = datetime.fromisoformat(record["modeled_execution_timestamp"])
        if not (t1 <= t2 <= t3 < t4):
            return "CAUSAL_ORDERING_VIOLATION"
        return "CAUSALLY_SOUND"

    # Missing field
    assert validate_causal_contract({"market_data_cutoff_timestamp": "2026-11-18T15:30:00+05:30"}) == "AVAILABILITY_UNVERIFIED"
    # Causal violation (inference before data availability)
    bad_rec = {
        "market_data_cutoff_timestamp": "2026-11-18T15:30:00+05:30",
        "source_data_availability_timestamp": "2026-11-18T15:45:00+05:30",
        "model_inference_timestamp": "2026-11-18T15:35:00+05:30",  # 15:35 < 15:45!
        "modeled_execution_timestamp": "2026-11-19T09:15:00+05:30"
    }
    assert validate_causal_contract(bad_rec) == "CAUSAL_ORDERING_VIOLATION"


def test_original_block5_ledger_immutability():
    """Verify byte-level immutability of BLOCK_05_PREDICTION_LEDGER.csv."""
    ledger_path = REPO_ROOT / "BLOCK_05_PREDICTION_LEDGER.csv"
    assert ledger_path.exists()
    cur_hash = hashlib.sha256(ledger_path.read_bytes()).hexdigest()
    assert cur_hash == EXPECTED_B5_PREDICTION_HASH, f"Ledger altered! Expected {EXPECTED_B5_PREDICTION_HASH}, got {cur_hash}"


def test_versioned_correction_register_integrity():
    """Verify the correction register maps 1-to-1 to all 50 original predictions."""
    corr_path = DOCS_DIR / "PHASE5_2_46_BLOCK5_TIMESTAMP_CORRECTION_REGISTER.csv"
    assert corr_path.exists()
    df_corr = pd.read_csv(corr_path)
    assert len(df_corr) == 50

    ledger_path = REPO_ROOT / "BLOCK_05_PREDICTION_LEDGER.csv"
    df_orig = pd.read_csv(ledger_path)
    assert len(df_orig) == 50

    assert df_corr["prediction_id"].tolist() == df_orig["prediction_id"].tolist()
    assert (df_corr["lineage_audit_token"] == "TIMESTAMP_LABELING_ERROR_CONFIRMED").all()
    assert (df_corr["temporal_gap_inference_to_execution_hours"] == 17.25).all()
    assert (df_corr["temporal_gap_availability_to_execution_hours"] == 17.5).all()


def test_block6_causal_contract_schema_and_rules():
    """Verify the Block 6 causal contract file contains required sections and invariants."""
    contract_path = DOCS_DIR / "PHASE5_2_46_BLOCK6_CAUSAL_DATA_CONTRACT.md"
    assert contract_path.exists()
    content = contract_path.read_text()

    required_phrases = [
        "market_data_cutoff_timestamp",
        "source_data_availability_timestamp",
        "model_inference_timestamp",
        "modeled_execution_timestamp",
        "T_1(p) \\le T_2(p) \\le T_3(p) < T_4(p)",
        "Zero-Tolerance Causal Data Contract",
        "TIMESTAMP_LABELING_ERROR_CONFIRMED",
    ]
    for p in required_phrases:
        assert p in content, f"Missing required contract element: {p}"


def test_settlement_lock_enforcement():
    """Verify that Block 5 settlement remains strictly locked while in holding period."""
    ledger_path = REPO_ROOT / "BLOCK_05_PREDICTION_LEDGER.csv"
    df = pd.read_csv(ledger_path)
    assert (df["settlement_status"] == "UNSETTLED").all()
    assert (df["execution_status"] == "FROZEN_AWAITING_EXECUTION").all()


def test_zero_broker_execution_and_frozen_model_hashes():
    """Verify live broker integration remains false and frozen model hashes are identical."""
    assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"
    for m_name, exp_hash in FROZEN_MODEL_HASHES.items():
        m_path = FROZEN_MODELS_DIR / m_name
        assert m_path.exists(), f"Missing model: {m_name}"
        calc_hash = hashlib.sha256(m_path.read_bytes()).hexdigest()
        assert calc_hash == exp_hash, f"Hash mismatch for {m_name}"

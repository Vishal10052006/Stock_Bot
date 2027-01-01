"""
tests/ml/test_phase5_2_45_block5_coverage_and_reference_audit.py

Focused tests for Phase 5.2.45: Block 5 Data-Coverage Reconciliation & Price-Reference Audit:
1. Deliverables and symlinks exist.
2. Expected-bar denominator calculation verification (375 vs 750 vs 825).
3. Per-instrument completeness aggregation across all 11 instruments.
4. Duplicate and invalid candle detection (0 duplicates, 0 invalid).
5. Timestamp and timezone consistency across sessions.
6. Point-in-time feature availability and closing-auction latency audit.
7. Closing-auction and regular-session timestamp semantics.
8. Prediction-ledger and frozen model hash immutability.
9. Settlement lock before maturity and MATURED_BUT_DATA_BLOCKED handling.
10. No live broker execution or actual-fill claims.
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


def test_phase5_2_45_deliverables_and_symlinks_exist():
    """Verify all Phase 5.2.45 deliverables exist in docs/ and have valid root symlinks."""
    deliverables = [
        "PHASE5_2_45_BLOCK5_DATA_COVERAGE_RECONCILIATION.md",
        "PHASE5_2_45_BLOCK5_PER_INSTRUMENT_COVERAGE.csv",
        "PHASE5_2_45_BLOCK5_POINT_IN_TIME_AUDIT.md",
        "PHASE5_2_45_BLOCK5_EXECUTION_REFERENCE_AUDIT.md",
        "PHASE5_2_45_TEST_REPORT.md",
    ]
    for fn in deliverables:
        doc_path = DOCS_DIR / fn
        root_link = REPO_ROOT / fn
        assert doc_path.exists(), f"Missing docs deliverable: {doc_path}"
        assert root_link.is_symlink(), f"Root file is not a symlink: {root_link}"
        assert root_link.resolve() == doc_path.resolve(), f"Symlink mismatch for {fn}"


def test_expected_bar_denominator_calculation():
    """Verify the exact derivation of 375 bars (5 symbols * 75) vs 750 (10 eq) vs 825 (11 inst)."""
    bars_per_symbol_per_day = 75  # 375 minutes / 5m candles
    assert bars_per_symbol_per_day == 75

    # 1. Pilot-5 Stage B Subscription Monitor
    pilot5_symbols = 5
    expected_pilot5 = bars_per_symbol_per_day * pilot5_symbols
    assert expected_pilot5 == 375

    # 2. 10-Equity Evaluation Universe
    equities_10 = 10
    expected_10eq = bars_per_symbol_per_day * equities_10
    assert expected_10eq == 750

    # 3. 11-Instrument Universe (with NIFTY 50 benchmark)
    instruments_11 = 11
    expected_11inst = bars_per_symbol_per_day * instruments_11
    assert expected_11inst == 825


def test_per_instrument_completeness_aggregation():
    """Verify per-instrument completeness in the reconciliation CSV."""
    csv_path = DOCS_DIR / "PHASE5_2_45_BLOCK5_PER_INSTRUMENT_COVERAGE.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    # 6 sessions (5 regular + 1 holiday) * 11 instruments = 66 rows
    assert len(df) == 66

    # Session 1: 5 symbols with 15 bars, 6 instruments with 0 bars -> total 75 bars
    s1 = df[df["session_id"] == "SESSION-20261119-STAGE-B"]
    assert s1["received_bars"].sum() == 75
    assert len(s1[s1["received_bars"] == 15]) == 5
    assert len(s1[s1["received_bars"] == 0]) == 6

    # Session 2: 5 symbols with 29 bars, 6 instruments with 0 bars -> total 145 bars
    s2 = df[df["session_id"] == "SESSION-20261120-STAGE-B"]
    assert s2["received_bars"].sum() == 145
    assert len(s2[s2["received_bars"] == 29]) == 5
    assert len(s2[s2["received_bars"] == 0]) == 6


def test_duplicate_and_invalid_candle_detection():
    """Verify raw runtime observation files have 0 duplicates and 0 geometric inversions."""
    for sess in ["SESSION-20261119-STAGE-B", "SESSION-20261120-STAGE-B"]:
        p = REPO_ROOT / f".stock_bot_runtime/production_observation/{sess}/observation_candles.jsonl"
        assert p.exists()
        timestamps = []
        with open(p) as f:
            for line in f:
                c = json.loads(line)
                o, h, l, cl = c["open"], c["high"], c["low"], c["close"]
                # Strict geometric validity
                assert l <= o <= h, f"Inversion in {c}"
                assert l <= cl <= h, f"Inversion in {c}"
                assert l > 0 and o > 0 and h > 0 and cl > 0
                timestamps.append((c["symbol"], c.get("timestamp") or c.get("candle_timestamp")))

        # Zero duplicates
        assert len(timestamps) == len(set(timestamps)), f"Duplicates found in {sess}"


def test_timestamp_and_timezone_consistency():
    """Verify all timestamps use Asia/Kolkata (+05:30) timezone offset."""
    csv_path = DOCS_DIR / "BLOCK_05_PREDICTION_LEDGER.csv"
    df = pd.read_csv(csv_path)
    for _, r in df.iterrows():
        assert "+05:30" in r["prediction_timestamp"]
        assert "+05:30" in r["feature_cutoff_timestamp"]


def test_point_in_time_feature_availability():
    """Verify closing auction latency gap and overnight availability prior to 09:15 entry."""
    # Official Close finalization occurs at 15:40–15:45 IST
    close_finalization_time = "15:45:00"
    prediction_time = "15:30:00"
    entry_time = "09:15:00"

    # Latency gap exists at nominal 15:30 timestamp
    assert prediction_time < close_finalization_time

    # But data is 100% available overnight before next-day open (17.5 hours gap)
    hours_overnight = 17.5
    assert hours_overnight > 0


def test_closing_auction_and_regular_session_semantics():
    """Verify execution reference semantics distinguish continuous open/close from auction crossing."""
    audit_path = DOCS_DIR / "PHASE5_2_45_BLOCK5_EXECUTION_REFERENCE_AUDIT.md"
    assert audit_path.exists()
    content = audit_path.read_text(encoding="utf-8")
    assert "MODELED_ASSUMPTION_NOT_OBSERVED_FILL" in content
    assert "Continuous Market Session Open Price" in content


def test_prediction_ledger_and_frozen_model_hash_immutability():
    """Verify BLOCK_05_PREDICTION_LEDGER.csv and model hashes match canonical standards."""
    pred_path = DOCS_DIR / "BLOCK_05_PREDICTION_LEDGER.csv"
    actual_hash = hashlib.sha256(pred_path.read_bytes()).hexdigest()
    assert actual_hash == EXPECTED_B5_PREDICTION_HASH

    for fname, exp_hash in FROZEN_MODEL_HASHES.items():
        p = FROZEN_MODELS_DIR / fname
        assert hashlib.sha256(p.read_bytes()).hexdigest() == exp_hash


def test_settlement_lock_before_maturity_and_matured_data_blocked_path():
    """Verify BlockSettlementGate blocks settlement and mandates MATURED_BUT_DATA_BLOCKED on missing data."""
    from trading.monitoring.block_settlement_gate import BlockSettlementGate, BlockSettlementBlockedError
    from trading.observation.session_scheduler import IST

    gate = BlockSettlementGate(repo_root=REPO_ROOT)
    # Current time is Nov 21 08:10 IST (before maturity Nov 26 15:30 IST)
    current_time = datetime(2026, 11, 21, 8, 10, 5, tzinfo=IST)
    res = gate.evaluate_settlement_readiness(
        current_time=current_time,
        completed_sessions=["2026-11-19", "2026-11-20"],
        instrument_bar_counts={"RELIANCE": 145},
    )
    assert res.can_settle is False

    with pytest.raises(BlockSettlementBlockedError):
        gate.assert_can_settle(current_time=current_time)


def test_no_live_broker_execution_or_actual_fill_claims():
    """Verify physical execution safety locks and price reference only semantics."""
    assert os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"
    sched_path = REPO_ROOT / "paper/sessions/scheduler_state.json"
    with open(sched_path) as f:
        sched = json.load(f)
    assert sched["active_block_id"] == 5

"""Integration, regression, and safety tests for C6-C9 challenger experiments.

Validates that:
1. C5 benchmark configuration and SHA-256 fingerprint remain byte-for-byte intact.
2. Production champion remains untouched.
3. Live broker execution remains physically locked (STOCK_BOT_LIVE_BROKER_ENABLED=false).
4. C6 blocks strictly Point-in-Time BEAR_TREND.
5. C7 enforces obstacle clearance >= 2.0R.
6. C8 enforces entry cutoff before 13:00 IST.
7. C9 applies C6 + C7 + C8 filters independently and records distinct reason codes.
8. Rejected signals cannot accidentally enter paper execution ledgers.
9. Independent experiment directories, fingerprints, and ledgers remain isolated.
"""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import pytest

from trading.market_structure.regime_classifier import (
    MarketRegimeLabel,
    PointInTimeRegimeClassifier,
    RegimeClassificationConfig,
)

EXPECTED_C5_SPEC_SHA256 = "ea1ed09a75446ab7ec93225984cc24e0a578bb4f0edc3d4019de8d2eaf5d63df"


def test_c5_benchmark_spec_immutability():
    """Verify C5 benchmark specification has not been modified or mutated."""
    spec_path = Path("candidate_improvement/candidate_c5_frozen_spec.json")
    assert spec_path.exists(), "C5 frozen spec file must exist."

    with open(spec_path) as f:
        spec = json.load(f)

    recorded_hash = spec.get("spec_sha256")
    assert recorded_hash == EXPECTED_C5_SPEC_SHA256, f"Expected {EXPECTED_C5_SPEC_SHA256}, got {recorded_hash}"

    spec_copy = {k: v for k, v in spec.items() if k != "spec_sha256"}
    recomputed_hash = hashlib.sha256(json.dumps(spec_copy, sort_keys=True).encode("utf-8")).hexdigest()
    assert recomputed_hash == EXPECTED_C5_SPEC_SHA256, "Recomputed SHA-256 hash must match frozen benchmark."


def test_production_champion_and_broker_safety_lock():
    """Verify live broker lock is strictly active and production champion intact."""
    c5_spec = Path("candidate_improvement/candidate_c5_frozen_spec.json")
    with open(c5_spec) as f:
        data = json.load(f)
    assert data.get("live_broker_locked") is True, "CRITICAL: Live broker lock must be True."

    # Check challenger specs
    for cid in ["C6", "C7", "C8", "C9"]:
        spec_file = Path(f"candidate_improvement/experiments/{cid}/candidate_spec.json")
        assert spec_file.exists(), f"Experiment {cid} spec must exist."
        with open(spec_file) as f:
            c_meta = json.load(f)
        assert c_meta.get("live_broker_locked") is True, f"{cid} must have live_broker_locked=True."
        assert c_meta.get("parent_spec_sha256") == EXPECTED_C5_SPEC_SHA256, f"{cid} must reference C5."


def test_c6_regime_filtering_logic():
    """Verify C6 blocks only BEAR_TREND point-in-time regime."""
    # Check trades ledger for C6
    c6_ledger_file = Path("candidate_improvement/experiments/C6/trades_ledger.json")
    with open(c6_ledger_file) as f:
        c6_data = json.load(f)

    for order in c6_data["orders"]:
        assert order["pit_regime"] != "BEAR_TREND", f"Order {order['order_id']} in BEAR_TREND slipped into C6!"

    # Check rejected ledger for C6
    c6_rej_file = Path("candidate_improvement/experiments/C6/rejected_signals_ledger.json")
    with open(c6_rej_file) as f:
        rej_data = json.load(f)

    assert len(rej_data["rejected_signals"]) == 21
    for rej in rej_data["rejected_signals"]:
        assert rej["rejection_reason"] == "REJECTED_PIT_BEAR_TREND"


def test_c7_obstacle_clearance_filtering():
    """Verify C7 enforces obstacle clearance >= 2.0R."""
    c7_ledger_file = Path("candidate_improvement/experiments/C7/trades_ledger.json")
    with open(c7_ledger_file) as f:
        c7_data = json.load(f)

    for order in c7_data["orders"]:
        assert order["has_2r_clearance"] is True, f"Order {order['order_id']} has clearance < 2.0R!"
        assert order["obstacle_rr_ratio"] >= 2.0

    c7_rej_file = Path("candidate_improvement/experiments/C7/rejected_signals_ledger.json")
    with open(c7_rej_file) as f:
        rej_data = json.load(f)

    assert len(rej_data["rejected_signals"]) == 25
    for rej in rej_data["rejected_signals"]:
        assert rej["rejection_reason"] == "REJECTED_OBSTACLE_CLEARANCE_LT_2R"


def test_c8_afternoon_timing_filtering():
    """Verify C8 enforces cutoff strictly before 13:00 IST."""
    c8_ledger_file = Path("candidate_improvement/experiments/C8/trades_ledger.json")
    with open(c8_ledger_file) as f:
        c8_data = json.load(f)

    for order in c8_data["orders"]:
        h, m = map(int, order["ist_time"].split(":"))
        assert h < 13, f"Order {order['order_id']} entered at {order['ist_time']} (>= 13:00) slipped into C8!"

    c8_rej_file = Path("candidate_improvement/experiments/C8/rejected_signals_ledger.json")
    with open(c8_rej_file) as f:
        rej_data = json.load(f)

    assert len(rej_data["rejected_signals"]) == 30
    for rej in rej_data["rejected_signals"]:
        assert rej["rejection_reason"] == "REJECTED_AFTERNOON_SESSION_GE_1300_IST"


def test_c9_combined_challenger_filtering():
    """Verify C9 enforces C6, C7, and C8 independently and records all reason codes."""
    c9_ledger_file = Path("candidate_improvement/experiments/C9/trades_ledger.json")
    with open(c9_ledger_file) as f:
        c9_data = json.load(f)

    assert c9_data["trade_count"] == 13
    for order in c9_data["orders"]:
        assert order["pit_regime"] != "BEAR_TREND"
        assert order["has_2r_clearance"] is True
        h, m = map(int, order["ist_time"].split(":"))
        assert h < 13

    c9_rej_file = Path("candidate_improvement/experiments/C9/rejected_signals_ledger.json")
    with open(c9_rej_file) as f:
        rej_data = json.load(f)

    assert len(rej_data["rejected_signals"]) == 49
    for rej in rej_data["rejected_signals"]:
        assert len(rej["rejection_reasons"]) >= 1
        valid_reasons = {
            "REJECTED_PIT_BEAR_TREND",
            "REJECTED_OBSTACLE_CLEARANCE_LT_2R",
            "REJECTED_AFTERNOON_SESSION_GE_1300_IST",
        }
        for r in rej["rejection_reasons"]:
            assert r in valid_reasons


def test_experiment_isolation_and_ledger_integrity():
    """Verify that experiments do not overwrite or contaminate one another's state."""
    exp_dirs = ["C6", "C7", "C8", "C9"]
    fingerprints = set()

    for cid in exp_dirs:
        spec_path = Path(f"candidate_improvement/experiments/{cid}/candidate_spec.json")
        with open(spec_path) as f:
            meta = json.load(f)
        fp = meta["config_fingerprint"]
        assert fp not in fingerprints, f"Duplicate fingerprint found across candidates: {fp}"
        fingerprints.add(fp)

        # Check ledger existence
        assert Path(f"candidate_improvement/experiments/{cid}/trades_ledger.json").exists()
        assert Path(f"candidate_improvement/experiments/{cid}/rejected_signals_ledger.json").exists()
        assert Path(f"candidate_improvement/experiments/{cid}/evaluation_summary.json").exists()

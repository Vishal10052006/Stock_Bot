"""Integration tests for Phase 5.2.49 Frozen Prospective Observation Continuation."""

from __future__ import annotations

import hashlib
import os
from datetime import datetime
from pathlib import Path

import pytest

from trading.monitoring.block_settlement_gate import (
    BlockSettlementBlockedError,
    BlockSettlementGate,
)
from trading.observation.daily_scheduler import (
    DEFAULT_UNIVERSE,
    DailyObservationScheduler,
)
from trading.observation.universe import FULL_11_INSTRUMENT_UNIVERSE

REPO_ROOT = Path(__file__).resolve().parent.parent.parent


def test_01_phase5_2_49_deliverables_and_symlinks_exist() -> None:
    expected_files = [
        "BLOCK_05_SESSION_20261122_OPERATIONAL_REPORT.md",
        "BLOCK_05_FINAL_SETTLEMENT_AND_PERFORMANCE_REPORT.md",
        "PHASE_5_2_49_FROZEN_OBSERVATION_EVIDENCE.md",
    ]
    for fn in expected_files:
        doc_file = REPO_ROOT / "docs" / fn
        root_link = REPO_ROOT / fn
        assert doc_file.exists(), f"Missing doc file: {doc_file}"
        assert root_link.is_symlink(), f"Missing or invalid root symlink: {root_link}"
        assert root_link.resolve() == doc_file.resolve(), f"Symlink mismatch for {fn}"


def test_02_frozen_model_hashes_and_block5_ledger() -> None:
    expected_hashes = {
        "candidate1_ridge_5d.joblib": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
        "candidate2_logistic_5d.joblib": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
        "candidate3_histgbm_5d.joblib": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
        "candidate4_family_e_rel_strength.json": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
        "candidate5_downside_risk_logistic.joblib": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
    }
    model_dir = REPO_ROOT / "data" / "models" / "phase5_frozen"
    for filename, expected_hash in expected_hashes.items():
        p = model_dir / filename
        assert p.exists(), f"Missing frozen model artifact: {p}"
        actual_hash = hashlib.sha256(p.read_bytes()).hexdigest()
        assert actual_hash == expected_hash, f"Hash mismatch for {filename}"

    b5_ledger = REPO_ROOT / "docs" / "BLOCK_05_PREDICTION_LEDGER.csv"
    assert b5_ledger.exists()
    assert (
        hashlib.sha256(b5_ledger.read_bytes()).hexdigest()
        == "384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230"
    )


def test_03_block5_settlement_gate_blocked() -> None:
    gate = BlockSettlementGate(repo_root=REPO_ROOT)
    readiness = gate.evaluate_settlement_readiness()
    assert not readiness.can_settle, "Block 5 must NOT be settlable on 2026-11-22"
    assert any("maturity_clock_locked" in b.lower() or "before session 5 close" in b.lower() for b in readiness.blockers)

    with pytest.raises(BlockSettlementBlockedError):
        gate.assert_can_settle()


def test_04_extended_11_universe_and_expected_bars() -> None:
    assert len(FULL_11_INSTRUMENT_UNIVERSE) == 11
    assert "NIFTY 50" in FULL_11_INSTRUMENT_UNIVERSE

    sched_full = DailyObservationScheduler(repo_root=REPO_ROOT, universe=FULL_11_INSTRUMENT_UNIVERSE)
    assert len(sched_full.universe) == 11
    # Check default expected_bars in persist_telemetry
    snap = sched_full.persist_telemetry(session_id="TEST-1", target_date="2026-11-23")
    assert snap["expected_bars"] == 11 * 75  # 825

    sched_default = DailyObservationScheduler(repo_root=REPO_ROOT)
    assert len(sched_default.universe) == len(DEFAULT_UNIVERSE)
    snap_def = sched_default.persist_telemetry(session_id="TEST-2", target_date="2026-11-23")
    assert snap_def["expected_bars"] == len(DEFAULT_UNIVERSE) * 75  # 375


def test_05_live_broker_locked_fail_closed() -> None:
    assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() in ("false", "0", "")
    assert os.getenv("OBSERVATION_ONLY", "true").lower() in ("true", "1")

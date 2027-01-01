"""Master acceptance test suite for Final Master Autonomous Execution Directive."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from candidate_improvement.champion_controller import (
    LiveTradingLockedError,
    assert_live_broker_locked,
)
from trading.monitoring.block_settlement_gate import (
    BlockSettlementBlockedError,
    BlockSettlementGate,
)
from trading.observation.universe import FULL_11_INSTRUMENT_UNIVERSE

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DOCS_DIR = REPO_ROOT / "docs"

MASTER_DELIVERABLES = [
    "FINAL_MASTER_EXECUTION_STATUS.md",
    "AUTONOMOUS_EXECUTION_BACKLOG.md",
    "FINAL_ARCHITECTURE_ACCEPTANCE_MATRIX.md",
    "PREDICTIVE_VALIDATION_STATUS.md",
    "OPERATIONAL_READINESS_AND_BLOCKERS.md",
    "FINAL_TEST_AND_REGRESSION_REPORT.md",
    "CHANGELOG_AND_REMEDIATION_REGISTER.md",
    "BLOCK_05_SESSION_20261123_OPERATIONAL_REPORT.md",
]


def test_01_all_master_deliverables_and_symlinks_exist() -> None:
    for fn in MASTER_DELIVERABLES:
        doc_path = DOCS_DIR / fn
        root_path = REPO_ROOT / fn
        assert doc_path.exists(), f"Missing docs file: {doc_path}"
        assert doc_path.stat().st_size > 500, f"File too small: {doc_path}"
        assert root_path.exists(), f"Missing root link: {root_path}"
        assert root_path.is_symlink(), f"Not a symlink: {root_path}"
        assert root_path.resolve() == doc_path.resolve(), f"Symlink mismatch for {fn}"


def test_02_five_frozen_candidate_model_hashes_verified() -> None:
    canonical_hashes = {
        "candidate1_ridge_5d.joblib": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
        "candidate2_logistic_5d.joblib": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
        "candidate3_histgbm_5d.joblib": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
        "candidate4_family_e_rel_strength.json": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
        "candidate5_downside_risk_logistic.joblib": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
    }
    model_dir = REPO_ROOT / "data" / "models" / "phase5_frozen"
    for fname, exp_hash in canonical_hashes.items():
        p = model_dir / fname
        assert p.exists(), f"Missing model: {p}"
        act_hash = hashlib.sha256(p.read_bytes()).hexdigest()
        assert act_hash == exp_hash, f"Hash mismatch for {fname}"

    b5_ledger = DOCS_DIR / "BLOCK_05_PREDICTION_LEDGER.csv"
    assert b5_ledger.exists()
    assert (
        hashlib.sha256(b5_ledger.read_bytes()).hexdigest()
        == "384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230"
    )


def test_03_governance_locks_and_live_broker_physically_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() in ("false", "0", "")
    assert os.getenv("OBSERVATION_ONLY", "true").lower() in ("true", "1")
    # In normal observation state, assert_live_broker_locked passes cleanly
    assert_live_broker_locked()

    # If any execution attempts to enable live trading, assert_live_broker_locked raises LiveTradingLockedError
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
    with pytest.raises(LiveTradingLockedError):
        assert_live_broker_locked()


def test_04_block_05_settlement_strictly_locked_fail_closed() -> None:
    gate = BlockSettlementGate(repo_root=REPO_ROOT)
    readiness = gate.evaluate_settlement_readiness()
    assert readiness.can_settle is False
    assert len(readiness.blockers) > 0
    with pytest.raises(BlockSettlementBlockedError):
        gate.assert_can_settle()


def test_05_universe_contains_full_11_instruments() -> None:
    assert len(FULL_11_INSTRUMENT_UNIVERSE) == 11
    assert "NIFTY 50" in FULL_11_INSTRUMENT_UNIVERSE
    for s in ["AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY", "ITC", "LT", "RELIANCE", "SBIN", "TCS"]:
        assert s in FULL_11_INSTRUMENT_UNIVERSE

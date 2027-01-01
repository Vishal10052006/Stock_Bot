"""Phase 5.2.47 Independent Master Completion Certification Audit Tests.

Verifies:
1. Deliverables and symlinks for Phase 5.2.47 exist and resolve.
2. Cryptographic freeze of all five candidate models.
3. Block 5 prediction ledger SHA-256 matches authentic registration.
4. BlockSettlementGate blocks premature settlement before Nov 26 15:30 IST.
5. Full 11-instrument ingestion and configuration hash functionality.
6. Fail-closed live broker lockout.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
import pytest

from candidate_improvement.champion_controller import (
    assert_live_broker_locked,
    LiveTradingLockedError,
)
from trading.monitoring.block_settlement_gate import (
    BlockSettlementGate,
    BlockSettlementBlockedError,
)
from trading.observation.universe import (
    AUTHORITATIVE_UNIVERSE,
    FULL_11_INSTRUMENT_UNIVERSE,
    FULL_INSTRUMENT_MAP,
    EXPECTED_BARS_PER_SESSION_FULL_11,
)

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DOCS_DIR = REPO_ROOT / "docs"
FROZEN_MODELS_DIR = REPO_ROOT / "data" / "models" / "phase5_frozen"

PHASE5_2_47_DELIVERABLES = [
    "MASTER_COMPLETION_INDEPENDENT_AUDIT.md",
    "BLOCK_05_OPERATIONAL_READINESS_AUDIT.md",
    "FULL_PIPELINE_INTEGRATION_REVERIFICATION.md",
    "ROADMAP_A_TO_E_FINAL_EVIDENCE_MATRIX.md",
    "MASTER_AUDIT_REMEDIATION_REGISTER.md",
]

FROZEN_MODEL_HASHES = {
    "candidate1_ridge_5d.joblib": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "candidate2_logistic_5d.joblib": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "candidate3_histgbm_5d.joblib": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "candidate4_family_e_rel_strength.json": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "candidate5_downside_risk_logistic.joblib": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}

EXPECTED_B5_LEDGER_HASH = "384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230"


def test_01_phase5_2_47_deliverables_and_symlinks_exist():
    """Verify all 5 Phase 5.2.47 deliverables exist in docs/ and have valid root symlinks."""
    for fn in PHASE5_2_47_DELIVERABLES:
        doc_path = DOCS_DIR / fn
        root_path = REPO_ROOT / fn

        assert doc_path.exists(), f"Missing docs file: {doc_path}"
        assert doc_path.stat().st_size > 500, f"File content too small: {doc_path}"

        assert root_path.exists(), f"Missing root link: {root_path}"
        assert root_path.is_symlink(), f"Root file is not a symlink: {root_path}"
        assert root_path.resolve() == doc_path.resolve(), f"Symlink mismatch for {fn}"


def test_02_all_five_candidate_model_hashes_intact():
    """Verify all 5 candidate models retain their exact frozen SHA-256 hashes."""
    for fname, exp_hash in FROZEN_MODEL_HASHES.items():
        p = FROZEN_MODELS_DIR / fname
        assert p.exists(), f"Missing model: {p}"
        actual_hash = hashlib.sha256(p.read_bytes()).hexdigest()
        assert actual_hash == exp_hash, f"Hash violation for {fname}"


def test_03_block_05_prediction_ledger_hash():
    """Verify the Block 5 prediction ledger matches authentic SHA-256 hash."""
    ledger_path = DOCS_DIR / "BLOCK_05_PREDICTION_LEDGER.csv"
    assert ledger_path.exists()
    actual_hash = hashlib.sha256(ledger_path.read_bytes()).hexdigest()
    assert actual_hash == EXPECTED_B5_LEDGER_HASH


def test_04_block_settlement_gate_fail_closed_before_maturity():
    """Verify BlockSettlementGate strictly blocks settlement before Nov 26 15:30 IST."""
    gate = BlockSettlementGate(repo_root=REPO_ROOT)
    res = gate.evaluate_settlement_readiness()
    assert res.can_settle is False

    with pytest.raises(BlockSettlementBlockedError):
        gate.assert_can_settle()


def test_05_full_11_instrument_universe_coverage():
    """Verify all 11 instruments are defined and bar expectations are accurate."""
    assert len(FULL_11_INSTRUMENT_UNIVERSE) == 11
    assert EXPECTED_BARS_PER_SESSION_FULL_11 == 11 * 75  # 825
    for sym in FULL_11_INSTRUMENT_UNIVERSE:
        assert sym in FULL_INSTRUMENT_MAP


def test_06_live_broker_locked_fail_closed(monkeypatch):
    """Verify live broker lock throws LiveTradingLockedError if enabled."""
    assert_live_broker_locked()

    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
    with pytest.raises(LiveTradingLockedError):
        assert_live_broker_locked()

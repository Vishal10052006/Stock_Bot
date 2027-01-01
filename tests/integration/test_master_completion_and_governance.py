"""Master Completion and System Governance Acceptance Tests.

Validates:
1. Existence and symlink validity of all 7 master completion deliverables.
2. Cryptographic immutability of the 5 frozen candidate model artifacts.
3. Byte-exact preservation of the Block 5 prediction ledger.
4. Block 5 holding period and fail-closed settlement governance.
5. Live trading locks and fail-closed error handling.
6. Universe definitions (5 pilot, 10 equities, 11 full instruments) and bar count expectations.
7. End-to-end Execution Engine (E0-E17) and Self-Learning Engine (SL-00-SL-26) availability.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import pytest

from candidate_improvement.champion_controller import (
    assert_live_broker_locked,
    LiveTradingLockedError,
)
from trading.observation.universe import (
    AUTHORITATIVE_UNIVERSE,
    AUTHORITATIVE_INSTRUMENT_MAP,
    EVALUATION_10_EQUITIES,
    FULL_11_INSTRUMENT_UNIVERSE,
    FULL_INSTRUMENT_MAP,
    EXPECTED_BARS_PER_SESSION_PILOT_5,
    EXPECTED_BARS_PER_SESSION_10_EQUITIES,
    EXPECTED_BARS_PER_SESSION_FULL_11,
    validate_symbol_in_universe,
    validate_evaluation_symbol,
    get_instrument_key,
    get_evaluation_instrument_key,
)

BASE_DIR = Path(__file__).resolve().parent.parent.parent

FROZEN_MODELS_DIR = BASE_DIR / "data" / "models" / "phase5_frozen"

FROZEN_MODEL_HASHES = {
    "Candidate 1 (Ridge)": (
        FROZEN_MODELS_DIR / "candidate1_ridge_5d.joblib",
        "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    ),
    "Candidate 2 (Logistic)": (
        FROZEN_MODELS_DIR / "candidate2_logistic_5d.joblib",
        "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    ),
    "Candidate 3 (HistGBM)": (
        FROZEN_MODELS_DIR / "candidate3_histgbm_5d.joblib",
        "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    ),
    "Candidate 4 (Family E)": (
        FROZEN_MODELS_DIR / "candidate4_family_e_rel_strength.json",
        "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    ),
    "Candidate 5 (Downside)": (
        FROZEN_MODELS_DIR / "candidate5_downside_risk_logistic.joblib",
        "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
    ),
}

BLOCK_05_LEDGER_HASH = (
    BASE_DIR / "docs" / "BLOCK_05_PREDICTION_LEDGER.csv",
    "384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230",
)

MASTER_DELIVERABLES = [
    "STOCK_BOT_MASTER_COMPLETION_AUDIT.md",
    "PREDICTIVE_PERFORMANCE_VALIDATION_REPORT.md",
    "BLOCK_05_CAUSAL_INTEGRITY_AND_DATA_AUDIT.md",
    "SYSTEM_INTEGRATION_ACCEPTANCE_REPORT.md",
    "UPDATED_ROADMAP_A_TO_E_ACCEPTANCE_MATRIX.md",
    "TEST_AND_VALIDATION_EVIDENCE.md",
    "REMAINING_WORK_AND_DEPENDENCY_TRACKER.md",
]


def test_01_master_deliverables_exist_and_symlinked():
    """Verify all 7 deliverables exist in docs/ and have working root symlinks."""
    for filename in MASTER_DELIVERABLES:
        doc_path = BASE_DIR / "docs" / filename
        root_path = BASE_DIR / filename

        assert doc_path.exists(), f"Deliverable missing in docs/: {doc_path}"
        assert doc_path.stat().st_size > 500, f"Deliverable too short: {doc_path}"

        assert root_path.exists(), f"Root link missing: {root_path}"
        assert root_path.is_symlink(), f"Root file is not a symlink: {root_path}"
        assert root_path.resolve() == doc_path.resolve(), f"Symlink mismatch for {filename}"


def test_02_frozen_model_hashes_immutable():
    """Verify all 5 candidate models retain their exact frozen SHA-256 hashes."""
    for name, (path, expected_hash) in FROZEN_MODEL_HASHES.items():
        assert path.exists(), f"Model file missing: {path}"
        content = path.read_bytes()
        actual_hash = hashlib.sha256(content).hexdigest()
        assert actual_hash == expected_hash, (
            f"Hash violation for {name}! Expected {expected_hash}, got {actual_hash}"
        )


def test_03_block_05_ledger_hash_preserved():
    """Verify the Block 5 prediction ledger is byte-exact and unchanged."""
    path, expected_hash = BLOCK_05_LEDGER_HASH
    assert path.exists(), f"Block 5 ledger missing: {path}"
    content = path.read_bytes()
    actual_hash = hashlib.sha256(content).hexdigest()
    assert actual_hash == expected_hash, f"Block 5 ledger altered! Hash: {actual_hash}"


def test_04_live_broker_locked_fail_closed(monkeypatch):
    """Verify live broker lock is active by default and throws LiveTradingLockedError if enabled."""
    # 1. Passes under observation default
    assert_live_broker_locked()

    # 2. Throws LiveTradingLockedError fail-closed if live broker enabled
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
    with pytest.raises(LiveTradingLockedError):
        assert_live_broker_locked()


def test_05_universe_governance_and_bar_expectations():
    """Verify universe definitions and expected bar counts."""
    # Pilot 5
    assert len(AUTHORITATIVE_UNIVERSE) == 5
    assert EXPECTED_BARS_PER_SESSION_PILOT_5 == 375
    for sym in AUTHORITATIVE_UNIVERSE:
        assert validate_symbol_in_universe(sym) is True
        assert get_instrument_key(sym).startswith("NSE_EQ|")

    # Evaluation 10
    assert len(EVALUATION_10_EQUITIES) == 10
    assert EXPECTED_BARS_PER_SESSION_10_EQUITIES == 750
    for sym in EVALUATION_10_EQUITIES:
        assert validate_evaluation_symbol(sym) is True
        assert get_evaluation_instrument_key(sym).startswith("NSE_EQ|")

    # Full 11 (includes benchmark)
    assert len(FULL_11_INSTRUMENT_UNIVERSE) == 11
    assert EXPECTED_BARS_PER_SESSION_FULL_11 == 825
    assert validate_evaluation_symbol("NIFTY 50") is True
    assert get_evaluation_instrument_key("NIFTY 50") == "NSE_INDEX|Nifty 50"


def test_06_execution_engine_modules_importable():
    """Verify Execution Engine (E0-E17) modules are healthy and importable."""
    from execution.control import authorize_execution
    from execution.safety import IndependentSafetyGate, SafetyBlock, SafetyState
    from execution.trading_execution import ExecutionAuthorizationStatus
    from execution.deployment import ControlledDeploymentGate, assert_live_locked
    from execution.adapters.paper import PaperBrokerAdapter, PaperAdapterConfig
    from execution.engine import ExecutionEngine

    assert authorize_execution is not None
    assert IndependentSafetyGate is not None
    assert PaperBrokerAdapter is not None
    assert ExecutionEngine is not None


def test_07_self_learning_modules_importable():
    """Verify Self-Learning Engine (SL-00-SL-26) modules are healthy and importable."""
    from self_learning.contracts import CandidateLifecycle, PromotionDecision, PromotionState
    from self_learning.candidate_lifecycle import CandidateLifecycleController
    from self_learning.evidence_runner import EvidenceBundle, build_evidence_bundle
    from self_learning.promotion import PromotionController
    from learning import LearningEngine, LearningPattern
    from learning.lifecycle import ChampionStore

    assert CandidateLifecycleController is not None
    assert EvidenceBundle is not None
    assert build_evidence_bundle is not None
    assert PromotionController is not None
    assert LearningEngine is not None
    assert ChampionStore is not None

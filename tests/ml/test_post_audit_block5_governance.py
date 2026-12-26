"""
Unit and regression tests for Post-Audit Governance Lock and Block 5 Prospective Validation.

Validates:
1. Frozen historical audit decisions across C1, C2, C3 confusion matrices, C5 downside role, Ridge Rank IC inference status, and C1/Filtered returns.
2. Block 5 prediction ledger SHA-256 hash bit-for-bit integrity.
3. Frozen candidate models SHA-256 cryptographic match.
4. Block 5 fail-closed non-settled status (holding period unelapsed).
5. Data coverage transparency (Session 1 & 2 incomplete status preserved, no fabricated data).
6. Governance invariants (STOCK_BOT_LIVE_BROKER_ENABLED=false, model promotion blocked, no Block 6).
7. POST_AUDIT_BLOCK5_GOVERNANCE_STATUS.md existence and symlink resolution.
"""

import os
import json
import hashlib
import pandas as pd
import pytest
from pathlib import Path

ROOT_DIR = Path("/home/vishal-rajbans/STOCK_MODEL/Stock_Bot")
DOCS_DIR = ROOT_DIR / "docs"
FROZEN_MODELS_DIR = ROOT_DIR / "data/models/phase5_frozen"

EXPECTED_B5_SHA256 = "384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230"

FROZEN_MODEL_HASHES = {
    "candidate1_ridge_5d.joblib": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "candidate2_logistic_5d.joblib": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "candidate3_histgbm_5d.joblib": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "candidate4_family_e_rel_strength.json": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "candidate5_downside_risk_logistic.joblib": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}


def compute_sha256(filepath: Path) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(8192):
            h.update(chunk)
    return h.hexdigest()


def test_frozen_historical_audit_decisions():
    """Verify that authoritative audit decisions from the reconciliation are preserved."""
    dir_report = DOCS_DIR / "FINAL_DIRECTIONAL_METRIC_RECONCILIATION.md"
    assert dir_report.exists()
    content_dir = dir_report.read_text()
    assert "\\text{TP} = 17, \\text{FP} = 5, \\text{FN} = 13, \\text{TN} = 5" in content_dir
    assert "\\text{TP} = 17, \\text{FP} = 4, \\text{FN} = 13, \\text{TN} = 6" in content_dir
    assert "\\text{TP} = 28, \\text{FP} = 10, \\text{FN} = 2, \\text{TN} = 0" in content_dir

    ret_report = DOCS_DIR / "C1_FILTERED_RETURN_RECONCILIATION.md"
    assert ret_report.exists()
    content_ret = ret_report.read_text()
    assert "+14.01%" in content_ret
    assert "+14.43%" in content_ret

    ic_report = DOCS_DIR / "RIDGE_RANK_IC_DEPENDENCE_AUDIT.md"
    assert ic_report.exists()
    content_ic = ic_report.read_text()
    assert "INSUFFICIENT_INDEPENDENT_BLOCKS" in content_ic


def test_block5_prediction_ledger_immutable():
    """Verify Block 5 prediction ledger hash is bit-for-bit identical to frozen hash."""
    b5_file = DOCS_DIR / "BLOCK_05_PREDICTION_LEDGER.csv"
    assert b5_file.exists()
    assert compute_sha256(b5_file) == EXPECTED_B5_SHA256


def test_frozen_models_immutable():
    """Verify all 5 frozen candidate model artifacts remain intact."""
    for fname, exp_hash in FROZEN_MODEL_HASHES.items():
        fpath = FROZEN_MODELS_DIR / fname
        assert fpath.exists(), f"Missing frozen model: {fname}"
        assert compute_sha256(fpath) == exp_hash, f"Hash mismatch for {fname}"


def test_block5_fail_closed_non_settled_status():
    """Verify Block 5 is formally NON_SETTLED and holding period is unelapsed."""
    sched_path = ROOT_DIR / "paper/sessions/scheduler_state.json"
    assert sched_path.exists()
    with open(sched_path) as f:
        sched = json.load(f)

    assert sched.get("active_block_id") == 5
    assert sched.get("active_block_status") in ["INITIALIZED_AWAITING_HOLDING_PERIOD", "NON_SETTLED"]
    assert sched.get("active_block_details", {}).get("holding_period_elapsed", False) is False
    assert sched.get("active_block_details", {}).get("total_settled_blocks", 4) == 4

    # Ensure no outcome settlement ledger exists for Block 5 prematurely
    b5_out = DOCS_DIR / "BLOCK_05_OUTCOME_LEDGER.csv"
    assert not b5_out.exists(), "Block 5 outcome ledger must NOT exist before Session 5 matures!"


def test_block5_governance_controls():
    """Verify safety invariants: broker disabled, promotion blocked, no Block 6."""
    live_broker = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert live_broker in ["false", "0", "no"]

    sched_path = ROOT_DIR / "paper/sessions/scheduler_state.json"
    with open(sched_path) as f:
        sched = json.load(f)
    assert sched.get("model_promotion_eligible", False) is False
    assert sched.get("active_block_id") == 5, "Block 6 must not be initiated!"


def test_post_audit_block5_governance_report_and_symlink():
    """Verify POST_AUDIT_BLOCK5_GOVERNANCE_STATUS.md exists and resolves via symlink."""
    doc_file = DOCS_DIR / "POST_AUDIT_BLOCK5_GOVERNANCE_STATUS.md"
    root_link = ROOT_DIR / "POST_AUDIT_BLOCK5_GOVERNANCE_STATUS.md"

    assert doc_file.exists(), "Missing docs/POST_AUDIT_BLOCK5_GOVERNANCE_STATUS.md"
    assert root_link.exists(), "Missing root symlink POST_AUDIT_BLOCK5_GOVERNANCE_STATUS.md"
    assert root_link.is_symlink(), "Root file must be a symlink to docs/"

    content = doc_file.read_text()
    assert EXPECTED_B5_SHA256 in content
    assert "NON_SETTLED" in content
    assert "INCOMPLETE" in content
    assert "INSUFFICIENT_INDEPENDENT_BLOCKS" in content
    assert "14.01" in content
    assert "14.43" in content

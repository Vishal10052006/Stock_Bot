"""
Unit and regression tests for Final Probability Audit Discrepancy Reconciliation.

Validates:
1. Reconciled Directional Confusion Matrices for C1 (17, 5, 13, 5), C2 (17, 4, 13, 6), C3 (28, 10, 2, 0).
2. Brier Skill Score recomputation and resolution of C5 baseline denominator ambiguity (+5.24% vs 0.2540, +14.17% vs 0.2804).
3. Ridge Rank IC dependence audit: pooled IC (+0.3737) vs block-aware cluster test (mean +0.1212, p=0.2647, INSUFFICIENT_INDEPENDENT_BLOCKS).
4. Reconciled returns: C1 Unfiltered (+14.01%) vs C1+C5 Filtered (+14.43% Def A, +14.66% Def B).
5. C5 5-bin reliability table integrity, Bin [0.8, 1.0] Clopper-Pearson CI, and small-sample disclosures.
6. Deliverable existence and SHA-256 integrity across docs/ and root symlinks.
7. CTO Final Decision text: FINAL_METRICS_RECONCILED_WITH_LIMITATIONS.
8. Standing governance invariants preserved.
"""

import os
import json
import hashlib
import pandas as pd
import pytest
from pathlib import Path

ROOT_DIR = Path("/home/vishal-rajbans/STOCK_MODEL/Stock_Bot")
DOCS_DIR = ROOT_DIR / "docs"
EXPECTED_B5_SHA256 = "384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230"


def compute_sha256(filepath: Path) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(8192):
            h.update(chunk)
    return h.hexdigest()


def test_reconciled_confusion_matrices():
    """Verify that FINAL_DIRECTIONAL_METRIC_RECONCILIATION.md contains authoritative matrices."""
    doc_path = DOCS_DIR / "FINAL_DIRECTIONAL_METRIC_RECONCILIATION.md"
    assert doc_path.exists()
    content = doc_path.read_text()

    # Matrix 1 (Authoritative)
    assert "\\text{TP} = 17, \\text{FP} = 5, \\text{FN} = 13, \\text{TN} = 5" in content  # C1
    assert "\\text{TP} = 17, \\text{FP} = 4, \\text{FN} = 13, \\text{TN} = 6" in content  # C2
    assert "\\text{TP} = 28, \\text{FP} = 10, \\text{FN} = 2, \\text{TN} = 0" in content  # C3

    # Supersession documentation
    assert "Matrix 2" in content
    assert "superseded" in content.lower() or "supersession" in content.lower()


def test_final_brier_skill_score_csv():
    """Verify Brier Skill Score recomputation and resolution of C5 baseline denominators."""
    csv_path = DOCS_DIR / "FINAL_BRIER_SKILL_SCORE_RECONCILIATION.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    # Check C5 rows
    c5_rows = df[df["candidate_id"] == "Candidate_5_Downside_Risk_Logistic"]
    assert len(c5_rows) >= 3

    # Check C5 vs Downside Static Training Prior (0.2540 -> +5.24%)
    c5_tr = c5_rows[c5_rows["reference_baseline_name"] == "STATIC_DOWNSIDE_TRAINING_PRIOR_5930"].iloc[0]
    assert float(c5_tr["model_brier_score"]) == pytest.approx(0.2407, abs=1e-4)
    assert float(c5_tr["reference_brier_score"]) == pytest.approx(0.2540, abs=1e-4)
    assert float(c5_tr["calculated_bss"]) == pytest.approx(0.0524, abs=1e-4)

    # Check C5 vs Downside Expanding Baseline (0.2804 -> +14.17%)
    c5_seq = c5_rows[c5_rows["reference_baseline_name"] == "SEQUENTIAL_DOWNSIDE_EXPANDING_BASELINE"].iloc[0]
    assert float(c5_seq["model_brier_score"]) == pytest.approx(0.2407, abs=1e-4)
    assert float(c5_seq["reference_brier_score"]) == pytest.approx(0.2804, abs=1e-4)
    assert float(c5_seq["calculated_bss"]) == pytest.approx(0.1417, abs=1e-4)

    # Check C1 is DISALLOWED
    c1_row = df[df["candidate_id"] == "Candidate_1_Ridge_5d"].iloc[0]
    assert c1_row["calculated_bss"] == "NOT_APPLICABLE"
    assert "DISALLOWED" in str(c1_row["validity_status"])


def test_ridge_rank_ic_dependence_audit():
    """Verify Ridge Rank IC dependence audit and INSUFFICIENT_INDEPENDENT_BLOCKS determination."""
    doc_path = DOCS_DIR / "RIDGE_RANK_IC_DEPENDENCE_AUDIT.md"
    assert doc_path.exists()
    content = doc_path.read_text()

    assert "0.3737" in content
    assert "0.0175" in content
    assert "0.1212" in content  # Mean block IC
    assert "0.2647" in content  # Block-aware p-value
    assert "INSUFFICIENT_INDEPENDENT_BLOCKS" in content


def test_c1_and_filtered_return_reconciliation():
    """Verify C1 Unfiltered (+14.01%) vs C1+C5 Filtered (+14.43% Def A, +14.66% Def B)."""
    doc_path = DOCS_DIR / "C1_FILTERED_RETURN_RECONCILIATION.md"
    assert doc_path.exists()
    content = doc_path.read_text()

    assert "+14.01%" in content
    assert "+14.43%" in content
    assert "+14.66%" in content
    assert "-0.567400%" in content or "-0.57%" in content  # C1 Block 4 loss
    assert "0.000000%" in content or "100% Cash" in content or "100% cash" in content


def test_c5_reliability_table_csv():
    """Verify C5 5-bin reliability table, Bin [0.8, 1.0] Clopper-Pearson CI, and uncertainty disclosures."""
    csv_path = DOCS_DIR / "C5_RELIABILITY_TABLE.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    assert len(df) == 5

    # Check Bin 5 [0.8, 1.0]
    bin5 = df[df["bin_interval"] == "[0.8, 1.0]"].iloc[0]
    assert int(bin5["observation_count_N"]) == 7
    assert int(bin5["adverse_event_count_k"]) == 6
    assert float(bin5["observed_event_frequency"]) == pytest.approx(6 / 7, abs=1e-4)
    assert float(bin5["confidence_interval_95_low"]) == pytest.approx(0.4213, abs=1e-4)
    assert float(bin5["confidence_interval_95_high"]) == pytest.approx(0.9964, abs=1e-4)

    # Check empty bin disclosure
    bin1 = df[df["bin_interval"] == "[0.0, 0.2]"].iloc[0]
    assert int(bin1["observation_count_N"]) == 0
    assert "EMPTY_BIN" in str(bin1["uncertainty_disclosure"])


def test_deliverables_and_symlinks():
    """Verify all 6 required deliverables and dashboard exist in docs/ and are symlinked to root."""
    deliverables = [
        "FINAL_DIRECTIONAL_METRIC_RECONCILIATION.md",
        "FINAL_BRIER_SKILL_SCORE_RECONCILIATION.csv",
        "RIDGE_RANK_IC_DEPENDENCE_AUDIT.md",
        "C1_FILTERED_RETURN_RECONCILIATION.md",
        "C5_RELIABILITY_TABLE.csv",
        "FINAL_PROBABILITY_AUDIT_DECISION.md",
        "PREDICTIVE_VALIDATION_DASHBOARD.md"
    ]
    for d in deliverables:
        doc_file = DOCS_DIR / d
        root_link = ROOT_DIR / d
        assert doc_file.exists(), f"Missing docs/{d}"
        assert root_link.exists(), f"Missing root symlink for {d}"
        assert root_link.is_symlink(), f"Root {d} is not a symlink"


def test_cto_final_decision_text():
    """Verify CTO decision is exactly FINAL_METRICS_RECONCILED_WITH_LIMITATIONS."""
    decision_path = DOCS_DIR / "FINAL_PROBABILITY_AUDIT_DECISION.md"
    assert decision_path.exists()
    content = decision_path.read_text()
    assert "FINAL_METRICS_RECONCILED_WITH_LIMITATIONS" in content


def test_block5_invariants_and_governance():
    """Ensure Block 5 hash is intact, live broker is false, and promotion is blocked."""
    b5_ledger = DOCS_DIR / "BLOCK_05_PREDICTION_LEDGER.csv"
    assert b5_ledger.exists()
    assert compute_sha256(b5_ledger) == EXPECTED_B5_SHA256

    sched_path = ROOT_DIR / "paper/sessions/scheduler_state.json"
    if sched_path.exists():
        with open(sched_path) as f:
            sched = json.load(f)
        assert sched.get("active_block_id") in [5, "BLOCK_05"]
        assert sched.get("active_block_details", {}).get("total_settled_blocks", 4) == 4
        assert sched.get("model_promotion_eligible", False) is False

    live_broker_env = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert live_broker_env in ["false", "0", "no"]

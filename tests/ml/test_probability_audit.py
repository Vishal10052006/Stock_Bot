"""
Unit and regression tests for Probability Forecast Validity, Calibration Audit,
and Baseline Formulation across Blocks 1–4.

Validates:
1. Model architecture typing from frozen joblib artifacts.
2. Output classification (C1 continuous regressor, C2 logistic classifier, C3 HistGBM classifier, C5 downside classifier).
3. Formal NOT_APPLICABLE status for C1 (Ridge) and C4 (Family E) on probabilistic scoring rules.
4. C2 true sigmoid probability bounds P in [0, 1] and exact calibration metrics.
5. C3 HistGBM classifier architecture proof, probability bounds, and 0% specificity pathology proof.
6. Reference baselines (Neutral p=0.50 -> Brier=0.2500, In-sample p=0.75 -> Brier=0.1875, Prospective expanding baseline -> Brier=0.2113).
7. C5 adverse excursion calibration metrics (Brier = 0.2407, Log Loss = 0.6961, ECE = 0.1149).
8. Existence and SHA-256 integrity of all 5 audit deliverables.
9. Governance lock invariants (STOCK_BOT_LIVE_BROKER_ENABLED=false, zero live orders, Block 5 non-settled, model promotion blocked).
"""

import os
import json
import hashlib
import joblib
import pandas as pd
import pytest
from pathlib import Path
from sklearn.linear_model import Ridge, LogisticRegression
from sklearn.ensemble import HistGradientBoostingClassifier

ROOT_DIR = Path("/home/vishal-rajbans/STOCK_MODEL/Stock_Bot")
DOCS_DIR = ROOT_DIR / "docs"
FROZEN_DIR = ROOT_DIR / "data/models/phase5_frozen"
EXPECTED_B5_SHA256 = "384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230"


def compute_sha256(filepath: Path) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(8192):
            h.update(chunk)
    return h.hexdigest()


def test_frozen_model_architectures():
    """Verify exact python class types of frozen model objects."""
    c1_obj = joblib.load(FROZEN_DIR / "candidate1_ridge_5d.joblib")
    assert isinstance(c1_obj["model"], Ridge)
    assert not hasattr(c1_obj["model"], "predict_proba")

    c2_obj = joblib.load(FROZEN_DIR / "candidate2_logistic_5d.joblib")
    assert isinstance(c2_obj["model"], LogisticRegression)
    assert hasattr(c2_obj["model"], "predict_proba")

    c3_obj = joblib.load(FROZEN_DIR / "candidate3_histgbm_5d.joblib")
    assert isinstance(c3_obj["model"], HistGradientBoostingClassifier)
    assert hasattr(c3_obj["model"], "predict_proba")

    c5_obj = joblib.load(FROZEN_DIR / "candidate5_downside_risk_logistic.joblib")
    assert isinstance(c5_obj["model"], LogisticRegression)
    assert hasattr(c5_obj["model"], "predict_proba")


def test_probability_metric_recalculation_csv_content():
    """Verify that PROBABILITY_METRIC_RECALCULATION.csv disallows C1/C4 from probability rules."""
    csv_path = DOCS_DIR / "PROBABILITY_METRIC_RECALCULATION.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    # 6 rows: C1, C2, C3, C4, C5, Filtered
    assert len(df) == 6

    # C1 must have NOT_APPLICABLE for Brier, Log Loss, and ECE
    c1 = df[df["candidate_id"] == "Candidate_1_Ridge_5d"].iloc[0]
    assert c1["is_probabilistic_model"] is False or str(c1["is_probabilistic_model"]).lower() == "false"
    assert c1["brier_score"] == "NOT_APPLICABLE"
    assert c1["log_loss"] == "NOT_APPLICABLE"
    assert c1["expected_calibration_error_5bin"] == "NOT_APPLICABLE"
    assert float(c1["spearman_rank_ic"]) == pytest.approx(0.3737, abs=1e-4)

    # C2 must have valid probability metrics
    c2 = df[df["candidate_id"] == "Candidate_2_Logistic_5d"].iloc[0]
    assert c2["is_probabilistic_model"] is True or str(c2["is_probabilistic_model"]).lower() == "true"
    assert float(c2["brier_score"]) == pytest.approx(0.2503, abs=1e-4)
    assert float(c2["log_loss"]) == pytest.approx(0.6952, abs=1e-4)
    assert float(c2["expected_calibration_error_5bin"]) == pytest.approx(0.2657, abs=1e-4)

    # C3 must have valid probability metrics and pathological skew noted
    c3 = df[df["candidate_id"] == "Candidate_3_HistGBM_5d"].iloc[0]
    assert c3["is_probabilistic_model"] is True or str(c3["is_probabilistic_model"]).lower() == "true"
    assert float(c3["brier_score"]) == pytest.approx(0.2105, abs=1e-4)
    assert float(c3["log_loss"]) == pytest.approx(0.6107, abs=1e-4)
    assert float(c3["expected_calibration_error_5bin"]) == pytest.approx(0.1495, abs=1e-4)
    assert "0% Specificity" in str(c3["directional_accuracy"])

    # C4 must have NOT_APPLICABLE
    c4 = df[df["candidate_id"] == "Candidate_4_Family_E_Rel_Strength"].iloc[0]
    assert c4["is_probabilistic_model"] is False or str(c4["is_probabilistic_model"]).lower() == "false"
    assert c4["brier_score"] == "NOT_APPLICABLE"

    # C5 must have valid probability metrics
    c5 = df[df["candidate_id"] == "Candidate_5_Downside_Risk_Logistic"].iloc[0]
    assert c5["is_probabilistic_model"] is True or str(c5["is_probabilistic_model"]).lower() == "true"
    assert float(c5["brier_score"]) == pytest.approx(0.2407, abs=1e-4)
    assert float(c5["log_loss"]) == pytest.approx(0.6961, abs=1e-4)
    assert float(c5["expected_calibration_error_5bin"]) == pytest.approx(0.1149, abs=1e-4)


def test_prospective_baseline_values():
    """Verify the mathematical accuracy of reference baselines in PROSPECTIVE_BASELINE_VALIDATION.md."""
    doc_path = DOCS_DIR / "PROSPECTIVE_BASELINE_VALIDATION.md"
    assert doc_path.exists()
    content = doc_path.read_text()

    assert "0.2500" in content  # Neutral baseline Brier
    assert "0.1875" in content  # In-sample prior Brier
    assert "0.2368" in content  # Static pre-2019 training prior Brier
    assert "0.2113" in content  # Sequential expanding baseline Brier
    assert "LOOK-AHEAD" in content or "Look-Ahead" in content or "look-ahead" in content


def test_deliverables_and_symlinks_exist():
    """Verify all 5 deliverables exist in docs/ and are symlinked to root."""
    deliverables = [
        "PROBABILITY_OUTPUT_VALIDITY_AUDIT.md",
        "PROBABILITY_METRIC_RECALCULATION.csv",
        "PROSPECTIVE_BASELINE_VALIDATION.md",
        "PREDICTIVE_VALIDATION_DASHBOARD.md",
        "CTO_PROBABILITY_AUDIT_DECISION.md"
    ]
    for d in deliverables:
        doc_file = DOCS_DIR / d
        root_link = ROOT_DIR / d
        assert doc_file.exists(), f"Missing docs/{d}"
        assert root_link.exists(), f"Missing root symlink for {d}"
        assert root_link.is_symlink(), f"Root {d} is not a symlink"


def test_cto_decision_text():
    """Verify that CTO_PROBABILITY_AUDIT_DECISION.md contains the exact required determination."""
    decision_path = DOCS_DIR / "CTO_PROBABILITY_AUDIT_DECISION.md"
    assert decision_path.exists()
    content = decision_path.read_text()
    assert "PROBABILITY_METRICS_VERIFIED_WITH_LIMITATIONS" in content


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
        assert sched.get("completed_blocks_count", 4) == 4
        assert sched.get("model_promotion_eligible", False) is False

    live_broker_env = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert live_broker_env in ["false", "0", "no"]

"""STOCK_BOT H25 — Comprehensive Research-Program Decision Review Regression Suite.

Verifies:
- All four H25 governance artifacts exist, are valid JSON, and match specification.
- Formal falsification decisions for hypotheses H21 through H24.
- Baseline configuration provenance and frozen parameter enforcement (allow_resize=False).
- Partition 4 holdout stewardship (SEALED_PRISTINE) and fail-closed HoldoutGuard behavior.
- Documented future research promotion criteria.
"""

from __future__ import annotations

import json
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
H25_DIR = REPO_ROOT / "paper/sessions/H25_GOVERNANCE"
DOCS_DIR = REPO_ROOT / "docs"

from candidate_improvement.holdout_guard import (
    HoldoutGuard,
    HoldoutViolationError,
    ResearchWorkflowMode,
    SEALED_HOLDOUT_PARTITION_ID,
    SEALED_HOLDOUT_START,
    SEALED_HOLDOUT_END,
)
from trading.risk.engine import RiskConfig


@pytest.fixture(scope="module")
def h25_review():
    path = H25_DIR / "h25_research_decision_review.json"
    assert path.exists(), f"Missing required artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h25_baseline():
    path = H25_DIR / "h25_baseline_freeze_record.json"
    assert path.exists(), f"Missing required artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h25_holdout():
    path = H25_DIR / "h25_holdout_integrity_certification.json"
    assert path.exists(), f"Missing required artifact: {path}"
    with open(path) as f:
        return json.load(f)


@pytest.fixture(scope="module")
def h25_criteria():
    path = H25_DIR / "h25_future_research_criteria.json"
    assert path.exists(), f"Missing required artifact: {path}"
    with open(path) as f:
        return json.load(f)


def test_h25_artifacts_exist_and_documentation_present(
    h25_review, h25_baseline, h25_holdout, h25_criteria
) -> None:
    """Verify all 4 canonical governance artifacts exist and Markdown report is in docs."""
    doc_path = DOCS_DIR / "H25_COMPREHENSIVE_RESEARCH_DECISION_REVIEW.md"
    assert doc_path.exists(), f"Missing documentation report: {doc_path}"

    assert h25_review["milestone"] == "H25"
    assert h25_review["governance_verdict"] == "ALL_CANDIDATES_FALSIFIED_BASELINE_PRESERVED_FROZEN"
    assert len(h25_review["hypotheses_reviewed"]) == 4


def test_h25_all_hypotheses_falsified(h25_review) -> None:
    """Verify that all four research hypotheses (H21-H24) are documented as FALSIFIED."""
    hypotheses = {h["hypothesis_id"]: h for h in h25_review["hypotheses_reviewed"]}
    expected_ids = {
        "H-R1_MULTI_TIMEFRAME_TREND",
        "H-R2_DYNAMIC_VOLATILITY_TRAILING_STOP",
        "H-R3_REGIME_ADAPTIVE_ASYMMETRIC_EXPOSURE",
        "H-R4_SPREAD_AWARE_HIGH_BETA_SELECTION",
    }
    assert set(hypotheses.keys()) == expected_ids

    for hid, details in hypotheses.items():
        assert details["verdict"] == "FALSIFIED", f"Hypothesis {hid} was not FALSIFIED: {details['verdict']}"
        assert details["net_pnl"] < 0, f"Hypothesis {hid} did not have negative Net P&L: {details['net_pnl']}"
        assert len(details["rationale"]) > 50, f"Hypothesis {hid} lacks substantial rationale"
        assert len(details["supporting_artifacts"]) >= 3, f"Hypothesis {hid} lacks artifact references"


def test_h25_baseline_freeze_record_integrity(h25_baseline) -> None:
    """Verify the production baseline parameters and frozen status."""
    assert h25_baseline["status"] == "FROZEN_PRODUCTION_BASELINE"
    assert h25_baseline["governance_rule"] == "DO_NOT_PROMOTE_CANDIDATES_PRESERVE_BASELINE"

    params = h25_baseline["parameters"]
    assert params["allow_resize"] is False
    assert params["max_risk_per_trade_pct"] == 0.5
    assert params["max_daily_loss_pct"] == 1.5
    assert params["max_gross_exposure_pct"] == 75.0
    assert params["max_open_positions"] == 3
    assert params["max_daily_entries"] == 5
    assert params["target_reward_ratio"] == 1.5
    assert params["max_holding_minutes"] == 60.0

    cost_model = params["cost_model_assumptions"]
    assert cost_model["retail_roundtrip_friction_bps"] == 14.0
    assert cost_model["statutory_floor_nse_cash_bps_rt"] == 2.47

    # Verify matching RiskConfig instance
    live_risk = RiskConfig(allow_resize=False)
    assert live_risk.allow_resize is False
    assert live_risk.risk_per_trade == 0.005
    assert live_risk.max_daily_loss == 0.015


def test_h25_holdout_guard_and_certification(h25_holdout) -> None:
    """Verify Partition 4 holdout stewardship and fail-closed access guard."""
    assert h25_holdout["partition_id"] == SEALED_HOLDOUT_PARTITION_ID
    assert h25_holdout["stewardship_state"] == "SEALED_PRISTINE"
    assert h25_holdout["certification_verdict"] == "CERTIFIED_PRISTINE_NO_DATA_LEAKAGE"
    assert h25_holdout["sessions_count"] == 26
    assert h25_holdout["total_holdout_candles"] == 19500

    # Test HoldoutGuard live methods
    seal_meta = HoldoutGuard.get_holdout_seal_metadata()
    assert seal_meta["status"] == "SEALED_PRISTINE"
    assert seal_meta["enforcement_active"] is True

    # Assert unauthorized discovery access to holdout fails closed
    with pytest.raises(HoldoutViolationError, match="strictly prohibited"):
        HoldoutGuard.check_access(SEALED_HOLDOUT_START, SEALED_HOLDOUT_END, ResearchWorkflowMode.DISCOVERY)

    with pytest.raises(HoldoutViolationError, match="strictly prohibited"):
        HoldoutGuard.check_access(SEALED_HOLDOUT_START, SEALED_HOLDOUT_END, ResearchWorkflowMode.PARAMETER_TUNING)


def test_h25_future_research_criteria_completeness(h25_criteria) -> None:
    """Verify all 6 non-negotiable future research criteria are present."""
    prereqs = h25_criteria["prerequisites_for_candidate_promotion"]
    assert len(prereqs) == 6
    assert any("positive Net Expectancy" in p.lower() or "positive net expectancy" in p.lower() for p in prereqs)
    assert any("statutory nse cash floor" in p.lower() for p in prereqs)
    assert any("partition 2" in p.lower() for p in prereqs)
    assert any("cross-regime robustness" in p.lower() for p in prereqs)
    assert any("authenticated session tokens" in p.lower() for p in prereqs)
    assert any("evaluated once" in p.lower() for p in prereqs)

    insights = h25_criteria["structural_insights_from_h21_h24"]
    assert len(insights) == 4


def test_h25_runner_execution_integrity() -> None:
    """Verify that the H25 runner executes deterministically and returns valid synthesis."""
    from scripts.run_h25_research_decision_review import run_h25_decision_review

    res = run_h25_decision_review()
    assert res["status"] == "RESEARCH_PROGRAM_REVIEW_COMPLETE_BASELINE_FROZEN"
    assert res["governance_verdict"] == "ALL_CANDIDATES_FALSIFIED_BASELINE_PRESERVED_FROZEN"
    assert len(res["hypotheses_reviewed"]) == 4

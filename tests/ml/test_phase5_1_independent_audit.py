"""
Unit and regression tests for Phase 5.1: Independent Signal Attribution & Economic Reproducibility Audit.
Verifies bit-for-bit replication, multiple-testing counts, clustered inference properties,
sector concentration invariants, downside risk calibration, and governance requirements.
"""

import json
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
AUDIT_RESULTS_PATH = REPO_ROOT / "docs" / "PHASE5_1_AUDIT_RESULTS.json"
PILOT_PATH = REPO_ROOT / "data" / "research" / "derived" / "adjusted" / "derived_adjusted_daily_pilot_v2.parquet"

@pytest.fixture(scope="module")
def audit_results():
    assert AUDIT_RESULTS_PATH.exists(), f"Missing audit results: {AUDIT_RESULTS_PATH}"
    with open(AUDIT_RESULTS_PATH, "r") as f:
        return json.load(f)

def test_phase5_1_governance_and_primary_verdict(audit_results):
    """Test governance metadata and authoritative primary verdict."""
    meta = audit_results["metadata"]
    assert meta["authority"] == "OBSERVATION_ONLY"
    assert meta["broker_enabled"] is False
    assert meta["phase"] == "5.1"
    
    # Primary verdict must be exactly the certified choice
    assert audit_results["primary_verdict"] == "STATISTICAL SIGNAL EXISTS BUT ECONOMIC VALUE IS UNCONFIRMED"
    assert len(audit_results["verdict_justification"]) > 50

def test_phase5_1_pilot_dataset_untouched():
    """Verify that the frozen 5-stock pilot dataset was never modified or overwritten."""
    assert PILOT_PATH.exists()
    assert PILOT_PATH.stat().st_size == 433735

def test_phase5_1_replication_invariants(audit_results):
    """Test that all Phase 5 metrics were replicated bit-for-bit with 0 discrepancies."""
    rep = audit_results["replication_and_discrepancies"]
    assert rep["status"] == "BIT_FOR_BIT_REPRODUCED"
    assert rep["discrepancies_count"] == 0
    assert len(rep["discrepancies"]) == 0

def test_phase5_1_multiple_testing_counts(audit_results):
    """Test hypothesis space reconstruction and multiple testing survival numbers."""
    mt = audit_results["expanded_multiple_testing"]
    assert mt["total_hypotheses"] == 96
    assert mt["fdr_q_level"] == 0.05
    assert mt["survived_bh_count"] == 53
    assert mt["survived_bonferroni_count"] == 16
    
    top = mt["top_hypotheses"]
    assert len(top) > 0
    # Top hypothesis should be sma20_sma50_ratio at h=5d with negative IC
    top_hypo = top[0]
    assert top_hypo["feature"] == "sma20_sma50_ratio"
    assert top_hypo["horizon"] == "h=5d"
    assert top_hypo["ic"] < -0.05
    assert top_hypo["bh_survives"] is True
    assert top_hypo["bonf_survives"] is True

def test_phase5_1_clustered_inference_properties(audit_results):
    """Test that standard errors widen under cluster-robust estimators."""
    dep = audit_results["dependence_and_clustered_inference"]
    assert dep["feature"] == "price_to_sma50"
    
    se_naive = dep["naive_ols"]["se"]
    se_date = dep["date_clustered"]["se"]
    se_twoway = dep["two_way_clustered"]["se"]
    
    # Date clustering must increase standard error relative to naive OLS
    assert se_date > se_naive * 1.5
    # Two-way clustering must further widen standard error
    assert se_twoway >= se_date
    
    # p-value weakens substantially
    assert dep["naive_ols"]["p_val"] < 0.001
    assert dep["two_way_clustered"]["p_val"] > 0.05

def test_phase5_1_ridge_reconstruction_properties(audit_results):
    """Test Ridge 5-day economic reconstruction, trade count, and banking concentration."""
    econ = audit_results["ridge_economic_reconstruction"]
    assert econ["total_trades"] == 924
    assert abs(econ["gross_expectancy_bps"] - 86.10) < 0.01
    assert abs(econ["net_expectancy_35bps"] - 51.10) < 0.01
    assert abs(econ["net_profit_factor"] - 1.35) < 0.01
    
    # Banking concentration must be approximately 80%
    assert 75.0 <= econ["banking_concentration_pct"] <= 85.0
    
    # Capital concurrency constraints
    assert econ["max_concurrent_positions"] >= 10
    assert econ["mean_concurrent_positions"] > 1.0

def test_phase5_1_family_e_2026_attribution(audit_results):
    """Test Family E relative strength 2026 collapse attribution."""
    fe = audit_results["family_e_relative_strength_attribution"]
    assert fe["trades"] == 76
    assert fe["net_expectancy_35bps"] < -50.0  # -61.43 bps
    assert fe["net_profit_factor"] < 0.70      # 0.60
    assert "AXISBANK" in fe["stock_breakdown"]
    assert "SBIN" in fe["stock_breakdown"]
    # AXISBANK was the primary driver of losses
    assert fe["stock_breakdown"]["AXISBANK"]["net_expectancy_35bps"] < -100.0

def test_phase5_1_downside_model_calibration(audit_results):
    """Test Downside risk model calibration and risk-return opportunity cost trade-off."""
    down = audit_results["downside_risk_model_audit"]
    assert 0.55 <= down["roc_auc"] <= 0.60
    assert 0.50 <= down["unconditional_downside_rate"] <= 0.65
    
    q_break = down["risk_quintile_breakdown"]
    assert "Q1_Low" in q_break
    assert "Q5_High" in q_break
    
    # Monotonic risk: Q5 actual downside rate must be higher than Q1
    assert q_break["Q5_High"]["actual_downside_rate"] > q_break["Q1_Low"]["actual_downside_rate"]
    # Tail MAE: Q5 worst 5% MAE must be more negative than Q1
    assert q_break["Q5_High"]["worst_5pct_mae"] < q_break["Q1_Low"]["worst_5pct_mae"]
    # Opportunity cost paradox: Q5 forward return is higher than Q1
    assert q_break["Q5_High"]["mean_fwd_ret_bps"] > q_break["Q1_Low"]["mean_fwd_ret_bps"]

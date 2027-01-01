"""
Tests for Phase 5: Market Signal Discovery & Predictive Edge Research.
Verifies signal profiling, multi-horizon evaluation, walk-forward performance,
excursion modeling, reconciliation register, and final decision gate.
"""

import json
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_PATH = REPO_ROOT / "docs" / "PHASE5_EXPERIMENT_RESULTS.json"

@pytest.fixture(scope="module")
def results():
    assert RESULTS_PATH.exists(), f"Missing Phase 5 results artifact: {RESULTS_PATH}"
    with open(RESULTS_PATH) as f:
        return json.load(f)

def test_governance_and_verdict(results):
    """Verify non-negotiable governance invariants and official decision."""
    meta = results["metadata"]
    assert meta["broker_enabled"] is False
    assert meta["authority"] == "OBSERVATION_ONLY"
    assert meta["return_series_type"] == "PRICE_RETURN"
    assert meta["dataset_cutoff"] == "2026-10-15"
    assert results["primary_verdict"] == "PREDICTIVE INFORMATION EXISTS BUT IS NOT ECONOMICALLY VIABLE"

def test_phase4_5_reconciliation_register(results):
    """Verify that discrepancy register resolves Phase 4.3 vs 4.5 differences."""
    recon = results["phase4_5_reconciliation"]
    assert len(recon) >= 3
    ids = [r["id"] for r in recon]
    assert "DISC-001" in ids
    assert "DISC-002" in ids
    assert "DISC-003" in ids
    for r in recon:
        assert r["status"] == "RECONCILED"

def test_signal_family_evaluations(results):
    """Verify that all 5 signal families were independently evaluated."""
    fams = results["signal_family_evaluations"]
    assert len(fams) == 5
    assert "Family_A_Trend_Momentum" in fams
    assert "Family_B_Mean_Reversion" in fams
    assert "Family_C_Volume_Participation" in fams
    assert "Family_D_Volatility_Regime" in fams
    assert "Family_E_Cross_Sectional" in fams

    # Mean reversion shows negative average OOS net expectancy
    assert fams["Family_B_Mean_Reversion"]["average_oos_net_bps"] < 0.0

def test_multi_horizon_economic_collapse_at_short_horizons(results):
    """Verify that short horizons (1d, 2d, 3d) are economically destroyed by 35 bps friction."""
    horizons = results["multi_horizon_models"]
    assert "horizon_1d" in horizons
    assert "horizon_2d" in horizons
    assert "horizon_3d" in horizons
    assert "horizon_5d" in horizons

    # At 1d and 2d, net expectancy is negative across linear and non-linear classifiers
    h1 = horizons["horizon_1d"]
    assert h1["logistic_regression"]["net_expectancy_35bps"] < -20.0
    assert h1["hist_gradient_boosting"]["net_expectancy_35bps"] < -25.0

    h2 = horizons["horizon_2d"]
    assert h2["logistic_regression"]["net_expectancy_35bps"] < -15.0
    assert h2["hist_gradient_boosting"]["net_expectancy_35bps"] < -20.0

def test_excursion_and_downside_risk_modeling(results):
    """Verify maximum adverse excursion (MAE) and downside risk classification."""
    exc = results["excursion_and_downside_risk"]
    mae_reg = exc["mae_regression"]
    assert mae_reg["model"] == "Ridge Regression"
    assert mae_reg["rmse"] < 0.05
    assert mae_reg["mean_actual_mae"] < 0.0

    down = exc["downside_risk_classification"]
    assert down["model"] == "Logistic Regression"
    assert down["auc"] > 0.50
    assert down["brier_score"] < 0.30

def test_development_reserve_2026_performance(results):
    """Verify performance on the 2026 development holdout."""
    dev = results["development_reserve_2026"]
    assert dev["period"] == "2026-01-01 to 2026-10-15"
    assert dev["selected_trades"] > 0
    # In 2026 development holdout, the multi-feature model was unprofitable after friction
    assert dev["net_expectancy_35bps"] < 0.0
    assert dev["profitable"] is False

def test_multiple_testing_and_fdr_control(results):
    """Verify Benjamini-Hochberg FDR control across tested features."""
    bm = results["benchmarks_and_multiple_testing"]
    fdr = bm["benjamini_hochberg_fdr_features"]
    assert fdr["fdr_q_level"] == 0.05
    assert fdr["total_hypotheses_tested"] >= 19
    # Multiple features survive FDR control, confirming predictive information exists
    assert len(fdr["statistically_significant_features"]) >= 5
    assert "price_to_sma50" in fdr["statistically_significant_features"]
    assert "stock_rel_strength_20d" in fdr["statistically_significant_features"]

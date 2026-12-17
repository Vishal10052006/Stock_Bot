"""
Tests for Phase 4.5: Expanded-Universe RSI Mean-Reversion Validation.
Verifies frozen RSI(14) < 35 strategy results on Phase 4.4.1 certified data:
data coverage, policy divergence (overlapping vs discrete), walk-forward failure,
benchmark underperformance, statistical insignificance, and cross-sectional collapse.
"""

import json
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_PATH = REPO_ROOT / "docs" / "PHASE4_5_VALIDATION_RESULTS.json"

@pytest.fixture(scope="module")
def results():
    assert RESULTS_PATH.exists(), f"Missing Phase 4.5 results artifact: {RESULTS_PATH}"
    with open(RESULTS_PATH) as f:
        return json.load(f)

def test_governance_and_final_verdict(results):
    """Verify non-negotiable governance invariants and official decision."""
    meta = results["metadata"]
    assert meta["broker_enabled"] is False
    assert meta["authority"] == "OBSERVATION_ONLY"
    assert meta["return_series_type"] == "PRICE_RETURN"
    assert meta["dataset_cutoff"] == "2026-10-15"
    assert results["primary_verdict"] == "EDGE DISAPPEARS ON EXPANDED UNIVERSE"

def test_data_coverage_and_quarantine_selection_bias(results):
    """Verify universe expansion numbers and quarantine selection bias."""
    cov_stocks = results["data_coverage"]["per_stock"]
    assert len(cov_stocks) == 10
    
    # 7 securities have eligible bars
    eligible_stocks = [s for s, v in cov_stocks.items() if v["eligible_bars"] > 0]
    assert len(eligible_stocks) == 7
    assert set(eligible_stocks) == {"AXISBANK", "SBIN", "HDFCBANK", "ICICIBANK", "INFY", "ITC", "TCS"}
    
    # 3 securities are 100% quarantined
    quarantined_stocks = [s for s, v in cov_stocks.items() if v["eligible_bars"] == 0]
    assert set(quarantined_stocks) == {"BHARTIARTL", "LT", "RELIANCE"}
    
    # Verify annual quarantine jump post-2019
    cov_years = results["data_coverage"]["per_year"]
    for yr in ["2016", "2017", "2018", "2019"]:
        assert abs(cov_years[yr]["quarantine_pct"] - 30.0) < 0.5
    for yr in ["2020", "2021", "2022", "2023", "2024", "2025", "2026"]:
        assert abs(cov_years[yr]["quarantine_pct"] - 80.0) < 0.5

def test_policy_a_overlapping_edge_collapse(results):
    """Verify that expanding universe to 7 stocks destroys overlapping net edge."""
    ov = results["policy_a_overlapping"]
    assert ov["trades"] == 1503
    assert abs(ov["gross_expectancy_bps"] - 24.07) < 0.1
    # Net edge at 35 bps is negative
    assert ov["net_35bps"]["expectancy_bps"] < 0.0
    assert abs(ov["net_35bps"]["expectancy_bps"] - (-10.93)) < 0.1
    # Net profit factor is below unity (< 1.0)
    assert ov["net_35bps"]["profit_factor"] < 1.0
    assert abs(ov["net_35bps"]["profit_factor"] - 0.93) < 0.02
    assert ov["net_35bps"]["win_rate"] < 0.50

def test_policy_b_discrete_lockout_insignificance(results):
    """Verify discrete lockout trade count and lack of edge."""
    disc = results["policy_b_discrete_lockout"]
    assert disc["trades"] == 454
    assert abs(disc["gross_expectancy_bps"] - 36.84) < 0.1
    # Net expectancy at 35 bps is near zero (+1.84 bps)
    assert abs(disc["net_35bps"]["expectancy_bps"] - 1.84) < 0.1
    assert abs(disc["net_35bps"]["profit_factor"] - 1.01) < 0.02
    # At 50 bps adverse friction, discrete net expectancy becomes negative
    assert disc["net_50bps"]["expectancy_bps"] < 0.0

def test_walk_forward_expanding_window_performance(results):
    """Verify that walk-forward OOS performance breaks down."""
    wf = results["walk_forward_expanding_window"]
    folds = wf["folds"]
    assert len(folds) == 6
    profitable_folds = [f for f in folds if f["profitable"]]
    unprofitable_folds = [f for f in folds if not f["profitable"]]
    # Exactly half the folds are unprofitable
    assert len(unprofitable_folds) == 3
    assert len(profitable_folds) == 3
    # COVID Fold (Fold 4: 2020-2021) suffered massive loss
    fold_4 = folds[3]
    assert fold_4["net_expectancy_35bps"] < -200.0
    assert fold_4["net_profit_factor_35bps"] < 0.60
    # Reserve period (2026) is also unprofitable
    res_2026 = wf["reserve_period_2026"]
    assert res_2026["trades"] == 90
    assert res_2026["net_expectancy_35bps"] < -80.0
    assert res_2026["profitable"] is False

def test_benchmark_comparisons(results):
    """Verify strategy performs worse than random entry and passive buy-and-hold."""
    bm = results["benchmarks"]
    rand = bm["random_entry_1000_sims"]
    assert rand["simulations"] == 1000
    # Strategy ranks below the 15th percentile of random entries
    assert rand["rsi_empirical_percentile"] < 15.0
    # Empirical p-value vs random entry is > 0.80 (far worse than random)
    assert rand["empirical_p_value"] > 0.80
    # Passive buy and hold has positive net expectancy (+0.98 bps)
    assert bm["passive_buy_and_hold"]["net_expectancy_35bps"] > 0.0

def test_statistical_inference_and_hac(results):
    """Verify that Newey-West HAC and Bootstrap confirm no statistical edge."""
    st = results["statistical_inference"]
    assert st["sample_size"] == 1503
    # Both IID and HAC p-values are not significant (p > 0.30)
    assert st["iid"]["p_value"] > 0.30
    assert st["newey_west_hac_l5"]["p_value"] > 0.50
    # Bootstrap 95% CI spans deep into negative territory
    ci = st["moving_block_bootstrap"]["ci_95_bps"]
    assert ci[0] < -40.0
    assert ci[1] > 20.0
    assert st["moving_block_bootstrap"]["probability_mean_greater_than_zero"] < 0.40

def test_cross_sectional_stock_divergence(results):
    """Verify that new certified additions (AXISBANK, SBIN) are severely negative."""
    cs = results["cross_sectional_robustness"]
    excl = cs["exclusion_experiments"]
    
    # 5 Pilot stocks alone match the Phase 4.3 reference (+22.40 bps net)
    assert abs(excl["pilot_5_stocks_alone"]["net_expectancy_35bps"] - 22.40) < 0.1
    assert abs(excl["pilot_5_stocks_alone"]["net_profit_factor"] - 1.20) < 0.05
    
    # 2 New stocks alone (AXISBANK, SBIN) are deeply negative
    new_stocks = excl["new_2_stocks_alone_axis_sbin"]
    assert new_stocks["trades"] == 860
    assert new_stocks["net_expectancy_35bps"] < -30.0
    assert new_stocks["net_profit_factor"] < 0.85
    
    # SBIN is the worst performing stock
    sbin = cs["stock_breakdown"]["SBIN"]
    assert sbin["trades"] == 459
    assert sbin["net_expectancy_35bps"] < -45.0
    assert sbin["net_profit_factor_35bps"] < 0.80
    
    # INFY is the strongest stock
    infy = cs["stock_breakdown"]["INFY"]
    assert infy["net_expectancy_35bps"] > 90.0

def test_portfolio_risk_and_concurrency(results):
    """Verify tail risk and concurrent position peaks."""
    pr = results["portfolio_risk"]
    tail = pr["tail_risk"]
    assert tail["one_trade_var_95_pct"] < -6.0
    assert tail["one_trade_cvar_95_pct"] < -11.0
    assert tail["max_drawdown_compounded_pct"] < -90.0
    
    concur = pr["concurrency"]
    assert concur["max_concurrent_positions"] >= 25
    assert concur["average_concurrent_positions"] > 2.0

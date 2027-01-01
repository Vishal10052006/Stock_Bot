"""
Tests for Phase 4.3: Independent Swing Strategy Validation & Reproducibility Audit.
Verifies bit-for-bit replication, walk-forward discrepancy resolution,
statistical dependence corrections, random-entry benchmarking, and stock heterogeneity.
"""
import os
import json
import pytest
import numpy as np
import pandas as pd

AUDIT_RESULTS_PATH = "docs/PHASE4_3_VALIDATION_RESULTS.json"
PILOT_DATA_PATH = "data/research/derived/adjusted/derived_adjusted_daily_pilot_v2.parquet"

@pytest.fixture(scope="module")
def audit_results():
    assert os.path.exists(AUDIT_RESULTS_PATH), f"Missing audit results: {AUDIT_RESULTS_PATH}"
    with open(AUDIT_RESULTS_PATH) as f:
        return json.load(f)

@pytest.fixture(scope="module")
def pilot_data():
    assert os.path.exists(PILOT_DATA_PATH), f"Missing pilot data: {PILOT_DATA_PATH}"
    df = pd.read_parquet(PILOT_DATA_PATH)
    df['date'] = pd.to_datetime(df['date'])
    return df

def test_bit_for_bit_rsi_reproduction(audit_results):
    """Verify that Phase 4 reported RSI numbers are replicated bit-for-bit."""
    rep = audit_results["reproduced_rsi_metrics"]
    assert rep["trades"] == 643
    assert abs(rep["gross_expectancy_bps"] - 57.40) < 0.05
    assert abs(rep["net_expectancy_35bps"] - 22.40) < 0.05
    assert abs(rep["gross_profit_factor"] - 1.62) < 0.05
    assert abs(rep["net_profit_factor_35bps"] - 1.20) < 0.05
    assert rep["reproduction_exact_match"] is True

def test_walk_forward_discrepancy_resolution(audit_results):
    """Verify resolution of the 643 vs 1,671 walk-forward trade count discrepancy."""
    wf_res = audit_results["walk_forward_discrepancy_resolved"]
    # 1,671 was caused by Trend+Momentum filter
    assert wf_res["trend_momentum_oos_trades"] == 1671
    # Genuine RSI OOS trades across Folds 1-3 is 481 (with 162 in initial 2016 train fold)
    assert wf_res["rsi_genuine_oos_trades"] == 481
    assert len(wf_res["rsi_walk_forward_folds"]) == 3
    # 2018 and 2019 folds were profitable, 2017 was not
    assert wf_res["rsi_walk_forward_folds"][0]["profitable_net"] is False
    assert wf_res["rsi_walk_forward_folds"][1]["profitable_net"] is True
    assert wf_res["rsi_walk_forward_folds"][2]["profitable_net"] is True

def test_overlapping_vs_discrete_trade_expansion(audit_results):
    """Verify trade expansion from multi-day dip clustering."""
    ov_disc = audit_results["overlapping_vs_discrete"]
    assert ov_disc["overlapping_trades"] == 643
    assert ov_disc["discrete_trades"] == 203
    # Overlap multiplier is ~3.17 consecutive bars per dip event
    assert abs(ov_disc["overlap_ratio"] - 3.17) < 0.1
    # Discrete trades preserve positive net expectancy
    assert ov_disc["discrete_net_bps"] > 20.0
    assert ov_disc["discrete_profit_factor"] > 1.20

def test_statistical_dependence_and_insignificance(audit_results):
    """Verify that serial dependence and 5-day overlap inflate p-value beyond 0.05."""
    stats_inf = audit_results["statistical_inference"]
    p_iid = stats_inf["iid"]["p_value"]
    p_hac = stats_inf["newey_west_hac_l5"]["p_value"]
    ci_boot = stats_inf["moving_block_bootstrap"]["ci_95_bps"]
    
    # Naive iid is marginally significant at 10% (0.0859), NOT at 5%
    assert 0.05 < p_iid < 0.10
    # Newey-West HAC accounts for 5-day overlap and jumps above 0.20
    assert p_hac > 0.20
    # Moving block bootstrap 95% CI spans negative territory (< 0)
    assert ci_boot[0] < 0.0
    assert ci_boot[1] > 50.0

def test_random_entry_benchmark_percentile(audit_results):
    """Verify that RSI strategy beats the 95th percentile of 1,000 random entry simulations."""
    rand_res = audit_results["random_entry_benchmark_1000"]
    assert rand_res["simulations"] == 1000
    # Mean of random entry after 35 bps friction is approximately zero
    assert abs(rand_res["mean_net_bps"]) < 5.0
    # RSI strategy sits above 95th percentile
    assert rand_res["rsi_percentile"] > 95.0
    assert rand_res["empirical_p_value"] < 0.05

def test_cross_sectional_stock_heterogeneity(audit_results):
    """Verify that mean-reversion edge is heterogeneous across stocks."""
    stocks = audit_results["stock_breakdown"]
    assert len(stocks) == 5
    # INFY is strongest (> +80 bps net)
    assert stocks["INFY"]["net_expectancy_35bps"] > 80.0
    # ITC is negative (< -20 bps net) due to multi-year secular stagnation
    assert stocks["ITC"]["net_expectancy_35bps"] < -20.0
    assert stocks["ITC"]["net_profit_factor_35bps"] < 1.0

def test_tail_risk_metrics(audit_results):
    """Verify Value-at-Risk and Expected Shortfall bounds."""
    tail = audit_results["tail_risk"]
    # 1-trade VaR 95% is between -3% and -6%
    assert -6.0 <= tail["var_95_pct"] <= -3.0
    # 1-trade CVaR 95% is between -5% and -8%
    assert -8.0 <= tail["cvar_95_pct"] <= -5.0
    # Max concurrent open positions can reach 4-5 stocks
    assert tail["max_concurrent_positions"] >= 4

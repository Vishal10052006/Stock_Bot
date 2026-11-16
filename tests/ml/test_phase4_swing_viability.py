"""
Tests for Phase 4: Multi-Day Swing Signal Viability Research.
Verifies holding horizon properties, excursion scaling, overnight gap statistics,
economic friction models, and feature stability invariants.
"""
import os
import json
import pytest
import numpy as np
import pandas as pd

from trading.accounting.trade_accounting import (
    FeeSchedule,
    TradeAccountingRecord,
    compute_trade_accounting,
)

SUMMARY_PATH = "scratch/phase4_swing_research_summary.json"
PILOT_DATA_PATH = "data/research/derived/adjusted/derived_adjusted_daily_pilot_v2.parquet"

@pytest.fixture(scope="module")
def summary_data():
    assert os.path.exists(SUMMARY_PATH), f"Summary file missing: {SUMMARY_PATH}"
    with open(SUMMARY_PATH) as f:
        return json.load(f)

@pytest.fixture(scope="module")
def pilot_df():
    assert os.path.exists(PILOT_DATA_PATH), f"Pilot dataset missing: {PILOT_DATA_PATH}"
    df = pd.read_parquet(PILOT_DATA_PATH)
    df['date'] = pd.to_datetime(df['date'])
    return df

def test_historical_pilot_data_integrity(pilot_df):
    """Verify that the certified daily pilot dataset satisfies zero-anomaly invariants."""
    # 5 symbols, 984 sessions each
    symbols = set(pilot_df['symbol'].unique())
    expected_symbols = {'HDFCBANK', 'ICICIBANK', 'INFY', 'ITC', 'TCS'}
    assert symbols == expected_symbols, f"Unexpected symbols: {symbols}"
    
    # 4920 total rows
    assert len(pilot_df) == 4920
    
    # Session count per symbol
    counts = pilot_df.groupby('symbol')['date'].count()
    for sym, count in counts.items():
        assert count == 984, f"Symbol {sym} has {count} sessions, expected 984"
        
    # Prices must be strictly positive
    for col in ['adj_open', 'adj_high', 'adj_low', 'adj_close']:
        assert (pilot_df[col] > 0).all(), f"Non-positive price found in {col}"
        
    # High >= Low, High >= Open, High >= Close, Low <= Open, Low <= Close
    assert (pilot_df['adj_high'] >= pilot_df['adj_low']).all(), "High < Low anomaly detected"
    assert (pilot_df['adj_high'] >= pilot_df['adj_open']).all(), "High < Open anomaly detected"
    assert (pilot_df['adj_high'] >= pilot_df['adj_close']).all(), "High < Close anomaly detected"
    assert (pilot_df['adj_low'] <= pilot_df['adj_open']).all(), "Low > Open anomaly detected"
    assert (pilot_df['adj_low'] <= pilot_df['adj_close']).all(), "Low > Close anomaly detected"

def test_holding_horizon_excursions(summary_data):
    """Verify holding horizon scaling: MFE and MAE scale with horizon sqrt(T)."""
    horizons = summary_data["holding_horizon_excursions"]
    assert "1d" in horizons and "5d" in horizons
    
    mfe_1d = horizons["1d"]["mean_mfe_bps"]
    mfe_5d = horizons["5d"]["mean_mfe_bps"]
    mae_1d = horizons["1d"]["mean_mae_bps"]
    mae_5d = horizons["5d"]["mean_mae_bps"]
    
    # Excursions must increase monotonically with holding horizon
    assert mfe_5d > mfe_1d, "5d MFE should exceed 1d MFE"
    assert abs(mae_5d) > abs(mae_1d), "5d MAE magnitude should exceed 1d MAE"
    
    # 5d MFE must be substantial (> 200 bps) to absorb delivery friction
    assert mfe_5d > 200.0, f"5d MFE {mfe_5d} bps too small"
    
    # MFE/MAE ratio should be favorable (> 1.10) reflecting market drift
    for h in ["1d", "2d", "3d", "5d"]:
        assert horizons[h]["mfe_mae_ratio"] > 1.10, f"MFE/MAE ratio at {h} is below 1.10"

def test_overnight_gap_risk_and_penalty(summary_data):
    """Verify overnight gap statistics and gap-through execution penalties."""
    gap_stats = summary_data["overnight_gap_risk"]
    assert "mean_gap_bps" in gap_stats
    assert "p05_gap_bps" in gap_stats
    
    # 5th percentile gap must be negative and severe (> 50 bps)
    assert gap_stats["p05_gap_bps"] < -50.0, f"P05 gap {gap_stats['p05_gap_bps']} not sufficiently negative"
    
    # Frequency of gap downs > 100 bps should be measurable (~2-10%)
    assert 2.0 <= gap_stats["pct_gap_down_gt_100bps"] <= 10.0
    
    # Gap-through penalty on stop-loss execution must exceed 100 bps
    barriers = summary_data["barrier_analysis"]
    for name, b in barriers.items():
        assert b["avg_gap_penalty_bps"] > 100.0, f"Gap penalty in {name} is below 100 bps"

def test_swing_feature_stability_psi(summary_data):
    """Verify that daily swing features exhibit high distributional stability (PSI < 0.10)."""
    psi_results = summary_data["feature_stability_psi"]
    assert len(psi_results) >= 10
    
    for feat_name, res in psi_results.items():
        psi_val = res["psi"]
        # Daily features must be stable (PSI < 0.10) unlike intraday macro features
        assert psi_val < 0.10, f"Feature {feat_name} exhibited PSI {psi_val} >= 0.10"
        assert res["status"] == "STABLE"

def test_delivery_friction_schedule_impact(summary_data):
    """Verify that delivery friction of 35 bps significantly degrades trend strategies."""
    benchmarks = summary_data["benchmark_comparisons"]
    assert "Trend_Following_SMA50" in benchmarks
    
    tf = benchmarks["Trend_Following_SMA50"]
    gross_exp = tf["gross_expectancy_bps"]
    net_exp_35 = tf["net_by_friction"]["35bps"]["net_expectancy_bps"]
    
    # Gross is positive, but net after 35 bps friction is negative
    assert gross_exp > 0, "Trend following gross expectancy should be positive"
    assert net_exp_35 < 0, "Trend following net expectancy after 35 bps should be negative"
    assert tf["net_by_friction"]["35bps"]["profit_factor"] < 1.0

def test_mean_reversion_edge_potential(summary_data):
    """Verify that Mean Reversion (RSI < 35) achieves positive net expectancy after 35 bps friction."""
    benchmarks = summary_data["benchmark_comparisons"]
    assert "Mean_Reversion_RSI35" in benchmarks
    
    mr = benchmarks["Mean_Reversion_RSI35"]
    gross_exp = mr["gross_expectancy_bps"]
    net_exp_35 = mr["net_by_friction"]["35bps"]["net_expectancy_bps"]
    
    # Mean reversion produces substantial gross edge (> 50 bps) and positive net (> 15 bps)
    assert gross_exp > 50.0, f"Expected gross > 50 bps, got {gross_exp}"
    assert net_exp_35 > 15.0, f"Expected net > 15 bps, got {net_exp_35}"
    assert mr["net_by_friction"]["35bps"]["profit_factor"] > 1.10

def test_authoritative_delivery_accounting_calculation():
    """Verify authoritative trade accounting calculation for multi-day delivery swing trade."""
    delivery_fee = FeeSchedule(
        brokerage_bps=2.5,
        stt_bps=20.0, # 0.1% buy + 0.1% sell = 20 bps
        exchange_turnover_bps=0.35,
        sebi_charges_bps=0.1,
        stamp_duty_bps=1.5,
        gst_bps=0.55
    )
    # Total statutory fee = 2.5 + 20.0 + 0.35 + 0.1 + 1.5 + 0.55 = 25.0 bps
    assert abs(delivery_fee.total_statutory_and_brokerage_bps - 25.0) < 1e-6
    
    # Simulate a trade with 5 bps entry slippage and 5 bps exit slippage:
    # Benchmark entry: 1000.0, actual: 1000.5 (+5 bps)
    # Benchmark exit: 1020.0 (+200 bps gross), actual: 1019.49 (-5 bps slippage)
    record = compute_trade_accounting(
        symbol="TCS",
        direction="BUY",
        timestamp_entry="2018-01-02",
        timestamp_exit="2018-01-09",
        benchmark_entry_price=1000.0,
        actual_entry_price=1000.5,
        benchmark_exit_price=1020.0,
        actual_exit_price=1019.49,
        barrier_outcome="PROFIT_TARGET",
        fee_schedule=delivery_fee
    )
    # Gross return: (1020 - 1000) / 1000 = +2.0% (+200 bps)
    assert abs(record.gross_market_return_bps - 200.0) < 1e-3
    # Total friction: 25.0 bps fees + 5 bps entry slippage + 5.1 bps exit slippage = ~35.1 bps
    assert abs(record.total_friction_bps - 35.1) < 0.2
    # Net return: ~164.9 bps
    assert abs(record.net_realized_pnl_bps - 164.9) < 0.2

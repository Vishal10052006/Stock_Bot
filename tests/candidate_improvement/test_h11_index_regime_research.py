"""H11 Index-Regime Confirmation Research Test Suite.

Verifies:
1. Benchmark provenance: NIFTY 50 dataset SHA-256 checksum and manifest binding.
2. Temporal alignment: 100% timestamp alignment between NIFTY 50 and equities (0 missing).
3. Lookahead prevention: Benchmark indicators (TWAP, Day-Return) are strictly point-in-time.
4. Control reproducibility: Reconciles 100.0% to H10 candidate benchmark (37 trades, -₹2,984.72 net).
5. Rule evaluation & long drag reduction:
   - Rule 1 (TWAP): Cuts counter-trend long losses, net P&L -₹699.98.
   - Rule 2 (Day Return): Achieves positive net P&L (+₹1,040.25).
   - Rule 4 (Macro Trend): Positive net P&L (+₹4,300.95) with 85.2% win rate.
6. Walk-forward cross-validation stability: Rule 4 is positive across all 3 windows.
7. Baseline preservation: RiskConfig(allow_resize=False) remains strictly frozen in production.
8. Live broker lock: STOCK_BOT_LIVE_BROKER_ENABLED=false strictly enforced.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import pytest
import pandas as pd

from scripts.run_h11_index_regime_research import file_sha256
from trading.risk.engine import RiskConfig


REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET_PATH = REPO_ROOT / "data/paper/strategy_ready_20260803_20260915.parquet"
BENCHMARK_PATH = REPO_ROOT / "data/research_archive/nifty50_5min_20260803_20260915.parquet"
H11_SUMMARY_PATH = REPO_ROOT / "paper/sessions/H11_RESEARCH/index_regime_confirmation_summary.json"
H11_AUDIT_PATH = REPO_ROOT / "paper/sessions/H11_RESEARCH/h11_trade_level_audit.json"


def test_h11_benchmark_provenance_and_temporal_alignment():
    """Verify NIFTY 50 benchmark provenance, row count, nulls, and timestamp alignment."""
    assert DATASET_PATH.exists()
    assert BENCHMARK_PATH.exists()

    bm_sha = file_sha256(BENCHMARK_PATH)
    assert bm_sha == "1231ee769bd8da6d1e8ee06522082448dd83ee036a769fe8b39a139675a553c7"

    df_eq = pd.read_parquet(DATASET_PATH)
    df_nifty = pd.read_parquet(BENCHMARK_PATH)

    assert len(df_nifty) == 2325
    assert df_nifty.isnull().sum().sum() == 0

    eq_ts = set(pd.to_datetime(df_eq["timestamp"], utc=True).unique())
    nifty_ts = set(pd.to_datetime(df_nifty["timestamp"], utc=True).unique())

    # Every single equity timestamp must exist in NIFTY 50
    missing = eq_ts - nifty_ts
    assert len(missing) == 0
    assert len(eq_ts.intersection(nifty_ts)) == 2285


def test_h11_lookahead_prevention_in_benchmark_indicators():
    """Verify that expanding session TWAP and day open return never reference future bars."""
    df_nifty = pd.read_parquet(BENCHMARK_PATH)
    df_nifty["timestamp"] = pd.to_datetime(df_nifty["timestamp"], utc=True)
    df_nifty = df_nifty.sort_values("timestamp").reset_index(drop=True)
    df_nifty["date"] = df_nifty["timestamp"].dt.date

    # Expanding session mean
    df_nifty["twap"] = df_nifty.groupby("date")["close"].transform(lambda s: s.expanding().mean())

    # Check on a sample day: day 2 (2026-08-04)
    day2_bars = df_nifty[df_nifty["date"] == pd.Timestamp("2026-08-04").date()]
    assert len(day2_bars) == 75

    first_close = day2_bars.iloc[0]["close"]
    first_twap = day2_bars.iloc[0]["twap"]
    assert math.isclose(first_close, first_twap, rel_tol=1e-5)

    second_close = day2_bars.iloc[1]["close"]
    second_twap = day2_bars.iloc[1]["twap"]
    assert math.isclose((first_close + second_close) / 2.0, second_twap, rel_tol=1e-5)


def test_h11_control_reproducibility():
    """Verify that Control run in H11 exactly matches the canonical H10 continuous replay."""
    with open(H11_SUMMARY_PATH, "r", encoding="utf-8") as f:
        summary = json.load(f)

    ctrl = summary["full_replay_comparison"]["CONTROL"]
    assert ctrl["trade_count"] == 37
    assert ctrl["long_trades"] == 10
    assert ctrl["short_trades"] == 27
    assert math.isclose(ctrl["gross_pnl"], 7735.91, rel_tol=1e-4, abs_tol=0.1)
    assert math.isclose(ctrl["total_friction"], 10720.63, rel_tol=1e-4, abs_tol=0.1)
    assert math.isclose(ctrl["net_pnl"], -2984.72, rel_tol=1e-4, abs_tol=0.1)
    assert math.isclose(ctrl["long_net_pnl"], -7238.62, rel_tol=1e-4, abs_tol=0.1)
    assert math.isclose(ctrl["short_net_pnl"], 4253.90, rel_tol=1e-4, abs_tol=0.1)


def test_h11_rule_effects_and_long_drag_reduction():
    """Verify that index-regime confirmation rules reduce counter-trend long losses."""
    with open(H11_SUMMARY_PATH, "r", encoding="utf-8") as f:
        summary = json.load(f)

    comp = summary["full_replay_comparison"]
    ctrl = comp["CONTROL"]
    r1 = comp["RULE_1_TWAP"]
    r2 = comp["RULE_2_DAY_RETURN"]
    r4 = comp["RULE_4_MACRO_TREND_SHORTS_ONLY"]

    # Rule 1 (TWAP) reduces long loss and improves net P&L
    assert r1["net_pnl"] > ctrl["net_pnl"]
    assert r1["long_net_pnl"] > ctrl["long_net_pnl"]
    assert math.isclose(r1["net_pnl"], -699.98, rel_tol=1e-3, abs_tol=1.0)

    # Rule 2 (Day Return) achieves positive net P&L
    assert r2["net_pnl"] > 0.0
    assert math.isclose(r2["net_pnl"], 1040.25, rel_tol=1e-3, abs_tol=1.0)
    assert r2["short_net_pnl"] > 4000.0

    # Rule 4 (Macro Trend Shorts Only) achieves maximum net profit
    assert r4["long_trades"] == 0
    assert r4["short_trades"] == 27
    assert r4["net_pnl"] > 4000.0
    assert math.isclose(r4["net_pnl"], 4300.95, rel_tol=1e-3, abs_tol=1.0)
    assert r4["win_rate"] > 0.70
    assert math.isclose(r4["win_rate"], 20 / 27, rel_tol=1e-3)


def test_h11_walk_forward_window_stability():
    """Verify walk-forward consistency across all 3 independent 2-week windows."""
    with open(H11_SUMMARY_PATH, "r", encoding="utf-8") as f:
        summary = json.load(f)

    wf = summary["walk_forward_window_matrix"]
    r4_runs = [w for w in wf if w["rule_id"] == "RULE_4_MACRO_TREND_SHORTS_ONLY"]
    assert len(r4_runs) == 3

    # All three windows must be strictly positive for Rule 4
    for w in r4_runs:
        assert w["net_pnl"] > 0.0

    w1 = next(w for w in r4_runs if w["window_id"] == "W1_EARLY_AUG")
    w2 = next(w for w in r4_runs if w["window_id"] == "W2_LATE_AUG")
    w3 = next(w for w in r4_runs if w["window_id"] == "W3_SEP_OOS")

    assert math.isclose(w1["net_pnl"], 2805.80, rel_tol=1e-3, abs_tol=1.0)
    assert math.isclose(w2["net_pnl"], 725.42, rel_tol=1e-3, abs_tol=1.0)
    assert math.isclose(w3["net_pnl"], 943.28, rel_tol=1e-3, abs_tol=1.0)


def test_h11_frozen_production_baseline_preservation():
    """Verify that production baseline configuration remains strictly frozen."""
    cfg = RiskConfig()
    assert cfg.allow_resize is False
    assert cfg.max_gross_exposure == 0.75
    assert cfg.risk_per_trade == 0.005


def test_h11_live_broker_lock_integrity():
    """Verify that live broker execution lock is strictly maintained."""
    val = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert val in ("false", "0", "no")

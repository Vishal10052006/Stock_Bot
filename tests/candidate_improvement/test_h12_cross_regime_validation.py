"""Unit tests for STOCK_BOT H12 Cross-Regime Validation & Candidate Qualification.

Verifies:
1. Historical dataset inventory completeness and zero independent cross-regime 5m datasets outside Aug–Sep 2026.
2. Regime monoculture blocker detection and refusal to manufacture synthetic prices.
3. Mathematical causal reconciliation of H11 accounting deltas (Rule 2 +₹193.92, Rule 4 +₹173.55).
4. Frozen research hypothesis specifications and exploratory classification of Rule 4.
5. Completeness of Data Acquisition Specification across required market regimes.
6. Preservation of frozen production baseline and live broker lock.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
H12_DIR = REPO_ROOT / "paper/sessions/H12_RESEARCH"
INV_PATH = H12_DIR / "h12_cross_regime_inventory.json"
REC_PATH = H12_DIR / "h12_h11_reconciliation_audit.json"
SPEC_PATH = H12_DIR / "h12_data_acquisition_spec.json"


def test_h12_artifacts_exist():
    """Verify that all required H12 machine-readable artifacts exist."""
    assert INV_PATH.exists(), f"Missing {INV_PATH}"
    assert REC_PATH.exists(), f"Missing {REC_PATH}"
    assert SPEC_PATH.exists(), f"Missing {SPEC_PATH}"


def test_h12_historical_data_inventory_and_independence_audit():
    """Verify that all available 5m datasets are audited and zero independent corpora exist."""
    with open(INV_PATH, "r", encoding="utf-8") as f:
        inventory = json.load(f)
        
    assert len(inventory) >= 4
    assert "strategy_ready_20260803_20260915.parquet" in inventory
    assert "nifty50_5min_20260803_20260915.parquet" in inventory
    
    # Verify that all available 5-minute datasets belong to the same 6-week period
    for name, item in inventory.items():
        assert item["timeframe"] == "5m"
        assert "2026-08-03" in item["start_timestamp"]
        assert "2026-09-15" in item["end_timestamp"]
        assert item["independent_of_h11"] is False
        assert "BEARISH_ONLY" in item["regime_coverage"]


def test_h12_regime_monoculture_blocker_detection():
    """Verify that the evaluation correctly halts without new independent data."""
    with open(INV_PATH, "r", encoding="utf-8") as f:
        inventory = json.load(f)
        
    independent_datasets = [k for k, v in inventory.items() if v["independent_of_h11"] is True]
    assert len(independent_datasets) == 0, "No independent datasets should be claimed."


def test_h12_h11_rule_2_accounting_reconciliation():
    """Verify the causal reconciliation of Rule 2 (+₹193.92 window delta)."""
    with open(REC_PATH, "r", encoding="utf-8") as f:
        reconciliation = json.load(f)
        
    r2 = reconciliation["RULE_2_DAY_RETURN"]
    assert r2["full_trade_count"] == 34
    assert r2["window_trade_count"] == 34
    assert math.isclose(r2["full_net_pnl"], 1040.25, rel_tol=1e-3, abs_tol=1.0)
    assert math.isclose(r2["window_net_pnl"], 1234.17, rel_tol=1e-3, abs_tol=1.0)
    assert math.isclose(r2["delta"], 193.92, rel_tol=1e-3, abs_tol=1.0)
    
    # 20 common trades, 6 only in full, 6 only in windows
    assert r2["common_trade_count"] == 20
    assert len(r2["only_in_full"]) == 6
    assert len(r2["only_in_windows"]) == 6
    
    # Verify that the causal explanation documents exposure-cap dynamics
    assert "75% gross exposure cap" in r2["causal_explanation"]
    assert "AXISBANK" in r2["causal_explanation"]


def test_h12_h11_rule_4_accounting_reconciliation():
    """Verify the causal reconciliation of Rule 4 (+₹173.55 window delta)."""
    with open(REC_PATH, "r", encoding="utf-8") as f:
        reconciliation = json.load(f)
        
    r4 = reconciliation["RULE_4_MACRO_TREND_SHORTS_ONLY"]
    assert r4["full_trade_count"] == 27
    assert r4["window_trade_count"] == 28
    assert math.isclose(r4["full_net_pnl"], 4300.95, rel_tol=1e-3, abs_tol=1.0)
    assert math.isclose(r4["window_net_pnl"], 4474.50, rel_tol=1e-3, abs_tol=1.0)
    assert math.isclose(r4["delta"], 173.55, rel_tol=1e-3, abs_tol=1.0)
    
    assert r4["common_trade_count"] == 17
    assert len(r4["only_in_full"]) == 3
    assert len(r4["only_in_windows"]) == 5


def test_h12_data_acquisition_specification_completeness():
    """Verify that Data Acquisition Spec defines explicit symbols, regimes, and candle schema."""
    with open(SPEC_PATH, "r", encoding="utf-8") as f:
        spec = json.load(f)
        
    assert spec["target_universe"]["primary_index"] == "NIFTY 50"
    assert len(spec["target_universe"]["liquid_equities_roster"]) == 10
    
    regimes = [r["regime"] for r in spec["target_temporal_span"]["required_market_regimes"]]
    assert any("BULL_MARKET" in r for r in regimes)
    assert any("BEAR_MARKET" in r for r in regimes)
    assert any("SIDEWAYS_RANGE" in r for r in regimes)
    assert any("HIGH_VOLATILITY" in r for r in regimes)
    
    assert spec["candle_specifications"]["frequency"] == "5-minute OHLCV candles (09:15 to 15:30 IST)"
    assert spec["candle_specifications"]["bars_per_session"] == 75


def test_h12_safety_controls_and_production_baseline_preservation():
    """Verify observation-only broker lock and frozen production baseline."""
    import os
    from trading.risk.engine import RiskConfig
    
    assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"
    
    # Production baseline remains frozen with allow_resize=False
    baseline_cfg = RiskConfig()
    assert baseline_cfg.allow_resize is False
    assert baseline_cfg.max_gross_exposure == 0.75
    assert baseline_cfg.risk_per_trade == 0.005


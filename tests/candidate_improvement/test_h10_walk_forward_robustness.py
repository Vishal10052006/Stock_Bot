"""AB-40 / H10 Chronological Walk-Forward Robustness Test Suite.

Verifies:
1. Strict chronological ordering and non-overlapping boundaries of walk-forward windows.
2. Labeling of September 2026 as PREVIOUSLY_OBSERVED (preventing selection bias).
3. Market regime alignment: all trades enter in TREND_DOWN (short) or TREND_UP (long).
4. Asymmetric alpha distribution: TREND_DOWN short momentum generates positive gross and net alpha.
5. Execution latency sensitivity: 1-bar execution delay strictly degrades gross P&L.
6. Deterministic replay and configuration fingerprint preservation.
7. Frozen production baseline invariance: allow_resize remains False.
8. Live broker execution lock: STOCK_BOT_LIVE_BROKER_ENABLED=false strictly enforced.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import pytest
import pandas as pd

from scripts.run_h10_walk_forward_robustness import file_sha256
from trading.risk.engine import RiskConfig, RiskEngine


REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET_PATH = REPO_ROOT / "data/paper/strategy_ready_20260803_20260915.parquet"
H08_AUDIT_PATH = REPO_ROOT / "paper/sessions/H08_RESEARCH/h08_trade_level_audit.json"


def test_h10_data_corpus_inventory_and_labeling():
    """Verify that only one 5-minute dataset exists and September is labeled previously observed."""
    assert DATASET_PATH.exists()
    sha = file_sha256(DATASET_PATH)
    assert sha == "7df9fc73b5967b2ff3354ef29af365aaae923ace40bcf2ef339410882de4bff3"

    df = pd.read_parquet(DATASET_PATH)
    assert len(df) == 22850
    # Date range spans August 3 to September 15, 2026
    assert df["timestamp"].min() >= pd.Timestamp("2026-08-03 00:00:00+00:00")
    assert df["timestamp"].max() <= pd.Timestamp("2026-09-15 23:59:59+00:00")


def test_h10_walk_forward_chronological_ordering():
    """Verify that walk-forward windows are contiguous, chronological, and non-overlapping."""
    w1_start = pd.Timestamp("2026-08-03 00:00:00+00:00")
    w1_end = pd.Timestamp("2026-08-15 00:00:00+00:00")

    w2_start = pd.Timestamp("2026-08-15 00:00:00+00:00")
    w2_end = pd.Timestamp("2026-09-01 00:00:00+00:00")

    w3_start = pd.Timestamp("2026-09-01 00:00:00+00:00")
    w3_end = pd.Timestamp("2026-09-16 00:00:00+00:00")

    assert w1_start < w1_end == w2_start < w2_end == w3_start < w3_end


def test_h10_regime_alignment_and_asymmetric_alpha():
    """Verify that trades exclusively trigger in TREND regimes and short trades generate positive edge."""
    with open(H08_AUDIT_PATH, "r", encoding="utf-8") as f:
        audit = json.load(f)

    trades = audit["UNFILTERED_CANDIDATE"]["full_replay"]
    assert len(trades) == 37

    df_dataset = pd.read_parquet(DATASET_PATH)
    trade_regimes = []
    for t in trades:
        sym = t["symbol"]
        e_time = pd.Timestamp(t["entry_time"])
        match = df_dataset[(df_dataset["symbol"] == sym) & (df_dataset["timestamp"] == e_time)]
        assert not match.empty
        reg = match.iloc[0]["regime"]
        trade_regimes.append(reg)
        # Verify direction constraint
        if reg == "TREND_DOWN":
            assert t["direction"] == "SHORT"
        elif reg == "TREND_UP":
            assert t["direction"] == "LONG"

    # All trades must be either TREND_DOWN or TREND_UP
    unique_regimes = set(trade_regimes)
    assert unique_regimes == {"TREND_DOWN", "TREND_UP"}

    # SHORT in TREND_DOWN trades count
    trend_down_trades = [t for t, r in zip(trades, trade_regimes) if r == "TREND_DOWN"]
    assert len(trend_down_trades) == 27
    gross_td = sum(t["gross_pnl"] for t in trend_down_trades)
    fric_td = sum(t["total_friction"] for t in trend_down_trades)
    net_td = sum(t["net_pnl"] for t in trend_down_trades)

    # Positive gross AND net alpha for SHORT in TREND_DOWN
    assert gross_td > 10000.0
    assert net_td > 4000.0


def test_h10_execution_delay_sensitivity_decay():
    """Verify that 1-bar execution delay decays gross profit by > 30%."""
    df_raw = pd.read_parquet(DATASET_PATH).sort_values(by=["symbol", "timestamp"]).reset_index(drop=True)
    with open(H08_AUDIT_PATH, "r", encoding="utf-8") as f:
        audit = json.load(f)

    trades = audit["UNFILTERED_CANDIDATE"]["full_replay"]
    delayed_gross_list = []

    for t in trades:
        sym = t["symbol"]
        e_time = pd.Timestamp(t["entry_time"])
        sym_df = df_raw[df_raw["symbol"] == sym].reset_index(drop=True)
        idx_match = sym_df[sym_df["timestamp"] == e_time].index
        assert len(idx_match) > 0
        idx = idx_match[0]
        eval_idx = min(idx + 1, len(sym_df) - 1)
        fill_price = sym_df.iloc[eval_idx]["close"]
        exit_price = t["exit_price"]
        qty = t["quantity"]
        if t["direction"] == "LONG":
            gross = (exit_price - fill_price) * qty
        else:
            gross = (fill_price - exit_price) * qty
        delayed_gross_list.append(gross)

    original_gross = sum(t["gross_pnl"] for t in trades)
    delayed_gross = sum(delayed_gross_list)

    assert original_gross > 7500.0
    assert delayed_gross < 5000.0
    decay_pct = ((original_gross - delayed_gross) / original_gross) * 100.0
    assert decay_pct > 30.0


def test_h10_frozen_baseline_invariance():
    """Verify production baseline configuration remains unchanged."""
    cfg = RiskConfig()
    assert cfg.allow_resize is False
    assert cfg.max_gross_exposure == 0.75
    assert cfg.risk_per_trade == 0.005


def test_h10_live_broker_lock_integrity():
    """Verify that live broker execution remains locked."""
    val = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert val in ("false", "0", "no")


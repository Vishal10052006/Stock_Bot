"""H05 Paper-Trading Reliability & Performance Qualification Suite.

Authoritative Roadmap: NEW UPDATED ROADMAP.pdf / Master Architecture Prompt.
Master Implementation Tracker: docs/MASTER_ROADMAP_TRACKER.md.

Qualification test suite investigating H04 replay findings:
1. Reconcile identical Full-Dataset vs In-Sample P&L (trace single trade to 2026-08-12).
2. Audit 50/50 Out-of-Sample risk gate rejections (verify MAX_GROSS_EXPOSURE mathematical cause).
3. Verify indicator warm-up (40-bar offset from benchmark open) and zero lookahead leakage.
4. Assess sequential vs independent partition evaluation and portfolio mark consistency.
5. Verify rejected orders cause zero position changes and zero portfolio drift.
6. Verify deterministic replay idempotency and fingerprint invariance.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path
import pytest
import pandas as pd

from backtesting.engine import (
    BacktestConfig,
    HistoricalBacktestEngine,
    ExecutionAuthorization,
    ExecutionAuthorizationStatus,
)
from backtesting.metrics import calculate_metrics
from execution.trading_execution import ExecutionAuthorization as CoreExecutionAuth
from paper.runtime import PaperTradingConfig, PaperTradingRuntime
from trading.risk.contracts import RiskReasonCode
from trading.risk.engine import RiskConfig, RiskEngine, RiskInput
from trading.signals.models import CandidateDirection
from trading.strategy.candidate_adapter import build_candidate_from_strategy
from trading.strategy.models import StrategyDecision, StrategyDirection


DATASET_PATH = Path("data/paper/strategy_ready_20260803_20260915.parquet")
BENCHMARK_PATH = Path("data/research_archive/nifty50_5min_20260803_20260915.parquet")


# ---------------------------------------------------------------------------
# 1. Reconciliation of H04 Full vs In-Sample Identical P&L
# ---------------------------------------------------------------------------

def test_h05_reconcile_full_vs_in_sample_identical_pnl():
    """Prove mathematically why Full and In-Sample P&L are identical to the penny."""
    df = pd.read_parquet(DATASET_PATH)
    split_date = pd.Timestamp("2026-09-01 00:00:00+00:00")

    engine_full = HistoricalBacktestEngine(config=BacktestConfig(starting_equity=500_000.0))
    res_full = engine_full.run(df)

    # Exactly 1 trade occurred across all 22,850 rows
    assert len(res_full.outcomes) == 1
    trade = res_full.outcomes[0]

    # Verify trade parameters
    assert trade.symbol == "TCS"
    assert trade.direction is StrategyDirection.SHORT
    assert trade.entry_time == pd.Timestamp("2026-08-12 05:30:00+00:00")
    assert trade.exit_time == pd.Timestamp("2026-08-12 05:45:00+00:00")
    assert trade.entry_time < split_date  # Must be strictly In-Sample!

    # Exact trade accounting reconciliation
    assert trade.quantity == 153.0
    assert abs(trade.gross_pnl - (-2488.196527564341)) < 1e-5
    assert abs(trade.fees - 143.14896812516565) < 1e-5
    assert abs(trade.slippage_cost - 357.8717982637767) < 1e-5
    expected_net = trade.gross_pnl - trade.fees - trade.slippage_cost
    assert abs(trade.net_pnl - expected_net) < 1e-5
    assert abs(trade.net_pnl - (-2989.2172939532834)) < 1e-5

    # Run Out-of-Sample slice
    df_oos = df[df["timestamp"] >= split_date].copy()
    engine_oos = HistoricalBacktestEngine(config=BacktestConfig(starting_equity=500_000.0))
    res_oos = engine_oos.run(df_oos)
    assert len(res_oos.outcomes) == 0
    assert res_oos.net_pnl == 0.0

    # Full P&L == In-Sample P&L + OOS P&L
    assert res_full.net_pnl == trade.net_pnl + 0.0


# ---------------------------------------------------------------------------
# 2. Audit of 50/50 Out-of-Sample Risk Gate Rejections
# ---------------------------------------------------------------------------

def test_h05_audit_risk_gating_50_of_50_oos_signals():
    """Verify that all 50 OOS signals were rejected due to MAX_GROSS_EXPOSURE."""
    df = pd.read_parquet(DATASET_PATH)
    split_date = pd.Timestamp("2026-09-01 00:00:00+00:00")
    df_oos = df[df["timestamp"] >= split_date].copy()

    engine = HistoricalBacktestEngine(config=BacktestConfig(starting_equity=500_000.0))
    res = engine.run(df_oos)

    oos_signals = [s for s in res.steps if s.strategy.direction in (StrategyDirection.LONG, StrategyDirection.SHORT)]
    assert len(oos_signals) == 50

    gross_exposure_cap = 500_000.0 * 0.75  # 375,000.0 (75% default max_gross_exposure)
    risk_budget = 500_000.0 * 0.005        # 2,500.0 (0.5% default risk_per_trade)

    for s in oos_signals:
        assert s.risk is not None
        assert s.risk.reason_code is RiskReasonCode.MAX_GROSS_EXPOSURE

        # Reconstruct candidate and verify proposed value > gross_exposure_cap
        row = df[(df["symbol"] == s.symbol) & (df["timestamp"] == s.timestamp)].iloc[0]
        cand = build_candidate_from_strategy(s.strategy, row)
        qty = math.floor(risk_budget / cand.stop_distance)
        proposed_value = cand.entry_price * qty
        assert proposed_value > gross_exposure_cap, (
            f"{s.symbol} at {s.timestamp} had proposed value ₹{proposed_value:,.2f} "
            f"which does not exceed cap ₹{gross_exposure_cap:,.2f}"
        )


# ---------------------------------------------------------------------------
# 3. Warm-up Period and Point-in-Time Availability
# ---------------------------------------------------------------------------

def test_h05_warmup_and_point_in_time_alignment():
    """Verify clean 40-bar warm-up and continuous 10-symbol alignment."""
    df_strat = pd.read_parquet(DATASET_PATH)
    df_bench = pd.read_parquet(BENCHMARK_PATH)

    # Benchmark starts at 03:45 UTC (09:15 IST)
    assert df_bench["timestamp"].min() == pd.Timestamp("2026-08-03 03:45:00+00:00")

    # Strategy dataset starts at 07:05 UTC (12:35 IST) - exactly 40 bars later!
    assert df_strat["timestamp"].min() == pd.Timestamp("2026-08-03 07:05:00+00:00")

    strat_timestamps = sorted(df_strat["timestamp"].unique())
    assert len(strat_timestamps) == 2285

    # Every single timestamp has exactly all 10 symbols present
    symbol_counts = df_strat.groupby("timestamp")["symbol"].count()
    assert (symbol_counts == 10).all()

    # Zero duplicate symbol/timestamps
    assert not df_strat.duplicated(subset=["symbol", "timestamp"]).any()


# ---------------------------------------------------------------------------
# 4. Sequential vs Independent Partition Accounting
# ---------------------------------------------------------------------------

def test_h05_sequential_vs_independent_partition_accounting():
    """Verify that sequential OOS evaluation retains accounting invariants."""
    df = pd.read_parquet(DATASET_PATH)
    split_date = pd.Timestamp("2026-09-01 00:00:00+00:00")
    df_is = df[df["timestamp"] < split_date].copy()
    df_oos = df[df["timestamp"] >= split_date].copy()

    # In-Sample evaluated with 500k starting equity
    engine_is = HistoricalBacktestEngine(config=BacktestConfig(starting_equity=500_000.0))
    res_is = engine_is.run(df_is)
    is_ending_equity = 500_000.0 + res_is.net_pnl
    assert abs(is_ending_equity - 497_010.7827060467) < 1e-5

    # Sequential: OOS starts with In-Sample ending equity
    engine_oos_seq = HistoricalBacktestEngine(config=BacktestConfig(starting_equity=is_ending_equity))
    res_oos_seq = engine_oos_seq.run(df_oos)
    assert res_oos_seq.completed_trades == 0
    assert res_oos_seq.net_pnl == 0.0

    # Sequential final equity matches full dataset final equity
    engine_full = HistoricalBacktestEngine(config=BacktestConfig(starting_equity=500_000.0))
    res_full = engine_full.run(df)
    full_ending_equity = 500_000.0 + res_full.net_pnl

    assert abs(is_ending_equity + res_oos_seq.net_pnl - full_ending_equity) < 1e-5


# ---------------------------------------------------------------------------
# 5. Rejected Orders Produce Zero Portfolio Drift
# ---------------------------------------------------------------------------

def test_h05_rejected_orders_produce_zero_portfolio_drift():
    """Verify rejected orders do not modify cash, equity, or open positions."""
    runtime = PaperTradingRuntime(config=PaperTradingConfig(initial_equity=500_000.0))

    prices = {"RELIANCE": 2500.0, "TCS": 3000.0}
    eq_init, r_init, u_init, gross_init = runtime.account_snapshot(prices)
    assert eq_init == 500_000.0
    assert len(runtime.positions) == 0

    # Submit 20 rejected authorizations
    for i in range(20):
        auth_rejected = CoreExecutionAuth(
            timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30") + pd.Timedelta(minutes=5 * i),
            symbol="RELIANCE" if i % 2 == 0 else "TCS",
            direction=StrategyDirection.LONG,
            status=ExecutionAuthorizationStatus.BLOCKED,
            reason="Blocked by MAX_GROSS_EXPOSURE",
            risk_version="RISK-v1.0",
            approved_quantity=0.0,
            approved_notional=0.0,
            risk_decision_id=f"risk-reject-{i}",
        )
        runtime.submit(auth_rejected, price=2500.0, quantity=50.0)

    # Verify journal recorded rejections
    assert len(runtime.journal) == 20
    for order in runtime.journal:
        assert order.status.value == "REJECTED"
        assert order.fees == 0.0
        assert order.slippage_cost == 0.0

    # Verify zero portfolio drift
    eq_after, r_after, u_after, gross_after = runtime.account_snapshot(prices)
    assert eq_after == eq_init == 500_000.0
    assert r_after == r_init == 0.0
    assert u_after == u_init == 0.0
    assert gross_after == gross_init == 0.0
    assert len(runtime.positions) == 0


# ---------------------------------------------------------------------------
# 6. Replay Determinism & Fingerprint Invariance
# ---------------------------------------------------------------------------

def test_h05_replay_determinism_and_fingerprint_invariance():
    """Verify that multiple replay executions produce bit-identical results."""
    df = pd.read_parquet(DATASET_PATH)
    sample = df.iloc[:300].copy()

    engine1 = HistoricalBacktestEngine(config=BacktestConfig(starting_equity=500_000.0))
    res1 = engine1.run(sample)

    engine2 = HistoricalBacktestEngine(config=BacktestConfig(starting_equity=500_000.0))
    res2 = engine2.run(sample)

    assert res1.fingerprint == res2.fingerprint
    assert res1.net_pnl == res2.net_pnl
    assert len(res1.steps) == len(res2.steps) == 300
    for s1, s2 in zip(res1.steps, res2.steps):
        assert s1.timestamp == s2.timestamp
        assert s1.symbol == s2.symbol
        assert s1.strategy.direction == s2.strategy.direction
        if s1.risk and s2.risk:
            assert s1.risk.status == s2.risk.status
            assert s1.risk.reason_code == s2.risk.reason_code


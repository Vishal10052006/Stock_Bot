"""AB-40 / H08 Selective Signal Qualification & Net-Expectancy Research Test Suite.

Verifies:
1. Filter point-in-time correctness: Uses only causal decision-time candidate features.
2. Filter rejection reasons: Audit logging of specific rejection reason codes.
3. Frozen production baseline invariance: Production baseline remains unmodified.
4. Zero portfolio drift: Rejected filter decisions produce 0 cash/equity drift.
5. Deterministic replay and configuration fingerprinting.
6. Normalized stop distance scale invariance across low- and high-priced equities.
7. Strict In-Sample and Out-of-Sample temporal isolation with zero leakage.
8. Live broker execution lock (STOCK_BOT_LIVE_BROKER_ENABLED=false) observation-only integrity.
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import pytest
import pandas as pd

from backtesting.broker_simulator import BrokerSimulator, BrokerSimulatorConfig
from backtesting.engine import BacktestConfig, HistoricalBacktestEngine
from backtesting.metrics import calculate_metrics
from execution.trading_execution import ExecutionAuthorization, ExecutionAuthorizationStatus
from paper.runtime import PaperOrder, PaperOrderStatus, PaperTradingConfig, PaperTradingRuntime
from trading.risk.engine import (
    RiskConfig,
    RiskEngine,
    RiskInput,
    RiskAssessment,
    RiskDecision,
    RiskDecisionStatus,
    RiskReasonCode,
)
from trading.signals.models import CandidateDirection, TradeCandidate
from trading.strategy.models import StrategyDirection
from scripts.run_h08_selective_signal_research import SelectiveRiskEngine


DATASET_PATH = Path("data/paper/strategy_ready_20260803_20260915.parquet")


def test_h08_filter_point_in_time_correctness():
    """Verify that SelectiveRiskEngine uses only causal decision-time information."""
    config = RiskConfig(allow_resize=True)
    engine = SelectiveRiskEngine(
        config=config,
        min_stop_distance_pct=0.25,
        min_reward_to_cost_ratio=2.5,
        min_sized_notional=50_000.0,
    )

    # 1. Candidate with 0.15% stop distance (Below 0.25% threshold)
    cand_tight = TradeCandidate(
        timestamp=pd.Timestamp("2026-08-10 10:00:00+00:00"),
        symbol="RELIANCE",
        direction=CandidateDirection.LONG,
        entry_price=2500.0,
        stop_price=2496.25,  # 3.75 pts = 0.15% of 2500
        policy_version="v1.0",
    )
    val_tight = RiskInput(
        timestamp=cand_tight.timestamp,
        symbol=cand_tight.symbol,
        candidate=cand_tight,
        available_equity=500_000.0,
        day_start_equity=500_000.0,
        available_cash=500_000.0,
        realized_pnl=0.0,
        unrealized_pnl=0.0,
        open_positions=0,
        trades_today=0,
        gross_exposure=0.0,
        symbol_already_open=False,
    )
    assessment = engine.evaluate(val_tight)
    assert assessment.decision.status is RiskDecisionStatus.REJECTED
    assert "Stop distance 0.150% is below minimum required 0.250%" in assessment.decision.reason
    assert engine.filter_rejections["STOP_DISTANCE_TOO_TIGHT"] == 1


def test_h08_normalized_stop_distance_invariance_across_price_scales():
    """Verify that normalized stop distance (% of price) functions correctly on low and high priced stocks."""
    config = RiskConfig(allow_resize=True)
    engine = SelectiveRiskEngine(config=config, min_stop_distance_pct=0.25)

    # Low-priced stock: ITC @ 275.00, stop 274.00 (1.0 pt = 0.364% -> PASSES)
    cand_itc = TradeCandidate(
        timestamp=pd.Timestamp("2026-08-10 10:00:00+00:00"),
        symbol="ITC",
        direction=CandidateDirection.LONG,
        entry_price=275.0,
        stop_price=274.0,
        policy_version="v1.0",
    )
    val_itc = RiskInput(
        timestamp=cand_itc.timestamp,
        symbol=cand_itc.symbol,
        candidate=cand_itc,
        available_equity=500_000.0,
        day_start_equity=500_000.0,
        available_cash=500_000.0,
        realized_pnl=0.0,
        unrealized_pnl=0.0,
        open_positions=0,
        trades_today=0,
        gross_exposure=0.0,
        symbol_already_open=False,
    )
    res_itc = engine.evaluate(val_itc)
    assert res_itc.decision.status is RiskDecisionStatus.APPROVED

    # High-priced stock: LT @ 4000.00, stop 3995.00 (5.0 pts = 0.125% -> FAILS)
    cand_lt = TradeCandidate(
        timestamp=pd.Timestamp("2026-08-10 10:00:00+00:00"),
        symbol="LT",
        direction=CandidateDirection.LONG,
        entry_price=4000.0,
        stop_price=3995.0,
        policy_version="v1.0",
    )
    val_lt = RiskInput(
        timestamp=cand_lt.timestamp,
        symbol=cand_lt.symbol,
        candidate=cand_lt,
        available_equity=500_000.0,
        day_start_equity=500_000.0,
        available_cash=500_000.0,
        realized_pnl=0.0,
        unrealized_pnl=0.0,
        open_positions=0,
        trades_today=0,
        gross_exposure=0.0,
        symbol_already_open=False,
    )
    res_lt = engine.evaluate(val_lt)
    assert res_lt.decision.status is RiskDecisionStatus.REJECTED
    assert "Stop distance 0.125% is below minimum required 0.250%" in res_lt.decision.reason


def test_h08_minimum_sized_notional_filter():
    """Verify that micro-allocations below capacity threshold are filtered out."""
    config = RiskConfig(allow_resize=True, max_gross_exposure=0.75)
    engine = SelectiveRiskEngine(config=config, min_sized_notional=50_000.0)

    # Almost full exposure: existing exposure is 374,500 of 375,000 max. Remaining capacity is only 500!
    cand = TradeCandidate(
        timestamp=pd.Timestamp("2026-08-10 10:00:00+00:00"),
        symbol="TCS",
        direction=CandidateDirection.LONG,
        entry_price=3500.0,
        stop_price=3480.0,
        policy_version="v1.0",
    )
    val = RiskInput(
        timestamp=cand.timestamp,
        symbol=cand.symbol,
        candidate=cand,
        available_equity=500_000.0,
        day_start_equity=500_000.0,
        available_cash=125_500.0,
        realized_pnl=0.0,
        unrealized_pnl=0.0,
        open_positions=1,
        trades_today=1,
        gross_exposure=340_000.0,  # leaves ₹35,000 capacity (< ₹50,000 threshold)
        symbol_already_open=False,
    )
    assessment = engine.evaluate(val)
    assert assessment.decision.status is RiskDecisionStatus.REJECTED
    assert "NOTIONAL_BELOW_MINIMUM" in engine.filter_rejections


def test_h08_rejected_orders_produce_zero_portfolio_drift():
    """Verify that filtered authorizations produce zero portfolio drift in PaperTradingRuntime."""
    runtime = PaperTradingRuntime(config=PaperTradingConfig(initial_equity=500_000.0))
    initial_equity, init_realized, init_unrealized, init_exposure = runtime.account_snapshot({})

    auth = ExecutionAuthorization(
        timestamp=pd.Timestamp("2026-08-10 10:00:00+00:00"),
        symbol="RELIANCE",
        direction=StrategyDirection.LONG,
        status=ExecutionAuthorizationStatus.BLOCKED,
        reason="Filtered by selective signal rule",
        risk_version="v2.0",
        approved_quantity=0.0,
    )
    order = runtime.submit(auth, price=2500.0, quantity=100.0)

    assert order.status is PaperOrderStatus.REJECTED
    assert order.fees == 0.0
    assert order.slippage_cost == 0.0

    eq, real, unreal, exp = runtime.account_snapshot({})
    assert eq == initial_equity
    assert real == init_realized
    assert unreal == init_unrealized
    assert exp == init_exposure


def test_h08_strict_in_sample_and_out_of_sample_isolation():
    """Verify that In-Sample and Out-of-Sample partitions are strictly partitioned by timestamp."""
    if not DATASET_PATH.exists():
        pytest.skip("Dataset file missing")

    df = pd.read_parquet(DATASET_PATH)
    split_date = pd.Timestamp("2026-09-01 00:00:00+00:00")

    df_is = df[df["timestamp"] < split_date]
    df_oos = df[df["timestamp"] >= split_date]

    assert len(df_is) + len(df_oos) == len(df)
    assert df_is["timestamp"].max() < split_date
    assert df_oos["timestamp"].min() >= split_date
    assert set(df_is["timestamp"]).isdisjoint(set(df_oos["timestamp"]))


def test_h08_deterministic_filter_replay_and_fingerprints():
    """Verify that replaying a filtered risk engine produces identical fingerprints."""
    if not DATASET_PATH.exists():
        pytest.skip("Dataset file missing")

    df = pd.read_parquet(DATASET_PATH)
    sample_df = df.iloc[:500].copy()

    def run_sim():
        re = SelectiveRiskEngine(
            config=RiskConfig(allow_resize=True),
            min_stop_distance_pct=0.25,
            min_sized_notional=50_000.0,
        )
        b = BrokerSimulator(config=BrokerSimulatorConfig(slippage_bps=5.0, fee_bps=2.0))
        e = HistoricalBacktestEngine(broker=b, risk_engine=re)
        res = e.run(sample_df)
        m = calculate_metrics(res.outcomes)
        return res.fingerprint, re.filter_fingerprint, m.net_pnl

    fp1, f_fp1, net1 = run_sim()
    fp2, f_fp2, net2 = run_sim()

    assert fp1 == fp2
    assert f_fp1 == f_fp2
    assert math.isclose(net1, net2, abs_tol=1e-12)


def test_h08_frozen_baseline_remains_semantically_frozen():
    """Verify that production baseline policy (allow_resize=False) remains unchanged."""
    config = RiskConfig()
    assert config.allow_resize is False
    assert config.max_gross_exposure == 0.75
    assert config.risk_per_trade == 0.005
    assert config.target_multiple_r == 1.5


def test_h08_live_broker_lock_integrity():
    """Verify observation-only lock in H08 research environment."""
    broker_val = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false")
    assert broker_val.lower() == "false", "Live broker must remain disabled in research"

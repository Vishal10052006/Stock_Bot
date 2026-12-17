"""H04 Controlled Paper-Trading Validation Suite.

Authoritative Roadmap: NEW UPDATED ROADMAP.pdf / Master Architecture Prompt.
Master Implementation Tracker: docs/MASTER_ROADMAP_TRACKER.md.

Validates the end-to-end trading pipeline using chronological historical replay
and simulated paper execution:
1. Chronological market-data replay and point-in-time causality (zero lookahead).
2. Feature/indicator calculation and deterministic strategy decision generation.
3. Position sizing and multi-layer risk-limit enforcement.
4. Simulated order lifecycle, directional fill slippage, and transaction fee models.
5. Deterministic portfolio accounting: equity == initial_equity + realized_pnl + unrealized_pnl.
6. 10 adversarial failure modes:
   - Out-of-order and duplicate market events.
   - Stale / gap / missing candles.
   - NaN / infinite prices and indicator values.
   - Signals attempted before warm-up or with future context.
   - Position and gross exposure limit trip.
   - Insufficient simulated cash / capital starvation.
   - Rejected and resized orders.
   - Portfolio reconciliation and replay restart idempotency.
   - Dataset / provenance SHA-256 fingerprint mismatch.
   - Safety check: live broker execution locked fail-closed (STOCK_BOT_LIVE_BROKER_ENABLED=false).
"""

from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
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
from market.candles.models import Candle
from paper.runtime import PaperTradingConfig, PaperTradingRuntime
from paper.virtual_session import (
    VirtualAccountSnapshot,
    VirtualIntradaySession,
    VirtualIntradaySessionConfig,
)
from trading.paper.live_loop import LivePaperEngine, LivePaperSessionConfig
from trading.risk.contracts import (
    RiskAction,
    RiskPositionContext,
    RiskPositionTransition,
    RiskReasonCode,
)
from trading.risk.engine import (
    RiskConfig,
    RiskDecision,
    RiskDecisionStatus,
    RiskEngine,
    RiskInput,
    TradeCandidate,
)
from trading.signals.models import CandidateDirection
from trading.strategy.models import (
    NoTradeReason,
    StrategyConfig,
    StrategyDecision,
    StrategyDirection,
    StrategyInput,
)
from utils.fingerprint import artifact_fingerprint


HISTORICAL_DATASET_PATH = Path("data/paper/strategy_ready_20260803_20260915.parquet")
BENCHMARK_DATASET_PATH = Path("data/research_archive/nifty50_5min_20260803_20260915.parquet")
EXPECTED_HISTORICAL_SHA256 = "7df9fc73b5967b2ff3354ef29af365aaae923ace40bcf2ef339410882de4bff3"


def _make_mock_orchestrator(initial_equity: float = 100_000.0):
    engine = LivePaperEngine(
        LivePaperSessionConfig(
            symbol="RELIANCE",
            initial_equity=initial_equity,
            stop_on_target_trades=False,
        )
    )
    return SimpleNamespace(
        paper_engine=engine,
        config=SimpleNamespace(initial_equity=initial_equity),
        process_candle=lambda candle: "PREDICTION",
    )


# ---------------------------------------------------------------------------
# 1. Dataset Verification & Point-in-Time Causality
# ---------------------------------------------------------------------------

def test_h04_historical_dataset_fingerprint_and_monotonicity():
    """Verify historical dataset identity, SHA-256 fingerprint, and monotonic timestamps."""
    assert HISTORICAL_DATASET_PATH.is_file(), f"Dataset missing: {HISTORICAL_DATASET_PATH}"

    # Verify SHA-256
    hasher = hashlib.sha256()
    with open(HISTORICAL_DATASET_PATH, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    actual_sha = hasher.hexdigest()
    assert actual_sha == EXPECTED_HISTORICAL_SHA256, (
        f"Dataset fingerprint mismatch: expected {EXPECTED_HISTORICAL_SHA256}, got {actual_sha}"
    )

    # Verify rows, symbols, and monotonic ordering
    df = pd.read_parquet(HISTORICAL_DATASET_PATH)
    assert len(df) == 22850
    assert df["symbol"].nunique() == 10
    assert set(df["symbol"].unique()) == {
        "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY",
        "ITC", "LT", "RELIANCE", "SBIN", "TCS"
    }

    # Verify timestamps are timezone-aware and within expected range
    timestamps = pd.to_datetime(df["timestamp"], utc=True)
    assert not timestamps.isna().any()
    assert timestamps.min() == pd.Timestamp("2026-08-03 07:05:00+00:00")
    assert timestamps.max() == pd.Timestamp("2026-09-15 09:55:00+00:00")


def test_h04_chronological_replay_pipeline():
    """Verify full end-to-end replay on historical multi-symbol slice."""
    df = pd.read_parquet(HISTORICAL_DATASET_PATH)
    sample = df.iloc[:500].copy()

    engine = HistoricalBacktestEngine()
    result = engine.run(sample)

    assert len(result.steps) == 500
    assert result.fingerprint is not None

    # Verify all timestamps in steps are non-decreasing
    ts_list = [step.timestamp for step in result.steps]
    for i in range(1, len(ts_list)):
        assert ts_list[i] >= ts_list[i - 1], f"Non-chronological step at {i}: {ts_list[i]} < {ts_list[i-1]}"

    # Verify strategy and risk contracts on all steps
    for step in result.steps:
        assert isinstance(step.strategy, StrategyDecision)
        assert step.strategy.direction in {
            StrategyDirection.LONG,
            StrategyDirection.SHORT,
            StrategyDirection.NO_TRADE,
        }
        if step.risk is not None:
            assert isinstance(step.risk, RiskDecision)
            assert step.risk.status in {
                RiskDecisionStatus.APPROVED,
                RiskDecisionStatus.REJECTED,
            }
        assert isinstance(step.authorization, ExecutionAuthorization)


# ---------------------------------------------------------------------------
# 2. Portfolio Accounting & Cost Verification
# ---------------------------------------------------------------------------

def test_h04_portfolio_accounting_equation():
    """Verify equity == initial_equity + realized_pnl + unrealized_pnl at all times."""
    runtime = PaperTradingRuntime(
        config=PaperTradingConfig(
            initial_equity=500_000.0,
            fee_bps=2.0,
            slippage_bps=5.0,
        )
    )

    # Initial state
    prices = {"RELIANCE": 2500.0}
    eq, r_pnl, u_pnl, gross = runtime.account_snapshot(prices)
    assert eq == 500_000.0
    assert r_pnl == 0.0
    assert u_pnl == 0.0
    assert gross == 0.0

    # Submit LONG order via ExecutionAuthorization
    auth_long = CoreExecutionAuth(
        timestamp=pd.Timestamp("2026-08-03 09:15:00+05:30"),
        symbol="RELIANCE",
        direction=StrategyDirection.LONG,
        status=ExecutionAuthorizationStatus.AUTHORIZED,
        reason="Approved by Risk",
        risk_version="RISK-v1.0",
        approved_quantity=50.0,
        approved_notional=125_000.0,
        risk_decision_id="risk-001",
    )
    order_long = runtime.submit(auth_long, price=2500.0)
    assert order_long.fill_price > 2500.0  # Directional slippage added
    assert order_long.fees > 0.0

    # Check state with position marked at 2550.0
    prices["RELIANCE"] = 2550.0
    eq, r_pnl, u_pnl, gross = runtime.account_snapshot(prices)
    assert abs(eq - (500_000.0 + r_pnl + u_pnl)) < 1e-6
    assert gross == 2550.0 * 50.0
    assert u_pnl > 0.0  # Profitable mark

    # Close position at 2560.0
    auth_close = CoreExecutionAuth(
        timestamp=pd.Timestamp("2026-08-03 10:15:00+05:30"),
        symbol="RELIANCE",
        direction=StrategyDirection.SHORT,
        status=ExecutionAuthorizationStatus.AUTHORIZED,
        reason="Exit approved",
        risk_version="RISK-v1.0",
        approved_quantity=50.0,
        approved_notional=128_000.0,
        risk_decision_id="risk-002",
    )
    runtime.submit(auth_close, price=2560.0)

    prices["RELIANCE"] = 2560.0
    eq, r_pnl, u_pnl, gross = runtime.account_snapshot(prices)
    assert abs(eq - (500_000.0 + r_pnl + u_pnl)) < 1e-6
    assert u_pnl == 0.0
    assert gross == 0.0
    assert r_pnl > 0.0  # Realized profit after slippage and fees


def test_h04_transaction_costs_and_slippage_accounting():
    """Verify directional slippage and fees are deducted correctly in trade outcomes."""
    df = pd.read_parquet(HISTORICAL_DATASET_PATH)
    sample = df.iloc[:2000].copy()
    engine = HistoricalBacktestEngine()
    result = engine.run(sample)

    metrics = calculate_metrics(result.outcomes)
    assert metrics.trade_count == len(result.outcomes)
    assert metrics.total_fees >= 0.0
    assert metrics.total_slippage >= 0.0

    if metrics.trade_count > 0:
        expected_net = metrics.gross_pnl - metrics.total_fees - metrics.total_slippage
        assert abs(metrics.net_pnl - expected_net) < 1e-5


# ---------------------------------------------------------------------------
# 3. Adversarial Tests: 10 Failure Modes
# ---------------------------------------------------------------------------

def test_h04_adversarial_1_out_of_order_and_duplicates():
    """Adversarial 1: Reject duplicate timestamps and out-of-order streams."""
    df = pd.read_parquet(HISTORICAL_DATASET_PATH)
    sample = df.iloc[:10].copy()

    # Introduce duplicate symbol/timestamp
    duplicate_row = sample.iloc[0:1].copy()
    tampered = pd.concat([sample, duplicate_row], ignore_index=True)

    engine = HistoricalBacktestEngine()
    with pytest.raises(ValueError, match="duplicate symbol/timestamp decisions"):
        engine.run(tampered)

    # In VirtualIntradaySession, out-of-order stream must be rejected
    session = VirtualIntradaySession(_make_mock_orchestrator())
    c1 = Candle("RELIANCE", "NSE", 5, pd.Timestamp("2026-08-03 09:20:00+05:30"), 100, 101, 99, 100, 1000)
    c2 = Candle("RELIANCE", "NSE", 5, pd.Timestamp("2026-08-03 09:15:00+05:30"), 100, 101, 99, 100, 1000)
    with pytest.raises(ValueError, match="session candles must be strictly chronological"):
        session.run_candles([c1, c2])


def test_h04_adversarial_2_stale_and_missing_candles():
    """Adversarial 2: Stale market data triggers risk rejection; missing candles fail validation."""
    risk_engine = RiskEngine()
    candidate = TradeCandidate(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="RELIANCE",
        direction=CandidateDirection.LONG,
        entry_price=2500.0,
        stop_price=2450.0,
        policy_version="POL_V1",
    )

    # Stale/invalid market data
    risk_in = RiskInput(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="RELIANCE",
        candidate=candidate,
        available_equity=500_000.0,
        day_start_equity=500_000.0,
        market_data_valid=False,  # Stale data flag
    )
    assessment = risk_engine.evaluate(risk_in)
    assert assessment.decision.status is RiskDecisionStatus.REJECTED
    assert assessment.decision.reason_code is RiskReasonCode.STALE_MARKET_DATA

    # Missing required columns in backtest frame
    engine = HistoricalBacktestEngine()
    broken_df = pd.DataFrame([{"timestamp": pd.Timestamp("2026-08-03 09:30:00+05:30"), "symbol": "RELIANCE"}])
    with pytest.raises(ValueError, match="missing required columns"):
        engine.run(broken_df)


def test_h04_adversarial_3_nan_and_infinite_values():
    """Adversarial 3: NaN or infinite values must fail closed at boundaries."""
    df = pd.read_parquet(HISTORICAL_DATASET_PATH)
    sample = df.iloc[:5].copy()
    sample.loc[0, "close"] = float("nan")

    engine = HistoricalBacktestEngine()
    with pytest.raises(ValueError, match="prices must be positive and numeric"):
        engine.run(sample)

    # Non-finite equity in VirtualAccountSnapshot
    with pytest.raises(ValueError, match="equity must be finite"):
        VirtualAccountSnapshot(
            timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
            equity=float("inf"),
            realized_pnl=0.0,
            unrealized_pnl=0.0,
            gross_exposure=0.0,
            open_positions=0,
        )


def test_h04_adversarial_4_warmup_and_lookahead_leakage():
    """Adversarial 4: Prevent lookahead leakage and enforce warmup/confidence gates."""
    from backtesting.engine import StrategyEngine
    strat_engine = StrategyEngine()

    # 1. Lookahead: prediction timestamp from the future must raise ValueError
    pred_mock = MagicMock()
    pred_mock.timestamp = pd.Timestamp("2026-08-03 09:35:00+05:30")  # 5 min in the future
    pred_mock.symbol = "RELIANCE"
    pred_mock.prediction_class = "TRENDING_UP"
    pred_mock.probability = 0.80
    pred_mock.margin = 0.20
    strat_in_future = StrategyInput(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="RELIANCE",
        decision_features={
            "vwap_distance_pct": 0.5,
            "rvol_20": 1.5,
            "higher_high": True,
            "higher_low": True,
            "lower_high": False,
            "lower_low": False,
        },
        regime="TRENDING_UP",
        regime_probability=0.75,
        prediction=pred_mock,
        versions={"strategy": "V1", "feature": "V1"},
    )
    with pytest.raises(ValueError, match="prediction cannot be from the future"):
        strat_engine.decide(strat_in_future)

    # 2. Warm-up / low confidence regime: regime probability below threshold
    strat_in_low_conf = StrategyInput(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="RELIANCE",
        decision_features={
            "vwap_distance_pct": 0.5,
            "rvol_20": 1.5,
            "higher_high": True,
            "higher_low": True,
            "lower_high": False,
            "lower_low": False,
        },
        regime="TRENDING_UP",
        regime_probability=0.40,  # Below 0.55 min
        versions={"strategy": "V1", "feature": "V1"},
    )
    decision, _ = strat_engine.decide(strat_in_low_conf)
    assert decision.direction is StrategyDirection.NO_TRADE
    assert decision.primary_reason is NoTradeReason.REGIME_CONFIDENCE_TOO_LOW


def test_h04_adversarial_5_position_and_exposure_limits():
    """Adversarial 5: Risk engine strictly enforces position count and gross exposure limits."""
    risk_engine = RiskEngine(
        config=RiskConfig(
            max_open_positions=1,
            max_gross_exposure=0.50,  # 50% max gross exposure
        )
    )
    candidate = TradeCandidate(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="RELIANCE",
        direction=CandidateDirection.LONG,
        entry_price=2500.0,
        stop_price=2450.0,
        policy_version="POL_V1",
    )

    # 1. Max open positions reached
    risk_in = RiskInput(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="RELIANCE",
        candidate=candidate,
        available_equity=500_000.0,
        day_start_equity=500_000.0,
        open_positions=1,  # Already at limit
    )
    assessment = risk_engine.evaluate(risk_in)
    assert assessment.decision.status is RiskDecisionStatus.REJECTED
    assert assessment.decision.reason_code is RiskReasonCode.MAX_OPEN_POSITIONS

    # 2. Duplicate symbol already open
    risk_in_dup = RiskInput(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="RELIANCE",
        candidate=candidate,
        available_equity=500_000.0,
        day_start_equity=500_000.0,
        symbol_already_open=True,
    )
    assessment_dup = risk_engine.evaluate(risk_in_dup)
    assert assessment_dup.decision.status is RiskDecisionStatus.REJECTED
    assert assessment_dup.decision.reason_code is RiskReasonCode.DUPLICATE_SYMBOL

    # 3. Gross exposure limit exceeded
    risk_in_exp = RiskInput(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="RELIANCE",
        candidate=candidate,
        available_equity=500_000.0,
        day_start_equity=500_000.0,
        gross_exposure=245_000.0,  # Adding 50 shares * 2500 = 125,000 pushes gross to 370k > 250k cap
    )
    assessment_exp = risk_engine.evaluate(risk_in_exp)
    assert assessment_exp.decision.status is RiskDecisionStatus.REJECTED
    assert assessment_exp.decision.reason_code is RiskReasonCode.MAX_GROSS_EXPOSURE


def test_h04_adversarial_6_cash_starvation():
    """Adversarial 6: Insufficient capital floors sizing to zero, rejecting order."""
    risk_engine = RiskEngine()
    candidate = TradeCandidate(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="RELIANCE",
        direction=CandidateDirection.LONG,
        entry_price=2500.0,
        stop_price=2450.0,  # 50 pt stop
        policy_version="POL_V1",
    )

    # Available equity = 100. 0.5% risk budget = 0.50. Stop distance = 50. Size = 0.01 -> floors to 0
    risk_in = RiskInput(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="RELIANCE",
        candidate=candidate,
        available_equity=100.0,
        day_start_equity=100.0,
    )
    assessment = risk_engine.evaluate(risk_in)
    assert assessment.decision.status is RiskDecisionStatus.REJECTED
    assert assessment.decision.reason_code is RiskReasonCode.ZERO_POSITION_SIZE


def test_h04_adversarial_7_rejected_and_resized_orders():
    """Adversarial 7: Gross exposure limit resizes order when allow_resize=True; blocks when False."""
    candidate = TradeCandidate(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="RELIANCE",
        direction=CandidateDirection.LONG,
        entry_price=2500.0,
        stop_price=2450.0,
        policy_version="POL_V1",
    )
    risk_in = RiskInput(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="RELIANCE",
        candidate=candidate,
        available_equity=500_000.0,
        day_start_equity=500_000.0,
    )

    # 1. Without allow_resize (default): gross exposure > 20% cap rejects order
    risk_engine_strict = RiskEngine(
        config=RiskConfig(
            risk_per_trade=0.01,
            max_gross_exposure=0.20,  # 100,000 max gross cap
            allow_resize=False,
        )
    )
    assessment_strict = risk_engine_strict.evaluate(risk_in)
    assert assessment_strict.decision.status is RiskDecisionStatus.REJECTED
    assert assessment_strict.decision.reason_code is RiskReasonCode.MAX_GROSS_EXPOSURE

    # 2. With allow_resize=True: resizes quantity to fit within 100,000 cap (40 shares)
    risk_engine_resizing = RiskEngine(
        config=RiskConfig(
            risk_per_trade=0.01,
            max_gross_exposure=0.20,  # 100,000 max gross cap
            allow_resize=True,
        )
    )
    assessment_resizing = risk_engine_resizing.evaluate(risk_in)
    assert assessment_resizing.decision.status is RiskDecisionStatus.APPROVED
    assert assessment_resizing.decision.resized is True
    assert assessment_resizing.decision.reason_code is RiskReasonCode.RESIZED
    assert assessment_resizing.position_size == 40.0
    assert assessment_resizing.decision.approved_quantity == 40.0


def test_h04_adversarial_8_replay_restart_idempotency():
    """Adversarial 8: Replay restart produces identical outcomes and deterministic fingerprint."""
    df = pd.read_parquet(HISTORICAL_DATASET_PATH)
    sample = df.iloc[:200].copy()

    engine_a = HistoricalBacktestEngine()
    result_a = engine_a.run(sample)

    engine_b = HistoricalBacktestEngine()
    result_b = engine_b.run(sample)

    assert result_a.fingerprint == result_b.fingerprint
    assert result_a.completed_trades == result_b.completed_trades
    assert result_a.net_pnl == result_b.net_pnl
    assert len(result_a.steps) == len(result_b.steps)


def test_h04_adversarial_9_provenance_and_fingerprint_mismatch():
    """Adversarial 9: Tampering with a single data point changes artifact fingerprint."""
    df = pd.read_parquet(HISTORICAL_DATASET_PATH)
    sample_clean = df.iloc[:50].copy()
    sample_tampered = sample_clean.copy()
    sample_tampered.loc[10, "close"] = float(sample_tampered.loc[10, "close"]) + 0.05

    engine_clean = HistoricalBacktestEngine()
    res_clean = engine_clean.run(sample_clean)

    engine_tampered = HistoricalBacktestEngine()
    res_tampered = engine_tampered.run(sample_tampered)

    assert res_clean.fingerprint != res_tampered.fingerprint


def test_h04_adversarial_10_live_execution_lock_fails_closed(monkeypatch):
    """Adversarial 10: Enabling live broker execution fails doctor safety gate immediately."""
    from deploy_local.doctor import build_report

    # Verify normal observation-only state passes doctor
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false")
    report = build_report()
    assert report["status"] == "PASS"

    # Adversarial: attempt to set live broker enabled = true
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
    report_adversarial = build_report()
    assert report_adversarial["status"] == "BLOCKED"
    assert any("STOCK_BOT_LIVE_BROKER_ENABLED must remain false" in f for f in report_adversarial["failures"])


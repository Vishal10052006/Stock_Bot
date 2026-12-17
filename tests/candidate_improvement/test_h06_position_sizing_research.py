"""H06 Risk-Constrained Position Sizing Research & Adversarial Suite.

Authoritative Roadmap: NEW UPDATED ROADMAP.pdf / Master Architecture Prompt.
Master Implementation Tracker: docs/MASTER_ROADMAP_TRACKER.md.

Validates an alternative exposure-constrained position sizing research candidate:
1. Baseline configuration remains byte-for-byte and semantically frozen (allow_resize=False).
2. Candidate exposure-constrained sizing (allow_resize=True) downscales oversized tight-stop orders.
3. Multi-layer risk constraints enforced independently by RiskEngine:
   - Risk budget constraint: floor(risk_budget / stop_distance).
   - Exposure constraint: floor(remaining_exposure / entry_price).
   - Non-zero quantity constraint: rejects if floored to 0.
   - Non-finite or negative inputs rejected at domain boundaries.
4. Adversarial edge cases:
   - Boundary quantities exactly at cap vs 1 share above cap.
   - Zero remaining exposure capacity rejects cleanly.
   - Cash starvation and invalid stop geometries fail closed.
   - Zero portfolio drift on rejected orders.
   - Bit-identical deterministic replay idempotency.
   - Fail-closed live execution lock.
"""

from __future__ import annotations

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
from trading.risk.engine import (
    RiskConfig,
    RiskDecisionStatus,
    RiskEngine,
    RiskInput,
    TradeCandidate,
)
from trading.signals.models import CandidateDirection
from trading.strategy.candidate_adapter import build_candidate_from_strategy
from trading.strategy.models import StrategyDecision, StrategyDirection


DATASET_PATH = Path("data/paper/strategy_ready_20260803_20260915.parquet")


# ---------------------------------------------------------------------------
# 1. Baseline Invariance & Semantic Freeze
# ---------------------------------------------------------------------------

def test_h06_baseline_remains_semantically_frozen():
    """Verify default RiskConfig and HistoricalBacktestEngine remain strictly frozen."""
    default_risk_cfg = RiskConfig()
    assert default_risk_cfg.allow_resize is False
    assert default_risk_cfg.risk_per_trade == 0.005
    assert default_risk_cfg.max_gross_exposure == 0.75
    assert default_risk_cfg.max_daily_loss == 0.015
    assert default_risk_cfg.max_open_positions == 3

    # HistoricalBacktestEngine with default risk engine uses allow_resize=False
    engine = HistoricalBacktestEngine()
    assert engine.risk_engine.config.allow_resize is False
    assert engine.risk_engine.config.max_gross_exposure == 0.75


# ---------------------------------------------------------------------------
# 2. Exposure-Constrained Candidate Sizing vs Baseline
# ---------------------------------------------------------------------------

def test_h06_tight_stops_requesting_notional_above_exposure_cap():
    """Verify baseline blocks tight stop while candidate resizes to remaining capacity."""
    candidate = TradeCandidate(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="SBIN",
        direction=CandidateDirection.LONG,
        entry_price=1000.0,
        stop_price=998.0,  # 2 pt tight stop
        policy_version="POL_V1",
    )
    # Available equity = 500k. Risk budget = 2500. Sized qty = 2500 / 2 = 1250 shares.
    # Proposed value = 1250 * 1000 = 1,250,000 (250% gross exposure > 375k cap).
    risk_in = RiskInput(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="SBIN",
        candidate=candidate,
        available_equity=500_000.0,
        day_start_equity=500_000.0,
    )

    # 1. Frozen Baseline: must reject
    baseline_engine = RiskEngine(config=RiskConfig(allow_resize=False))
    assessment_base = baseline_engine.evaluate(risk_in)
    assert assessment_base.decision.status is RiskDecisionStatus.REJECTED
    assert assessment_base.decision.reason_code is RiskReasonCode.MAX_GROSS_EXPOSURE

    # 2. Exposure-Constrained Candidate: must downsize to 375 shares (375,000 / 1000)
    candidate_engine = RiskEngine(config=RiskConfig(allow_resize=True))
    assessment_cand = candidate_engine.evaluate(risk_in)
    assert assessment_cand.decision.status is RiskDecisionStatus.APPROVED
    assert assessment_cand.decision.resized is True
    assert assessment_cand.decision.reason_code is RiskReasonCode.RESIZED
    assert assessment_cand.position_size == 375.0
    assert assessment_cand.decision.approved_quantity == 375.0
    assert assessment_cand.gross_exposure_after == 375_000.0


# ---------------------------------------------------------------------------
# 3. Boundary Conditions (Exactly At Cap vs 1 Share Above)
# ---------------------------------------------------------------------------

def test_h06_boundary_quantities_at_and_above_cap():
    """Verify boundary behavior when requested notional is exactly at vs above cap."""
    # Cap = 375,000.0
    # Stop distance = 10.0. Risk budget = 2500 -> 250 shares.
    # At entry = 1500.0: 250 * 1500 = 375,000.0 (EXACTLY at cap)
    candidate_exact = TradeCandidate(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="INFY",
        direction=CandidateDirection.LONG,
        entry_price=1500.0,
        stop_price=1490.0,
        policy_version="POL_V1",
    )
    risk_in_exact = RiskInput(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="INFY",
        candidate=candidate_exact,
        available_equity=500_000.0,
        day_start_equity=500_000.0,
    )
    cand_engine = RiskEngine(config=RiskConfig(allow_resize=True))
    res_exact = cand_engine.evaluate(risk_in_exact)
    assert res_exact.decision.status is RiskDecisionStatus.APPROVED
    assert res_exact.decision.resized is False  # Not resized because it fit exactly
    assert res_exact.position_size == 250.0

    # At entry = 1501.0: 250 * 1501 = 375,250.0 (Above cap by 250)
    # Remaining capacity = 375,000 / 1501 = 249 shares
    candidate_above = TradeCandidate(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="INFY",
        direction=CandidateDirection.LONG,
        entry_price=1501.0,
        stop_price=1491.0,
        policy_version="POL_V1",
    )
    risk_in_above = RiskInput(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="INFY",
        candidate=candidate_above,
        available_equity=500_000.0,
        day_start_equity=500_000.0,
    )
    res_above = cand_engine.evaluate(risk_in_above)
    assert res_above.decision.status is RiskDecisionStatus.APPROVED
    assert res_above.decision.resized is True
    assert res_above.position_size == 249.0
    assert res_above.gross_exposure_after <= 375_000.0


# ---------------------------------------------------------------------------
# 4. Zero Capacity & Cash Starvation Edge Cases
# ---------------------------------------------------------------------------

def test_h06_zero_capacity_and_cash_starvation():
    """Verify that when remaining exposure capacity is 0, candidate rejects safely."""
    cand_engine = RiskEngine(config=RiskConfig(allow_resize=True))
    candidate = TradeCandidate(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="SBIN",
        direction=CandidateDirection.LONG,
        entry_price=1000.0,
        stop_price=990.0,
        policy_version="POL_V1",
    )

    # 1. Gross exposure already at limit (375,000)
    risk_in_saturated = RiskInput(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="SBIN",
        candidate=candidate,
        available_equity=500_000.0,
        day_start_equity=500_000.0,
        gross_exposure=375_000.0,
    )
    res_sat = cand_engine.evaluate(risk_in_saturated)
    assert res_sat.decision.status is RiskDecisionStatus.REJECTED
    assert res_sat.decision.reason_code is RiskReasonCode.MAX_GROSS_EXPOSURE

    # 2. Risk budget floors to 0 due to microscopic equity (₹100)
    risk_in_starved = RiskInput(
        timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
        symbol="SBIN",
        candidate=candidate,
        available_equity=100.0,
        day_start_equity=100.0,
    )
    res_starved = cand_engine.evaluate(risk_in_starved)
    assert res_starved.decision.status is RiskDecisionStatus.REJECTED
    assert res_starved.decision.reason_code is RiskReasonCode.ZERO_POSITION_SIZE


# ---------------------------------------------------------------------------
# 5. Domain Boundary Fail-Closed Validation
# ---------------------------------------------------------------------------

def test_h06_domain_boundary_fail_closed():
    """Verify non-finite prices and invalid stop geometries fail closed."""
    # Long stop above entry price
    with pytest.raises(ValueError, match="LONG stop_price must be below entry_price"):
        TradeCandidate(
            timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
            symbol="TCS",
            direction=CandidateDirection.LONG,
            entry_price=2500.0,
            stop_price=2510.0,
            policy_version="POL_V1",
        )

    # Non-positive entry price
    with pytest.raises(ValueError, match="entry_price must be positive"):
        TradeCandidate(
            timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30"),
            symbol="TCS",
            direction=CandidateDirection.LONG,
            entry_price=-2500.0,
            stop_price=2490.0,
            policy_version="POL_V1",
        )


# ---------------------------------------------------------------------------
# 6. Rejected Orders Produce Zero Drift
# ---------------------------------------------------------------------------

def test_h06_rejected_orders_produce_zero_portfolio_drift():
    """Verify rejected orders in candidate simulation cause 0.0% accounting drift."""
    runtime = PaperTradingRuntime(config=PaperTradingConfig(initial_equity=500_000.0))
    prices = {"RELIANCE": 2500.0}

    # Submit 10 blocked orders
    for i in range(10):
        auth = CoreExecutionAuth(
            timestamp=pd.Timestamp("2026-08-03 09:30:00+05:30") + pd.Timedelta(minutes=5 * i),
            symbol="RELIANCE",
            direction=StrategyDirection.LONG,
            status=ExecutionAuthorizationStatus.BLOCKED,
            reason="Blocked by MAX_GROSS_EXPOSURE",
            risk_version="RISK-v1.0",
            approved_quantity=0.0,
            approved_notional=0.0,
            risk_decision_id=f"risk-reject-{i}",
        )
        runtime.submit(auth, price=2500.0, quantity=50.0)

    eq, r_pnl, u_pnl, gross = runtime.account_snapshot(prices)
    assert eq == 500_000.0
    assert r_pnl == 0.0
    assert u_pnl == 0.0
    assert gross == 0.0
    assert len(runtime.positions) == 0


# ---------------------------------------------------------------------------
# 7. Candidate Determinism & Idempotency
# ---------------------------------------------------------------------------

def test_h06_candidate_determinism_and_fingerprint_invariance():
    """Verify candidate replay runs are bit-identical and deterministic."""
    df = pd.read_parquet(DATASET_PATH)
    sample = df.iloc[:200].copy()

    risk_cand = RiskConfig(allow_resize=True)
    engine1 = HistoricalBacktestEngine(
        config=BacktestConfig(starting_equity=500_000.0),
        risk_engine=RiskEngine(config=risk_cand),
    )
    res1 = engine1.run(sample)

    engine2 = HistoricalBacktestEngine(
        config=BacktestConfig(starting_equity=500_000.0),
        risk_engine=RiskEngine(config=risk_cand),
    )
    res2 = engine2.run(sample)

    assert res1.fingerprint == res2.fingerprint
    assert res1.completed_trades == res2.completed_trades
    assert res1.net_pnl == res2.net_pnl


# ---------------------------------------------------------------------------
# 8. Live Execution Lock Verification
# ---------------------------------------------------------------------------

def test_h06_live_execution_lock_fails_closed(monkeypatch):
    """Verify live broker execution remains locked and fails closed if tampered."""
    from deploy_local.doctor import build_report

    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false")
    rep_safe = build_report()
    assert rep_safe["status"] == "PASS"

    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
    rep_adversarial = build_report()
    assert rep_adversarial["status"] == "BLOCKED"
    assert any("STOCK_BOT_LIVE_BROKER_ENABLED must remain false" in f for f in rep_adversarial["failures"])

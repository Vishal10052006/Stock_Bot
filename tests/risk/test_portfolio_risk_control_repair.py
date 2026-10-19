"""Deterministic regression tests for portfolio risk-control repair (Phase 11.3B).

Validates:
1. Three simultaneous ₹74,000 requests under a ₹75,000 aggregate cap.
2. Pending position-slot reservations (max_open_positions).
3. Fill-price gaps that exceed available capacity.
4. Reservation release on cancellation and overnight expiry.
5. Daily trade-entry capacity across simultaneous pending orders (max_trades_per_day).
6. No double-counting during pending-to-filled transitions.
7. Existing baseline risk behavior and quantity-step constraints (allow_resize=False).
8. Auditor detection of aggregate exposure violations even when single orders are under cap.
"""

from __future__ import annotations

import pandas as pd
import pytest

from backtesting.engine import (
    BacktestConfig,
    BacktestResult,
    BacktestStep,
    HistoricalBacktestEngine,
)
from execution.trading_execution import ExecutionAuthorization, ExecutionAuthorizationStatus
from paper.runtime import PaperOrder, PaperOrderStatus
from trading.risk import (
    RiskAction,
    RiskConfig,
    RiskDecision,
    RiskDecisionStatus,
    RiskEngine,
    RiskReasonCode,
    audit_aggregate_portfolio_invariants,
    make_resized_candidate_risk_config,
)
from trading.strategy.models import StrategyDecision, StrategyDirection


def _row(
    timestamp: str,
    *,
    symbol: str = "ITC",
    open: float | None = None,
    close: float = 100.0,
    high: float | None = None,
    low: float | None = None,
    regime: str = "TREND_UP",
    regime_probability: float = 0.90,
    vwap_distance_pct: float = 1.0,
    rvol_20: float = 1.5,
    higher_high: bool = True,
    higher_low: bool = True,
    lower_low: bool = False,
    lower_high: bool = False,
    atr_14: float = 10.0,
    support_20: float | None = None,
    resistance_20: float | None = None,
    volume: float = 10_000_000.0,
) -> dict:
    if open is None:
        open = close
    if high is None:
        high = max(open, close)
    if low is None:
        low = min(open, close)
    if support_20 is None:
        support_20 = close - 2.0
    if resistance_20 is None:
        resistance_20 = close + 2.0

    return {
        "timestamp": timestamp,
        "symbol": symbol,
        "open": open,
        "close": close,
        "high": high,
        "low": low,
        "regime": regime,
        "regime_probability": regime_probability,
        "vwap_distance_pct": vwap_distance_pct,
        "rvol_20": rvol_20,
        "higher_high": higher_high,
        "higher_low": higher_low,
        "lower_low": lower_low,
        "lower_high": lower_high,
        "atr_14": atr_14,
        "support_20": support_20,
        "resistance_20": resistance_20,
        "volume": volume,
    }


# =========================================================================
# 1. Three Simultaneous Requests under ₹75k Aggregate Cap
# =========================================================================


def test_three_simultaneous_requests_under_aggregate_cap() -> None:
    """Under allow_resize=True, three concurrent ₹74,000 requests are properly capped.

    SYM_A: approved for ₹74,000 (100 shares at ₹740).
    SYM_B: resized down to ₹740 (1 share) to fit remaining ₹1,000 headroom.
    SYM_C: rejected with MAX_GROSS_EXPOSURE (₹0 remaining headroom).
    Aggregate exposure never exceeds ₹75,000.
    """
    engine = HistoricalBacktestEngine(
        risk_engine=RiskEngine(make_resized_candidate_risk_config()),
    )
    # Candle 1: Signals generated for all 3 symbols on bar 1 close
    # Candle 2: Orders execute at bar 2 open
    # Candle 3: Positions held
    rows = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", symbol="SYM_A", close=740.0, support_20=735.0),
        _row("2026-01-01 09:15:00+05:30", symbol="SYM_B", close=740.0, support_20=735.0),
        _row("2026-01-01 09:15:00+05:30", symbol="SYM_C", close=740.0, support_20=735.0),
        _row("2026-01-01 09:20:00+05:30", symbol="SYM_A", open=740.0, close=741.0),
        _row("2026-01-01 09:20:00+05:30", symbol="SYM_B", open=740.0, close=741.0),
        _row("2026-01-01 09:20:00+05:30", symbol="SYM_C", open=740.0, close=741.0),
        _row("2026-01-01 09:25:00+05:30", symbol="SYM_A", open=741.0, close=741.0),
        _row("2026-01-01 09:25:00+05:30", symbol="SYM_B", open=741.0, close=741.0),
        _row("2026-01-01 09:25:00+05:30", symbol="SYM_C", open=741.0, close=741.0),
    ])

    result = engine.run(rows)

    # Check step 0 decisions on candle 1 close
    step_a_c1 = [s for s in result.steps if s.symbol == "SYM_A" and s.timestamp == pd.Timestamp("2026-01-01 09:15:00+05:30")][0]
    step_b_c1 = [s for s in result.steps if s.symbol == "SYM_B" and s.timestamp == pd.Timestamp("2026-01-01 09:15:00+05:30")][0]
    step_c_c1 = [s for s in result.steps if s.symbol == "SYM_C" and s.timestamp == pd.Timestamp("2026-01-01 09:15:00+05:30")][0]

    assert step_a_c1.risk.status.value == "APPROVED"
    assert step_a_c1.risk.approved_quantity == 100.0
    assert step_a_c1.risk.approved_notional == 74_000.0

    assert step_b_c1.risk.status.value == "APPROVED"
    assert step_b_c1.risk.resized is True
    assert step_b_c1.risk.approved_quantity == 1.0  # 1 share * 740 = 740 <= 1000 headroom
    assert step_b_c1.risk.approved_notional == 740.0

    assert step_c_c1.risk.status.value == "REJECTED"
    assert step_c_c1.risk.reason_code is RiskReasonCode.MAX_GROSS_EXPOSURE

    # Check execution at candle 2 open
    assert len(result.orders) == 2
    executed_symbols = {o.symbol for o in result.orders}
    assert executed_symbols == {"SYM_A", "SYM_B"}

    # Aggregate exposure audit
    audit = audit_aggregate_portfolio_invariants(result, max_gross_exposure_limit=75_000.0)
    assert audit.passed is True
    assert audit.gross_exposure_violations == 0
    assert audit.peak_aggregate_gross_exposure <= 75_000.0


# =========================================================================
# 2. Pending Position-Slot Reservations (max_open_positions)
# =========================================================================


def test_pending_position_slot_reservations() -> None:
    """When max_open_positions=2, pending orders reserve position slots.

    The third concurrent signal must be rejected with MAX_OPEN_POSITIONS.
    """
    engine = HistoricalBacktestEngine(
        risk_engine=RiskEngine(RiskConfig(max_open_positions=2, allow_resize=True)),
    )
    rows = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", symbol="SYM_A", close=100.0, support_20=98.0),
        _row("2026-01-01 09:15:00+05:30", symbol="SYM_B", close=100.0, support_20=98.0),
        _row("2026-01-01 09:15:00+05:30", symbol="SYM_C", close=100.0, support_20=98.0),
        _row("2026-01-01 09:20:00+05:30", symbol="SYM_A", open=100.0, close=100.0),
        _row("2026-01-01 09:20:00+05:30", symbol="SYM_B", open=100.0, close=100.0),
        _row("2026-01-01 09:20:00+05:30", symbol="SYM_C", open=100.0, close=100.0),
        _row("2026-01-01 09:25:00+05:30", symbol="SYM_A", open=100.0, close=100.0),
        _row("2026-01-01 09:25:00+05:30", symbol="SYM_B", open=100.0, close=100.0),
        _row("2026-01-01 09:25:00+05:30", symbol="SYM_C", open=100.0, close=100.0),
    ])

    result = engine.run(rows)

    c1_steps = {s.symbol: s for s in result.steps if s.timestamp == pd.Timestamp("2026-01-01 09:15:00+05:30")}
    assert c1_steps["SYM_A"].risk.status.value == "APPROVED"
    assert c1_steps["SYM_B"].risk.status.value == "APPROVED"
    assert c1_steps["SYM_C"].risk.status.value == "REJECTED"
    assert c1_steps["SYM_C"].risk.reason_code is RiskReasonCode.MAX_OPEN_POSITIONS

    assert len(result.orders) == 2
    audit = audit_aggregate_portfolio_invariants(result, max_open_positions_limit=2)
    assert audit.passed is True
    assert audit.position_count_violations == 0


# =========================================================================
# 3. Fill-Price Gap Exceeding Available Capacity
# =========================================================================


def test_fill_price_gap_exceeds_available_capacity() -> None:
    """When candle k+1 gaps up, pre-fill revalidation cancels order if capacity breached."""
    engine = HistoricalBacktestEngine(
        risk_engine=RiskEngine(RiskConfig(max_gross_exposure=0.75, allow_resize=True)),
    )
    # Entry at 100.0 with 749 shares -> notional ₹74,900 on 100k account (cap ₹75,000)
    # Next bar gaps up to 105.0 -> fill notional = 749 * 105 * 1.0005 = ~78,684 > 75,000 cap
    rows = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0, support_20=99.33244),
        _row("2026-01-01 09:20:00+05:30", open=105.0, close=105.0, regime="RANGE"),
        _row("2026-01-01 09:25:00+05:30", open=105.0, close=105.0, regime="RANGE"),
    ])

    result = engine.run(rows)

    # Order must be cancelled at fill time due to gap breach
    assert len(result.orders) == 0
    assert len(result.cancellations) == 1
    cancellation = result.cancellations[0]
    assert cancellation["reason"] == "GROSS_EXPOSURE_CAPACITY_EXCEEDED"
    assert "exceeds limit" in str(cancellation["detail"])


# =========================================================================
# 4. Reservation Release on Cancellation and Overnight Expiry
# =========================================================================


def test_reservation_released_on_cancellation_and_overnight_expiry() -> None:
    """Pending reservation must be released upon cancellation/expiry, restoring headroom."""
    engine = HistoricalBacktestEngine(
        risk_engine=RiskEngine(RiskConfig(max_gross_exposure=0.75, allow_resize=True)),
    )
    # Day 1: Order queued at 15:15 with notional ~₹74,000
    # Day 1 15:20 (session end): order cancelled via SESSION_END_PROHIBITED
    # Reservation released immediately.
    # Day 2 09:20: new signal for SYM_B observes fully restored headroom and executes
    rows = pd.DataFrame([
        _row("2026-01-01 15:15:00+05:30", symbol="SYM_A", close=740.0, support_20=735.0),
        _row("2026-01-01 15:20:00+05:30", symbol="SYM_A", open=740.0, close=740.0, regime="RANGE"),
        _row("2026-01-02 09:15:00+05:30", symbol="SYM_A", open=740.0, close=740.0, regime="RANGE"),
        _row("2026-01-02 09:20:00+05:30", symbol="SYM_B", close=740.0, support_20=735.0, regime="TREND_UP"),
        _row("2026-01-02 09:25:00+05:30", symbol="SYM_B", open=740.0, close=740.0),
        _row("2026-01-02 09:30:00+05:30", symbol="SYM_B", open=740.0, close=740.0),
    ])

    result = engine.run(rows)

    # Day 1 order was cancelled at session end
    cancelled = [c for c in result.cancellations if c["reason"] == "SESSION_END_PROHIBITED"]
    assert len(cancelled) == 1
    assert cancelled[0]["symbol"] == "SYM_A"

    # Day 2 order for SYM_B must be approved for full ₹74,000 notional and filled
    step_b = [s for s in result.steps if s.symbol == "SYM_B" and s.timestamp == pd.Timestamp("2026-01-02 09:20:00+05:30")][0]
    assert step_b.risk.status.value == "APPROVED"
    assert step_b.risk.approved_notional == 74_000.0
    assert len(result.orders) == 1
    assert result.orders[0].symbol == "SYM_B"


# =========================================================================
# 5. Daily Trade-Entry Capacity Across Simultaneous Pending Orders
# =========================================================================


def test_daily_trade_entry_capacity_across_simultaneous_pending_orders() -> None:
    """When max_trades_per_day=2, pending orders consume daily entry capacity."""
    engine = HistoricalBacktestEngine(
        risk_engine=RiskEngine(RiskConfig(max_trades_per_day=2, allow_resize=True)),
    )
    rows = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", symbol="SYM_A", close=100.0, support_20=98.0),
        _row("2026-01-01 09:15:00+05:30", symbol="SYM_B", close=100.0, support_20=98.0),
        _row("2026-01-01 09:15:00+05:30", symbol="SYM_C", close=100.0, support_20=98.0),
        _row("2026-01-01 09:20:00+05:30", symbol="SYM_A", open=100.0, close=100.0),
        _row("2026-01-01 09:20:00+05:30", symbol="SYM_B", open=100.0, close=100.0),
        _row("2026-01-01 09:20:00+05:30", symbol="SYM_C", open=100.0, close=100.0),
        _row("2026-01-01 09:25:00+05:30", symbol="SYM_A", open=100.0, close=100.0),
        _row("2026-01-01 09:25:00+05:30", symbol="SYM_B", open=100.0, close=100.0),
        _row("2026-01-01 09:25:00+05:30", symbol="SYM_C", open=100.0, close=100.0),
    ])

    result = engine.run(rows)

    c1_steps = {s.symbol: s for s in result.steps if s.timestamp == pd.Timestamp("2026-01-01 09:15:00+05:30")}
    assert c1_steps["SYM_A"].risk.status.value == "APPROVED"
    assert c1_steps["SYM_B"].risk.status.value == "APPROVED"
    assert c1_steps["SYM_C"].risk.status.value == "REJECTED"
    assert c1_steps["SYM_C"].risk.reason_code is RiskReasonCode.MAX_TRADES_REACHED

    audit = audit_aggregate_portfolio_invariants(result, max_trades_per_day_limit=2)
    assert audit.passed is True
    assert audit.daily_trade_violations == 0


# =========================================================================
# 6. No Double-Counting During Pending-to-Filled Transitions
# =========================================================================


def test_no_double_counting_during_pending_to_filled_transition() -> None:
    """Transitioning an order from pending to filled does not double count exposure."""
    engine = HistoricalBacktestEngine(
        risk_engine=RiskEngine(RiskConfig(max_gross_exposure=0.75, allow_resize=True)),
    )
    # Candle 1: SYM_A queued with ~₹50,000 notional (500 / 1.0 = 500 shares * 100 = 50,000)
    # Candle 2: SYM_A fills at open (gross_open becomes 50k, pending becomes 0)
    #           SYM_B signals on candle 2 close with ~₹20,000 notional (fits within remaining 25k)
    rows = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", symbol="SYM_A", close=100.0, support_20=99.0),
        _row("2026-01-01 09:20:00+05:30", symbol="SYM_A", open=100.0, close=100.0),
        _row("2026-01-01 09:20:00+05:30", symbol="SYM_B", close=100.0, support_20=97.5),  # 500 / 2.5 = 200 shares * 100 = 20,000
        _row("2026-01-01 09:25:00+05:30", symbol="SYM_A", open=100.0, close=100.0),
        _row("2026-01-01 09:25:00+05:30", symbol="SYM_B", open=100.0, close=100.0),
        _row("2026-01-01 09:30:00+05:30", symbol="SYM_A", open=100.0, close=100.0),
        _row("2026-01-01 09:30:00+05:30", symbol="SYM_B", open=100.0, close=100.0),
    ])

    result = engine.run(rows)

    # SYM_B at 09:20 should observe exactly 50,000 gross exposure (not 100,000 from double-counting)
    # and be approved without rejection
    step_b = [s for s in result.steps if s.symbol == "SYM_B" and s.timestamp == pd.Timestamp("2026-01-01 09:20:00+05:30")][0]
    assert step_b.risk.status.value == "APPROVED"
    assert step_b.risk.approved_notional in (19_900.0, 20_000.0)

    # Both orders execute
    assert len(result.orders) == 2
    audit = audit_aggregate_portfolio_invariants(result, max_gross_exposure_limit=75_000.0)
    assert audit.passed is True
    assert audit.peak_aggregate_gross_exposure <= 75_000.0


# =========================================================================
# 7. Existing Baseline Risk Behavior Preserved (allow_resize=False)
# =========================================================================


def test_existing_baseline_risk_behavior_preserved() -> None:
    """When allow_resize=False (baseline), concurrent requests exceeding cap are rejected, not resized."""
    baseline_engine = HistoricalBacktestEngine(
        risk_engine=RiskEngine(RiskConfig(allow_resize=False)),
    )
    rows = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", symbol="SYM_A", close=740.0, support_20=735.0),
        _row("2026-01-01 09:15:00+05:30", symbol="SYM_B", close=740.0, support_20=735.0),
        _row("2026-01-01 09:20:00+05:30", symbol="SYM_A", open=740.0, close=740.0),
        _row("2026-01-01 09:20:00+05:30", symbol="SYM_B", open=740.0, close=740.0),
        _row("2026-01-01 09:25:00+05:30", symbol="SYM_A", open=740.0, close=740.0),
        _row("2026-01-01 09:25:00+05:30", symbol="SYM_B", open=740.0, close=740.0),
    ])

    result = baseline_engine.run(rows)

    c1_steps = {s.symbol: s for s in result.steps if s.timestamp == pd.Timestamp("2026-01-01 09:15:00+05:30")}
    assert c1_steps["SYM_A"].risk.status.value == "APPROVED"
    assert c1_steps["SYM_A"].risk.approved_notional == 74_000.0

    # Under baseline allow_resize=False, SYM_B is REJECTED outright (never resized)
    assert c1_steps["SYM_B"].risk.status.value == "REJECTED"
    assert c1_steps["SYM_B"].risk.reason_code is RiskReasonCode.MAX_GROSS_EXPOSURE

    assert len(result.orders) == 1
    assert result.orders[0].symbol == "SYM_A"


# =========================================================================
# 8. Auditor Detection of Aggregate Violations Even When Single Orders Under Cap
# =========================================================================


def test_auditor_detects_aggregate_violations_even_when_single_orders_under_cap() -> None:
    """The aggregate invariant auditor flags a violation if aggregate gross exposure exceeds cap,

    even when every individual order notional is strictly below the limit.
    """
    ts = pd.Timestamp("2026-01-01 09:20:00+05:30")
    dummy_strategy = StrategyDecision(
        timestamp=ts,
        symbol="SYM_A",
        direction=StrategyDirection.LONG,
        strategy_version="STRAT-v1.0",
        rationale="Synthetic test decision",
    )
    dummy_risk_a = RiskDecision(
        timestamp=ts,
        symbol="SYM_A",
        status=RiskDecisionStatus.APPROVED,
        strategy_direction=StrategyDirection.LONG,
        reason="Approved within individual limit",
        reason_code=RiskReasonCode.APPROVED,
        approved_quantity=50.0,
        approved_notional=50_000.0,  # <= ₹75,000 single-order limit
    )
    dummy_risk_b = RiskDecision(
        timestamp=ts,
        symbol="SYM_B",
        status=RiskDecisionStatus.APPROVED,
        strategy_direction=StrategyDirection.LONG,
        reason="Approved within individual limit",
        reason_code=RiskReasonCode.APPROVED,
        approved_quantity=50.0,
        approved_notional=50_000.0,  # <= ₹75,000 single-order limit
    )
    dummy_auth_a = ExecutionAuthorization(
        timestamp=ts,
        symbol="SYM_A",
        direction=StrategyDirection.LONG,
        status=ExecutionAuthorizationStatus.AUTHORIZED,
        reason="Authorized",
        risk_version="RISK-v1.0",
        approved_quantity=50.0,
        approved_notional=50_000.0,
        risk_decision_id="risk-a",
    )
    dummy_auth_b = ExecutionAuthorization(
        timestamp=ts,
        symbol="SYM_B",
        direction=StrategyDirection.LONG,
        status=ExecutionAuthorizationStatus.AUTHORIZED,
        reason="Authorized",
        risk_version="RISK-v1.0",
        approved_quantity=50.0,
        approved_notional=50_000.0,
        risk_decision_id="risk-b",
    )

    # Synthesize BacktestResult where single orders are ₹50k each,
    # but aggregate gross exposure reaches ₹100k (> ₹75k limit)
    synthetic_steps = (
        BacktestStep(
            timestamp=ts,
            symbol="SYM_A",
            price=1000.0,
            strategy=dummy_strategy,
            risk=dummy_risk_a,
            authorization=dummy_auth_a,
            order=None,
            open_positions=1,
            gross_exposure=50_000.0,
        ),
        BacktestStep(
            timestamp=ts,
            symbol="SYM_B",
            price=1000.0,
            strategy=dummy_strategy,
            risk=dummy_risk_b,
            authorization=dummy_auth_b,
            order=None,
            open_positions=2,
            gross_exposure=100_000.0,  # Aggregate breach: ₹100,000 > ₹75,000!
        ),
    )

    synthetic_result = BacktestResult(
        steps=synthetic_steps,
        outcomes=(),
    )

    audit = audit_aggregate_portfolio_invariants(
        synthetic_result,
        max_gross_exposure_limit=75_000.0,
        max_open_positions_limit=3,
    )

    # Single order check must pass (both orders are 50k <= 75k)
    assert audit.single_order_exposure_violations == 0
    # Aggregate check must FAIL
    assert audit.gross_exposure_violations == 1
    assert audit.peak_aggregate_gross_exposure == 100_000.0
    assert audit.passed is False
    assert any("Aggregate gross exposure breach" in d for d in audit.details)


# =========================================================================
# 9. Phase 11.3D: Fill-Time Stop-Risk Enforcement & Evidence Persistence Tests
# =========================================================================


def test_fill_time_stop_risk_long_opening_gap_breach() -> None:
    """A LONG order whose opening gap pushes effective stop risk above the limit fails closed."""
    engine = HistoricalBacktestEngine()
    # Candle 1 close: 100.0, stop: 98.0, stop distance = 2.0. Sized for Q = 250 (nominal risk ₹500).
    # Candle 2 open: 101.0 (adverse opening gap of 1.0). Fill price = 101.05. Effective stop risk = 250 * 3.05 = ₹762.50 > ₹512.50 limit.
    rows = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0, support_20=98.0),
        _row("2026-01-01 09:20:00+05:30", open=101.0, close=101.0),
        _row("2026-01-01 09:25:00+05:30", open=101.0, close=101.0),
    ])

    result = engine.run(rows)

    # Order must not fill
    assert len(result.orders) == 0
    assert result.completed_trades == 0

    # Cancellation must be recorded
    cancelled = [c for c in result.cancellations if c["reason"] == "STOP_RISK_CAPACITY_EXCEEDED"]
    assert len(cancelled) == 1
    assert cancelled[0]["symbol"] == "ITC"
    assert "exceeds limit" in str(cancelled[0]["detail"])


def test_fill_time_stop_risk_short_opening_gap_breach() -> None:
    """A SHORT order whose opening gap pushes effective stop risk above the limit fails closed."""
    engine = HistoricalBacktestEngine()
    # Candle 1 close: 100.0, stop: 102.0. Direction: SHORT. Sized for Q = 250 (nominal risk ₹500).
    # Candle 2 open: 97.0 (adverse gap for short entry away from stop). Fill price ~ 96.95. Stop distance = 102 - 96.95 = 5.05.
    # Effective stop risk = 250 * 5.05 = ₹1262.50 > ₹512.50.
    rows = pd.DataFrame([
        _row(
            "2026-01-01 09:15:00+05:30",
            close=100.0,
            resistance_20=102.0,
            regime="TREND_DOWN",
            vwap_distance_pct=-1.0,
            lower_low=True,
            lower_high=True,
            higher_high=False,
            higher_low=False,
        ),
        _row(
            "2026-01-01 09:20:00+05:30",
            open=97.0,
            close=97.0,
            regime="TREND_DOWN",
            vwap_distance_pct=-1.0,
            lower_low=True,
            lower_high=True,
            higher_high=False,
            higher_low=False,
        ),
        _row(
            "2026-01-01 09:25:00+05:30",
            open=97.0,
            close=97.0,
            regime="TREND_DOWN",
            vwap_distance_pct=-1.0,
            lower_low=True,
            lower_high=True,
            higher_high=False,
            higher_low=False,
        ),
    ])

    result = engine.run(rows)

    # Order must not fill
    assert len(result.orders) == 0
    assert result.completed_trades == 0

    # Cancellation must be recorded with STOP_RISK_CAPACITY_EXCEEDED
    cancelled = [c for c in result.cancellations if c["reason"] == "STOP_RISK_CAPACITY_EXCEEDED"]
    assert len(cancelled) == 1
    assert cancelled[0]["symbol"] == "ITC"
    assert "exceeds limit" in str(cancelled[0]["detail"])


def test_fill_time_stop_risk_boundary_exact_match_and_excess() -> None:
    """An opening gap that leaves effective risk exactly at or within boundary fills; exceeding by epsilon fails closed."""
    # Case A: Exactly at 0-gap boundary (open == close) -> fills
    engine_pass = HistoricalBacktestEngine()
    rows_pass = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0, support_20=98.0),
        _row("2026-01-01 09:20:00+05:30", open=100.0, close=100.0),
        _row("2026-01-01 09:25:00+05:30", open=100.0, close=100.0),
    ])
    result_pass = engine_pass.run(rows_pass)
    assert len(result_pass.orders) == 1
    assert result_pass.orders[0].fill_price == pytest.approx(100.05)

    # Case B: Exceeding boundary by +0.05 (open = 100.05) -> fails closed
    engine_fail = HistoricalBacktestEngine()
    rows_fail = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0, support_20=98.0),
        _row("2026-01-01 09:20:00+05:30", open=100.05, close=100.05),
        _row("2026-01-01 09:25:00+05:30", open=100.05, close=100.05),
    ])
    result_fail = engine_fail.run(rows_fail)
    assert len(result_fail.orders) == 0
    assert any(c["reason"] == "STOP_RISK_CAPACITY_EXCEEDED" for c in result_fail.cancellations)


def test_fill_time_cancellation_releases_all_reservations_cleanly() -> None:
    """When an order is cancelled due to stop risk, reservations are cleanly released and next signal gets full headroom."""
    engine = HistoricalBacktestEngine()
    rows = pd.DataFrame([
        # Candle 1: signal produced at 100.0, stop 98.0
        _row("2026-01-01 09:15:00+05:30", close=100.0, support_20=98.0),
        # Candle 2: opens at 101.0 (adverse gap) -> cancelled
        _row("2026-01-01 09:20:00+05:30", open=101.0, close=101.0, support_20=99.0),
        # Candle 3: opens flat at 101.0 -> fills cleanly with full reservation headroom
        _row("2026-01-01 09:25:00+05:30", open=101.0, close=101.0),
        _row("2026-01-01 09:30:00+05:30", open=101.0, close=101.0),
    ])

    result = engine.run(rows)

    # 1 cancellation from bar 2 open
    assert any(c["reason"] == "STOP_RISK_CAPACITY_EXCEEDED" for c in result.cancellations)
    # 1 filled order from bar 3 open
    assert len(result.orders) == 1
    assert result.orders[0].fill_price == pytest.approx(101.0505)


def test_stop_price_persistence_on_order_and_outcome() -> None:
    """The original stop_price is persisted on PaperOrder and TradeOutcome through the trade lifecycle."""
    engine = HistoricalBacktestEngine()
    rows = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0, support_20=98.0),
        # Opens flat at 100.0; target exit at 104.0
        _row("2026-01-01 09:20:00+05:30", open=100.0, high=104.0, low=100.0, close=103.0),
        _row("2026-01-01 09:25:00+05:30", open=103.0, close=103.0),
    ])

    result = engine.run(rows)

    # PaperOrder must store the original stop_price
    assert len(result.orders) >= 1
    order = result.orders[0]
    assert order.stop_price == 98.0

    # TradeOutcome must store initial_stop_price and stop_price property
    assert len(result.outcomes) >= 1
    outcome = result.outcomes[0]
    assert outcome.initial_stop_price == 98.0
    assert outcome.stop_price == 98.0


def test_aggregate_audit_evaluates_fill_price_risk_and_flags_gap_breach() -> None:
    """The aggregate auditor uses actual fill_price (not decision price) and catches effective stop risk breaches."""
    ts = pd.Timestamp("2026-01-01 09:20:00+05:30")
    dummy_strategy = StrategyDecision(
        timestamp=ts,
        symbol="ITC",
        direction=StrategyDirection.LONG,
        strategy_version="STRAT-v1.0",
        rationale="test",
        primary_reason=None,
        secondary_reasons=(),
        prediction_class=None,
        prediction_probability=None,
        prediction_margin=None,
        regime="TREND_UP",
        regime_probability=0.90,
        entry_reference=None,
        stop_reference=None,
        target_reference=None,
        expected_reward=None,
        expected_loss=None,
        expected_value=None,
        estimated_cost=None,
        slippage_assumption_bps=None,
        research_version=None,
        analysis_version=None,
        market_version=None,
        prediction_model_version=None,
        feature_version=None,
        cost_model_version="cost-v1.0",
        provenance={"strategy_id": "test"},
        features={},
    )
    dummy_risk = RiskDecision(
        timestamp=ts,
        symbol="ITC",
        status=RiskDecisionStatus.APPROVED,
        strategy_direction=StrategyDirection.LONG,
        reason="Approved",
        risk_version="RISK-v1.0",
        approved_quantity=250.0,
        approved_notional=25_000.0,
    )
    dummy_auth = ExecutionAuthorization(
        timestamp=ts,
        symbol="ITC",
        direction=StrategyDirection.LONG,
        status=ExecutionAuthorizationStatus.AUTHORIZED,
        reason="auth",
        risk_version="RISK-v1.0",
        approved_quantity=250.0,
        approved_notional=25_000.0,
        risk_decision_id="risk-1",
    )

    # Filled order at 106.0 with stop at 98.0: effective stop risk = 250 * 8 = ₹2000 > ₹500 limit
    breached_order = PaperOrder(
        timestamp=ts,
        symbol="ITC",
        direction=StrategyDirection.LONG,
        requested_price=106.0,
        fill_price=106.0,
        quantity=250.0,
        status=PaperOrderStatus.FILLED,
        fees=5.0,
        slippage_cost=12.5,
        reason="fill",
        stop_price=98.0,
    )

    step = BacktestStep(
        timestamp=ts,
        symbol="ITC",
        price=100.0,  # Decision-time price was 100.0 (where risk was 500)
        strategy=dummy_strategy,
        risk=dummy_risk,
        authorization=dummy_auth,
        order=breached_order,
        stop_price=98.0,
        open_positions=1,
        gross_exposure=26_500.0,
    )

    synthetic_result = BacktestResult(
        steps=(step,),
        outcomes=(),
    )

    audit = audit_aggregate_portfolio_invariants(
        synthetic_result,
        max_stop_risk_inr=500.0,
    )

    assert audit.stop_risk_violations == 1
    assert audit.passed is False
    assert any("Effective fill-time stop risk breach" in d for d in audit.details)


def test_aggregate_audit_handles_missing_stop_price_evidence_explicitly() -> None:
    """Missing stop_price on a filled order or outcome is explicitly flagged as a violation, never silently passed."""
    ts = pd.Timestamp("2026-01-01 09:20:00+05:30")
    dummy_strategy = StrategyDecision(
        timestamp=ts,
        symbol="ITC",
        direction=StrategyDirection.LONG,
        strategy_version="STRAT-v1.0",
        rationale="test",
        primary_reason=None,
        secondary_reasons=(),
        prediction_class=None,
        prediction_probability=None,
        prediction_margin=None,
        regime="TREND_UP",
        regime_probability=0.90,
        entry_reference=None,
        stop_reference=None,
        target_reference=None,
        expected_reward=None,
        expected_loss=None,
        expected_value=None,
        estimated_cost=None,
        slippage_assumption_bps=None,
        research_version=None,
        analysis_version=None,
        market_version=None,
        prediction_model_version=None,
        feature_version=None,
        cost_model_version="cost-v1.0",
        provenance={"strategy_id": "test"},
        features={},
    )
    dummy_risk = RiskDecision(
        timestamp=ts,
        symbol="ITC",
        status=RiskDecisionStatus.APPROVED,
        strategy_direction=StrategyDirection.LONG,
        reason="Approved",
        risk_version="RISK-v1.0",
        approved_quantity=250.0,
        approved_notional=25_000.0,
    )
    dummy_auth = ExecutionAuthorization(
        timestamp=ts,
        symbol="ITC",
        direction=StrategyDirection.LONG,
        status=ExecutionAuthorizationStatus.AUTHORIZED,
        reason="auth",
        risk_version="RISK-v1.0",
        approved_quantity=250.0,
        approved_notional=25_000.0,
        risk_decision_id="risk-1",
    )

    # Filled order with stop_price=None (missing evidence)
    order_missing_stop = PaperOrder(
        timestamp=ts,
        symbol="ITC",
        direction=StrategyDirection.LONG,
        requested_price=100.0,
        fill_price=100.05,
        quantity=250.0,
        status=PaperOrderStatus.FILLED,
        fees=5.0,
        slippage_cost=12.5,
        reason="fill",
        stop_price=None,
    )

    step = BacktestStep(
        timestamp=ts,
        symbol="ITC",
        price=100.0,
        strategy=dummy_strategy,
        risk=dummy_risk,
        authorization=dummy_auth,
        order=order_missing_stop,
        stop_price=None,
        open_positions=1,
        gross_exposure=25_000.0,
    )

    synthetic_result = BacktestResult(
        steps=(step,),
        outcomes=(),
    )

    audit = audit_aggregate_portfolio_invariants(synthetic_result)
    assert audit.stop_risk_violations == 1
    assert audit.passed is False
    assert any("Missing stop price evidence" in d for d in audit.details)


def test_overnight_expiry_cancellation_branch() -> None:
    """A pending order from a previous day is cancelled with EXPIRED_OVERNIGHT and releases reservations."""
    from backtesting.engine import _QueuedOrder
    import datetime

    engine = HistoricalBacktestEngine()
    ts_day1 = pd.Timestamp("2026-01-01 15:20:00+05:30")
    dummy_auth = ExecutionAuthorization(
        timestamp=ts_day1,
        symbol="SYM_OLD",
        direction=StrategyDirection.LONG,
        status=ExecutionAuthorizationStatus.AUTHORIZED,
        reason="Authorized",
        risk_version="RISK-v1.0",
        approved_quantity=100.0,
        approved_notional=74_000.0,
        risk_decision_id="old-order",
    )

    # Inject pending order from Day 1
    engine._pending_orders["SYM_OLD"] = _QueuedOrder(
        authorization=dummy_auth,
        stop_price=735.0,
        target_price=750.0,
        signal_timestamp=ts_day1,
        signal_day=datetime.date(2026, 1, 1),
    )

    # Replay on Day 2 morning
    rows_day2 = pd.DataFrame([
        _row("2026-01-02 09:15:00+05:30", symbol="SYM_OLD", open=740.0, close=740.0, regime="RANGE"),
        _row("2026-01-02 09:20:00+05:30", symbol="SYM_OLD", open=740.0, close=740.0, regime="RANGE"),
    ])

    result = engine.run(rows_day2)

    # Must be cancelled with EXPIRED_OVERNIGHT
    expired = [c for c in result.cancellations if c["reason"] == "EXPIRED_OVERNIGHT"]
    assert len(expired) == 1
    assert expired[0]["symbol"] == "SYM_OLD"
    assert "Signal day 2026-01-01 does not match current day 2026-01-02" in str(expired[0]["detail"])
    assert len(result.orders) == 0


# =========================================================================
# 9. Phase 11.3G Risk Contract Corrections & Regression Tests
# =========================================================================


def test_pre_fill_stop_risk_contracts_with_intraday_drawdown() -> None:
    """Per-trade risk limit scales with current available equity, not day_start_equity."""
    engine = HistoricalBacktestEngine()

    rows = pd.DataFrame([
        # Candle 1: Signal 1 at 100.0, stop 98.0 (sized for 500 risk)
        _row("2026-01-01 09:15:00+05:30", close=100.0, support_20=98.0),
        # Candle 2: Fills Trade 1 at open 100.0, stops out at low 97.0. Close 97.0 is RANGE -> NO_TRADE
        _row("2026-01-01 09:20:00+05:30", open=100.0, high=100.5, low=97.0, close=97.0, regime="RANGE"),
        # Candle 3: Stopped out at 98.0 (loss of ~500 + costs -> equity ~ 99,480)
        _row("2026-01-01 09:25:00+05:30", open=97.0, close=97.0, regime="RANGE"),
        # Candle 4: Signal 2 generated at close 100.0, stop 98.0
        # Sizing now sees available_equity ~ 99,480 -> budget = 99,480 * 0.005 = 497.40
        # Q = floor(497.40 / 2.0) = 248 shares (not 250!)
        _row("2026-01-01 09:30:00+05:30", close=100.0, support_20=98.0, regime="TREND_UP"),
        # Candle 5: Opens flat at 100.0 -> Trade 2 fills with contracted quantity and passes
        _row("2026-01-01 09:35:00+05:30", open=100.0, close=100.0),
        _row("2026-01-01 09:40:00+05:30", open=100.0, close=100.0),
    ])

    result = engine.run(rows)

    # Trade 1 completed with loss
    assert result.completed_trades >= 1
    assert result.outcomes[0].net_pnl < 0

    # Trade 2 approved with contracted quantity (248 shares)
    step_4 = [s for s in result.steps if s.timestamp == pd.Timestamp("2026-01-01 09:30:00+05:30")][0]
    assert step_4.risk.status.value == "APPROVED"
    assert step_4.risk.approved_quantity == 248.0  # Contracted from 250!

    # Trade 2 filled and passes dynamic auditor
    audit = audit_aggregate_portfolio_invariants(result)
    assert audit.passed is True
    assert audit.stop_risk_violations == 0


def test_pre_fill_stop_risk_cancels_on_short_adverse_gap() -> None:
    """For a SHORT trade, an adverse opening gap (opening lower away from entry) widens stop distance beyond allowance and cancels."""
    engine = HistoricalBacktestEngine()
    rows = pd.DataFrame([
        # Candle 1: SHORT signal at close 100.0, resistance at 102.0 (stop at 102.0)
        _row(
            "2026-01-01 09:15:00+05:30",
            close=100.0,
            resistance_20=102.0,
            regime="TREND_DOWN",
            vwap_distance_pct=-1.0,
            lower_low=True,
            lower_high=True,
            higher_high=False,
            higher_low=False,
        ),
        # Candle 2: Adverse opening gap down to 98.0 (stop distance becomes 102 - 98 = 4.0 points!)
        # Effective stop risk = 250 * 4.0 = ~1000 > allowed 500 + allowance -> cancels!
        _row(
            "2026-01-01 09:20:00+05:30",
            open=98.0,
            close=98.0,
            regime="TREND_DOWN",
            vwap_distance_pct=-1.0,
            lower_low=True,
            lower_high=True,
            higher_high=False,
            higher_low=False,
        ),
        _row(
            "2026-01-01 09:25:00+05:30",
            open=98.0,
            close=98.0,
            regime="TREND_DOWN",
            vwap_distance_pct=-1.0,
            lower_low=True,
            lower_high=True,
            higher_high=False,
            higher_low=False,
        ),
    ])

    result = engine.run(rows)

    # Order must not fill
    assert len(result.orders) == 0
    cancelled = [c for c in result.cancellations if c["reason"] == "STOP_RISK_CAPACITY_EXCEEDED"]
    assert len(cancelled) == 1
    assert "exceeds limit" in str(cancelled[0]["detail"])


def test_favorable_opening_gaps_fill_cleanly() -> None:
    """Favorable opening gaps that reduce effective stop distance fill cleanly without false rejection."""
    # Case A: LONG favorable gap (opens at 99.5 vs signal close 100.0, stop at 98.0)
    # Stop distance narrows from 2.0 to 1.5 -> effective risk decreases
    engine_long = HistoricalBacktestEngine()
    rows_long = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0, support_20=98.0),
        _row("2026-01-01 09:20:00+05:30", open=99.5, close=99.5),
        _row("2026-01-01 09:25:00+05:30", open=99.5, close=99.5),
    ])
    result_long = engine_long.run(rows_long)
    assert len(result_long.orders) == 1
    assert len(result_long.cancellations) == 0

    audit_long = audit_aggregate_portfolio_invariants(result_long)
    assert audit_long.passed is True
    assert audit_long.stop_risk_violations == 0


def test_engine_and_auditor_allowance_exact_agreement() -> None:
    """Auditor's slippage allowance matches engine execution convention exactly based on requested open price."""
    engine = HistoricalBacktestEngine()
    rows = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0, support_20=98.0),
        _row("2026-01-01 09:20:00+05:30", open=100.0, close=100.0),
        _row("2026-01-01 09:25:00+05:30", open=100.0, close=100.0),
    ])
    result = engine.run(rows)
    assert len(result.orders) == 1
    order = result.orders[0]

    rate = 5.0 / 10_000.0
    expected_allowance = order.quantity * order.requested_price * rate
    assert order.slippage_cost == pytest.approx(expected_allowance)

    audit = audit_aggregate_portfolio_invariants(result)
    assert audit.passed is True
    assert audit.stop_risk_violations == 0


def test_aggregate_audit_directional_stop_validation() -> None:
    """The aggregate auditor independently rejects inverted fill-to-stop geometry for LONG and SHORT orders."""
    ts = pd.Timestamp("2026-01-01 09:20:00+05:30")

    dummy_strategy = StrategyDecision(
        timestamp=ts,
        symbol="ITC",
        direction=StrategyDirection.LONG,
        strategy_version="STRAT-v1.0",
        rationale="test",
        primary_reason=None,
        secondary_reasons=(),
        prediction_class=None,
        prediction_probability=None,
        prediction_margin=None,
        regime="TREND_UP",
        regime_probability=0.90,
        entry_reference=None,
        stop_reference=None,
        target_reference=None,
        expected_reward=None,
        expected_loss=None,
        expected_value=None,
        estimated_cost=None,
        slippage_assumption_bps=None,
        research_version=None,
        analysis_version=None,
        market_version=None,
        prediction_model_version=None,
        feature_version=None,
        cost_model_version="cost-v1.0",
        provenance={"strategy_id": "test"},
        features={},
    )
    dummy_risk = RiskDecision(
        timestamp=ts,
        symbol="ITC",
        status=RiskDecisionStatus.APPROVED,
        strategy_direction=StrategyDirection.LONG,
        reason="auth",
        risk_version="RISK-v1.0",
        approved_quantity=100.0,
        approved_notional=10_000.0,
    )
    dummy_auth = ExecutionAuthorization(
        timestamp=ts,
        symbol="ITC",
        direction=StrategyDirection.LONG,
        status=ExecutionAuthorizationStatus.AUTHORIZED,
        reason="auth",
        risk_version="RISK-v1.0",
        approved_quantity=100.0,
        approved_notional=10_000.0,
        risk_decision_id="auth-1",
    )

    # Inverted LONG: fill_price (97.05) <= stop_price (98.0)
    inverted_long = PaperOrder(
        timestamp=ts,
        symbol="ITC",
        direction=StrategyDirection.LONG,
        requested_price=97.0,
        fill_price=97.05,
        quantity=100.0,
        status=PaperOrderStatus.FILLED,
        fees=5.0,
        slippage_cost=5.0,
        reason="fill",
        stop_price=98.0,  # Invalid: stop is above fill price for LONG!
    )
    step_long = BacktestStep(
        timestamp=ts,
        symbol="ITC",
        price=100.0,
        strategy=dummy_strategy,
        risk=dummy_risk,
        authorization=dummy_auth,
        order=inverted_long,
        stop_price=98.0,
        equity=100_000.0,
    )
    res_long = BacktestResult(steps=(step_long,), outcomes=())
    audit_long = audit_aggregate_portfolio_invariants(res_long)
    assert audit_long.passed is False
    assert any("Invalid LONG stop geometry" in d for d in audit_long.details)

    # Inverted SHORT: fill_price (102.95) >= stop_price (102.0)
    dummy_short_strat = StrategyDecision(
        timestamp=ts,
        symbol="ITC",
        direction=StrategyDirection.SHORT,
        strategy_version="STRAT-v1.0",
        rationale="test",
        primary_reason=None,
        secondary_reasons=(),
        prediction_class=None,
        prediction_probability=None,
        prediction_margin=None,
        regime="TREND_DOWN",
        regime_probability=0.90,
        entry_reference=None,
        stop_reference=None,
        target_reference=None,
        expected_reward=None,
        expected_loss=None,
        expected_value=None,
        estimated_cost=None,
        slippage_assumption_bps=None,
        research_version=None,
        analysis_version=None,
        market_version=None,
        prediction_model_version=None,
        feature_version=None,
        cost_model_version="cost-v1.0",
        provenance={"strategy_id": "test"},
        features={},
    )
    dummy_short_risk = RiskDecision(
        timestamp=ts,
        symbol="ITC",
        status=RiskDecisionStatus.APPROVED,
        strategy_direction=StrategyDirection.SHORT,
        reason="auth",
        risk_version="RISK-v1.0",
        approved_quantity=100.0,
        approved_notional=10_000.0,
    )
    dummy_short_auth = ExecutionAuthorization(
        timestamp=ts,
        symbol="ITC",
        direction=StrategyDirection.SHORT,
        status=ExecutionAuthorizationStatus.AUTHORIZED,
        reason="auth",
        risk_version="RISK-v1.0",
        approved_quantity=100.0,
        approved_notional=10_000.0,
        risk_decision_id="auth-2",
    )
    inverted_short = PaperOrder(
        timestamp=ts,
        symbol="ITC",
        direction=StrategyDirection.SHORT,
        requested_price=103.0,
        fill_price=102.95,
        quantity=100.0,
        status=PaperOrderStatus.FILLED,
        fees=5.0,
        slippage_cost=5.0,
        reason="fill",
        stop_price=102.0,  # Invalid: stop is below fill price for SHORT!
    )
    step_short = BacktestStep(
        timestamp=ts,
        symbol="ITC",
        price=100.0,
        strategy=dummy_short_strat,
        risk=dummy_short_risk,
        authorization=dummy_short_auth,
        order=inverted_short,
        stop_price=102.0,
        equity=100_000.0,
    )
    res_short = BacktestResult(steps=(step_short,), outcomes=())
    audit_short = audit_aggregate_portfolio_invariants(res_short)
    assert audit_short.passed is False
    assert any("Invalid SHORT stop geometry" in d for d in audit_short.details)

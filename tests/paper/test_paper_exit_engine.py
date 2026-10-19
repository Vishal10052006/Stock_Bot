"""Tests for PaperExitEngine and same-candle ambiguity resolution."""

from __future__ import annotations

import pandas as pd
import pytest

from execution.trading_execution import (
    ExecutionAuthorization,
    ExecutionAuthorizationStatus,
)
from paper.runtime import PaperOrder, PaperOrderStatus, PaperTradingConfig, PaperTradingRuntime
from trading.paper.exit_engine import ExitReason, PaperExitEngine
from trading.strategy.models import StrategyDirection


def _filled_order(
    direction: StrategyDirection = StrategyDirection.LONG,
    fill_price: float = 100.0,
    quantity: float = 10.0,
    timestamp: str = "2026-09-29 10:00:00+05:30",
) -> PaperOrder:
    runtime = PaperTradingRuntime(config=PaperTradingConfig(fee_bps=0.0, slippage_bps=0.0))
    auth = ExecutionAuthorization(
        timestamp=pd.Timestamp(timestamp),
        symbol="RELIANCE",
        direction=direction,
        status=ExecutionAuthorizationStatus.AUTHORIZED,
        reason="test",
        risk_version="test",
        approved_quantity=quantity,
        approved_notional=fill_price * quantity,
    )
    return runtime.submit(auth, price=fill_price, quantity=quantity)


def test_exit_engine_opens_position():
    engine = PaperExitEngine()
    order = _filled_order()

    pos = engine.open_position(
        order,
        stop_price=98.0,
        target_price=104.0,
    )
    assert engine.has_open_position("RELIANCE")
    assert pos.symbol == "RELIANCE"
    assert pos.stop_price == 98.0
    assert pos.target_price == 104.0


def test_exit_engine_long_target_hit():
    engine = PaperExitEngine(fee_bps=0.0, slippage_bps=0.0)
    order = _filled_order(direction=StrategyDirection.LONG, fill_price=100.0)
    pos = engine.open_position(order, stop_price=98.0, target_price=104.0)

    # Candle reaches 105.0 high, low is 99.0 (stop not touched)
    candle = {
        "symbol": "RELIANCE",
        "timestamp": pd.Timestamp("2026-09-29 10:05:00+05:30"),
        "open": 100.5,
        "high": 105.0,
        "low": 99.0,
        "close": 103.5,
    }
    outcomes = engine.process_candle(candle)

    assert len(outcomes) == 1
    assert not engine.has_open_position("RELIANCE")
    outcome = outcomes[0]
    assert outcome.exit_price == 104.0
    assert outcome.net_pnl == 40.0  # (104 - 100) * 10
    assert engine.exit_reasons[pos.trade_id] == ExitReason.TARGET


def test_exit_engine_long_stop_loss_hit():
    engine = PaperExitEngine(fee_bps=0.0, slippage_bps=0.0)
    order = _filled_order(direction=StrategyDirection.LONG, fill_price=100.0)
    pos = engine.open_position(order, stop_price=98.0, target_price=104.0)

    # Candle drops to 97.0 low, high is 101.0 (target not touched)
    candle = {
        "symbol": "RELIANCE",
        "timestamp": pd.Timestamp("2026-09-29 10:05:00+05:30"),
        "open": 99.5,
        "high": 101.0,
        "low": 97.0,
        "close": 97.5,
    }
    outcomes = engine.process_candle(candle)

    assert len(outcomes) == 1
    outcome = outcomes[0]
    assert outcome.exit_price == 98.0
    assert outcome.net_pnl == -20.0  # (98 - 100) * 10
    assert engine.exit_reasons[pos.trade_id] == ExitReason.STOP_LOSS


def test_exit_engine_conservative_same_candle_ambiguity():
    """When both Target and Stop are hit in the same candle, must resolve to STOP_LOSS."""
    engine = PaperExitEngine(fee_bps=0.0, slippage_bps=0.0)
    order = _filled_order(direction=StrategyDirection.LONG, fill_price=100.0)
    pos = engine.open_position(order, stop_price=98.0, target_price=104.0)

    # Wide candle: low hits 97.0 (below stop) AND high hits 105.0 (above target)
    candle = {
        "symbol": "RELIANCE",
        "timestamp": pd.Timestamp("2026-09-29 10:05:00+05:30"),
        "open": 100.0,
        "high": 105.0,
        "low": 97.0,
        "close": 102.0,
    }
    outcomes = engine.process_candle(candle)

    assert len(outcomes) == 1
    outcome = outcomes[0]
    # Under conservative rule, STOP_LOSS must win
    assert outcome.exit_price == 98.0
    assert outcome.net_pnl < 0
    assert engine.exit_reasons[pos.trade_id] == ExitReason.STOP_LOSS


def test_exit_engine_session_cutoff():
    """At or after 15:15 IST, open positions must be closed at market close."""
    engine = PaperExitEngine(session_cutoff_time="15:15", fee_bps=0.0, slippage_bps=0.0)
    order = _filled_order(direction=StrategyDirection.LONG, fill_price=100.0)
    pos = engine.open_position(order, stop_price=95.0, target_price=110.0)

    # 15:15 IST candle (neither stop nor target touched)
    candle = {
        "symbol": "RELIANCE",
        "timestamp": pd.Timestamp("2026-09-29 15:15:00+05:30"),
        "open": 101.0,
        "high": 102.0,
        "low": 100.5,
        "close": 101.5,
    }
    outcomes = engine.process_candle(candle)

    assert len(outcomes) == 1
    outcome = outcomes[0]
    assert outcome.exit_price == 101.5
    assert engine.exit_reasons[pos.trade_id] == ExitReason.SESSION_CLOSE


def test_exit_engine_tracks_mae_and_mfe():
    engine = PaperExitEngine(fee_bps=0.0, slippage_bps=0.0)
    order = _filled_order(direction=StrategyDirection.LONG, fill_price=100.0, quantity=10.0)
    pos = engine.open_position(order, stop_price=90.0, target_price=115.0)

    # Candle 1: High 103, Low 99 (no exit)
    engine.process_candle({
        "symbol": "RELIANCE",
        "timestamp": pd.Timestamp("2026-09-29 10:05:00+05:30"),
        "open": 100.0,
        "high": 103.0,
        "low": 99.0,
        "close": 102.0,
    })
    assert pos.mfe == 30.0   # (103 - 100) * 10
    assert pos.mae == -10.0  # (99 - 100) * 10


def test_exit_engine_utc_cutoff_triggers_session_close():
    """Requirement 6: A UTC timestamp at 09:45 UTC triggers the same cutoff behavior as 15:15 IST."""
    engine = PaperExitEngine(session_cutoff_time="15:15", fee_bps=0.0, slippage_bps=0.0)
    order = _filled_order(direction=StrategyDirection.LONG, fill_price=100.0, timestamp="2026-09-29 09:00:00+00:00")
    pos = engine.open_position(order, stop_price=95.0, target_price=110.0)

    # 09:45:00 UTC is exactly 15:15:00 IST
    candle_utc = {
        "symbol": "RELIANCE",
        "timestamp": pd.Timestamp("2026-09-29 09:45:00+00:00"),
        "open": 101.0,
        "high": 102.0,
        "low": 100.5,
        "close": 101.5,
    }
    outcomes = engine.process_candle(candle_utc)
    assert len(outcomes) == 1
    assert outcomes[0].exit_price == 101.5
    assert engine.exit_reasons[pos.trade_id] == ExitReason.SESSION_CLOSE


def test_exit_engine_utc_and_ist_equivalent_timestamps_identical():
    """Requirement 7: Equivalent UTC and IST timestamps yield identical exit decisions."""
    # Pre-cutoff: 09:40 UTC == 15:10 IST (position should remain open)
    engine_ist = PaperExitEngine(session_cutoff_time="15:15", fee_bps=0.0, slippage_bps=0.0)
    order_ist = _filled_order(direction=StrategyDirection.LONG, fill_price=100.0, timestamp="2026-09-29 14:00:00+05:30")
    engine_ist.open_position(order_ist, stop_price=95.0, target_price=110.0)

    engine_utc = PaperExitEngine(session_cutoff_time="15:15", fee_bps=0.0, slippage_bps=0.0)
    order_utc = _filled_order(direction=StrategyDirection.LONG, fill_price=100.0, timestamp="2026-09-29 08:30:00+00:00")
    engine_utc.open_position(order_utc, stop_price=95.0, target_price=110.0)

    candle_ist = {
        "symbol": "RELIANCE",
        "timestamp": pd.Timestamp("2026-09-29 15:10:00+05:30"),
        "open": 101.0, "high": 102.0, "low": 100.5, "close": 101.2,
    }
    candle_utc = {
        "symbol": "RELIANCE",
        "timestamp": pd.Timestamp("2026-09-29 09:40:00+00:00"),
        "open": 101.0, "high": 102.0, "low": 100.5, "close": 101.2,
    }
    assert len(engine_ist.process_candle(candle_ist)) == 0
    assert len(engine_utc.process_candle(candle_utc)) == 0

    # At-cutoff: 09:45 UTC == 15:15 IST (both close with SESSION_CLOSE)
    candle_ist_cutoff = {
        "symbol": "RELIANCE",
        "timestamp": pd.Timestamp("2026-09-29 15:15:00+05:30"),
        "open": 101.0, "high": 102.0, "low": 100.5, "close": 101.8,
    }
    candle_utc_cutoff = {
        "symbol": "RELIANCE",
        "timestamp": pd.Timestamp("2026-09-29 09:45:00+00:00"),
        "open": 101.0, "high": 102.0, "low": 100.5, "close": 101.8,
    }
    outcomes_ist = engine_ist.process_candle(candle_ist_cutoff)
    outcomes_utc = engine_utc.process_candle(candle_utc_cutoff)
    assert len(outcomes_ist) == 1
    assert len(outcomes_utc) == 1
    assert outcomes_ist[0].exit_price == outcomes_utc[0].exit_price == 101.8
    assert outcomes_ist[0].net_pnl == outcomes_utc[0].net_pnl


def test_exit_engine_naive_timestamps_rejected():
    """Requirement 8: Naive timestamps follow the established validation contract (raise ValueError)."""
    engine = PaperExitEngine()
    order = _filled_order(direction=StrategyDirection.LONG, fill_price=100.0)
    engine.open_position(order, stop_price=95.0, target_price=110.0)

    # Naive timestamp in process_candle
    with pytest.raises(ValueError, match="candle timestamp must be timezone-aware"):
        engine.process_candle({
            "symbol": "RELIANCE",
            "timestamp": pd.Timestamp("2026-09-29 15:15:00"),
            "open": 101.0, "high": 102.0, "low": 100.5, "close": 101.5,
        })

    # Naive timestamp in close_all
    with pytest.raises(ValueError, match="timestamp must be timezone-aware"):
        engine.close_all(timestamp=pd.Timestamp("2026-09-29 15:15:00"))


def test_exit_engine_stop_target_precedence_at_cutoff_time():
    """Requirement 9: Stop/target triggers take precedence over cutoff when touched at 15:15 IST."""
    engine = PaperExitEngine(session_cutoff_time="15:15", fee_bps=0.0, slippage_bps=0.0)
    order = _filled_order(direction=StrategyDirection.LONG, fill_price=100.0)
    pos = engine.open_position(order, stop_price=95.0, target_price=110.0)

    # Candle reaches target 110.0 exactly at 15:15 IST: TARGET must take precedence over SESSION_CLOSE
    candle = {
        "symbol": "RELIANCE",
        "timestamp": pd.Timestamp("2026-09-29 15:15:00+05:30"),
        "open": 101.0,
        "high": 111.0,
        "low": 100.0,
        "close": 109.0,
    }
    outcomes = engine.process_candle(candle)
    assert len(outcomes) == 1
    assert outcomes[0].exit_price == 110.0
    assert engine.exit_reasons[pos.trade_id] == ExitReason.TARGET

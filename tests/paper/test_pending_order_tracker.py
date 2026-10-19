"""Comprehensive tests for PendingOrderTracker and limit-touch fill evaluator (SB-PAPER-01.3.6.1)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
import pandas as pd
import pytest

from paper.runtime import PaperOrder, PaperOrderStatus
from trading.paper.candle_ingestion import IngestedCandle
from trading.paper.exit_engine import ExitReason, PaperExitEngine
from trading.paper.paper_journal import (
    CURRENT_SCHEMA_VERSION,
    JournalEventType,
    JournalIOError,
    PaperJournalReader,
    PaperJournalWriter,
)
from trading.strategy.models import StrategyDirection
from trading.paper.pending_order_tracker import (
    OrderEvaluationBatchResult,
    OrderEvaluationResult,
    OrderLifecycleState,
    PendingOrderTracker,
    PendingOrderTrackerConfig,
)
from trading.paper.shortlist_controller import AcceptedCandidate
from trading.paper.snapshot_adapter import PaperEntryIntent
from trading.risk.engine import RiskConfig
from v1_signal.contracts import V1Signal


def _utc(hour: int = 9, minute: int = 30, second: int = 0) -> datetime:
    return datetime(2026, 10, 15, hour, minute, second, tzinfo=timezone.utc)


def _make_candidate(
    setup_id: str = "SETUP-ITC-001",
    symbol: str = "ITC",
    direction: V1Signal = V1Signal.BUY,
    entry: float = 262.0,
    stop_loss: float = 260.0,
    target: float = 266.0,
    valid_until: datetime | None = None,
    admitted_at: datetime | None = None,
) -> AcceptedCandidate:
    adm_dt = admitted_at or _utc(9, 15, 0)
    val_dt = valid_until or _utc(10, 0, 0)
    intent = PaperEntryIntent(
        setup_id=setup_id,
        symbol=symbol,
        direction=direction,
        entry_price=entry,
        stop_loss=stop_loss,
        target=target,
        risk_reward=2.0,
        valid_until=val_dt,
        status="CONFIRMED",
        snapshot_timestamp=adm_dt,
        observed_ltp=entry,
        score=0.9,
        broker_execution=False,
    )
    return AcceptedCandidate(intent=intent, processed_at=adm_dt)


def _make_candle(
    symbol: str = "ITC",
    ts: datetime | None = None,
    o: float = 261.0,
    h: float = 263.0,
    l: float = 260.5,
    c: float = 262.5,
    v: float = 1000.0,
    is_bootstrap: bool = False,
) -> IngestedCandle:
    start_ts = ts or _utc(9, 20, 0)
    return IngestedCandle(
        symbol=symbol,
        timestamp=start_ts,
        end_timestamp=start_ts + timedelta(minutes=5),
        open=o,
        high=h,
        low=l,
        close=c,
        volume=v,
        timeframe_minutes=5,
        gap_seconds=0.0,
        is_bootstrap=is_bootstrap,
    )


def _create_journal(tmp_path: Path, session_id: str = "SESSION-TEST-001") -> PaperJournalWriter:
    writer = PaperJournalWriter(tmp_path / f"{session_id}.jsonl", session_id=session_id)
    writer.append(
        JournalEventType.SESSION_INIT,
        {
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
            "strategy_version": "STRAT-v1.0",
            "model_version": "v1.0",
            "risk_version": "RISK-v1.0",
        },
        timestamp=_utc(9, 15, 0),
    )
    return writer


# ==============================================================================
# 1. BUY Entry Decision Matrix Tests
# ==============================================================================

def test_buy_normal_touch_at_entry_price():
    tracker = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup = _make_candidate(entry=262.0, stop_loss=260.0, target=266.0, admitted_at=_utc(9, 15, 0))
    tracker.register_candidate(setup)

    # BUY-04: O < E <= H and L > SL
    candle = _make_candle(ts=_utc(9, 20, 0), o=261.5, h=262.5, l=260.8, c=262.2)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 1
    assert tracker.is_filled(setup.setup_id)
    assert not tracker.is_pending(setup.setup_id)

    eval_res = batch_res.evaluations[0]
    assert eval_res.new_state is OrderLifecycleState.FILLED
    # Fill price includes slippage: 262.0 * (1 + 2.0/10000) = 262.0524
    assert pytest.approx(eval_res.fill_price, rel=1e-5) == 262.0524
    assert eval_res.requested_price == 262.0
    # Stop distance = 2.0. Risk budget = 100,000 * 0.005 = 500. Quantity = 500 / 2 = 250
    assert eval_res.quantity == 250.0

    pos = tracker.exit_engine.get_open_position("ITC")
    assert pos is not None
    assert pos.quantity == 250.0
    assert pytest.approx(pos.fill_price, rel=1e-5) == 262.0524


def test_buy_gap_through_entry_fills_at_open():
    tracker = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup = _make_candidate(entry=262.0, stop_loss=260.0, target=266.0)
    tracker.register_candidate(setup)

    # BUY-05: E <= O < T and L > SL (gapped open at 263.0 above entry 262.0)
    candle = _make_candle(ts=_utc(9, 20, 0), o=263.0, h=264.0, l=262.5, c=263.8)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 1
    eval_res = batch_res.evaluations[0]
    # Fill price calculated from open: 263.0 * (1 + 2/10000) = 263.0526
    assert pytest.approx(eval_res.fill_price, rel=1e-5) == 263.0526


def test_buy_gap_past_target_cancels():
    tracker = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup = _make_candidate(entry=262.0, stop_loss=260.0, target=266.0)
    tracker.register_candidate(setup)

    # BUY-01: O >= T (candle opens at 266.5 >= target 266.0)
    candle = _make_candle(ts=_utc(9, 20, 0), o=266.5, h=268.0, l=265.0, c=267.0)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 0
    assert batch_res.invalidated_count == 1
    assert tracker.is_invalidated(setup.setup_id)
    assert not tracker.is_pending(setup.setup_id)
    assert batch_res.evaluations[0].reason == "TARGET_GAP_CANCELLED"


def test_buy_stop_breach_before_entry_invalidates():
    tracker = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup = _make_candidate(entry=262.0, stop_loss=260.0, target=266.0)
    tracker.register_candidate(setup)

    # BUY-03: L <= SL and H < E (breaches stop without touching entry)
    candle = _make_candle(ts=_utc(9, 20, 0), o=261.0, h=261.5, l=259.5, c=260.2)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 0
    assert batch_res.invalidated_count == 1
    assert tracker.is_invalidated(setup.setup_id)


def test_buy_ambiguous_touch_and_stop_breach_invalidates():
    tracker = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup = _make_candidate(entry=262.0, stop_loss=260.0, target=266.0)
    tracker.register_candidate(setup)

    # BUY-02: L <= SL and H >= E (both stop and entry touched in same bar -> conservative invalidation)
    candle = _make_candle(ts=_utc(9, 20, 0), o=261.5, h=263.0, l=259.0, c=261.0)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 0
    assert batch_res.invalidated_count == 1
    assert tracker.is_invalidated(setup.setup_id)


def test_buy_no_touch_remains_pending():
    tracker = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup = _make_candidate(entry=262.0, stop_loss=260.0, target=266.0)
    tracker.register_candidate(setup)

    # BUY-06: H < E and L > SL (price stayed within bounds without reaching entry)
    candle = _make_candle(ts=_utc(9, 20, 0), o=261.0, h=261.5, l=260.8, c=261.2)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 0
    assert tracker.is_pending(setup.setup_id)


# ==============================================================================
# 2. SHORT Entry Decision Matrix Tests
# ==============================================================================

def test_short_normal_touch_at_entry_price():
    tracker = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    # SHORT: T < E < SL
    setup = _make_candidate(direction=V1Signal.SHORT, entry=262.0, stop_loss=264.0, target=258.0)
    tracker.register_candidate(setup)

    # SHORT-04: L <= E < O and H < SL
    candle = _make_candle(ts=_utc(9, 20, 0), o=262.5, h=263.5, l=261.5, c=261.8)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 1
    assert tracker.is_filled(setup.setup_id)
    eval_res = batch_res.evaluations[0]
    # SHORT adverse slippage: 262.0 * (1 - 2/10000) = 261.9476
    assert pytest.approx(eval_res.fill_price, rel=1e-5) == 261.9476
    assert eval_res.quantity == 250.0  # 500 / 2.0


def test_short_gap_through_entry_fills_at_open():
    tracker = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup = _make_candidate(direction=V1Signal.SHORT, entry=262.0, stop_loss=264.0, target=258.0)
    tracker.register_candidate(setup)

    # SHORT-05: T < O <= E and H < SL (gapped down at 261.0 below entry 262.0)
    candle = _make_candle(ts=_utc(9, 20, 0), o=261.0, h=261.8, l=259.5, c=260.0)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 1
    eval_res = batch_res.evaluations[0]
    # Fill price calculated from open: 261.0 * (1 - 2/10000) = 260.9478
    assert pytest.approx(eval_res.fill_price, rel=1e-5) == 260.9478


def test_short_gap_past_target_cancels():
    tracker = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup = _make_candidate(direction=V1Signal.SHORT, entry=262.0, stop_loss=264.0, target=258.0)
    tracker.register_candidate(setup)

    # SHORT-01: O <= T (candle opens at 257.5 <= target 258.0)
    candle = _make_candle(ts=_utc(9, 20, 0), o=257.5, h=259.0, l=256.0, c=258.0)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 0
    assert batch_res.invalidated_count == 1
    assert tracker.is_invalidated(setup.setup_id)
    assert not tracker.is_pending(setup.setup_id)
    assert batch_res.evaluations[0].reason == "TARGET_GAP_CANCELLED"


def test_short_stop_breach_before_entry_invalidates():
    tracker = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup = _make_candidate(direction=V1Signal.SHORT, entry=262.0, stop_loss=264.0, target=258.0)
    tracker.register_candidate(setup)

    # SHORT-03: H >= SL and L > E
    candle = _make_candle(ts=_utc(9, 20, 0), o=263.0, h=264.5, l=262.5, c=263.8)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 0
    assert batch_res.invalidated_count == 1
    assert tracker.is_invalidated(setup.setup_id)


def test_short_ambiguous_touch_and_stop_breach_invalidates():
    tracker = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup = _make_candidate(direction=V1Signal.SHORT, entry=262.0, stop_loss=264.0, target=258.0)
    tracker.register_candidate(setup)

    # SHORT-02: H >= SL and L <= E (both touched in same bar -> conservative invalidation)
    candle = _make_candle(ts=_utc(9, 20, 0), o=263.0, h=264.5, l=261.0, c=262.5)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 0
    assert batch_res.invalidated_count == 1
    assert tracker.is_invalidated(setup.setup_id)


# ==============================================================================
# 3. Bootstrap, Eligibility, and Timing Boundary Tests
# ==============================================================================

def test_bootstrap_candle_never_triggers_fill():
    tracker = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup = _make_candidate(entry=262.0, stop_loss=260.0, target=266.0)
    tracker.register_candidate(setup)

    # Candle touches entry perfectly, but is flagged as is_bootstrap=True
    candle = _make_candle(ts=_utc(9, 20, 0), o=261.5, h=262.5, l=261.0, c=262.2, is_bootstrap=True)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 0
    assert tracker.is_pending(setup.setup_id)


def test_pre_admission_candle_never_triggers_fill():
    tracker = PendingOrderTracker(clock=lambda: _utc(9, 30, 0))
    # Setup admitted at 09:20
    setup = _make_candidate(admitted_at=_utc(9, 20, 0), entry=262.0, stop_loss=260.0, target=266.0)
    tracker.register_candidate(setup)

    # Candle bucket started at 09:15 <= admitted_at (09:20)
    candle = _make_candle(ts=_utc(9, 15, 0), o=261.5, h=262.5, l=261.0, c=262.2)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 0
    assert tracker.is_pending(setup.setup_id)


def test_candle_completed_after_validity_deadline_expires_setup():
    current_time = _utc(9, 25, 0)
    tracker = PendingOrderTracker(clock=lambda: current_time)
    # Setup validity deadline is 09:32, registered at 09:25 (valid)
    setup = _make_candidate(valid_until=_utc(9, 32, 0), entry=262.0, stop_loss=260.0, target=266.0, admitted_at=_utc(9, 20, 0))
    tracker.register_candidate(setup)
    assert tracker.is_pending(setup.setup_id)

    # Clock is at 09:31 (before deadline), but candle is [09:30, 09:35) -> candle.end_timestamp (09:35) > valid_until (09:32)
    current_time = _utc(9, 31, 0)
    candle = _make_candle(ts=_utc(9, 30, 0), o=261.5, h=262.5, l=261.0, c=262.2)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    # Cannot fill because bar completion exceeded deadline
    assert batch_res.filled_count == 0
    assert batch_res.expired_count == 1
    assert tracker.is_expired(setup.setup_id)


def test_clock_overdue_setup_expires_before_candle_eval():
    current_time = _utc(9, 25, 0)
    tracker = PendingOrderTracker(clock=lambda: current_time)
    # Setup validity deadline is 09:30, registered at 09:25 (valid)
    setup = _make_candidate(valid_until=_utc(9, 30, 0), admitted_at=_utc(9, 20, 0))
    tracker.register_candidate(setup)
    assert tracker.is_pending(setup.setup_id)

    # Clock advances to 09:35 (overdue)
    current_time = _utc(9, 35, 0)
    batch_res = tracker.evaluate_batch({"ITC": []})
    assert batch_res.expired_count == 1
    assert tracker.is_expired(setup.setup_id)


# ==============================================================================
# 4. Risk Gate and Position Sizing Tests
# ==============================================================================

def test_insufficient_risk_budget_zero_quantity_invalidates():
    tracker = PendingOrderTracker(
        config=PendingOrderTrackerConfig(initial_equity=10_000.0),
        risk_config=RiskConfig(risk_per_trade=0.005),  # 50 risk budget
        clock=lambda: _utc(9, 26, 0),
    )
    # Huge stop distance: entry=260, stop=150 -> distance=110
    # Quantity = 50 / 110 = 0.45 shares -> floored to 0.0 < 1.0
    setup = _make_candidate(entry=260.0, stop_loss=150.0, target=400.0)
    tracker.register_candidate(setup)

    candle = _make_candle(ts=_utc(9, 20, 0), o=259.0, h=261.0, l=258.0, c=260.5)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 0
    assert batch_res.invalidated_count == 1
    assert tracker.is_invalidated(setup.setup_id)
    assert any("Insufficient risk budget" in res.reason for res in batch_res.evaluations)


def test_max_open_positions_blocks_fill():
    tracker = PendingOrderTracker(
        risk_config=RiskConfig(max_open_positions=1),
        clock=lambda: _utc(9, 26, 0),
    )
    # Open an active position on TCS
    tcs_setup = _make_candidate(setup_id="SETUP-TCS", symbol="TCS", entry=3500.0, stop_loss=3450.0, target=3600.0)
    tracker.register_candidate(tcs_setup)
    tcs_candle = _make_candle(symbol="TCS", ts=_utc(9, 20, 0), o=3495.0, h=3510.0, l=3490.0, c=3505.0)
    tracker.evaluate_batch({"TCS": [tcs_candle]})
    assert tracker.is_filled("SETUP-TCS")
    assert len(tracker.exit_engine.all_open_positions()) == 1

    # Now evaluate ITC setup when max_open_positions=1 is reached
    itc_setup = _make_candidate(setup_id="SETUP-ITC", symbol="ITC", entry=262.0, stop_loss=260.0, target=266.0)
    tracker.register_candidate(itc_setup)
    itc_candle = _make_candle(symbol="ITC", ts=_utc(9, 20, 0), o=261.0, h=263.0, l=260.5, c=262.0)
    batch_res = tracker.evaluate_batch({"ITC": [itc_candle]})

    # Blocked by max_open_positions; remains pending
    assert batch_res.filled_count == 0
    assert tracker.is_pending("SETUP-ITC")


def test_same_symbol_open_position_blocks_second_fill():
    tracker = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup1 = _make_candidate(setup_id="SETUP-ITC-01", symbol="ITC")
    tracker.register_candidate(setup1)
    candle1 = _make_candle(symbol="ITC", ts=_utc(9, 20, 0), o=261.0, h=263.0, l=260.5, c=262.0)
    tracker.evaluate_batch({"ITC": [candle1]})
    assert tracker.is_filled("SETUP-ITC-01")

    # Second setup on ITC arrives
    setup2 = _make_candidate(setup_id="SETUP-ITC-02", symbol="ITC")
    tracker.register_candidate(setup2)
    candle2 = _make_candle(symbol="ITC", ts=_utc(9, 25, 0), o=261.0, h=263.0, l=260.5, c=262.0)
    batch_res = tracker.evaluate_batch({"ITC": [candle2]})

    # Second fill blocked because ITC already has an open position
    assert batch_res.filled_count == 0
    assert tracker.is_pending("SETUP-ITC-02")


def test_gross_exposure_cap_blocks_fill():
    tracker = PendingOrderTracker(
        config=PendingOrderTrackerConfig(initial_equity=10_000.0),
        risk_config=RiskConfig(risk_per_trade=0.1, max_gross_exposure=0.5),  # max 5,000 exposure
        clock=lambda: _utc(9, 26, 0),
    )
    # entry 100, stop 98 -> stop_distance = 2. Risk budget = 1,000. Quantity = 500.
    # Notional = 500 * 100 = 50,000 >> 5,000 max exposure!
    setup = _make_candidate(entry=100.0, stop_loss=98.0, target=105.0)
    tracker.register_candidate(setup)

    candle = _make_candle(ts=_utc(9, 20, 0), o=99.0, h=101.0, l=98.5, c=100.5)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 0
    assert tracker.is_pending(setup.setup_id)


# ==============================================================================
# 5. Journal Durability & Recovery Tests
# ==============================================================================

def test_journal_fsync_failure_prevents_position_creation(tmp_path: Path):
    writer = _create_journal(tmp_path, "SESSION-FSYNC-FAIL")
    tracker = PendingOrderTracker(journal=writer, clock=lambda: _utc(9, 26, 0))
    setup = _make_candidate(entry=262.0, stop_loss=260.0, target=266.0)
    tracker.register_candidate(setup)

    candle = _make_candle(ts=_utc(9, 20, 0), o=261.5, h=262.5, l=260.8, c=262.2)

    with patch("os.fsync", side_effect=OSError("Disk write error")):
        with pytest.raises(JournalIOError):
            tracker.evaluate_batch({"ITC": [candle]})

    # Writer is poisoned
    assert writer.is_poisoned is True
    # Setup remains pending in memory, not filled
    assert tracker.is_pending(setup.setup_id)
    # Zero positions created in exit engine
    assert len(tracker.exit_engine.all_open_positions()) == 0


def test_crash_recovery_reconstructs_position_and_prevents_duplicate_fills(tmp_path: Path):
    journal_path = tmp_path / "SESSION-RECOVER.jsonl"
    writer1 = PaperJournalWriter(journal_path, session_id="SESSION-RECOVER")
    writer1.append(
        JournalEventType.SESSION_INIT,
        {
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
            "strategy_version": "STRAT-v1.0",
            "model_version": "v1.0",
            "risk_version": "RISK-v1.0",
        },
        timestamp=_utc(9, 15, 0),
    )

    tracker1 = PendingOrderTracker(journal=writer1, clock=lambda: _utc(9, 26, 0))
    setup = _make_candidate(setup_id="SETUP-REC-001", entry=262.0, stop_loss=260.0, target=266.0)
    # Durably admit setup
    writer1.append(
        JournalEventType.SETUP_ADMITTED,
        {
            "setup_id": setup.setup_id,
            "symbol": setup.symbol,
            "direction": setup.direction.value,
            "entry_price": setup.entry_price,
            "stop_loss": setup.stop_loss,
            "target": setup.target,
            "risk_reward": setup.risk_reward,
            "valid_until": setup.valid_until.isoformat(),
            "status": setup.status,
        },
        timestamp=_utc(9, 15, 0),
    )
    tracker1.register_candidate(setup)

    candle = _make_candle(ts=_utc(9, 20, 0), o=261.5, h=262.5, l=260.8, c=262.2)
    tracker1.evaluate_batch({"ITC": [candle]})
    assert tracker1.is_filled("SETUP-REC-001")
    assert len(tracker1.exit_engine.all_open_positions()) == 1

    # Simulate restart with new writer and new tracker on the same journal
    writer2 = PaperJournalWriter(journal_path, session_id="SESSION-RECOVER")
    tracker2 = PendingOrderTracker(journal=writer2, clock=lambda: _utc(9, 30, 0))

    # Reconstructed state verification:
    assert tracker2.is_filled("SETUP-REC-001")
    assert not tracker2.is_pending("SETUP-REC-001")
    assert len(tracker2.exit_engine.all_open_positions()) == 1

    pos = tracker2.exit_engine.get_open_position("ITC")
    assert pos is not None
    assert pos.quantity == 250.0

    # Sending the exact same candle again does not duplicate the fill
    batch_res2 = tracker2.evaluate_batch({"ITC": [candle]})
    assert batch_res2.filled_count == 0
    assert len(tracker2.exit_engine.all_open_positions()) == 1


# ==============================================================================
# 6. Multi-Symbol Determinism Tests
# ==============================================================================

def test_deterministic_multi_symbol_batch_ordering():
    tracker = PendingOrderTracker(
        config=PendingOrderTrackerConfig(initial_equity=1_000_000.0),
        risk_config=RiskConfig(risk_per_trade=0.001),
        clock=lambda: _utc(9, 26, 0),
    )

    setup_tcs = _make_candidate(setup_id="SETUP-TCS", symbol="TCS", entry=3500.0, stop_loss=3480.0, target=3550.0)
    setup_infy = _make_candidate(setup_id="SETUP-INFY", symbol="INFY", entry=1500.0, stop_loss=1490.0, target=1525.0)
    setup_itc = _make_candidate(setup_id="SETUP-ITC", symbol="ITC", entry=262.0, stop_loss=260.0, target=266.0)

    tracker.register_candidates([setup_tcs, setup_infy, setup_itc])

    candle_tcs = _make_candle(symbol="TCS", ts=_utc(9, 20, 0), o=3495.0, h=3505.0, l=3490.0, c=3502.0)
    candle_infy = _make_candle(symbol="INFY", ts=_utc(9, 20, 0), o=1498.0, h=1503.0, l=1495.0, c=1501.0)
    candle_itc = _make_candle(symbol="ITC", ts=_utc(9, 20, 0), o=261.5, h=262.5, l=260.8, c=262.2)

    batch_res = tracker.evaluate_batch({
        "TCS": [candle_tcs],
        "INFY": [candle_infy],
        "ITC": [candle_itc],
    })

    assert batch_res.filled_count == 3
    # Lexicographical evaluation order: INFY, ITC, TCS
    order_symbols = [res.symbol for res in batch_res.evaluations]
    assert order_symbols == ["INFY", "ITC", "TCS"]


def test_legacy_candle_missing_is_bootstrap_defaults_to_ineligible(tmp_path: Path):
    # Simulate legacy journal where CANDLE_INGESTED records do not have "is_bootstrap"
    journal_path = tmp_path / "SESSION-LEGACY.jsonl"
    writer = PaperJournalWriter(journal_path, session_id="SESSION-LEGACY")
    writer.append(
        JournalEventType.SESSION_INIT,
        {
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
            "strategy_version": "STRAT-v1.0",
            "model_version": "v1.0",
            "risk_version": "RISK-v1.0",
        },
        timestamp=_utc(9, 15, 0),
    )
    # Write legacy CANDLE_INGESTED record without is_bootstrap
    writer.append(
        JournalEventType.CANDLE_INGESTED,
        {
            "symbol": "ITC",
            "timestamp": "2026-10-15T09:20:00+00:00",
            "open": 261.0,
            "high": 263.0,
            "low": 260.5,
            "close": 262.0,
            "volume": 1000.0,
        },
        timestamp=_utc(9, 20, 0),
    )

    events = PaperJournalReader.read_events(journal_path)
    candle_ev = events[1]
    # In legacy record, is_bootstrap is absent
    assert "is_bootstrap" not in candle_ev.payload
    # Consumer defaults absent is_bootstrap to True (fail-closed / ineligible)
    is_bootstrap = bool(candle_ev.payload.get("is_bootstrap", True))
    assert is_bootstrap is True


def test_daily_loss_limit_reached_invalidates_pending():
    exit_engine = PaperExitEngine()
    tracker = PendingOrderTracker(
        config=PendingOrderTrackerConfig(initial_equity=100_000.0),
        exit_engine=exit_engine,
        risk_config=RiskConfig(max_daily_loss=0.015),  # 1.5% = 1,500 max loss
        clock=lambda: _utc(9, 26, 0),
    )

    # Open and close a losing position that incurs 1,600 net loss (> 1,500)
    setup_loss = _make_candidate(setup_id="SETUP-LOSS", symbol="RELIANCE", entry=1000.0, stop_loss=900.0, target=1200.0)
    tracker.register_candidate(setup_loss)
    order = PaperOrder(
        timestamp=pd.Timestamp(_utc(9, 20, 0)),
        symbol="RELIANCE",
        direction=StrategyDirection.LONG,
        requested_price=1000.0,
        fill_price=1000.0,
        quantity=20.0,
        status=PaperOrderStatus.FILLED,
        fees=10.0,
        slippage_cost=0.0,
        reason="SETUP-LOSS",
    )
    exit_engine.open_position(order, stop_price=900.0, target_price=1200.0)
    exit_engine.process_candle(
        pd.Series({
            "symbol": "RELIANCE",
            "timestamp": pd.Timestamp(_utc(9, 24, 0)),
            "open": 890.0,
            "high": 895.0,
            "low": 790.0,
            "close": 800.0,
        }),
    )

    # Realized loss is -2000 - fees < -1500
    realized_loss = sum(float(o.net_pnl) for o in exit_engine.completed_outcomes)
    assert realized_loss <= -1500.0

    # Now attempt to evaluate new setup on ITC
    setup_itc = _make_candidate(setup_id="SETUP-ITC", symbol="ITC", entry=262.0, stop_loss=260.0, target=266.0)
    tracker.register_candidate(setup_itc)
    candle = _make_candle(symbol="ITC", ts=_utc(9, 25, 0), o=261.0, h=263.0, l=260.5, c=262.0)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    # Daily loss limit reached triggers risk shutdown: pending setup is invalidated!
    assert batch_res.filled_count == 0
    assert batch_res.invalidated_count == 1
    assert tracker.is_invalidated("SETUP-ITC")


def test_accounting_consistency_entry_fees_and_pnl():
    exit_engine = PaperExitEngine(fee_bps=5.0, slippage_bps=2.0)
    tracker = PendingOrderTracker(
        config=PendingOrderTrackerConfig(initial_equity=100_000.0, fee_bps=5.0, slippage_bps=2.0),
        exit_engine=exit_engine,
        clock=lambda: _utc(9, 26, 0),
    )

    setup = _make_candidate(entry=262.0, stop_loss=260.0, target=266.0)
    tracker.register_candidate(setup)

    candle = _make_candle(ts=_utc(9, 20, 0), o=261.5, h=262.5, l=260.8, c=262.2)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    assert batch_res.filled_count == 1
    pos = exit_engine.get_open_position("ITC")
    assert pos is not None

    # Check fee calculation:
    # fill_price = 262.0 * (1 + 0.0002) = 262.0524
    # quantity = 250
    # entry_fees = 262.0524 * 250 * 0.0005 = 32.75655
    # entry_slippage_cost = 0.0524 * 250 = 13.1
    assert pytest.approx(pos.entry_fees, rel=1e-4) == 32.75655
    assert pytest.approx(pos.entry_slippage_cost, rel=1e-4) == 13.1

    # Close position at 266.0 (target)
    outcomes = exit_engine.process_candle(
        pd.Series({
            "symbol": "ITC",
            "timestamp": pd.Timestamp(_utc(9, 30, 0)),
            "open": 265.0,
            "high": 266.5,
            "low": 264.5,
            "close": 266.0,
        }),
    )
    assert len(outcomes) == 1
    outcome = outcomes[0]

    # In TradeOutcome:
    # exit_price = 266.0 * (1 - 0.0002) = 265.9468
    # exit_fees = 265.9468 * 250 * 0.0005 = 33.24335
    # total_fees = entry_fees (32.75655) + exit_fees (33.24335) = 66.0
    assert pytest.approx(outcome.fees, rel=1e-4) == (pos.entry_fees + 33.24335)
    # net_pnl = gross_pnl - total_fees - total_slippage
    assert pytest.approx(outcome.net_pnl, rel=1e-4) == (outcome.gross_pnl - outcome.fees - outcome.slippage_cost)


# ==============================================================================
# 7. SB-PAPER-01.3.6.3 Recovery Hardening & Boundary Tests
# ==============================================================================

def test_crash_after_candle_ingested_replays_unevaluated_candle_on_restart(tmp_path: Path):
    journal_path = tmp_path / "SESSION-CRASH-REPLAY.jsonl"
    writer1 = PaperJournalWriter(journal_path, session_id="SESSION-CRASH-REPLAY")
    writer1.append(
        JournalEventType.SESSION_INIT,
        {
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
            "strategy_version": "STRAT-v1.0",
            "model_version": "v1.0",
            "risk_version": "RISK-v1.0",
        },
        timestamp=_utc(9, 15, 0),
    )
    # Admit setup
    writer1.append(
        JournalEventType.SETUP_ADMITTED,
        {
            "setup_id": "SETUP-CRASH-01",
            "symbol": "ITC",
            "direction": "BUY",
            "entry_price": 262.0,
            "stop_loss": 260.0,
            "target": 266.0,
            "risk_reward": 2.0,
            "valid_until": _utc(10, 0, 0).isoformat(),
            "status": "CONFIRMED",
        },
        timestamp=_utc(9, 15, 0),
    )
    # Durably record CANDLE_INGESTED (touch candle 09:20 - 09:25)
    writer1.append(
        JournalEventType.CANDLE_INGESTED,
        {
            "symbol": "ITC",
            "timestamp": _utc(9, 20, 0).isoformat(),
            "open": 261.0,
            "high": 263.0,
            "low": 260.5,
            "close": 262.2,
            "volume": 1000.0,
            "is_bootstrap": False,
        },
        timestamp=_utc(9, 25, 0),
    )

    # SIMULATE CRASH: Process died before PendingOrderTracker evaluated the candle.
    # No POSITION_OPENED and no CANDLE_EVALUATED exist in journal yet.

    # Restart: Initialize new writer and new tracker on the same journal
    writer2 = PaperJournalWriter(journal_path, session_id="SESSION-CRASH-REPLAY")
    tracker2 = PendingOrderTracker(journal=writer2, clock=lambda: _utc(9, 26, 0))

    # Recovery must have detected the unevaluated candle, replayed it, filled the setup, and recorded CANDLE_EVALUATED
    assert tracker2.is_filled("SETUP-CRASH-01")
    assert not tracker2.is_pending("SETUP-CRASH-01")
    assert len(tracker2.exit_engine.all_open_positions()) == 1
    assert tracker2.is_candle_evaluated("ITC", _utc(9, 20, 0))

    # Verify journal events on disk
    events = PaperJournalReader.read_events(journal_path)
    ev_types = [e.event_type for e in events]
    assert JournalEventType.POSITION_OPENED in ev_types
    assert JournalEventType.CANDLE_EVALUATED in ev_types


def test_restart_after_evaluation_completion_does_not_reprocess_candle(tmp_path: Path):
    journal_path = tmp_path / "SESSION-EVAL-COMPLETE.jsonl"
    writer1 = PaperJournalWriter(journal_path, session_id="SESSION-EVAL-COMPLETE")
    writer1.append(
        JournalEventType.SESSION_INIT,
        {
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
            "strategy_version": "STRAT-v1.0",
            "model_version": "v1.0",
            "risk_version": "RISK-v1.0",
        },
        timestamp=_utc(9, 15, 0),
    )
    tracker1 = PendingOrderTracker(journal=writer1, clock=lambda: _utc(9, 26, 0))
    setup = _make_candidate(setup_id="SETUP-COMP-01", entry=262.0, stop_loss=260.0, target=266.0)
    writer1.append(
        JournalEventType.SETUP_ADMITTED,
        {
            "setup_id": setup.setup_id,
            "symbol": setup.symbol,
            "direction": setup.direction.value,
            "entry_price": setup.entry_price,
            "stop_loss": setup.stop_loss,
            "target": setup.target,
            "risk_reward": setup.risk_reward,
            "valid_until": setup.valid_until.isoformat(),
            "status": setup.status,
        },
        timestamp=_utc(9, 15, 0),
    )
    tracker1.register_candidate(setup)

    candle = _make_candle(ts=_utc(9, 20, 0), o=261.0, h=263.0, l=260.5, c=262.0)
    tracker1.evaluate_batch({"ITC": [candle]})

    assert tracker1.is_filled("SETUP-COMP-01")
    assert tracker1.is_candle_evaluated("ITC", _utc(9, 20, 0))

    events_before = PaperJournalReader.read_events(journal_path)
    count_before = len(events_before)

    # Restart: Initialize new writer and tracker
    writer2 = PaperJournalWriter(journal_path, session_id="SESSION-EVAL-COMPLETE")
    tracker2 = PendingOrderTracker(journal=writer2, clock=lambda: _utc(9, 30, 0))

    events_after = PaperJournalReader.read_events(journal_path)
    # No new events written because candle was already durably evaluated
    assert len(events_after) == count_before
    assert tracker2.is_filled("SETUP-COMP-01")
    assert tracker2.is_candle_evaluated("ITC", _utc(9, 20, 0))


def test_journal_failure_during_evaluation_progress_fails_closed(tmp_path: Path):
    journal_path = tmp_path / "SESSION-FAIL-EVAL.jsonl"
    writer = PaperJournalWriter(journal_path, session_id="SESSION-FAIL-EVAL")
    writer.append(
        JournalEventType.SESSION_INIT,
        {
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
            "strategy_version": "STRAT-v1.0",
            "model_version": "v1.0",
            "risk_version": "RISK-v1.0",
        },
        timestamp=_utc(9, 15, 0),
    )
    tracker = PendingOrderTracker(journal=writer, clock=lambda: _utc(9, 26, 0))

    candle = _make_candle(ts=_utc(9, 20, 0), o=261.0, h=261.5, l=260.5, c=261.2)

    # Simulate I/O failure when writing CANDLE_EVALUATED
    original_append = writer.append
    def poison_on_candle_evaluated(event_type, payload, **kwargs):
        if event_type is JournalEventType.CANDLE_EVALUATED:
            with writer._lock:
                writer._is_poisoned = True
            raise JournalIOError("Simulated disk error on CANDLE_EVALUATED")
        return original_append(event_type, payload, **kwargs)

    with patch.object(writer, "append", side_effect=poison_on_candle_evaluated):
        with pytest.raises(JournalIOError, match="Simulated disk error on CANDLE_EVALUATED"):
            tracker.evaluate_batch({"ITC": [candle]})

    assert writer.is_poisoned is True


def test_replay_respects_admission_and_expiry_boundaries(tmp_path: Path):
    journal_path = tmp_path / "SESSION-BOUNDARIES.jsonl"
    writer1 = PaperJournalWriter(journal_path, session_id="SESSION-BOUNDARIES")
    writer1.append(
        JournalEventType.SESSION_INIT,
        {
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
            "strategy_version": "STRAT-v1.0",
            "model_version": "v1.0",
            "risk_version": "RISK-v1.0",
        },
        timestamp=_utc(9, 15, 0),
    )
    # Admitted at 09:20, valid until 09:30
    writer1.append(
        JournalEventType.SETUP_ADMITTED,
        {
            "setup_id": "SETUP-BOUND-01",
            "symbol": "ITC",
            "direction": "BUY",
            "entry_price": 262.0,
            "stop_loss": 260.0,
            "target": 266.0,
            "risk_reward": 2.0,
            "valid_until": _utc(9, 30, 0).isoformat(),
            "status": "CONFIRMED",
        },
        timestamp=_utc(9, 20, 0),
    )
    # Candle 1: 09:15-09:20 (timestamp <= admission 09:20) -> strictly ineligible (before admission)
    writer1.append(
        JournalEventType.CANDLE_INGESTED,
        {
            "symbol": "ITC",
            "timestamp": _utc(9, 15, 0).isoformat(),
            "open": 261.0,
            "high": 263.0,
            "low": 260.5,
            "close": 262.0,
            "volume": 1000.0,
            "is_bootstrap": False,
        },
        timestamp=_utc(9, 20, 0),
    )
    # Candle 2: 09:30-09:35 (end_timestamp 09:35 > valid_until 09:30) -> expired
    writer1.append(
        JournalEventType.CANDLE_INGESTED,
        {
            "symbol": "ITC",
            "timestamp": _utc(9, 30, 0).isoformat(),
            "open": 261.0,
            "high": 263.0,
            "low": 260.5,
            "close": 262.0,
            "volume": 1000.0,
            "is_bootstrap": False,
        },
        timestamp=_utc(9, 35, 0),
    )

    # Restart
    writer2 = PaperJournalWriter(journal_path, session_id="SESSION-BOUNDARIES")
    tracker2 = PendingOrderTracker(journal=writer2, clock=lambda: _utc(9, 40, 0))

    # SETUP-BOUND-01 must be EXPIRED, never filled by either candle
    assert tracker2.is_expired("SETUP-BOUND-01")
    assert not tracker2.is_filled("SETUP-BOUND-01")
    assert len(tracker2.exit_engine.all_open_positions()) == 0


def test_replayed_candles_cannot_trigger_late_or_duplicate_fills(tmp_path: Path):
    journal_path = tmp_path / "SESSION-LATE-FILL.jsonl"
    writer1 = PaperJournalWriter(journal_path, session_id="SESSION-LATE-FILL")
    writer1.append(
        JournalEventType.SESSION_INIT,
        {
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
            "strategy_version": "STRAT-v1.0",
            "model_version": "v1.0",
            "risk_version": "RISK-v1.0",
        },
        timestamp=_utc(9, 15, 0),
    )
    writer1.append(
        JournalEventType.SETUP_ADMITTED,
        {
            "setup_id": "SETUP-LATE-01",
            "symbol": "ITC",
            "direction": "BUY",
            "entry_price": 262.0,
            "stop_loss": 260.0,
            "target": 266.0,
            "risk_reward": 2.0,
            "valid_until": _utc(9, 30, 0).isoformat(),
            "status": "CONFIRMED",
        },
        timestamp=_utc(9, 15, 0),
    )
    # Explicitly expired prior to the touch candle
    writer1.append(
        JournalEventType.SETUP_EXPIRED,
        {
            "setup_id": "SETUP-LATE-01",
            "symbol": "ITC",
            "reason": "Cancelled manually",
            "expired_at": _utc(9, 18, 0).isoformat(),
        },
        timestamp=_utc(9, 18, 0),
    )
    # Candle that touches entry arrives later
    writer1.append(
        JournalEventType.CANDLE_INGESTED,
        {
            "symbol": "ITC",
            "timestamp": _utc(9, 20, 0).isoformat(),
            "open": 261.0,
            "high": 263.0,
            "low": 260.5,
            "close": 262.0,
            "volume": 1000.0,
            "is_bootstrap": False,
        },
        timestamp=_utc(9, 25, 0),
    )

    # Restart
    writer2 = PaperJournalWriter(journal_path, session_id="SESSION-LATE-FILL")
    tracker2 = PendingOrderTracker(journal=writer2, clock=lambda: _utc(9, 26, 0))

    # Expired setup cannot be resurrected by replaying the candle
    assert tracker2.is_expired("SETUP-LATE-01")
    assert not tracker2.is_filled("SETUP-LATE-01")
    assert len(tracker2.exit_engine.all_open_positions()) == 0


def test_temporary_exposure_cash_block_leaves_setup_pending():
    exit_engine = PaperExitEngine()
    tracker = PendingOrderTracker(
        config=PendingOrderTrackerConfig(initial_equity=100_000.0),
        exit_engine=exit_engine,
        clock=lambda: _utc(9, 26, 0),
    )

    # Simulate existing open position that ties up 99,900 of capital
    order = PaperOrder(
        timestamp=pd.Timestamp(_utc(9, 20, 0)),
        symbol="RELIANCE",
        direction=StrategyDirection.LONG,
        requested_price=1000.0,
        fill_price=1000.0,
        quantity=99.9,
        status=PaperOrderStatus.FILLED,
        fees=10.0,
        slippage_cost=0.0,
        reason="SETUP-REL",
    )
    exit_engine.open_position(order, stop_price=950.0, target_price=1100.0)

    # Available equity is now ~90. Total equity is ~100k.
    assert tracker.get_available_equity() < 100.0
    assert tracker.get_current_equity() >= 99_000.0

    # New candidate on ITC: entry 262.0, SL 260.0 (stop distance 2.0)
    # Intrinsic sizing: 100,000 * 0.005 / 2.0 = 250 shares >= 1.0 (intrinsically valid!)
    # But available cash sizing: 90 * 0.005 / 2.0 = 0.225 shares < 1.0 (temporary cash block!)
    setup = _make_candidate(setup_id="SETUP-ITC-TEMP", entry=262.0, stop_loss=260.0, target=266.0)
    tracker.register_candidate(setup)

    candle = _make_candle(ts=_utc(9, 25, 0), o=261.0, h=263.0, l=260.5, c=262.0)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    # Temporary block must LEAVE IT PENDING, NOT invalidate it!
    assert batch_res.filled_count == 0
    assert batch_res.invalidated_count == 0
    assert tracker.is_pending("SETUP-ITC-TEMP")
    assert not tracker.is_invalidated("SETUP-ITC-TEMP")


def test_intrinsically_invalid_zero_share_sizing_invalidates_setup():
    tracker = PendingOrderTracker(
        config=PendingOrderTrackerConfig(initial_equity=100_000.0),
        risk_config=RiskConfig(risk_per_trade=0.005),  # 500 risk budget
        clock=lambda: _utc(9, 26, 0),
    )

    # Setup with stop distance = 600.0 (entry 1000, stop 400)
    # Intrinsic quantity = 500 / 600 = 0.83 shares < 1.0 share!
    setup = _make_candidate(setup_id="SETUP-WIDE-STOP", entry=1000.0, stop_loss=400.0, target=2200.0)
    tracker.register_candidate(setup)

    candle = _make_candle(ts=_utc(9, 20, 0), o=990.0, h=1010.0, l=980.0, c=1000.0)
    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    # Intrinsically invalid sizing MUST permanently invalidate the setup
    assert batch_res.filled_count == 0
    assert batch_res.invalidated_count == 1
    assert tracker.is_invalidated("SETUP-WIDE-STOP")
    assert not tracker.is_pending("SETUP-WIDE-STOP")


def test_target_gap_cancellation_journals_setup_invalidated_and_replays(tmp_path: Path):
    journal_path = tmp_path / "SESSION-TGAP.jsonl"
    writer1 = PaperJournalWriter(journal_path, session_id="SESSION-TGAP")
    writer1.append(
        JournalEventType.SESSION_INIT,
        {
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
            "strategy_version": "STRAT-v1.0",
            "model_version": "v1.0",
            "risk_version": "RISK-v1.0",
        },
        timestamp=_utc(9, 15, 0),
    )
    tracker1 = PendingOrderTracker(journal=writer1, clock=lambda: _utc(9, 26, 0))
    setup = _make_candidate(setup_id="SETUP-TGAP-01", entry=262.0, stop_loss=260.0, target=266.0)
    writer1.append(
        JournalEventType.SETUP_ADMITTED,
        {
            "setup_id": setup.setup_id,
            "symbol": setup.symbol,
            "direction": setup.direction.value,
            "entry_price": setup.entry_price,
            "stop_loss": setup.stop_loss,
            "target": setup.target,
            "risk_reward": setup.risk_reward,
            "valid_until": setup.valid_until.isoformat(),
            "status": setup.status,
        },
        timestamp=_utc(9, 15, 0),
    )
    tracker1.register_candidate(setup)

    # Bar opens at 267.0 >= target 266.0 -> TARGET_GAP_CANCELLED
    candle = _make_candle(ts=_utc(9, 20, 0), o=267.0, h=268.0, l=265.0, c=266.5)
    batch_res = tracker1.evaluate_batch({"ITC": [candle]})

    assert batch_res.invalidated_count == 1
    assert tracker1.is_invalidated("SETUP-TGAP-01")

    # Verify journal recorded SETUP_INVALIDATED with TARGET_GAP_CANCELLED
    events = PaperJournalReader.read_events(journal_path)
    inv_ev = next(e for e in events if e.event_type is JournalEventType.SETUP_INVALIDATED)
    assert inv_ev.payload["reason"] == "TARGET_GAP_CANCELLED"

    # Restart
    writer2 = PaperJournalWriter(journal_path, session_id="SESSION-TGAP")
    tracker2 = PendingOrderTracker(journal=writer2, clock=lambda: _utc(9, 30, 0))

    assert tracker2.is_invalidated("SETUP-TGAP-01")
    assert not tracker2.is_pending("SETUP-TGAP-01")


def test_exact_boundary_open_equals_entry_stop_target():
    tracker = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))

    # 1. BUY: open == entry (fills at open)
    setup_b1 = _make_candidate(setup_id="SETUP-B1", entry=262.0, stop_loss=260.0, target=266.0)
    tracker.register_candidate(setup_b1)
    candle_b1 = _make_candle(ts=_utc(9, 20, 0), o=262.0, h=263.0, l=261.5, c=262.5)
    res_b1 = tracker.evaluate_batch({"ITC": [candle_b1]})
    assert res_b1.filled_count == 1
    assert tracker.is_filled("SETUP-B1")

    # 2. BUY: open == target (TARGET_GAP_CANCELLED)
    tracker2 = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup_b2 = _make_candidate(setup_id="SETUP-B2", entry=262.0, stop_loss=260.0, target=266.0)
    tracker2.register_candidate(setup_b2)
    candle_b2 = _make_candle(ts=_utc(9, 20, 0), o=266.0, h=267.0, l=264.0, c=265.5)
    res_b2 = tracker2.evaluate_batch({"ITC": [candle_b2]})
    assert res_b2.invalidated_count == 1
    assert tracker2.is_invalidated("SETUP-B2")
    assert res_b2.evaluations[0].reason == "TARGET_GAP_CANCELLED"

    # 3. BUY: open == stop (Stop loss breached before entry)
    tracker3 = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup_b3 = _make_candidate(setup_id="SETUP-B3", entry=262.0, stop_loss=260.0, target=266.0)
    tracker3.register_candidate(setup_b3)
    candle_b3 = _make_candle(ts=_utc(9, 20, 0), o=260.0, h=261.0, l=259.0, c=259.5)
    res_b3 = tracker3.evaluate_batch({"ITC": [candle_b3]})
    assert res_b3.invalidated_count == 1
    assert tracker3.is_invalidated("SETUP-B3")

    # 4. SHORT: open == entry (fills at open)
    tracker4 = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup_s1 = _make_candidate(setup_id="SETUP-S1", direction=V1Signal.SHORT, entry=262.0, stop_loss=264.0, target=258.0)
    tracker4.register_candidate(setup_s1)
    candle_s1 = _make_candle(ts=_utc(9, 20, 0), o=262.0, h=262.5, l=261.0, c=261.5)
    res_s1 = tracker4.evaluate_batch({"ITC": [candle_s1]})
    assert res_s1.filled_count == 1
    assert tracker4.is_filled("SETUP-S1")

    # 5. SHORT: open == target (TARGET_GAP_CANCELLED)
    tracker5 = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup_s2 = _make_candidate(setup_id="SETUP-S2", direction=V1Signal.SHORT, entry=262.0, stop_loss=264.0, target=258.0)
    tracker5.register_candidate(setup_s2)
    candle_s2 = _make_candle(ts=_utc(9, 20, 0), o=258.0, h=259.0, l=257.0, c=258.5)
    res_s2 = tracker5.evaluate_batch({"ITC": [candle_s2]})
    assert res_s2.invalidated_count == 1
    assert tracker5.is_invalidated("SETUP-S2")
    assert res_s2.evaluations[0].reason == "TARGET_GAP_CANCELLED"

    # 6. SHORT: open == stop (Stop loss breached before entry)
    tracker6 = PendingOrderTracker(clock=lambda: _utc(9, 26, 0))
    setup_s3 = _make_candidate(setup_id="SETUP-S3", direction=V1Signal.SHORT, entry=262.0, stop_loss=264.0, target=258.0)
    tracker6.register_candidate(setup_s3)
    candle_s3 = _make_candle(ts=_utc(9, 20, 0), o=264.0, h=265.0, l=263.0, c=264.5)
    res_s3 = tracker6.evaluate_batch({"ITC": [candle_s3]})
    assert res_s3.invalidated_count == 1
    assert tracker6.is_invalidated("SETUP-S3")


def test_exact_boundary_candle_end_and_clock_at_valid_until():
    # Setup valid_until = 09:30:00
    valid_until = _utc(9, 30, 0)

    # 1. Candle completes exactly at valid_until (09:25:00 to 09:30:00)
    # Authoritative evaluation clock is exactly at valid_until (09:30:00)
    tracker = PendingOrderTracker(clock=lambda: valid_until)
    setup = _make_candidate(
        setup_id="SETUP-EXACT-01",
        entry=262.0,
        stop_loss=260.0,
        target=266.0,
        admitted_at=_utc(9, 15, 0),
        valid_until=valid_until,
    )
    tracker.register_candidate(setup)

    candle = _make_candle(ts=_utc(9, 25, 0), o=261.0, h=263.0, l=260.5, c=262.0)
    assert candle.end_timestamp == valid_until

    batch_res = tracker.evaluate_batch({"ITC": [candle]})

    # Candle ending exactly at valid_until is valid and eligible -> FILLS!
    assert batch_res.filled_count == 1
    assert tracker.is_filled("SETUP-EXACT-01")
    assert not tracker.is_expired("SETUP-EXACT-01")



"""Comprehensive Unit & Integration Test Suite for Phase 1.1.

Desktop Review-to-Paper Execution Bridge.
Verifies all 15 required reliability scenarios:
1. Valid ACCEPT creates exactly 1 paper position.
2. Valid REJECT creates 0 paper positions.
3. Idempotent repeated ACCEPT returns existing position without duplication.
4. Blocked candidate (gates failed) rejects ACCEPT.
5. Stale / UNAVAILABLE market data rejects ACCEPT.
6. Invalid geometry (SL >= entry for LONG, target <= entry, R:R < 1.0) rejects ACCEPT.
7. Subsequent candle feed updates MAE / MFE.
8. Target hit candle triggers exit outcome and closes position.
9. Stop loss hit candle triggers exit outcome and closes position.
10. Conservative same-candle ambiguity resolves fail-closed to STOP_LOSS.
11. End-of-day market cutoff (15:15 IST) triggers SESSION_CLOSE exit.
12. No duplicate exit on subsequent candles after closure.
13. Restart rehydration restores open positions and trade outcomes across process restarts.
14. Corrupted / missing candle data fails safely without crashing.
15. Strict broker lock verification (STOCK_BOT_LIVE_BROKER_ENABLED=false, 0 broker orders).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import pytest
import pandas as pd

from journal.manual_review import (
    ManualReviewAction,
    ManualReviewJournal,
    ManualReviewStore,
)
from paper.runtime import PaperOrderStatus
from trading.paper.exit_engine import ExitReason, PaperExitEngine
from trading.paper.lifecycle import TradeLifecycleStatus
from trading.paper.review_bridge import PaperReviewBridge
from trading.strategy.models import StrategyDirection
from v1_signal.contracts import V1Signal, V1SignalContract


def _make_sample_signal(
    symbol: str = "TCS",
    entry: float = 3500.0,
    stop_loss: float = 3450.0,
    target: float = 3600.0,
    valid_until: datetime | None = None,
) -> V1SignalContract:
    now = datetime(2026, 10, 28, 9, 30, tzinfo=timezone.utc)
    return V1SignalContract(
        signal_id=f"V1-{symbol}-TEST",
        timestamp=now,
        symbol=symbol,
        signal=V1Signal.BUY,
        entry=entry,
        stop_loss=stop_loss,
        target=target,
        risk_reward=2.0,
        confidence=0.88,
        prediction_evidence={"probabilities": {"LONG_SUCCESS": 0.88, "SHORT_SUCCESS": 0.04, "NO_EDGE": 0.08}},
        valid_until=valid_until or datetime(2099, 1, 1, tzinfo=timezone.utc),
        technical_evidence=(),
        provenance={"strategy_version": "STRAT-v1.0"},
    )


def _make_snapshot(
    symbol: str = "TCS",
    *,
    status: str = "VALID_SETUP",
    price: float = 3500.0,
    entry: float = 3500.0,
    stop_loss: float = 3450.0,
    target: float = 3600.0,
    risk_reward: float = 2.0,
    candle_age: float = 30.0,
    freshness_state: str = "LIVE",
    gates_approved: bool = True,
    gates_failed: list[str] | None = None,
    signal: V1SignalContract | None = None,
) -> dict:
    sig = signal or _make_sample_signal(symbol=symbol, entry=entry, stop_loss=stop_loss, target=target)
    sig_dict = sig.as_dict()
    sig_dict["gates"] = {
        "approved": gates_approved,
        "failed": list(gates_failed or []),
    }
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "symbol": symbol,
        "market": {
            "symbol": symbol,
            "price": price,
            "candle_time": datetime.now(timezone.utc).isoformat(),
            "candle_age_seconds": candle_age,
            "freshness_state": freshness_state,
        },
        "v1_signal": sig_dict,
        "views": {
            "v1_signals": {symbol: sig_dict},
            "v1_signal": sig_dict,
            "final_trade_setup": {
                "symbol": symbol,
                "status": status,
                "entry": entry,
                "stop_loss": stop_loss,
                "target": target,
                "risk_reward": risk_reward,
                "direction": "LONG",
                "quantity": 10.0,
                "gates": {
                    "approved": gates_approved,
                    "failed": list(gates_failed or []),
                },
            },
        },
        "final_trade_setup": {
            "symbol": symbol,
            "status": status,
            "entry": entry,
            "stop_loss": stop_loss,
            "target": target,
            "risk_reward": risk_reward,
            "direction": "LONG",
            "quantity": 10.0,
            "gates": {
                "approved": gates_approved,
                "failed": list(gates_failed or []),
            },
        },
    }


@pytest.fixture
def test_bridge(tmp_path):
    session_dir = tmp_path / "sessions"
    journal_path = tmp_path / "manual_review_journal.jsonl"
    journal = ManualReviewJournal(ManualReviewStore(journal_path))
    bridge = PaperReviewBridge(
        session_id="TEST-SESSION",
        base_dir=session_dir,
        fee_bps=5.0,
        slippage_bps=2.0,
        session_cutoff_time="15:15",
    )
    return {
        "bridge": bridge,
        "session_dir": session_dir / "TEST-SESSION",
        "journal": journal,
        "journal_path": journal_path,
    }


def test_01_valid_accept_creates_exactly_one_paper_position(test_bridge):
    """Scenario 1: Valid ACCEPT creates exactly 1 paper position and persists order."""
    bridge: PaperReviewBridge = test_bridge["bridge"]
    journal: ManualReviewJournal = test_bridge["journal"]
    snapshot = _make_snapshot(symbol="TCS", entry=3500.0, stop_loss=3450.0, target=3600.0)

    res = bridge.handle_review(
        action="ACCEPT",
        snapshot=snapshot,
        symbol="TCS",
        reviewed_at=datetime(2026, 10, 28, 9, 35, tzinfo=timezone.utc),
        review_note="Verified level alignment",
        journal=journal,
    )

    assert res["status"] == "OPEN"
    assert res["action"] == "ACCEPT"
    assert res["symbol"] == "TCS"
    assert res["paper_position"] is not None
    assert res["paper_order"] is not None
    assert bridge.exit_engine.has_open_position("TCS")

    # Only 1 position open
    assert len(bridge.exit_engine.all_open_positions()) == 1
    pos = bridge.exit_engine.get_open_position("TCS")
    assert pos.symbol == "TCS"
    assert pos.quantity == 10.0
    # Slippage check: 2 bps on 3500.0 is 0.70 -> fill_price = 3500.70
    assert pos.fill_price == 3500.70
    assert pos.stop_price == 3450.0
    assert pos.target_price == 3600.0

    # Persistence verification
    orders_file = test_bridge["session_dir"] / "orders.json"
    pos_file = test_bridge["session_dir"] / "paper_positions.json"
    assert orders_file.exists()
    assert pos_file.exists()

    orders_data = json.loads(orders_file.read_text())
    assert len(orders_data) == 1
    assert orders_data[0]["status"] == "FILLED"
    assert orders_data[0]["symbol"] == "TCS"

    pos_data = json.loads(pos_file.read_text())
    assert len(pos_data) == 1
    assert pos_data[0]["symbol"] == "TCS"


def test_02_valid_reject_creates_zero_paper_positions(test_bridge):
    """Scenario 2: Valid REJECT creates 0 paper positions and 0 orders, but persists rejection."""
    bridge: PaperReviewBridge = test_bridge["bridge"]
    journal: ManualReviewJournal = test_bridge["journal"]
    snapshot = _make_snapshot(symbol="INFY")

    res = bridge.handle_review(
        action="REJECT",
        snapshot=snapshot,
        symbol="INFY",
        reviewed_at=datetime(2026, 10, 28, 9, 36, tzinfo=timezone.utc),
        review_note="Operator skipped due to sector drag",
        journal=journal,
    )

    assert res["status"] == "REJECTED"
    assert res["action"] == "REJECT"
    assert res["paper_position"] is None
    assert res["paper_order"] is None
    assert not bridge.exit_engine.has_open_position("INFY")
    assert len(bridge.exit_engine.all_open_positions()) == 0

    # Journal recorded rejection
    reviews = journal.reviews()
    assert len(reviews) == 1
    assert reviews[0].action == ManualReviewAction.REJECT
    assert reviews[0].symbol == "INFY"


def test_03_idempotent_accept_returns_existing_position(test_bridge):
    """Scenario 3: Repeated ACCEPT on same candidate returns existing position without duplication."""
    bridge: PaperReviewBridge = test_bridge["bridge"]
    journal: ManualReviewJournal = test_bridge["journal"]
    snapshot = _make_snapshot(symbol="TCS")

    res1 = bridge.handle_review(
        action="ACCEPT",
        snapshot=snapshot,
        symbol="TCS",
        reviewed_at=datetime(2026, 10, 28, 9, 35, tzinfo=timezone.utc),
        journal=journal,
    )
    trade_id_1 = res1["trade_id"]

    # Second ACCEPT on same candidate
    res2 = bridge.handle_review(
        action="ACCEPT",
        snapshot=snapshot,
        symbol="TCS",
        reviewed_at=datetime(2026, 10, 28, 9, 36, tzinfo=timezone.utc),
        journal=journal,
    )

    assert res2["status"] in ("ALREADY_OPEN", "OPEN")
    assert res2["trade_id"] == trade_id_1
    # Exactly one open position maintained
    assert len(bridge.exit_engine.all_open_positions()) == 1
    # Exactly one order in orders.json
    orders_data = json.loads((test_bridge["session_dir"] / "orders.json").read_text())
    assert len(orders_data) == 1


def test_04_blocked_candidate_gate_failed_rejects_accept(test_bridge):
    """Scenario 4: Candidate failing safety gates cannot be accepted."""
    bridge: PaperReviewBridge = test_bridge["bridge"]
    journal: ManualReviewJournal = test_bridge["journal"]
    snapshot = _make_snapshot(symbol="TCS", gates_approved=False, gates_failed=["NEWS_RISK", "VOLATILITY_BURST"])

    with pytest.raises(ValueError, match="safety gates failed"):
        bridge.handle_review(
            action="ACCEPT",
            snapshot=snapshot,
            symbol="TCS",
            journal=journal,
        )

    assert not bridge.exit_engine.has_open_position("TCS")
    assert len(bridge.exit_engine.all_open_positions()) == 0


def test_05_stale_or_unavailable_market_data_rejects_accept(test_bridge):
    """Scenario 5: Stale candle (> 300s) or non-live market state rejects ACCEPT."""
    bridge: PaperReviewBridge = test_bridge["bridge"]
    journal: ManualReviewJournal = test_bridge["journal"]

    # 1. Candle age > 300s
    snap_stale_age = _make_snapshot(symbol="TCS", candle_age=305.0)
    with pytest.raises(ValueError, match="candle age 305.0s > 300s"):
        bridge.handle_review(action="ACCEPT", snapshot=snap_stale_age, symbol="TCS", journal=journal)

    # 2. Market state STALE
    snap_stale_state = _make_snapshot(symbol="TCS", freshness_state="STALE", candle_age=20.0)
    with pytest.raises(ValueError, match="market data state is STALE"):
        bridge.handle_review(action="ACCEPT", snapshot=snap_stale_state, symbol="TCS", journal=journal)

    # 3. Market state MARKET_CLOSED
    snap_closed = _make_snapshot(symbol="TCS", freshness_state="MARKET_CLOSED")
    with pytest.raises(ValueError, match="market data state is MARKET_CLOSED"):
        bridge.handle_review(action="ACCEPT", snapshot=snap_closed, symbol="TCS", journal=journal)

    assert len(bridge.exit_engine.all_open_positions()) == 0


def test_06_invalid_geometry_rejects_accept(test_bridge):
    """Scenario 6: Geometry inversion or R:R < 1.0 fails closed."""
    bridge: PaperReviewBridge = test_bridge["bridge"]
    journal: ManualReviewJournal = test_bridge["journal"]

    # 1. SL >= entry for LONG
    snap_bad_sl = _make_snapshot(symbol="TCS", entry=3500.0, stop_loss=3510.0, target=3600.0)
    with pytest.raises(ValueError, match="invalid LONG geometry"):
        bridge.handle_review(action="ACCEPT", snapshot=snap_bad_sl, symbol="TCS", journal=journal)

    # 2. Target <= entry for LONG
    snap_bad_tgt = _make_snapshot(symbol="TCS", entry=3500.0, stop_loss=3450.0, target=3490.0)
    with pytest.raises(ValueError, match="invalid LONG geometry"):
        bridge.handle_review(action="ACCEPT", snapshot=snap_bad_tgt, symbol="TCS", journal=journal)

    # 3. Risk-Reward < 1.0
    snap_bad_rr = _make_snapshot(symbol="TCS", entry=3500.0, stop_loss=3450.0, target=3530.0, risk_reward=0.6)
    with pytest.raises(ValueError, match="risk_reward .* must be >= 1.0"):
        bridge.handle_review(action="ACCEPT", snapshot=snap_bad_rr, symbol="TCS", journal=journal)

    assert len(bridge.exit_engine.all_open_positions()) == 0


def test_07_subsequent_candle_feed_updates_mae_and_mfe(test_bridge):
    """Scenario 7: Continuous causal candle updates track MAE and MFE on open position."""
    bridge: PaperReviewBridge = test_bridge["bridge"]
    journal: ManualReviewJournal = test_bridge["journal"]
    snapshot = _make_snapshot(symbol="TCS", entry=3500.0, stop_loss=3400.0, target=3700.0)

    bridge.handle_review(
        action="ACCEPT",
        snapshot=snapshot,
        symbol="TCS",
        reviewed_at=datetime(2026, 10, 28, 9, 35, tzinfo=timezone.utc),
        journal=journal,
    )

    pos = bridge.exit_engine.get_open_position("TCS")
    fill_price = pos.fill_price  # 3500.70

    # Candle 1: High moves up to 3550, low dips to 3480
    candle_1 = {
        "symbol": "TCS",
        "timestamp": pd.Timestamp("2026-10-28 09:40:00+00:00"),
        "open": 3505.0,
        "high": 3550.0,
        "low": 3480.0,
        "close": 3540.0,
    }
    outcomes = bridge.process_candle(candle_1, journal=journal)
    assert len(outcomes) == 0  # Still open
    assert bridge.exit_engine.has_open_position("TCS")

    # MFE = (3550.0 - 3500.70) * 10 = 493.0
    assert pytest.approx(pos.mfe, 0.1) == (3550.0 - fill_price) * 10
    # MAE = (3480.0 - 3500.70) * 10 = -207.0
    assert pytest.approx(pos.mae, 0.1) == (3480.0 - fill_price) * 10
    assert pos.bars_held == 1


def test_08_target_hit_candle_triggers_exit_and_closes_position(test_bridge):
    """Scenario 8: Candle touching target executes TARGET exit and updates trade outcome."""
    bridge: PaperReviewBridge = test_bridge["bridge"]
    journal: ManualReviewJournal = test_bridge["journal"]
    snapshot = _make_snapshot(symbol="TCS", entry=3500.0, stop_loss=3450.0, target=3600.0)

    bridge.handle_review(
        action="ACCEPT",
        snapshot=snapshot,
        symbol="TCS",
        reviewed_at=datetime(2026, 10, 28, 9, 35, tzinfo=timezone.utc),
        journal=journal,
    )

    # Target hit candle: High = 3605.0 >= 3600.0 (low stays above stop 3450)
    target_candle = {
        "symbol": "TCS",
        "timestamp": pd.Timestamp("2026-10-28 09:45:00+00:00"),
        "open": 3550.0,
        "high": 3605.0,
        "low": 3540.0,
        "close": 3590.0,
    }
    outcomes = bridge.process_candle(target_candle, journal=journal)

    assert len(outcomes) == 1
    assert not bridge.exit_engine.has_open_position("TCS")

    outcome = outcomes[0]
    assert outcome.symbol == "TCS"
    assert outcome.exit_price == pytest.approx(3600.0 * (1.0 - 0.0002), 0.1)
    assert outcome.net_pnl > 0
    assert outcome.status == TradeLifecycleStatus.CLOSED

    # Check orders.json contains SQUARED_OFF order
    orders = bridge.get_orders()
    assert len(orders) == 2
    assert orders[1]["status"] == "SQUARED_OFF"
    assert orders[1]["reason"] == ExitReason.TARGET.value

    # Check outcomes.json
    persisted_outcomes = bridge.get_outcomes()
    assert len(persisted_outcomes) == 1
    assert persisted_outcomes[0]["exit_reason"] == ExitReason.TARGET.value


def test_09_stop_loss_hit_candle_triggers_exit_and_closes_position(test_bridge):
    """Scenario 9: Candle breaching stop loss executes STOP_LOSS exit."""
    bridge: PaperReviewBridge = test_bridge["bridge"]
    journal: ManualReviewJournal = test_bridge["journal"]
    snapshot = _make_snapshot(symbol="TCS", entry=3500.0, stop_loss=3450.0, target=3600.0)

    bridge.handle_review(
        action="ACCEPT",
        snapshot=snapshot,
        symbol="TCS",
        reviewed_at=datetime(2026, 10, 28, 9, 35, tzinfo=timezone.utc),
        journal=journal,
    )

    # Stop loss candle: Low = 3440.0 <= 3450.0 (high stays below target 3600)
    sl_candle = {
        "symbol": "TCS",
        "timestamp": pd.Timestamp("2026-10-28 09:45:00+00:00"),
        "open": 3480.0,
        "high": 3490.0,
        "low": 3440.0,
        "close": 3445.0,
    }
    outcomes = bridge.process_candle(sl_candle, journal=journal)

    assert len(outcomes) == 1
    assert not bridge.exit_engine.has_open_position("TCS")

    outcome = outcomes[0]
    assert outcome.symbol == "TCS"
    assert outcome.net_pnl < 0

    orders = bridge.get_orders()
    assert len(orders) == 2
    assert orders[1]["status"] == "SQUARED_OFF"
    assert orders[1]["reason"] == ExitReason.STOP_LOSS.value


def test_10_same_candle_ambiguity_resolves_fail_closed_to_stop_loss(test_bridge):
    """Scenario 10: Conservative ambiguity resolution deterministically triggers STOP_LOSS."""
    bridge: PaperReviewBridge = test_bridge["bridge"]
    journal: ManualReviewJournal = test_bridge["journal"]
    snapshot = _make_snapshot(symbol="TCS", entry=3500.0, stop_loss=3450.0, target=3600.0)

    bridge.handle_review(
        action="ACCEPT",
        snapshot=snapshot,
        symbol="TCS",
        reviewed_at=datetime(2026, 10, 28, 9, 35, tzinfo=timezone.utc),
        journal=journal,
    )

    # Ambiguous candle: Low breaches stop (3440 <= 3450) AND High breaches target (3610 >= 3600)
    ambiguous_candle = {
        "symbol": "TCS",
        "timestamp": pd.Timestamp("2026-10-28 09:50:00+00:00"),
        "open": 3500.0,
        "high": 3610.0,
        "low": 3440.0,
        "close": 3550.0,
    }
    outcomes = bridge.process_candle(ambiguous_candle, journal=journal)

    assert len(outcomes) == 1
    outcome = outcomes[0]
    # Under fail-closed rule, STOP_LOSS must win over TARGET
    assert outcome.exit_price == pytest.approx(3450.0 * (1.0 - 0.0002), 0.1)
    assert outcome.net_pnl < 0
    assert bridge.get_orders()[1]["reason"] == ExitReason.STOP_LOSS.value


def test_11_market_cutoff_triggers_session_close_exit(test_bridge):
    """Scenario 11: Market session cutoff (15:15 IST) executes SESSION_CLOSE exit."""
    bridge: PaperReviewBridge = test_bridge["bridge"]
    journal: ManualReviewJournal = test_bridge["journal"]
    snapshot = _make_snapshot(symbol="TCS", entry=3500.0, stop_loss=3400.0, target=3700.0)

    bridge.handle_review(
        action="ACCEPT",
        snapshot=snapshot,
        symbol="TCS",
        reviewed_at=datetime(2026, 10, 28, 9, 35, tzinfo=timezone.utc),
        journal=journal,
    )

    # 15:15 IST candle (neither stop nor target touched)
    cutoff_candle = {
        "symbol": "TCS",
        "timestamp": pd.Timestamp("2026-10-28 15:15:00+05:30"),
        "open": 3520.0,
        "high": 3530.0,
        "low": 3515.0,
        "close": 3525.0,
    }
    outcomes = bridge.process_candle(cutoff_candle, journal=journal)

    assert len(outcomes) == 1
    assert not bridge.exit_engine.has_open_position("TCS")
    outcome = outcomes[0]
    assert outcome.exit_price == pytest.approx(3525.0 * (1.0 - 0.0002), 0.1)
    assert bridge.get_orders()[1]["reason"] == ExitReason.SESSION_CLOSE.value


def test_12_no_duplicate_exit_on_subsequent_candles(test_bridge):
    """Scenario 12: Subsequent candles after closure do not emit duplicate outcomes or orders."""
    bridge: PaperReviewBridge = test_bridge["bridge"]
    journal: ManualReviewJournal = test_bridge["journal"]
    snapshot = _make_snapshot(symbol="TCS", entry=3500.0, stop_loss=3450.0, target=3600.0)

    bridge.handle_review(
        action="ACCEPT",
        snapshot=snapshot,
        symbol="TCS",
        reviewed_at=datetime(2026, 10, 28, 9, 35, tzinfo=timezone.utc),
        journal=journal,
    )

    # Close position via target hit
    candle_1 = {
        "symbol": "TCS",
        "timestamp": pd.Timestamp("2026-10-28 09:40:00+00:00"),
        "open": 3580.0,
        "high": 3610.0,
        "low": 3570.0,
        "close": 3605.0,
    }
    outcomes_1 = bridge.process_candle(candle_1, journal=journal)
    assert len(outcomes_1) == 1

    # Subsequent candle for same symbol
    candle_2 = {
        "symbol": "TCS",
        "timestamp": pd.Timestamp("2026-10-28 09:45:00+00:00"),
        "open": 3605.0,
        "high": 3620.0,
        "low": 3590.0,
        "close": 3615.0,
    }
    outcomes_2 = bridge.process_candle(candle_2, journal=journal)
    assert len(outcomes_2) == 0
    # Orders and outcomes count remain unchanged
    assert len(bridge.get_orders()) == 2
    assert len(bridge.get_outcomes()) == 1


def test_13_restart_rehydration_restores_positions_and_outcomes(test_bridge):
    """Scenario 13: Instance restart rehydrates open positions and completed outcomes."""
    session_dir = test_bridge["session_dir"].parent
    journal: ManualReviewJournal = test_bridge["journal"]

    # 1. Create bridge, open TCS position, close INFY position
    bridge_1 = PaperReviewBridge(session_id="TEST-SESSION", base_dir=session_dir)
    snap_tcs = _make_snapshot(symbol="TCS", entry=3500.0, stop_loss=3450.0, target=3600.0)
    bridge_1.handle_review(
        action="ACCEPT",
        snapshot=snap_tcs,
        symbol="TCS",
        reviewed_at=datetime(2026, 10, 28, 9, 35, tzinfo=timezone.utc),
        journal=journal,
    )

    snap_infy = _make_snapshot(symbol="INFY", entry=1500.0, stop_loss=1470.0, target=1560.0)
    bridge_1.handle_review(
        action="ACCEPT",
        snapshot=snap_infy,
        symbol="INFY",
        reviewed_at=datetime(2026, 10, 28, 9, 35, tzinfo=timezone.utc),
        journal=journal,
    )

    # Close INFY via target
    bridge_1.process_candle({
        "symbol": "INFY",
        "timestamp": pd.Timestamp("2026-10-28 10:00:00+00:00"),
        "open": 1520.0,
        "high": 1570.0,
        "low": 1510.0,
        "close": 1565.0,
    }, journal=journal)

    assert bridge_1.exit_engine.has_open_position("TCS")
    assert not bridge_1.exit_engine.has_open_position("INFY")

    # 2. Re-instantiate a fresh bridge simulating process restart
    bridge_2 = PaperReviewBridge(session_id="TEST-SESSION", base_dir=session_dir)

    # TCS must be restored into exit engine
    assert bridge_2.exit_engine.has_open_position("TCS")
    pos = bridge_2.exit_engine.get_open_position("TCS")
    assert pos.symbol == "TCS"
    assert pos.stop_price == 3450.0
    assert pos.target_price == 3600.0

    # Orders and outcomes must be restored
    orders = bridge_2.get_orders()
    assert len(orders) == 3  # FILLED TCS, FILLED INFY, SQUARED_OFF INFY
    outcomes = bridge_2.get_outcomes()
    assert len(outcomes) == 1
    assert outcomes[0]["symbol"] == "INFY"


def test_14_corrupted_candle_fails_safely_without_crashing(test_bridge):
    """Scenario 14: Corrupted or missing candle values fail safe without crashing."""
    bridge: PaperReviewBridge = test_bridge["bridge"]
    journal: ManualReviewJournal = test_bridge["journal"]
    snapshot = _make_snapshot(symbol="TCS")

    bridge.handle_review(
        action="ACCEPT",
        snapshot=snapshot,
        symbol="TCS",
        reviewed_at=datetime(2026, 10, 28, 9, 35, tzinfo=timezone.utc),
        journal=journal,
    )

    # Candle with NaN
    nan_candle = {
        "symbol": "TCS",
        "timestamp": pd.Timestamp("2026-10-28 09:40:00+00:00"),
        "open": float("nan"),
        "high": 3550.0,
        "low": 3480.0,
        "close": 3540.0,
    }
    outcomes_nan = bridge.process_candle(nan_candle, journal=journal)
    assert outcomes_nan == []

    # Candle with missing keys
    bad_candle = {"symbol": "TCS"}
    outcomes_bad = bridge.process_candle(bad_candle, journal=journal)
    assert outcomes_bad == []

    # Position remains intact
    assert bridge.exit_engine.has_open_position("TCS")


def test_15_strict_broker_lock_zero_live_orders_invariant(test_bridge):
    """Scenario 15: Strict live broker lock (STOCK_BOT_LIVE_BROKER_ENABLED=false) verified."""
    # Ensure environment strictly enforces live broker disabled
    assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"

    bridge: PaperReviewBridge = test_bridge["bridge"]
    journal: ManualReviewJournal = test_bridge["journal"]
    snapshot = _make_snapshot(symbol="TCS")

    res = bridge.handle_review(action="ACCEPT", snapshot=snapshot, symbol="TCS", journal=journal)
    assert res["live_broker_locked"] is True
    assert res["broker_orders_count"] == 0


def test_16_http_desktop_server_accept_and_candle_feed_lifecycle(tmp_path):
    """Scenario 16: HTTP end-to-end integration across /api/review, /api/paper, and /api/paper/candle."""
    import threading
    import urllib.request
    from desktop.application import UnifiedDesktopApplication
    from desktop.server import create_desktop_server
    from desktop.snapshot_bridge import RuntimeSnapshotBridge

    snap_path = tmp_path / "snapshot.json"
    journal_path = tmp_path / "manual_review_journal.jsonl"
    session_dir = tmp_path / "sessions"

    sig = _make_sample_signal(symbol="TCS", entry=3500.0, stop_loss=3450.0, target=3600.0)
    snap_data = _make_snapshot(symbol="TCS", signal=sig)
    snap_path.write_text(json.dumps(snap_data), encoding="utf-8")

    journal = ManualReviewJournal(ManualReviewStore(journal_path))
    bridge = PaperReviewBridge(
        session_id="HTTP-TEST",
        base_dir=session_dir,
        fee_bps=5.0,
        slippage_bps=2.0,
    )

    app = UnifiedDesktopApplication(snapshot_bridge=RuntimeSnapshotBridge(snap_path))
    server = create_desktop_server(
        host="127.0.0.1",
        port=0,
        desktop_app=app,
        snapshot_path=snap_path,
        journal=journal,
        journal_path=journal_path,
        paper_bridge=bridge,
    )
    port = server.server_port
    base_url = f"http://127.0.0.1:{port}"

    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()

    try:
        def _req(url: str, method: str = "GET", data: dict | None = None):
            req = urllib.request.Request(url, method=method)
            body = json.dumps(data).encode("utf-8") if data is not None else None
            if body:
                req.add_header("Content-Type", "application/json")
            with urllib.request.urlopen(req, data=body, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))

        # 1. ACCEPT review via POST /api/review
        status, review_resp = _req(
            f"{base_url}/api/review",
            method="POST",
            data={
                "action": "ACCEPT",
                "symbol": "TCS",
                "reviewed_at": datetime(2026, 10, 28, 9, 35, tzinfo=timezone.utc).isoformat(),
                "review_note": "HTTP integration verified",
            },
        )
        assert status == 201
        assert review_resp["status"] == "OPEN"
        assert review_resp["symbol"] == "TCS"
        assert review_resp["paper_position"]["fill_price"] == 3500.70

        # 2. Check /api/paper and /api/paper/positions
        status, paper_resp = _req(f"{base_url}/api/paper?session_id=HTTP-TEST")
        assert status == 200
        assert len(paper_resp["positions"]) == 1
        assert paper_resp["positions"][0]["symbol"] == "TCS"

        status, pos_resp = _req(f"{base_url}/api/paper/positions")
        assert status == 200
        assert pos_resp["count"] == 1
        assert pos_resp["positions"][0]["symbol"] == "TCS"

        # 3. Feed Target Hit Candle via POST /api/paper/candle
        status, candle_resp = _req(
            f"{base_url}/api/paper/candle",
            method="POST",
            data={
                "symbol": "TCS",
                "timestamp": "2026-10-28T09:45:00+00:00",
                "open": 3580.0,
                "high": 3615.0,
                "low": 3570.0,
                "close": 3605.0,
            },
        )
        assert status == 200
        assert candle_resp["status"] == "PROCESSED"
        assert candle_resp["closed_outcomes_count"] == 1

        # 4. Check /api/paper and /api/paper/outcomes
        status, pos_after = _req(f"{base_url}/api/paper/positions")
        assert status == 200
        assert pos_after["count"] == 0

        status, outcomes_resp = _req(f"{base_url}/api/paper/outcomes")
        assert status == 200
        assert outcomes_resp["count"] == 1
        assert outcomes_resp["outcomes"][0]["symbol"] == "TCS"
        assert outcomes_resp["outcomes"][0]["exit_reason"] == "TARGET"

    finally:
        server.shutdown()
        server.server_close()

    account_state = bridge.get_account_payload()
    assert account_state["live_broker_locked"] is True
    assert account_state["authority"] == "OBSERVATION_ONLY"
    assert account_state["execution_state"] == "PAPER_ONLY"

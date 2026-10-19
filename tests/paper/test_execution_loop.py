"""Comprehensive integration tests for UnifiedPaperExecutionLoop (SB-PAPER-01.3.6.5)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import patch
import pandas as pd
import pytest

from paper.virtual_session import (
    VirtualAccountSnapshot,
    VirtualIntradaySession,
    VirtualIntradaySessionConfig,
)
from trading.paper.candle_ingestion import CandleBootstrapPolicy, IngestedCandle
from trading.paper.execution_loop import (
    ExecutionCycleResult,
    UnifiedPaperExecutionConfig,
    UnifiedPaperExecutionLoop,
)
from trading.paper.exit_engine import ExitReason, PaperExitEngine
from trading.paper.paper_journal import (
    CURRENT_SCHEMA_VERSION,
    IncompatibleSessionError,
    JournalEventType,
    JournalIOError,
    PaperJournalReader,
    PaperJournalWriter,
)
from trading.paper.pending_order_tracker import OrderLifecycleState
from trading.paper.shortlist_controller import AcceptedCandidate
from trading.risk.engine import RiskConfig


def _utc(hour: int = 9, minute: int = 30, second: int = 0) -> datetime:
    return datetime(2026, 10, 15, hour, minute, second, tzinfo=timezone.utc)


def _build_snapshot_file(
    path: Path,
    *,
    snapshot_time: datetime,
    active_setups: list[dict] | None = None,
    charts: dict[str, list[dict]] | None = None,
    charts_meta: dict[str, dict] | None = None,
    market_status: str = "LIVE_OPEN",
    is_live: bool = True,
    freshness_state: str = "LIVE",
) -> Path:
    if active_setups is None:
        active_setups = []
    if charts is None:
        charts = {}
    if charts_meta is None:
        charts_meta = {}
        for sym in charts:
            charts_meta[sym] = {
                "freshness_state": freshness_state,
                "candle_age_seconds": 15.0,
                "is_forming": False,
            }

    payload = {
        "timestamp": snapshot_time.isoformat(),
        "market": {
            "status": market_status,
            "is_live": is_live,
            "freshness_state": freshness_state,
            "freshness_reason": "Live data active",
            "candle_age_seconds": 15.0,
            "symbol": next(iter(charts.keys())) if charts else "RELIANCE",
            "session_date": "2026-10-15",
            "candle_time": snapshot_time.isoformat(),
            "price": 100.0,
        },
        "metadata": {
            "snapshot_generation_time": snapshot_time.isoformat(),
            "exchange": "NSE",
        },
        "views": {
            "daily_shortlist": {
                "active": active_setups,
                "history": [],
            },
            "charts": charts,
            "charts_meta": charts_meta,
        },
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def _create_journal(tmp_path: Path, session_id: str = "SESSION-UNIFIED-001") -> PaperJournalWriter:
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
            "model_version": "phase9-logistic-v1",
            "risk_version": "RISK-v1.0",
        },
        timestamp=_utc(9, 15, 0),
    )
    return writer


# ==============================================================================
# Scenario 1: Multi-symbol cycle ordering and deterministic results
# ==============================================================================
def test_multi_symbol_cycle_ordering_and_deterministic_results(tmp_path: Path):
    journal = _create_journal(tmp_path)
    now = _utc(9, 20, 5)

    snap_file = tmp_path / "snap1.json"
    _build_snapshot_file(
        snap_file,
        snapshot_time=_utc(9, 20, 0),
        active_setups=[
            {
                "setup_id": "SETUP-INFY-001",
                "symbol": "INFY",
                "direction": "BUY",
                "entry": 1500.0,
                "stop_loss": 1490.0,
                "target": 1520.0,
                "risk_reward": 2.0,
                "valid_until": _utc(10, 0, 0).isoformat(),
                "status": "CONFIRMED",
                "score": 0.9,
                "ltp": 1499.0,
            },
            {
                "setup_id": "SETUP-RELIANCE-001",
                "symbol": "RELIANCE",
                "direction": "BUY",
                "entry": 2500.0,
                "stop_loss": 2480.0,
                "target": 2540.0,
                "risk_reward": 2.0,
                "valid_until": _utc(10, 0, 0).isoformat(),
                "status": "CONFIRMED",
                "score": 0.85,
                "ltp": 2499.0,
            },
        ],
        charts={
            "INFY": [
                {
                    "timestamp": _utc(9, 15, 0).isoformat(),
                    "open": 1502.0,
                    "high": 1505.0,
                    "low": 1498.0,
                    "close": 1501.0,
                    "volume": 1000.0,
                }
            ],
            "RELIANCE": [
                {
                    "timestamp": _utc(9, 15, 0).isoformat(),
                    "open": 2502.0,
                    "high": 2505.0,
                    "low": 2498.0,
                    "close": 2501.0,
                    "volume": 2000.0,
                }
            ],
        },
    )

    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(
            initial_equity=100_000.0,
            bootstrap_policy=CandleBootstrapPolicy.INGEST_ALL_COMPLETED,
        ),
        journal=journal,
        clock=lambda: now,
    )

    result = loop.process_snapshot(snap_file)

    assert result.success is True
    assert len(result.accepted_setups) == 2
    # Ingested candles at 9:15 started <= setup admission, so causal fence prevents fill on same bar
    assert len(result.filled_orders) == 0
    assert len(result.pending_setups) == 2
    assert loop.tracker.is_pending("SETUP-INFY-001")
    assert loop.tracker.is_pending("SETUP-RELIANCE-001")
    assert result.broker_execution is False


# ==============================================================================
# Scenario 2: Existing position exits and new entry evaluation on the same candle
# ==============================================================================
def test_existing_position_exits_and_new_entry_evaluation_on_same_candle(tmp_path: Path):
    journal = _create_journal(tmp_path)
    current_time = _utc(9, 15, 5)

    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(initial_equity=100_000.0),
        journal=journal,
        clock=lambda: current_time,
    )

    # 1. Admit candidate setup for RELIANCE at 09:15
    snap1 = tmp_path / "snap2_1.json"
    _build_snapshot_file(
        snap1,
        snapshot_time=_utc(9, 15, 0),
        active_setups=[
            {
                "setup_id": "SETUP-RELIANCE-NEW",
                "symbol": "RELIANCE",
                "direction": "BUY",
                "entry": 2520.0,
                "stop_loss": 2500.0,
                "target": 2560.0,
                "risk_reward": 2.0,
                "valid_until": _utc(10, 0, 0).isoformat(),
                "status": "CONFIRMED",
                "score": 0.95,
                "ltp": 2525.0,
            }
        ],
        charts={
            "RELIANCE": [
                {
                    "timestamp": _utc(9, 10, 0).isoformat(),
                    "open": 2500.0,
                    "high": 2510.0,
                    "low": 2495.0,
                    "close": 2505.0,
                    "volume": 1000.0,
                }
            ]
        },
    )
    res1 = loop.process_snapshot(snap1)
    assert len(res1.accepted_setups) == 1
    assert loop.tracker.is_pending("SETUP-RELIANCE-NEW")

    # 2. Manually open a pre-existing position on RELIANCE at 09:15
    from paper.runtime import PaperOrder, PaperOrderStatus
    from trading.strategy.models import StrategyDirection

    pre_order = PaperOrder(
        timestamp=pd.Timestamp(_utc(9, 15, 0)),
        symbol="RELIANCE",
        direction=StrategyDirection.LONG,
        requested_price=2500.0,
        fill_price=2500.0,
        quantity=10.0,
        status=PaperOrderStatus.FILLED,
        fees=12.5,
        slippage_cost=5.0,
        reason="PRE-SETUP-001",
    )
    loop.exit_engine.open_position(
        pre_order,
        stop_price=2480.0,
        target_price=2530.0,
        trade_id="TRADE-PRE-EXISTING",
    )
    assert loop.exit_engine.has_open_position("RELIANCE")

    # 3. Snapshot 2 arrives at 09:25 with completed 09:20 candle
    current_time = _utc(9, 25, 5)
    snap2 = tmp_path / "snap2_2.json"
    _build_snapshot_file(
        snap2,
        snapshot_time=_utc(9, 25, 0),
        active_setups=[],
        charts={
            "RELIANCE": [
                {
                    # Candle at 09:20 touches 2535 (hits target 2530 of pre-existing position)
                    # and also touches low 2515 (touches entry 2520 of new setup!)
                    "timestamp": _utc(9, 20, 0).isoformat(),
                    "open": 2525.0,
                    "high": 2535.0,
                    "low": 2515.0,
                    "close": 2530.0,
                    "volume": 5000.0,
                }
            ]
        },
    )

    result = loop.process_snapshot(snap2)

    assert result.success is True
    # Pre-existing position exited at target (2530)
    assert len(result.exited_trades) == 1
    assert result.exited_trades[0].symbol == "RELIANCE"
    assert loop.exit_engine.exit_reasons["TRADE-PRE-EXISTING"] == ExitReason.TARGET

    # Capital and symbol slot freed, allowing new setup to fill on that same candle
    assert len(result.filled_orders) == 1
    assert result.filled_orders[0].setup_id == "SETUP-RELIANCE-NEW"
    assert result.filled_orders[0].new_state is OrderLifecycleState.FILLED

    # New position is now open in exit_engine
    assert loop.exit_engine.has_open_position("RELIANCE")
    new_pos = loop.exit_engine.get_open_position("RELIANCE")
    assert new_pos.trade_id.startswith("TRADE-RELIANCE-SETUP-RELIANCE-NEW")


# ==============================================================================
# Scenario 3: No same-candle stop/target evaluation for newly opened positions
# ==============================================================================
def test_no_same_candle_stop_target_evaluation_for_newly_opened_positions(tmp_path: Path):
    journal = _create_journal(tmp_path)
    current_time = _utc(9, 15, 5)

    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(initial_equity=100_000.0),
        journal=journal,
        clock=lambda: current_time,
    )

    # 1. Admit candidate at 09:15
    snap1 = tmp_path / "snap3_1.json"
    _build_snapshot_file(
        snap1,
        snapshot_time=_utc(9, 15, 0),
        active_setups=[
            {
                "setup_id": "SETUP-TEST-NO-LOOKAHEAD",
                "symbol": "TCS",
                "direction": "BUY",
                "entry": 100.0,
                "stop_loss": 95.0,
                "target": 110.0,
                "risk_reward": 2.0,
                "valid_until": _utc(10, 0, 0).isoformat(),
                "status": "CONFIRMED",
                "score": 0.9,
                "ltp": 101.0,
            }
        ],
        charts={
            "TCS": [
                {
                    "timestamp": _utc(9, 10, 0).isoformat(),
                    "open": 100.0,
                    "high": 102.0,
                    "low": 99.0,
                    "close": 101.0,
                    "volume": 1000.0,
                }
            ]
        },
    )
    res1 = loop.process_snapshot(snap1)
    assert loop.tracker.is_pending("SETUP-TEST-NO-LOOKAHEAD")

    # 2. 09:25 snapshot delivers 09:20 candle
    current_time = _utc(9, 25, 5)
    snap2 = tmp_path / "snap3_2.json"
    _build_snapshot_file(
        snap2,
        snapshot_time=_utc(9, 25, 0),
        active_setups=[],
        charts={
            "TCS": [
                {
                    # Candle at 09:20 touches entry (low 99.0 <= 100.0)
                    # BUT ALSO reaches high 115.0 (which breaches target 110.0!)
                    # and low 99.0 > stop 95.0 (no stop breach)
                    "timestamp": _utc(9, 20, 0).isoformat(),
                    "open": 102.0,
                    "high": 115.0,
                    "low": 99.0,
                    "close": 105.0,
                    "volume": 10000.0,
                }
            ]
        },
    )

    result = loop.process_snapshot(snap2)

    assert result.success is True
    # The order was filled on this candle
    assert len(result.filled_orders) == 1
    assert result.filled_orders[0].setup_id == "SETUP-TEST-NO-LOOKAHEAD"

    # LOOKAHEAD PREVENTION INVARIANT:
    # Newly opened position must NOT be exited by the 09:20 candle extremes!
    assert len(result.exited_trades) == 0
    assert loop.exit_engine.has_open_position("TCS")
    pos = loop.exit_engine.get_open_position("TCS")
    assert pos.bars_held == 0  # Not yet evaluated against any subsequent bar!


# ==============================================================================
# Scenario 4: Partial-cycle crash and restart
# ==============================================================================
def test_partial_cycle_crash_and_restart(tmp_path: Path):
    journal_path = tmp_path / "crash_session.jsonl"
    journal = PaperJournalWriter(journal_path, session_id="SESSION-CRASH-001")
    journal.append(
        JournalEventType.SESSION_INIT,
        {
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
            "strategy_version": "STRAT-v1.0",
            "model_version": "phase9-logistic-v1",
            "risk_version": "RISK-v1.0",
        },
        timestamp=_utc(9, 15, 0),
    )

    current_time = _utc(9, 15, 5)
    loop1 = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(initial_equity=100_000.0),
        journal=journal,
        clock=lambda: current_time,
    )

    # Admit setup at 09:15
    snap1 = tmp_path / "snap_crash_1.json"
    _build_snapshot_file(
        snap1,
        snapshot_time=_utc(9, 15, 0),
        active_setups=[
            {
                "setup_id": "SETUP-CRASH-001",
                "symbol": "INFY",
                "direction": "BUY",
                "entry": 100.0,
                "stop_loss": 95.0,
                "target": 110.0,
                "risk_reward": 2.0,
                "valid_until": _utc(10, 0, 0).isoformat(),
                "status": "CONFIRMED",
                "score": 0.9,
                "ltp": 101.0,
            }
        ],
        charts={
            "INFY": [
                {
                    "timestamp": _utc(9, 10, 0).isoformat(),
                    "open": 101.0,
                    "high": 102.0,
                    "low": 100.0,
                    "close": 101.0,
                    "volume": 1000.0,
                }
            ]
        },
    )
    loop1.process_snapshot(snap1)

    # 09:25 snapshot delivers 09:20 candle -> fills setup
    current_time = _utc(9, 25, 5)
    snap2 = tmp_path / "snap_crash_2.json"
    _build_snapshot_file(
        snap2,
        snapshot_time=_utc(9, 25, 0),
        active_setups=[],
        charts={
            "INFY": [
                {
                    "timestamp": _utc(9, 20, 0).isoformat(),
                    "open": 102.0,
                    "high": 103.0,
                    "low": 99.0,
                    "close": 101.0,
                    "volume": 5000.0,
                }
            ]
        },
    )
    res2 = loop1.process_snapshot(snap2)
    assert res2.success is True
    assert len(res2.filled_orders) == 1
    assert loop1.exit_engine.has_open_position("INFY")

    # Simulate process crash and restart with a fresh loop pointing to the same journal
    journal_recovered = PaperJournalWriter(journal_path, session_id="SESSION-CRASH-001")
    now_restart = _utc(9, 30, 5)
    loop2 = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(initial_equity=100_000.0),
        journal=journal_recovered,
        clock=lambda: now_restart,
    )

    # Verify state reconstructed cleanly
    assert loop2.exit_engine.has_open_position("INFY")
    assert loop2.tracker.is_filled("SETUP-CRASH-001")
    assert not loop2.tracker.is_pending("SETUP-CRASH-001")

    # Re-running the same snapshot must not duplicate fills or candles
    res_repeat = loop2.process_snapshot(snap2)
    assert len(res_repeat.filled_orders) == 0


# ==============================================================================
# Scenario 5: Journal failure at durable transitions fails closed and poisons writer
# ==============================================================================
def test_journal_failure_at_durable_transitions_poisons_writer_and_fails_closed(tmp_path: Path):
    journal = _create_journal(tmp_path)
    now = _utc(9, 25, 5)

    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(initial_equity=100_000.0),
        journal=journal,
        clock=lambda: now,
    )

    snap = tmp_path / "snap_io_fail.json"
    _build_snapshot_file(
        snap,
        snapshot_time=_utc(9, 25, 0),
        active_setups=[
            {
                "setup_id": "SETUP-IO-FAIL",
                "symbol": "TCS",
                "direction": "BUY",
                "entry": 100.0,
                "stop_loss": 95.0,
                "target": 110.0,
                "risk_reward": 2.0,
                "valid_until": _utc(10, 0, 0).isoformat(),
                "status": "CONFIRMED",
                "score": 0.9,
                "ltp": 101.0,
            }
        ],
        charts={
            "TCS": [
                {
                    "timestamp": _utc(9, 20, 0).isoformat(),
                    "open": 102.0,
                    "high": 103.0,
                    "low": 99.0,
                    "close": 101.0,
                    "volume": 1000.0,
                }
            ]
        },
    )

    # Patch os.fsync to simulate I/O crash during setup admission
    with patch("os.fsync", side_effect=OSError("Disk full simulated")):
        with pytest.raises(JournalIOError):
            loop.process_snapshot(snap)

    # Verify writer is poisoned
    assert journal.is_poisoned is True

    # Subsequent attempts must immediately fail closed without writing bytes
    with pytest.raises(JournalIOError, match="poisoned"):
        loop.process_snapshot(snap)


# ==============================================================================
# Scenario 6: Snapshot staleness, malformed snapshots, and closed-market gates
# ==============================================================================
def test_snapshot_staleness_malformed_snapshots_and_closed_market_gates(tmp_path: Path):
    journal = _create_journal(tmp_path)
    now = _utc(9, 30, 0)

    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(
            initial_equity=100_000.0,
            max_heartbeat_age_seconds=30.0,
            max_future_skew_seconds=2.0,
            require_live_market=True,
        ),
        journal=journal,
        clock=lambda: now,
    )

    # 1. Stale snapshot (>30s)
    stale_file = tmp_path / "snap_stale.json"
    _build_snapshot_file(
        stale_file,
        snapshot_time=now - timedelta(seconds=45),
        active_setups=[],
    )
    res_stale = loop.process_snapshot(stale_file)
    assert res_stale.success is False
    assert any("heartbeat is stale" in err.lower() for err in res_stale.errors)

    # 2. Future skew (>2s)
    future_file = tmp_path / "snap_future.json"
    _build_snapshot_file(
        future_file,
        snapshot_time=now + timedelta(seconds=10),
        active_setups=[],
    )
    res_future = loop.process_snapshot(future_file)
    assert res_future.success is False
    assert any("future" in err.lower() for err in res_future.errors)

    # 3. Market closed when require_live_market=True
    closed_file = tmp_path / "snap_closed.json"
    _build_snapshot_file(
        closed_file,
        snapshot_time=now,
        active_setups=[],
        market_status="CLOSED",
        is_live=False,
    )
    res_closed = loop.process_snapshot(closed_file)
    assert res_closed.success is False
    assert any("closed" in err.lower() or "not live" in err.lower() for err in res_closed.errors)


# ==============================================================================
# Scenario 7: Risk constraints across competing candidates
# ==============================================================================
def test_risk_constraints_across_competing_candidates(tmp_path: Path):
    journal = _create_journal(tmp_path)
    current_time = _utc(9, 15, 5)

    risk_cfg = RiskConfig(
        max_open_positions=1,  # Max 1 position concurrency
        risk_per_trade=0.005,
        max_gross_exposure=0.75,
    )

    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(
            initial_equity=100_000.0,
            risk_config=risk_cfg,
        ),
        journal=journal,
        clock=lambda: current_time,
    )

    # 1. Admit SYM1 and SYM2 setups at 09:15
    snap1 = tmp_path / "snap_risk_1.json"
    _build_snapshot_file(
        snap1,
        snapshot_time=_utc(9, 15, 0),
        active_setups=[
            {
                "setup_id": "SETUP-SYM1-001",
                "symbol": "SYM1",
                "direction": "BUY",
                "entry": 100.0,
                "stop_loss": 95.0,
                "target": 110.0,
                "risk_reward": 2.0,
                "valid_until": _utc(10, 0, 0).isoformat(),
                "status": "CONFIRMED",
                "score": 0.9,
                "ltp": 101.0,
            },
            {
                "setup_id": "SETUP-SYM2-002",
                "symbol": "SYM2",
                "direction": "BUY",
                "entry": 200.0,
                "stop_loss": 190.0,
                "target": 220.0,
                "risk_reward": 2.0,
                "valid_until": _utc(10, 0, 0).isoformat(),
                "status": "CONFIRMED",
                "score": 0.85,
                "ltp": 201.0,
            },
        ],
        charts={
            "SYM1": [
                {
                    "timestamp": _utc(9, 10, 0).isoformat(),
                    "open": 102.0,
                    "high": 103.0,
                    "low": 100.0,
                    "close": 101.0,
                    "volume": 1000.0,
                }
            ],
            "SYM2": [
                {
                    "timestamp": _utc(9, 10, 0).isoformat(),
                    "open": 202.0,
                    "high": 203.0,
                    "low": 200.0,
                    "close": 201.0,
                    "volume": 1000.0,
                }
            ],
        },
    )
    loop.process_snapshot(snap1)

    # 2. Snapshot 2 at 09:25 delivers 09:20 candles for both
    current_time = _utc(9, 25, 5)
    snap2 = tmp_path / "snap_risk_2.json"
    _build_snapshot_file(
        snap2,
        snapshot_time=_utc(9, 25, 0),
        active_setups=[],
        charts={
            "SYM1": [
                {
                    "timestamp": _utc(9, 20, 0).isoformat(),
                    "open": 102.0,
                    "high": 103.0,
                    "low": 99.0,
                    "close": 101.0,
                    "volume": 1000.0,
                }
            ],
            "SYM2": [
                {
                    "timestamp": _utc(9, 20, 0).isoformat(),
                    "open": 202.0,
                    "high": 203.0,
                    "low": 198.0,
                    "close": 201.0,
                    "volume": 1000.0,
                }
            ],
        },
    )

    res = loop.process_snapshot(snap2)

    assert res.success is True
    # SYM1 evaluates first (sorted alphabetically) and fills
    assert len(res.filled_orders) == 1
    assert res.filled_orders[0].setup_id == "SETUP-SYM1-001"

    # SYM2 is blocked by max_open_positions=1 concurrency limit and remains pending
    assert loop.tracker.is_pending("SETUP-SYM2-002")
    assert any("PendingSetup:SYM2:SETUP-SYM2-002" in item for item in res.unresolved_items)


# ==============================================================================
# Scenario 8: Fee, PnL, and Equity reconciliation
# ==============================================================================
def test_fee_pnl_equity_reconciliation(tmp_path: Path):
    journal = _create_journal(tmp_path)
    current_time = _utc(9, 15, 5)

    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(
            initial_equity=100_000.0,
            fee_bps=5.0,
            slippage_bps=2.0,
        ),
        journal=journal,
        clock=lambda: current_time,
    )

    # 1. Admit candidate at 09:15
    snap1 = tmp_path / "snap_recon_1.json"
    _build_snapshot_file(
        snap1,
        snapshot_time=_utc(9, 15, 0),
        active_setups=[
            {
                "setup_id": "SETUP-RECON-001",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 200.0,
                "stop_loss": 190.0,
                "target": 220.0,
                "risk_reward": 2.0,
                "valid_until": _utc(10, 0, 0).isoformat(),
                "status": "CONFIRMED",
                "score": 0.9,
                "ltp": 201.0,
            }
        ],
        charts={
            "ITC": [
                {
                    "timestamp": _utc(9, 10, 0).isoformat(),
                    "open": 202.0,
                    "high": 203.0,
                    "low": 200.0,
                    "close": 201.0,
                    "volume": 1000.0,
                }
            ]
        },
    )
    loop.process_snapshot(snap1)

    # 2. 09:25 snapshot delivers 09:20 candle -> fills position
    current_time = _utc(9, 25, 5)
    snap2 = tmp_path / "snap_recon_2.json"
    _build_snapshot_file(
        snap2,
        snapshot_time=_utc(9, 25, 0),
        active_setups=[],
        charts={
            "ITC": [
                {
                    "timestamp": _utc(9, 20, 0).isoformat(),
                    "open": 202.0,
                    "high": 203.0,
                    "low": 199.0,
                    "close": 201.0,
                    "volume": 1000.0,
                }
            ]
        },
    )
    res2 = loop.process_snapshot(snap2)
    assert len(res2.filled_orders) == 1

    snap_acct2 = res2.account_snapshot
    assert snap_acct2 is not None
    # Entry fees are deducted from realized P&L even while position is open
    pos = loop.exit_engine.get_open_position("ITC")
    assert snap_acct2.realized_pnl == pytest.approx(-pos.entry_fees, rel=1e-5)
    assert snap_acct2.open_positions == 1
    assert snap_acct2.equity == pytest.approx(100_000.0 + snap_acct2.realized_pnl + snap_acct2.unrealized_pnl, rel=1e-5)

    # 3. Close position via subsequent candle reaching target (220.0)
    current_time = _utc(9, 30, 5)
    snap3 = tmp_path / "snap_recon_3.json"
    _build_snapshot_file(
        snap3,
        snapshot_time=_utc(9, 30, 0),
        active_setups=[],
        charts={
            "ITC": [
                {
                    "timestamp": _utc(9, 25, 0).isoformat(),
                    "open": 205.0,
                    "high": 225.0,
                    "low": 204.0,
                    "close": 222.0,
                    "volume": 2000.0,
                }
            ]
        },
    )

    res3 = loop.process_snapshot(snap3)
    assert len(res3.exited_trades) == 1
    trade = res3.exited_trades[0]
    snap_acct3 = res3.account_snapshot
    assert snap_acct3 is not None

    # Realized P&L in VirtualIntradaySession exactly equals net_pnl of closed trade
    assert snap_acct3.open_positions == 0
    assert snap_acct3.unrealized_pnl == 0.0
    assert snap_acct3.realized_pnl == pytest.approx(trade.net_pnl, rel=1e-5)
    assert snap_acct3.equity == pytest.approx(100_000.0 + trade.net_pnl, rel=1e-5)


# ==============================================================================
# Scenario 9: Session cutoff and finalized-session rejection
# ==============================================================================
def test_session_cutoff_and_finalized_session_rejection(tmp_path: Path):
    journal = _create_journal(tmp_path)
    # 15:16 IST is past the 15:15 cutoff
    market_tz = timezone(timedelta(hours=5, minutes=30))
    now_cutoff = datetime(2026, 10, 15, 15, 16, 0, tzinfo=market_tz).astimezone(timezone.utc)

    ee = PaperExitEngine(session_cutoff_time="15:15")
    vs = VirtualIntradaySession(
        exit_engine=ee,
        config=VirtualIntradaySessionConfig(
            initial_equity=100_000.0,
            output_dir=tmp_path / "virtual_sessions",
        ),
    )

    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(
            initial_equity=100_000.0,
            session_cutoff_time="15:15",
        ),
        exit_engine=ee,
        journal=journal,
        virtual_session=vs,
        clock=lambda: now_cutoff,
    )

    # Manually place an open position
    from paper.runtime import PaperOrder, PaperOrderStatus
    from trading.strategy.models import StrategyDirection

    order = PaperOrder(
        timestamp=pd.Timestamp(now_cutoff - timedelta(minutes=30)),
        symbol="RELIANCE",
        direction=StrategyDirection.LONG,
        requested_price=2500.0,
        fill_price=2500.0,
        quantity=10.0,
        status=PaperOrderStatus.FILLED,
        fees=12.5,
        slippage_cost=5.0,
        reason="PRE-CUTOFF",
    )
    loop.exit_engine.open_position(order, stop_price=2400.0, target_price=2600.0)

    snap = tmp_path / "snap_cutoff.json"
    _build_snapshot_file(
        snap,
        snapshot_time=now_cutoff - timedelta(seconds=10),
        active_setups=[],
        charts={
            "RELIANCE": [
                {
                    "timestamp": (now_cutoff - timedelta(minutes=5)).isoformat(),
                    "open": 2510.0,
                    "high": 2515.0,
                    "low": 2505.0,
                    "close": 2512.0,
                    "volume": 1000.0,
                }
            ]
        },
    )

    res = loop.process_snapshot(snap)
    assert res.success is True
    # The position was closed due to cutoff
    assert len(res.exited_trades) == 1
    assert loop.exit_engine.exit_reasons["PRE-CUTOFF:RELIANCE:" + pd.Timestamp(now_cutoff - timedelta(minutes=30)).strftime("%Y%m%d%H%M%S")] == ExitReason.SESSION_CLOSE
    assert not loop.exit_engine.has_open_position("RELIANCE")

    # Explicitly finalize session
    loop.finalize_session()
    assert loop.is_finalized is True

    # Subsequent process_snapshot must fail closed
    with pytest.raises(IncompatibleSessionError, match="finalized"):
        loop.process_snapshot(snap)


# ==============================================================================
# Scenario 10: Explicit broker-lock assertions
# ==============================================================================
def test_explicit_broker_lock_assertions(tmp_path: Path):
    # 1. Config rejects broker_execution=True
    with pytest.raises(ValueError, match="broker_execution must be strictly False"):
        UnifiedPaperExecutionConfig(broker_execution=True)

    # 2. Cycle result rejects broker_execution=True
    with pytest.raises(ValueError, match="broker_execution must be strictly False"):
        ExecutionCycleResult(
            cycle_id="CYCLE-TEST",
            success=True,
            evaluation_time=_utc(),
            snapshot_timestamp=_utc(),
            snapshot_path=tmp_path,
            accepted_setups=(),
            rejected_setups=(),
            pending_setups=(),
            filled_orders=(),
            exited_trades=(),
            unresolved_items=(),
            account_snapshot=None,
            errors=(),
            broker_execution=True,
        )

    # 3. Running loop asserts broker_execution=False across components
    journal = _create_journal(tmp_path)
    loop = UnifiedPaperExecutionLoop(journal=journal)
    assert loop.config.broker_execution is False
    assert getattr(loop.controller, "broker_execution", False) is False
    assert getattr(loop.candle_engine, "broker_execution", False) is False
    assert getattr(loop.tracker, "broker_execution", False) is False


# ==============================================================================
# Scenario 11: Session Cutoff Entry Suppression and Hardening (SB-PAPER-01.3.6.7)
# ==============================================================================
def test_entry_suppression_on_15_10_to_15_15_candle(tmp_path: Path):
    """Requirement 1: Entry suppression on the 15:10–15:15 candle."""
    journal = _create_journal(tmp_path, "SESSION-CUTOFF-1510")
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    current_time = datetime(2026, 10, 15, 15, 0, 5, tzinfo=ist_tz).astimezone(timezone.utc)

    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(initial_equity=100_000.0, session_cutoff_time="15:15"),
        journal=journal,
        clock=lambda: current_time,
    )

    # 1. First admit setup at 15:00 IST
    setup_snap = tmp_path / "snap_setup_1510.json"
    _build_snapshot_file(
        setup_snap,
        snapshot_time=datetime(2026, 10, 15, 15, 0, 0, tzinfo=ist_tz).astimezone(timezone.utc),
        active_setups=[
            {
                "setup_id": "SETUP-CUTOFF-1510",
                "symbol": "INFY",
                "direction": "BUY",
                "entry": 100.0,
                "stop_loss": 95.0,
                "target": 110.0,
                "risk_reward": 2.0,
                "valid_until": datetime(2026, 10, 15, 15, 30, 0, tzinfo=ist_tz).astimezone(timezone.utc).isoformat(),
                "status": "CONFIRMED",
            }
        ],
    )
    res1 = loop.process_snapshot(setup_snap)
    assert res1.success is True
    assert len(res1.accepted_setups) == 1
    assert loop.tracker.is_pending("SETUP-CUTOFF-1510")

    # 2. Advance clock to 15:14:05 (< 15:15 cutoff); candle 15:10–15:15 touches entry
    current_time = datetime(2026, 10, 15, 15, 14, 5, tzinfo=ist_tz).astimezone(timezone.utc)
    candle_snap = tmp_path / "snap_candle_1510.json"
    _build_snapshot_file(
        candle_snap,
        snapshot_time=datetime(2026, 10, 15, 15, 14, 0, tzinfo=ist_tz).astimezone(timezone.utc),
        charts={
            "INFY": [
                {
                    "timestamp": datetime(2026, 10, 15, 15, 10, 0, tzinfo=ist_tz).astimezone(timezone.utc).isoformat(),
                    "open": 101.0,
                    "high": 102.0,
                    "low": 99.0,
                    "close": 100.5,
                    "volume": 1000.0,
                }
            ]
        },
    )
    res2 = loop.process_snapshot(candle_snap)
    assert res2.success is True
    # MUST NOT create new positions
    assert len(res2.filled_orders) == 0
    assert not loop.exit_engine.has_open_position("INFY")


def test_entry_suppression_on_15_15_to_15_20_candle(tmp_path: Path):
    """Requirement 2: Entry suppression on the 15:15–15:20 candle."""
    journal = _create_journal(tmp_path, "SESSION-CUTOFF-1515")
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    current_time = datetime(2026, 10, 15, 15, 0, 5, tzinfo=ist_tz).astimezone(timezone.utc)

    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(initial_equity=100_000.0, session_cutoff_time="15:15"),
        journal=journal,
        clock=lambda: current_time,
    )

    setup_snap = tmp_path / "snap_setup_1515.json"
    _build_snapshot_file(
        setup_snap,
        snapshot_time=datetime(2026, 10, 15, 15, 0, 0, tzinfo=ist_tz).astimezone(timezone.utc),
        active_setups=[
            {
                "setup_id": "SETUP-CUTOFF-1515",
                "symbol": "TCS",
                "direction": "BUY",
                "entry": 100.0,
                "stop_loss": 95.0,
                "target": 110.0,
                "risk_reward": 2.0,
                "valid_until": datetime(2026, 10, 15, 15, 30, 0, tzinfo=ist_tz).astimezone(timezone.utc).isoformat(),
                "status": "CONFIRMED",
            }
        ],
    )
    res1 = loop.process_snapshot(setup_snap)
    assert res1.success is True
    assert loop.tracker.is_pending("SETUP-CUTOFF-1515")

    # Advance clock to 15:19:05; candle 15:15–15:20 touches entry
    current_time = datetime(2026, 10, 15, 15, 19, 5, tzinfo=ist_tz).astimezone(timezone.utc)
    candle_snap = tmp_path / "snap_candle_1515.json"
    _build_snapshot_file(
        candle_snap,
        snapshot_time=datetime(2026, 10, 15, 15, 19, 0, tzinfo=ist_tz).astimezone(timezone.utc),
        charts={
            "TCS": [
                {
                    "timestamp": datetime(2026, 10, 15, 15, 15, 0, tzinfo=ist_tz).astimezone(timezone.utc).isoformat(),
                    "open": 101.0,
                    "high": 102.0,
                    "low": 99.0,
                    "close": 100.5,
                    "volume": 1000.0,
                }
            ]
        },
    )
    res2 = loop.process_snapshot(candle_snap)
    assert res2.success is True
    assert len(res2.filled_orders) == 0
    assert not loop.exit_engine.has_open_position("TCS")


def test_entry_suppression_when_authoritative_time_reaches_15_15_ist(tmp_path: Path):
    """Requirement 3: Entry suppression when authoritative time reaches exactly 15:15 IST."""
    journal = _create_journal(tmp_path, "SESSION-CUTOFF-EXACT")
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    current_time = datetime(2026, 10, 15, 15, 0, 5, tzinfo=ist_tz).astimezone(timezone.utc)

    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(initial_equity=100_000.0, session_cutoff_time="15:15"),
        journal=journal,
        clock=lambda: current_time,
    )

    setup_snap = tmp_path / "snap_setup_exact.json"
    _build_snapshot_file(
        setup_snap,
        snapshot_time=datetime(2026, 10, 15, 15, 0, 0, tzinfo=ist_tz).astimezone(timezone.utc),
        active_setups=[
            {
                "setup_id": "SETUP-EXACT-1515",
                "symbol": "WIPRO",
                "direction": "BUY",
                "entry": 100.0,
                "stop_loss": 95.0,
                "target": 110.0,
                "risk_reward": 2.0,
                "valid_until": datetime(2026, 10, 15, 15, 30, 0, tzinfo=ist_tz).astimezone(timezone.utc).isoformat(),
                "status": "CONFIRMED",
            }
        ],
    )
    res1 = loop.process_snapshot(setup_snap)
    assert res1.success is True
    assert loop.tracker.is_pending("SETUP-EXACT-1515")

    # Advance clock to exactly 15:15:05 IST; snapshot timestamp is 15:15:00 IST
    current_time = datetime(2026, 10, 15, 15, 15, 5, tzinfo=ist_tz).astimezone(timezone.utc)
    candle_snap = tmp_path / "snap_candle_exact.json"
    _build_snapshot_file(
        candle_snap,
        snapshot_time=datetime(2026, 10, 15, 15, 15, 0, tzinfo=ist_tz).astimezone(timezone.utc),
        charts={
            "WIPRO": [
                {
                    "timestamp": datetime(2026, 10, 15, 15, 5, 0, tzinfo=ist_tz).astimezone(timezone.utc).isoformat(),
                    "open": 101.0,
                    "high": 102.0,
                    "low": 99.0,
                    "close": 100.5,
                    "volume": 1000.0,
                }
            ]
        },
    )
    res2 = loop.process_snapshot(candle_snap)
    assert res2.success is True
    assert len(res2.filled_orders) == 0
    assert not loop.exit_engine.has_open_position("WIPRO")


def test_existing_positions_receive_cutoff_exits_at_15_15_ist(tmp_path: Path):
    """Requirement 4: Existing positions still receive cutoff exits."""
    journal = _create_journal(tmp_path, "SESSION-CUTOFF-EXITS")
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    now_1515 = datetime(2026, 10, 15, 15, 15, 0, tzinfo=ist_tz).astimezone(timezone.utc)

    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(initial_equity=100_000.0, session_cutoff_time="15:15"),
        journal=journal,
        clock=lambda: now_1515,
    )

    from paper.runtime import PaperOrder, PaperOrderStatus
    from trading.strategy.models import StrategyDirection

    order = PaperOrder(
        timestamp=pd.Timestamp(now_1515 - timedelta(minutes=45)),
        symbol="SBIN",
        direction=StrategyDirection.LONG,
        requested_price=500.0,
        fill_price=500.0,
        quantity=20.0,
        status=PaperOrderStatus.FILLED,
        fees=5.0,
        slippage_cost=2.0,
        reason="SETUP-PRE-EXISTING",
    )
    loop.exit_engine.open_position(order, stop_price=480.0, target_price=550.0)
    assert loop.exit_engine.has_open_position("SBIN")

    snap = tmp_path / "snap_1515_exit.json"
    _build_snapshot_file(
        snap,
        snapshot_time=now_1515,
        charts={
            "SBIN": [
                {
                    "timestamp": datetime(2026, 10, 15, 15, 10, 0, tzinfo=ist_tz).astimezone(timezone.utc).isoformat(),
                    "open": 502.0,
                    "high": 505.0,
                    "low": 501.0,
                    "close": 504.0,
                    "volume": 5000.0,
                }
            ]
        },
    )

    res = loop.process_snapshot(snap)
    assert res.success is True
    # Position closed with SESSION_CLOSE
    assert len(res.exited_trades) == 1
    assert not loop.exit_engine.has_open_position("SBIN")
    assert loop.exit_engine.exit_reasons["SETUP-PRE-EXISTING:SBIN:" + pd.Timestamp(now_1515 - timedelta(minutes=45)).strftime("%Y%m%d%H%M%S")] == ExitReason.SESSION_CLOSE


def test_session_finalization_remains_at_15_30_ist_boundary(tmp_path: Path):
    """Requirement 5: Session finalization remains at the existing 15:30 IST boundary."""
    journal = _create_journal(tmp_path, "SESSION-FINAL-1530")
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    now_1530 = datetime(2026, 10, 15, 15, 30, 0, tzinfo=ist_tz).astimezone(timezone.utc)

    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(
            initial_equity=100_000.0,
            session_cutoff_time="15:15",
            session_close_time="15:30",
        ),
        journal=journal,
        clock=lambda: now_1530,
    )

    assert loop.virtual_session.config.session_close == "15:30"
    assert loop.config.session_close_time == "15:30"

    loop.finalize_session()
    assert loop.is_finalized is True
    assert loop.journal.is_finalized is True


@pytest.mark.parametrize("close_mode", ["cutoff", "finalize"])
def test_multiple_position_closures_preserve_trade_ids(
    tmp_path: Path,
    close_mode: str,
):
    """Each POSITION_CLOSED journal event must retain its own trade ID."""
    ist_tz = timezone(timedelta(hours=5, minutes=30))
    now = datetime(2026, 10, 15, 15, 16, 0, tzinfo=ist_tz).astimezone(
        timezone.utc
    )
    session_id = f"SESSION-MULTI-CLOSE-{close_mode.upper()}"
    journal = _create_journal(tmp_path, session_id)

    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(
            initial_equity=100_000.0,
            session_cutoff_time="15:15",
        ),
        journal=journal,
        clock=lambda: now,
    )

    from paper.runtime import PaperOrder, PaperOrderStatus
    from trading.strategy.models import StrategyDirection

    expected = {
        "RELIANCE": "TRADE-RELIANCE-001",
        "SBIN": "TRADE-SBIN-002",
    }

    for index, (symbol, trade_id) in enumerate(expected.items()):
        order = PaperOrder(
            timestamp=pd.Timestamp(now - timedelta(minutes=30 + index)),
            symbol=symbol,
            direction=StrategyDirection.LONG,
            requested_price=100.0 + index,
            fill_price=100.0 + index,
            quantity=10.0,
            status=PaperOrderStatus.FILLED,
            fees=1.0,
            slippage_cost=0.5,
            reason=f"SETUP-{symbol}",
        )
        loop.exit_engine.open_position(
            order,
            stop_price=90.0,
            target_price=120.0,
            trade_id=trade_id,
        )

    if close_mode == "cutoff":
        snap = tmp_path / "multi_position_cutoff.json"
        _build_snapshot_file(
            snap,
            snapshot_time=now - timedelta(seconds=10),
            charts={
                symbol: [
                    {
                        "timestamp": (
                            now - timedelta(minutes=5)
                        ).isoformat(),
                        "open": 101.0,
                        "high": 102.0,
                        "low": 100.0,
                        "close": 101.5,
                        "volume": 1000.0,
                    }
                ]
                for symbol in expected
            },
        )
        result = loop.process_snapshot(snap)
        assert result.success is True
        assert len(result.exited_trades) == 2
    else:
        loop.finalize_session()
        assert loop.is_finalized is True

    events = PaperJournalReader.read_events(
        tmp_path / f"{session_id}.jsonl",
        expected_session_id=session_id,
    )
    closed_events = [
        event for event in events
        if event.event_type is JournalEventType.POSITION_CLOSED
    ]

    assert len(closed_events) == 2
    actual = {
        (event.payload["symbol"], event.payload["trade_id"])
        for event in closed_events
    }
    assert actual == set(expected.items())
    assert all(
        event.payload["exit_reason"] == ExitReason.SESSION_CLOSE.value
        for event in closed_events
    )


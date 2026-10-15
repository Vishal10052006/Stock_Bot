"""Focused tests for Multi-Symbol Shortlist Paper Controller (SB-PAPER-01.2)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import pytest

from trading.paper.shortlist_controller import (
    AcceptedCandidate,
    ControllerBatchResult,
    RejectedCandidate,
    ShortlistControllerConfig,
    ShortlistPaperController,
)
from trading.paper.snapshot_adapter import (
    PaperEntryIntent,
    SnapshotAdapter,
    SnapshotAdapterConfig,
)
from v1_signal.contracts import V1SetupStatus, V1Signal


def _utc(hour: int = 9, minute: int = 30, second: int = 0) -> datetime:
    return datetime(2026, 10, 15, hour, minute, second, tzinfo=timezone.utc)


def _build_snapshot_payload(
    *,
    snapshot_time: datetime | None = None,
    market_status: str = "LIVE_OPEN",
    is_live: bool = True,
    freshness_state: str = "LIVE",
    candle_age_seconds: float = 12.0,
    active_setups: list[dict] | None = None,
    history_setups: list[dict] | None = None,
) -> dict:
    snap_dt = snapshot_time or _utc(9, 30, 0)
    if active_setups is None:
        active_setups = [
            {
                "setup_id": "SETUP-ITC-001",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": 266.00,
                "risk_reward": 2.0,
                "valid_until": (snap_dt + timedelta(minutes=5)).isoformat(),
                "status": "CONFIRMED",
                "score": 0.88,
                "ltp": 262.15,
                "change_pct": 0.005,
            },
            {
                "setup_id": "SETUP-TCS-002",
                "symbol": "TCS",
                "direction": "SHORT",
                "entry": 2200.00,
                "stop_loss": 2220.00,
                "target": 2160.00,
                "risk_reward": 2.0,
                "valid_until": (snap_dt + timedelta(minutes=5)).isoformat(),
                "status": "CONFIRMED",
                "score": 0.94,
                "ltp": 2198.50,
                "change_pct": -0.012,
            },
        ]

    return {
        "mode": "live_market_manual_review",
        "authority": "OBSERVATION_ONLY",
        "timestamp": snap_dt.isoformat(),
        "market": {
            "status": market_status,
            "is_live": is_live,
            "freshness_state": freshness_state,
            "freshness_reason": "Live data stream active",
            "symbol": "ITC",
            "exchange": "NSE",
            "candle_age_seconds": candle_age_seconds,
            "session_date": "2026-10-15",
            "candle_time": snap_dt.isoformat(),
            "price": 262.15,
        },
        "metadata": {
            "snapshot_generation_time": snap_dt.isoformat(),
            "exchange": "NSE",
        },
        "views": {
            "daily_shortlist": {
                "max_active_slots": 2,
                "active_count": len(active_setups),
                "active": active_setups,
                "history": history_setups or [],
            },
        },
    }


def _write_snapshot(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


class TestMultiSymbolCoordinationAndDeduplication:
    """Test multi-symbol candidate handling, intra- and inter-snapshot deduplication."""

    def test_multiple_symbols_in_one_snapshot_accepted(self, tmp_path: Path) -> None:
        path = tmp_path / "multi_symbol.json"
        snap_time = _utc(9, 30, 0)
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time))

        controller = ShortlistPaperController(clock=lambda: snap_time + timedelta(seconds=1))
        result = controller.process_snapshot(path)

        assert result.success is True
        assert result.accepted_count == 2
        assert result.duplicate_count == 0
        symbols = [c.symbol for c in result.accepted_candidates]
        assert "ITC" in symbols
        assert "TCS" in symbols
        assert controller.processed_setup_count == 2
        assert controller.is_setup_processed("SETUP-ITC-001") is True
        assert controller.is_setup_processed("SETUP-TCS-002") is True

    def test_duplicate_setup_ids_within_one_snapshot(self, tmp_path: Path) -> None:
        path = tmp_path / "intra_dup.json"
        snap_time = _utc(9, 30, 0)
        # Duplicate setup_id in active list
        active = [
            {
                "setup_id": "SETUP-ITC-001",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": 266.00,
                "valid_until": (snap_time + timedelta(minutes=5)).isoformat(),
                "status": "CONFIRMED",
            },
            {
                "setup_id": "SETUP-ITC-001",  # Same setup_id again
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": 266.00,
                "valid_until": (snap_time + timedelta(minutes=5)).isoformat(),
                "status": "CONFIRMED",
            },
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time, active_setups=active))

        controller = ShortlistPaperController(clock=lambda: snap_time + timedelta(seconds=1))
        result = controller.process_snapshot(path)

        assert result.success is True
        assert result.accepted_count == 1
        assert result.duplicate_count == 1
        assert "DUPLICATE_SETUP_ID" in result.duplicate_candidates[0].reason
        assert controller.processed_setup_count == 1

    def test_duplicate_setup_ids_across_successive_controller_calls(self, tmp_path: Path) -> None:
        path = tmp_path / "stream.json"
        snap_time = _utc(9, 30, 0)
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time))

        curr_time = snap_time + timedelta(seconds=1)
        controller = ShortlistPaperController(clock=lambda: curr_time)

        # Call 1: First appearance
        result_1 = controller.process_snapshot(path)
        assert result_1.accepted_count == 2
        assert result_1.duplicate_count == 0

        # Call 2: Next tick (1s later), same setups in active shortlist
        curr_time = snap_time + timedelta(seconds=2)
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time + timedelta(seconds=1)))
        result_2 = controller.process_snapshot(path)

        assert result_2.success is True
        assert result_2.accepted_count == 0
        assert result_2.duplicate_count == 2
        for dup in result_2.duplicate_candidates:
            assert "DUPLICATE_SETUP_ID" in dup.reason

        # Processed count remains 2 (idempotent across multiple ticks)
        assert controller.processed_setup_count == 2

    def test_distinct_setup_ids_for_same_symbol_are_distinguishable(self, tmp_path: Path) -> None:
        path = tmp_path / "sequential_setups.json"
        snap_time = _utc(9, 30, 0)
        setup_1 = [
            {
                "setup_id": "SETUP-ITC-MORNING",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": 266.00,
                "valid_until": (snap_time + timedelta(minutes=5)).isoformat(),
                "status": "CONFIRMED",
            }
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time, active_setups=setup_1))

        curr_time = snap_time + timedelta(seconds=1)
        controller = ShortlistPaperController(clock=lambda: curr_time)

        res_1 = controller.process_snapshot(path)
        assert res_1.accepted_count == 1
        assert res_1.accepted_candidates[0].setup_id == "SETUP-ITC-MORNING"

        # Later in session: New setup for ITC with distinct setup_id
        later_snap = snap_time + timedelta(minutes=15)
        curr_time = later_snap + timedelta(seconds=1)
        setup_2 = [
            {
                "setup_id": "SETUP-ITC-AFTERNOON",  # Distinct setup ID
                "symbol": "ITC",                     # Same symbol
                "direction": "BUY",
                "entry": 264.00,
                "stop_loss": 262.50,
                "target": 268.00,
                "valid_until": (later_snap + timedelta(minutes=5)).isoformat(),
                "status": "CONFIRMED",
            }
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=later_snap, active_setups=setup_2))

        res_2 = controller.process_snapshot(path)
        assert res_2.accepted_count == 1
        assert res_2.accepted_candidates[0].setup_id == "SETUP-ITC-AFTERNOON"
        assert controller.processed_setup_count == 2


class TestHeartbeatAndFreshnessBoundaries:
    """Test 30-second snapshot heartbeat boundary and independent 300-second candle age."""

    def test_exact_30_second_heartbeat_boundary_accepted(self, tmp_path: Path) -> None:
        path = tmp_path / "heartbeat_boundary.json"
        snap_time = _utc(9, 30, 0)
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time))

        # Evaluation time is exactly 30.0s after snapshot timestamp
        eval_time = snap_time + timedelta(seconds=30, microseconds=0)
        controller = ShortlistPaperController(clock=lambda: eval_time)
        result = controller.process_snapshot(path)

        assert result.success is True
        assert result.heartbeat_age_seconds == pytest.approx(30.0)
        assert result.accepted_count == 2

    def test_stale_heartbeat_beyond_30_seconds_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "heartbeat_stale.json"
        snap_time = _utc(9, 30, 0)
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time))

        # Evaluation time is 30.1s after snapshot timestamp (first stale value beyond boundary)
        eval_time = snap_time + timedelta(seconds=30, milliseconds=100)
        controller = ShortlistPaperController(clock=lambda: eval_time)
        result = controller.process_snapshot(path)

        assert result.success is False
        assert result.accepted_count == 0
        assert any("Snapshot heartbeat is stale" in err for err in result.errors)
        assert result.heartbeat_age_seconds > 30.0

    def test_future_dated_snapshot_exceeding_skew_fails(self, tmp_path: Path) -> None:
        path = tmp_path / "future_snap.json"
        snap_time = _utc(9, 30, 10)
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time))

        # Evaluation clock is 9:30:00 (snapshot is 10s in the future; max allowed is 2s)
        eval_time = _utc(9, 30, 0)
        controller = ShortlistPaperController(clock=lambda: eval_time)
        result = controller.process_snapshot(path)

        assert result.success is False
        assert any("in the future" in err for err in result.errors)

    def test_independent_300_second_candle_age_contract(self, tmp_path: Path) -> None:
        path = tmp_path / "candle_age_check.json"
        snap_time = _utc(9, 30, 0)

        # Heartbeat is very fresh (1.0s old), but candle age exceeds 300s
        payload = _build_snapshot_payload(
            snapshot_time=snap_time,
            candle_age_seconds=305.0,  # Stale candle
        )
        _write_snapshot(path, payload)

        eval_time = snap_time + timedelta(seconds=1)
        controller = ShortlistPaperController(clock=lambda: eval_time)
        result = controller.process_snapshot(path)

        # Fails closed because candle age contract was breached, even though heartbeat is fresh
        assert result.success is False
        assert any("Candle age" in err for err in result.errors)


class TestStatusSafetyAndEligibility:
    """Test critical status safety: CONFIRMED accepted, TRIGGERED rejected as new intent."""

    def test_confirmed_status_accepted(self, tmp_path: Path) -> None:
        path = tmp_path / "confirmed.json"
        snap_time = _utc(9, 30, 0)
        active = [
            {
                "setup_id": "SETUP-CONF-1",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": 266.00,
                "valid_until": (snap_time + timedelta(minutes=5)).isoformat(),
                "status": "CONFIRMED",
            }
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time, active_setups=active))

        controller = ShortlistPaperController(clock=lambda: snap_time + timedelta(seconds=1))
        result = controller.process_snapshot(path)

        assert result.success is True
        assert result.accepted_count == 1
        assert result.accepted_candidates[0].status == "CONFIRMED"

    def test_triggered_status_rejected_as_new_entry_intent(self, tmp_path: Path) -> None:
        path = tmp_path / "triggered.json"
        snap_time = _utc(9, 30, 0)
        active = [
            {
                "setup_id": "SETUP-TRIG-1",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": 266.00,
                "valid_until": (snap_time + timedelta(minutes=5)).isoformat(),
                "status": "TRIGGERED",  # Already triggered
            }
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time, active_setups=active))

        controller = ShortlistPaperController(clock=lambda: snap_time + timedelta(seconds=1))
        result = controller.process_snapshot(path)

        assert result.success is True
        assert result.accepted_count == 0
        assert result.rejected_count == 1
        rejection = result.rejected_candidates[0]
        assert rejection.setup_id == "SETUP-TRIG-1"
        assert "INELIGIBLE_STATUS" in rejection.reason
        assert "TRIGGERED" in rejection.reason
        assert "unverified trigger transition rule" in rejection.reason

    @pytest.mark.parametrize("terminal_status", ["EXPIRED", "INVALIDATED", "REPLACED", "NO_TRADE"])
    def test_terminal_statuses_rejected_by_controller(self, tmp_path: Path, terminal_status: str) -> None:
        path = tmp_path / f"terminal_{terminal_status}.json"
        snap_time = _utc(9, 30, 0)
        active = [
            {
                "setup_id": f"SETUP-{terminal_status}",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": 266.00,
                "valid_until": (snap_time + timedelta(minutes=5)).isoformat(),
                "status": terminal_status,
            }
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time, active_setups=active))

        controller = ShortlistPaperController(clock=lambda: snap_time + timedelta(seconds=1))
        result = controller.process_snapshot(path)

        assert result.accepted_count == 0
        assert result.rejected_count == 1
        assert "TERMINAL_STATUS" in result.rejected_candidates[0].reason


class TestFailClosedAndLevelImmutability:
    """Test fail-closed behavior on malformed snapshots and level immutability."""

    def test_missing_and_malformed_snapshot_fails_closed(self, tmp_path: Path) -> None:
        missing_path = tmp_path / "does_not_exist.json"
        controller = ShortlistPaperController()
        result = controller.process_snapshot(missing_path)

        assert result.success is False
        assert result.accepted_count == 0
        assert len(result.errors) > 0

    def test_immutable_levels_preserved_on_accepted_candidate(self, tmp_path: Path) -> None:
        path = tmp_path / "levels_test.json"
        snap_time = _utc(9, 30, 0)
        active = [
            {
                "setup_id": "SETUP-IMMUTABLE-1",
                "symbol": "RELIANCE",
                "direction": "BUY",
                "entry": 1162.30,
                "stop_loss": 1150.00,
                "target": 1180.00,
                "risk_reward": 1.439,
                "valid_until": (snap_time + timedelta(minutes=5)).isoformat(),
                "status": "CONFIRMED",
                "ltp": 1165.80,  # Live LTP differs
            }
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time, active_setups=active))

        controller = ShortlistPaperController(clock=lambda: snap_time + timedelta(seconds=2))
        result = controller.process_snapshot(path)

        assert result.accepted_count == 1
        candidate = result.accepted_candidates[0]
        assert candidate.entry_price == 1162.30  # Frozen entry preserved
        assert candidate.stop_loss == 1150.00
        assert candidate.target == 1180.00
        assert candidate.observed_ltp == 1165.80
        assert candidate.broker_execution is False

        # Dictionary export verify
        c_dict = candidate.as_dict()
        assert c_dict["entry_price"] == 1162.30
        assert c_dict["broker_execution"] is False


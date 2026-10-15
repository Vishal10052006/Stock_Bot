"""Tests for the Snapshot Ingestion and Validation Adapter (SB-PAPER-01.1)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import pytest

from trading.paper.snapshot_adapter import (
    PaperEntryIntent,
    RejectedSetupRecord,
    SnapshotAdapter,
    SnapshotAdapterConfig,
    SnapshotAdapterResult,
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
                "status": "WAITING_TRIGGER",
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


class TestSnapshotFileHandling:
    """Test safe handling of missing, unreadable, or malformed files."""

    def test_missing_snapshot_file_fails_safely(self, tmp_path: Path) -> None:
        missing_path = tmp_path / "non_existent.json"
        adapter = SnapshotAdapter()
        result = adapter.read_snapshot(missing_path)

        assert result.success is False
        assert len(result.errors) == 1
        assert "not found" in result.errors[0]
        assert result.eligible_intents == ()

    def test_unreadable_or_directory_path_fails_safely(self, tmp_path: Path) -> None:
        dir_path = tmp_path / "dir_target"
        dir_path.mkdir()
        adapter = SnapshotAdapter()
        result = adapter.read_snapshot(dir_path)

        assert result.success is False
        assert len(result.errors) == 1
        assert "not a regular file" in result.errors[0]

    def test_invalid_json_fails_safely(self, tmp_path: Path) -> None:
        bad_json_path = tmp_path / "broken.json"
        bad_json_path.write_text("{ incomplete json ...", encoding="utf-8")
        adapter = SnapshotAdapter()
        result = adapter.read_snapshot(bad_json_path)

        assert result.success is False
        assert "Invalid JSON" in result.errors[0]

    def test_root_non_dict_json_fails_safely(self, tmp_path: Path) -> None:
        list_json_path = tmp_path / "list.json"
        list_json_path.write_text('["not", "a", "dict"]', encoding="utf-8")
        adapter = SnapshotAdapter()
        result = adapter.read_snapshot(list_json_path)

        assert result.success is False
        assert "not a JSON object" in result.errors[0]

    def test_missing_timestamp_fails_safely(self, tmp_path: Path) -> None:
        path = tmp_path / "no_ts.json"
        _write_snapshot(path, {"market": {}, "views": {}})
        adapter = SnapshotAdapter()
        result = adapter.read_snapshot(path)

        assert result.success is False
        assert "Missing snapshot timestamp" in result.errors[0]


class TestMarketFreshnessValidation:
    """Test market data freshness gating and degradation rejection."""

    def test_valid_live_market_passes_freshness(self, tmp_path: Path) -> None:
        path = tmp_path / "live.json"
        snap_time = _utc(9, 30, 0)
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time))
        adapter = SnapshotAdapter(clock=lambda: snap_time)
        result = adapter.read_snapshot(path)

        assert result.success is True
        assert result.market is not None
        assert result.market.is_live is True
        assert result.market.freshness_state == "LIVE"
        assert len(result.eligible_intents) == 2

    def test_market_closed_fails_when_live_required(self, tmp_path: Path) -> None:
        path = tmp_path / "closed.json"
        _write_snapshot(
            path,
            _build_snapshot_payload(
                market_status="POST_MARKET_CLOSED",
                is_live=False,
                freshness_state="MARKET_CLOSED",
            ),
        )
        adapter = SnapshotAdapter()
        result = adapter.read_snapshot(path)

        assert result.success is False
        assert any("not live" in err for err in result.errors)
        assert len(result.eligible_intents) == 0

    def test_degraded_freshness_state_fails(self, tmp_path: Path) -> None:
        path = tmp_path / "stale.json"
        _write_snapshot(
            path,
            _build_snapshot_payload(
                freshness_state="STALE",
            ),
        )
        adapter = SnapshotAdapter()
        result = adapter.read_snapshot(path)

        assert result.success is False
        assert any("degraded" in err for err in result.errors)

    def test_feed_error_in_market_status_fails(self, tmp_path: Path) -> None:
        path = tmp_path / "feed_error.json"
        _write_snapshot(
            path,
            _build_snapshot_payload(
                market_status="FEED_ERROR: Webhook disconnected",
            ),
        )
        adapter = SnapshotAdapter()
        result = adapter.read_snapshot(path)

        assert result.success is False
        assert any("Feed error" in err for err in result.errors)

    def test_excessive_candle_age_fails(self, tmp_path: Path) -> None:
        path = tmp_path / "old_candle.json"
        _write_snapshot(
            path,
            _build_snapshot_payload(
                candle_age_seconds=450.0,  # Exceeds default 300s
            ),
        )
        adapter = SnapshotAdapter()
        result = adapter.read_snapshot(path)

        assert result.success is False
        assert any("exceeds maximum threshold" in err for err in result.errors)

    def test_require_live_market_false_allows_offline_evaluation(self, tmp_path: Path) -> None:
        path = tmp_path / "offline_allowed.json"
        snap_time = _utc(9, 30, 0)
        _write_snapshot(
            path,
            _build_snapshot_payload(
                snapshot_time=snap_time,
                is_live=False,
                freshness_state="MARKET_CLOSED",
                market_status="POST_MARKET_CLOSED",
            ),
        )
        config = SnapshotAdapterConfig(require_live_market=False)
        adapter = SnapshotAdapter(config=config, clock=lambda: snap_time)
        result = adapter.read_snapshot(path)

        assert result.success is True
        assert len(result.eligible_intents) == 2


class TestSetupValidationAndGeometry:
    """Test trade setup field validation, directional geometry, and level freezing."""

    def test_valid_buy_and_short_intents_extracted(self, tmp_path: Path) -> None:
        path = tmp_path / "valid.json"
        snap_time = _utc(9, 30, 0)
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time))
        adapter = SnapshotAdapter(clock=lambda: snap_time)
        result = adapter.read_snapshot(path)

        assert result.success is True
        assert len(result.eligible_intents) == 2

        itc_intent = result.eligible_intents[0]
        assert itc_intent.setup_id == "SETUP-ITC-001"
        assert itc_intent.symbol == "ITC"
        assert itc_intent.direction == V1Signal.BUY
        assert itc_intent.entry_price == 262.00
        assert itc_intent.stop_loss == 260.00
        assert itc_intent.target == 266.00
        assert itc_intent.risk_reward == pytest.approx(2.0)
        assert itc_intent.status == "CONFIRMED"
        assert itc_intent.broker_execution is False

        tcs_intent = result.eligible_intents[1]
        assert tcs_intent.setup_id == "SETUP-TCS-002"
        assert tcs_intent.symbol == "TCS"
        assert tcs_intent.direction == V1Signal.SHORT
        assert tcs_intent.entry_price == 2200.00
        assert tcs_intent.stop_loss == 2220.00
        assert tcs_intent.target == 2160.00
        assert tcs_intent.risk_reward == pytest.approx(2.0)
        assert tcs_intent.status == "WAITING_TRIGGER"
        assert tcs_intent.broker_execution is False

    def test_dynamic_ltp_does_not_override_frozen_entry(self, tmp_path: Path) -> None:
        path = tmp_path / "ltp_diff.json"
        snap_time = _utc(9, 30, 0)
        active = [
            {
                "setup_id": "SETUP-RELIANCE-001",
                "symbol": "RELIANCE",
                "direction": "BUY",
                "entry": 1160.00,
                "stop_loss": 1150.00,
                "target": 1180.00,
                "risk_reward": 2.0,
                "valid_until": (snap_dt := snap_time + timedelta(minutes=5)).isoformat(),
                "status": "CONFIRMED",
                "ltp": 1168.45,  # Significantly different from entry
            }
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time, active_setups=active))
        adapter = SnapshotAdapter(clock=lambda: snap_time)
        result = adapter.read_snapshot(path)

        assert len(result.eligible_intents) == 1
        intent = result.eligible_intents[0]
        assert intent.entry_price == 1160.00  # Strict frozen entry preserved
        assert intent.observed_ltp == 1168.45  # Stored separately

    def test_buy_rejects_inverted_geometry(self, tmp_path: Path) -> None:
        path = tmp_path / "bad_buy.json"
        snap_time = _utc(9, 30, 0)
        active = [
            {
                "setup_id": "SETUP-BAD-BUY-1",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 263.00,  # SL >= Entry
                "target": 266.00,
                "valid_until": (snap_time + timedelta(minutes=5)).isoformat(),
                "status": "CONFIRMED",
            },
            {
                "setup_id": "SETUP-BAD-BUY-2",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": 261.00,  # Target <= Entry
                "valid_until": (snap_time + timedelta(minutes=5)).isoformat(),
                "status": "CONFIRMED",
            },
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time, active_setups=active))
        adapter = SnapshotAdapter(clock=lambda: snap_time)
        result = adapter.read_snapshot(path)

        assert len(result.eligible_intents) == 0
        assert len(result.rejected_setups) == 2
        assert any("INVALID_BUY_GEOMETRY" in r.reason for r in result.rejected_setups)

    def test_short_rejects_inverted_geometry(self, tmp_path: Path) -> None:
        path = tmp_path / "bad_short.json"
        snap_time = _utc(9, 30, 0)
        active = [
            {
                "setup_id": "SETUP-BAD-SHORT-1",
                "symbol": "TCS",
                "direction": "SHORT",
                "entry": 2200.00,
                "stop_loss": 2190.00,  # SL <= Entry
                "target": 2160.00,
                "valid_until": (snap_time + timedelta(minutes=5)).isoformat(),
                "status": "CONFIRMED",
            },
            {
                "setup_id": "SETUP-BAD-SHORT-2",
                "symbol": "TCS",
                "direction": "SHORT",
                "entry": 2200.00,
                "stop_loss": 2220.00,
                "target": 2210.00,  # Target >= Entry
                "valid_until": (snap_time + timedelta(minutes=5)).isoformat(),
                "status": "CONFIRMED",
            },
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time, active_setups=active))
        adapter = SnapshotAdapter(clock=lambda: snap_time)
        result = adapter.read_snapshot(path)

        assert len(result.eligible_intents) == 0
        assert len(result.rejected_setups) == 2
        assert all("INVALID_SHORT_GEOMETRY" in r.reason for r in result.rejected_setups)

    def test_non_finite_and_missing_prices_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "bad_prices.json"
        snap_time = _utc(9, 30, 0)
        active = [
            {
                "setup_id": "SETUP-NAN-1",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": float("nan"),
                "stop_loss": 260.00,
                "target": 266.00,
                "valid_until": (snap_time + timedelta(minutes=5)).isoformat(),
                "status": "CONFIRMED",
            },
            {
                "setup_id": "SETUP-MISSING-TARGET",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": None,
                "valid_until": (snap_time + timedelta(minutes=5)).isoformat(),
                "status": "CONFIRMED",
            },
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time, active_setups=active))
        adapter = SnapshotAdapter(clock=lambda: snap_time)
        result = adapter.read_snapshot(path)

        assert len(result.eligible_intents) == 0
        assert len(result.rejected_setups) == 2
        reasons = [r.reason for r in result.rejected_setups]
        assert any("NON_FINITE_PRICE" in r for r in reasons)
        assert any("MISSING_TARGET" in r for r in reasons)


class TestValidityDeadlineAndExpiry:
    """Test validity window enforcement, timezone awareness, and expiry rejection."""

    def test_expired_setup_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "expired.json"
        snap_time = _utc(9, 30, 0)
        active = [
            {
                "setup_id": "SETUP-EXP-1",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": 266.00,
                "valid_until": (snap_time - timedelta(seconds=1)).isoformat(),  # Already past
                "status": "CONFIRMED",
            }
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time, active_setups=active))
        adapter = SnapshotAdapter(clock=lambda: snap_time)
        result = adapter.read_snapshot(path)

        assert len(result.eligible_intents) == 0
        assert len(result.rejected_setups) == 1
        assert "EXPIRED_SETUP" in result.rejected_setups[0].reason

    def test_timezone_naive_valid_until_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "naive_vu.json"
        snap_time = _utc(9, 30, 0)
        active = [
            {
                "setup_id": "SETUP-NAIVE-1",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": 266.00,
                "valid_until": "2026-10-15T09:35:00",  # No timezone offset
                "status": "CONFIRMED",
            }
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time, active_setups=active))
        adapter = SnapshotAdapter(clock=lambda: snap_time)
        result = adapter.read_snapshot(path)

        assert len(result.eligible_intents) == 0
        assert len(result.rejected_setups) == 1
        assert "TIMEZONE_NAIVE_DEADLINE" in result.rejected_setups[0].reason

    def test_malformed_valid_until_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "malformed_vu.json"
        snap_time = _utc(9, 30, 0)
        active = [
            {
                "setup_id": "SETUP-MAL-1",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": 266.00,
                "valid_until": "not-a-date",
                "status": "CONFIRMED",
            }
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time, active_setups=active))
        adapter = SnapshotAdapter(clock=lambda: snap_time)
        result = adapter.read_snapshot(path)

        assert len(result.eligible_intents) == 0
        assert len(result.rejected_setups) == 1
        assert "MALFORMED_VALIDITY_DEADLINE" in result.rejected_setups[0].reason


class TestSetupStatusEligibility:
    """Test that terminal and unconfirmed statuses fail closed."""

    @pytest.mark.parametrize("terminal_status", ["EXPIRED", "INVALIDATED", "REPLACED", "NO_TRADE"])
    def test_terminal_statuses_cannot_create_intents(self, tmp_path: Path, terminal_status: str) -> None:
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
        adapter = SnapshotAdapter(clock=lambda: snap_time)
        result = adapter.read_snapshot(path)

        assert len(result.eligible_intents) == 0
        assert len(result.rejected_setups) == 1
        assert "TERMINAL_STATUS" in result.rejected_setups[0].reason

    def test_unconfirmed_pending_status_rejected(self, tmp_path: Path) -> None:
        path = tmp_path / "pending.json"
        snap_time = _utc(9, 30, 0)
        active = [
            {
                "setup_id": "SETUP-PENDING-1",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": 266.00,
                "valid_until": (snap_time + timedelta(minutes=5)).isoformat(),
                "status": "PENDING_CONFIRMATION",
            }
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time, active_setups=active))
        adapter = SnapshotAdapter(clock=lambda: snap_time)
        result = adapter.read_snapshot(path)

        assert len(result.eligible_intents) == 0
        assert len(result.rejected_setups) == 1
        assert "INELIGIBLE_STATUS" in result.rejected_setups[0].reason

    def test_history_setups_reported_as_rejected_when_included(self, tmp_path: Path) -> None:
        path = tmp_path / "history_included.json"
        snap_time = _utc(9, 30, 0)
        history = [
            {
                "setup_id": "SETUP-HIST-1",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": 266.00,
                "valid_until": (snap_time - timedelta(minutes=10)).isoformat(),
                "status": "EXPIRED",
            }
        ]
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time, history_setups=history))
        adapter = SnapshotAdapter(clock=lambda: snap_time)
        result = adapter.read_snapshot(path, include_history=True)

        # 2 active from default payload should be eligible
        assert len(result.eligible_intents) == 2
        # History setup should appear in rejected_setups
        assert any(r.setup_id == "SETUP-HIST-1" for r in result.rejected_setups)


class TestRepeatabilityAndSafety:
    """Test idempotent repeatability, immutability, and zero broker orders."""

    def test_repeated_reads_preserve_exact_setup_id_and_levels(self, tmp_path: Path) -> None:
        path = tmp_path / "repeat.json"
        snap_time = _utc(9, 30, 0)
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time))
        adapter = SnapshotAdapter(clock=lambda: snap_time)

        result_1 = adapter.read_snapshot(path)
        result_2 = adapter.read_snapshot(path)

        assert len(result_1.eligible_intents) == len(result_2.eligible_intents)
        for i1, i2 in zip(result_1.eligible_intents, result_2.eligible_intents):
            assert i1.setup_id == i2.setup_id
            assert i1.symbol == i2.symbol
            assert i1.direction == i2.direction
            assert i1.entry_price == i2.entry_price
            assert i1.stop_loss == i2.stop_loss
            assert i1.target == i2.target
            assert i1.risk_reward == i2.risk_reward
            assert i1.valid_until == i2.valid_until

    def test_broker_execution_strictly_false(self, tmp_path: Path) -> None:
        path = tmp_path / "broker_check.json"
        snap_time = _utc(9, 30, 0)
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time))
        adapter = SnapshotAdapter(clock=lambda: snap_time)
        result = adapter.read_snapshot(path)

        for intent in result.eligible_intents:
            assert intent.broker_execution is False
            d = intent.as_dict()
            assert d["broker_execution"] is False

    def test_as_of_override_evaluates_deterministically(self, tmp_path: Path) -> None:
        path = tmp_path / "as_of_test.json"
        snap_time = _utc(9, 30, 0)
        _write_snapshot(path, _build_snapshot_payload(snapshot_time=snap_time))
        adapter = SnapshotAdapter()

        # At 09:32 UTC (validity is until 09:35): eligible
        result_early = adapter.read_snapshot(path, as_of=_utc(9, 32, 0))
        assert len(result_early.eligible_intents) == 2

        # At 09:36 UTC (validity ended at 09:35): expired
        result_late = adapter.read_snapshot(path, as_of=_utc(9, 36, 0))
        assert len(result_late.eligible_intents) == 0
        assert len(result_late.rejected_setups) == 2

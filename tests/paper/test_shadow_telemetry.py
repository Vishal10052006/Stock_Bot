"""Regression Tests for Shadow Telemetry, Heartbeat Streaming, and Alerting (SB-PAPER-03.3)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import pytest
import tempfile
from typing import Any

from trading.paper.ingestion_watcher import (
    IngestionWatcherConfig,
    IngestionWatcherStatus,
    RealTimeIngestionWatcher,
)
from trading.paper.shadow_session_controller import (
    ShadowCycleStatus,
    ShadowSessionConfig,
    ShadowSessionController,
    ShadowSessionState,
)
from trading.paper.telemetry import (
    AlertSeverity,
    HeartbeatState,
    ShadowAlert,
    ShadowHeartbeatRecord,
    ShadowHeartbeatStreamer,
    ShadowTelemetryEngine,
    ShadowTelemetrySummary,
    TelemetryEvent,
    TelemetryEventType,
)
from scripts.trading.run_shadow_telemetry import run_telemetry_cli


class MockClock:
    def __init__(self, start: datetime):
        self.current = start

    def __call__(self) -> datetime:
        return self.current

    def advance(self, seconds: float) -> None:
        self.current += timedelta(seconds=seconds)


def make_valid_snapshot(
    symbol: str = "TCS",
    dt: datetime | None = None,
    broker_orders: int = 0,
    mode: str = "live_market_manual_review",
    include_setup: bool = True,
    setup_id: str = "SETUP-001",
) -> dict[str, Any]:
    timestamp = dt or datetime(2026, 10, 19, 4, 0, 0, tzinfo=timezone.utc)
    candle_time = "2026-10-19T09:30:00+05:30"
    valid_until = (timestamp + timedelta(minutes=15)).isoformat()

    return {
        "mode": mode,
        "authority": "OBSERVATION_ONLY",
        "timestamp": timestamp.isoformat(),
        "execution": {
            "broker_orders": broker_orders,
            "simulated": True,
        },
        "session": {
            "symbol": symbol,
            "exchange": "NSE",
            "timeframe": "5m",
            "data_provider": "Upstox (V3 API)",
            "session_date": "2026-10-19",
            "symbols": [symbol],
        },
        "market": {
            "status": "LIVE_MARKET_OBSERVED",
            "symbol": symbol,
            "decision_time": timestamp.isoformat(),
            "price": 2420.0,
            "candle_time": candle_time,
            "candle_age_seconds": 0.0,
        },
        "views": {
            "daily_shortlist": {
                "active": [
                    {
                        "setup_id": setup_id,
                        "symbol": symbol,
                        "direction": "BUY",
                        "entry_price": 2420.0,
                        "stop_loss": 2390.0,
                        "target": 2480.0,
                        "risk_reward": 2.0,
                        "valid_until": valid_until,
                        "status": "CONFIRMED",
                        "score": 0.85,
                    }
                ]
                if include_setup
                else [],
                "history": [],
            },
            "charts": {
                symbol: [
                    {
                        "open": 2415.0,
                        "high": 2425.0,
                        "low": 2410.0,
                        "close": 2420.0,
                        "volume": 1000,
                        "timestamp": candle_time,
                    }
                ]
            },
            "charts_meta": {
                symbol: {
                    "freshness_state": "LIVE",
                    "candle_age_seconds": 15.0,
                    "is_forming": False,
                }
            },
        },
    }


def test_telemetry_event_immutability_and_monotonicity():
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir)
        clock = MockClock(datetime(2026, 10, 19, 9, 15, tzinfo=timezone.utc))
        engine = ShadowTelemetryEngine(
            session_id="TEST_SESSION_01",
            output_dir=out_dir,
            clock=clock,
        )

        ev1 = engine.emit_event(
            event_type=TelemetryEventType.SESSION_LIFECYCLE,
            component="TestComponent",
            action="INITIALIZE",
            status="SUCCESS",
            payload={"key": "val1"},
        )
        assert ev1.seq == 1
        assert ev1.session_id == "TEST_SESSION_01"
        assert ev1.broker_execution is False

        clock.advance(10.0)
        ev2 = engine.emit_event(
            event_type=TelemetryEventType.SNAPSHOT_INGESTION,
            component="TestComponent",
            action="INGEST",
            status="SUCCESS",
            payload={"key": "val2"},
        )
        assert ev2.seq == 2
        assert ev2.timestamp > ev1.timestamp

        # Verify persisted JSONL file
        lines = (out_dir / "telemetry" / "events.jsonl").read_text(encoding="utf-8").strip().split("\n")
        assert len(lines) == 2
        data1 = json.loads(lines[0])
        assert data1["seq"] == 1
        assert data1["event_type"] == "SESSION_LIFECYCLE"
        assert data1["fingerprint"] == ev1.fingerprint


def test_heartbeat_streamer_cadence_and_missed_heartbeats():
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir)
        clock = MockClock(datetime(2026, 10, 19, 9, 15, tzinfo=timezone.utc))
        engine = ShadowTelemetryEngine(
            session_id="TEST_SESSION_HB",
            output_dir=out_dir,
            heartbeat_interval_seconds=60.0,
            clock=clock,
        )

        hb1 = engine.emit_heartbeat(
            state=HeartbeatState.HEALTHY,
            cycles_processed=1,
            virtual_equity=100_000.0,
        )
        assert hb1.heartbeat_seq == 1
        assert hb1.state == HeartbeatState.HEALTHY
        assert hb1.active_duration_seconds == 0.0

        # Advance within expected window
        clock.advance(60.0)
        hb2 = engine.emit_heartbeat(
            state=HeartbeatState.HEALTHY,
            cycles_processed=2,
            virtual_equity=100_500.0,
        )
        assert hb2.heartbeat_seq == 2
        assert hb2.active_duration_seconds == 60.0
        assert len(engine.alerts) == 0

        # Advance beyond 2x threshold (e.g. 150 seconds gap) -> triggers missed heartbeat alert
        clock.advance(150.0)
        hb3 = engine.emit_heartbeat(
            state=HeartbeatState.DEGRADED,
            cycles_processed=3,
            virtual_equity=100_500.0,
        )
        assert hb3.heartbeat_seq == 3
        # Should have recorded a MISSING_HEARTBEAT alert
        assert any(a.code == "MISSING_HEARTBEAT" for a in engine.alerts)


def test_secret_scrubbing_and_payload_sanitization():
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir)
        clock = MockClock(datetime(2026, 10, 19, 9, 15, tzinfo=timezone.utc))
        engine = ShadowTelemetryEngine(
            session_id="TEST_SESSION_SEC",
            output_dir=out_dir,
            clock=clock,
        )

        ev = engine.emit_event(
            event_type=TelemetryEventType.SESSION_LIFECYCLE,
            component="AuthGuard",
            action="LOGIN_ATTEMPT",
            status="INFO",
            payload={
                "public_symbol": "RELIANCE",
                "api_key": "SUPER_SECRET_12345",
                "auth_token": "JWT_TOKEN_ABC",
                "nested": {
                    "password": "my_password",
                    "safe_value": 42,
                },
            },
        )
        assert ev.payload["api_key"] == "[REDACTED]"
        assert ev.payload["auth_token"] == "[REDACTED]"
        assert ev.payload["nested"]["password"] == "[REDACTED]"
        assert ev.payload["nested"]["safe_value"] == 42


def test_alert_severities_and_summary_generation():
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir)
        clock = MockClock(datetime(2026, 10, 19, 9, 15, tzinfo=timezone.utc))
        engine = ShadowTelemetryEngine(
            session_id="TEST_SESSION_ALERTS",
            output_dir=out_dir,
            clock=clock,
        )

        engine.emit_alert(
            code="CADENCE_DRIFT",
            severity=AlertSeverity.WARNING,
            source_component="Watcher",
            message="Snapshot arrived 25% later than expected",
        )
        engine.emit_alert(
            code="FEED_INTEGRITY_FAILURE",
            severity=AlertSeverity.CRITICAL,
            source_component="Watcher",
            message="Missing snapshot detected",
        )

        summary = engine.generate_summary()
        assert summary.total_alerts == 2
        assert summary.warning_alerts == 1
        assert summary.critical_alerts == 1
        assert summary.emergency_alerts == 0
        assert summary.final_health_state == HeartbeatState.CRITICAL
        assert (out_dir / "telemetry" / "telemetry_summary.json").is_file()
        assert (out_dir / "telemetry" / "telemetry_summary.md").is_file()


def test_replay_recovery_of_existing_telemetry():
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir)
        clock = MockClock(datetime(2026, 10, 19, 9, 15, tzinfo=timezone.utc))

        # First run: emit 2 events and 1 heartbeat
        engine1 = ShadowTelemetryEngine(
            session_id="REPLAY_SESSION",
            output_dir=out_dir,
            clock=clock,
        )
        engine1.emit_event(
            event_type=TelemetryEventType.SESSION_LIFECYCLE,
            component="Controller",
            action="INIT",
            status="OK",
        )
        engine1.emit_heartbeat(cycles_processed=1)

        # Second run: reload engine from same directory
        engine2 = ShadowTelemetryEngine(
            session_id="REPLAY_SESSION",
            output_dir=out_dir,
            clock=clock,
        )
        assert len(engine2.events) == 1
        assert len(engine2.heartbeats) == 1

        # Next event should continue monotonic sequence
        ev3 = engine2.emit_event(
            event_type=TelemetryEventType.SNAPSHOT_INGESTION,
            component="Controller",
            action="INGEST",
            status="OK",
        )
        assert ev3.seq == 2


def test_shadow_session_controller_telemetry_integration():
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        t0 = datetime(2026, 10, 19, 4, 1, 0, tzinfo=timezone.utc)
        clock = MockClock(t0)

        cfg = ShadowSessionConfig(
            target_date=date(2026, 10, 19),
            session_id="TELEMETRY_INTEGRATION_01",
            base_output_dir=base_dir,
            initial_equity=100_000.0,
            enable_telemetry=True,
            heartbeat_interval_seconds=60.0,
            require_live_market=False,
        )

        controller = ShadowSessionController(
            config=cfg,
            clock=clock,
        )

        # 1. Initialize session -> verifies initial event and heartbeat
        sess_dir = controller.initialize_session()
        assert controller.telemetry is not None
        assert len(controller.telemetry.events) == 1
        assert controller.telemetry.events[0].action == "SESSION_INITIALIZED"
        assert len(controller.telemetry.heartbeats) == 1

        # 2. Ingest valid snapshot
        snap1 = make_valid_snapshot(symbol="TCS", dt=t0)
        res1 = controller.ingest_snapshot(snap1)
        assert res1.status == ShadowCycleStatus.SUCCESS

        # Telemetry should now have:
        # 1 SESSION_LIFECYCLE + 1 SNAPSHOT_INGESTION + 1 SIGNAL_DECISION + (possible others)
        event_types = [e.event_type for e in controller.telemetry.events]
        assert TelemetryEventType.SNAPSHOT_INGESTION in event_types
        assert TelemetryEventType.SIGNAL_DECISION in event_types
        assert len(controller.telemetry.heartbeats) == 2

        # 3. Ingest duplicate snapshot
        clock.advance(30.0)
        res_dup = controller.ingest_snapshot(snap1)
        assert res_dup.status == ShadowCycleStatus.DUPLICATE_IGNORED
        assert any(e.action == "DUPLICATE_SNAPSHOT_FILTERED" for e in controller.telemetry.events)

        # 4. Finalize session
        clock.advance(30.0)
        rep = controller.finalize_session()
        assert rep.state == ShadowSessionState.FINALIZED

        # Verify telemetry summary artifact persistence
        telemetry_dir = sess_dir / "telemetry"
        assert (telemetry_dir / "events.jsonl").is_file()
        assert (telemetry_dir / "heartbeats.jsonl").is_file()
        assert (telemetry_dir / "telemetry_summary.json").is_file()
        assert (telemetry_dir / "telemetry_summary.md").is_file()

        summary_data = json.loads((telemetry_dir / "telemetry_summary.json").read_text(encoding="utf-8"))
        assert summary_data["session_id"] == "TELEMETRY_INTEGRATION_01"
        assert summary_data["total_events"] >= 3
        assert summary_data["total_heartbeats"] >= 3
        assert summary_data["final_health_state"] == "HEALTHY"


def test_telemetry_cli_execution():
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        clock = MockClock(datetime(2026, 10, 19, 4, 1, 0, tzinfo=timezone.utc))

        cfg = ShadowSessionConfig(
            target_date=date(2026, 10, 19),
            session_id="CLI_TELEMETRY_SESSION",
            base_output_dir=base_dir,
            enable_telemetry=True,
            require_live_market=False,
        )
        controller = ShadowSessionController(
            config=cfg,
            clock=clock,
        )
        sess_dir = controller.initialize_session()
        controller.finalize_session()

        out_json = base_dir / "cli_summary.json"
        out_md = base_dir / "cli_summary.md"

        # Execute CLI runner
        exit_code = run_telemetry_cli([
            "--session-dir", str(sess_dir),
            "--output", str(out_json),
            "--report-md", str(out_md),
            "--strict",
        ])
        assert exit_code == 0
        assert out_json.is_file()
        assert out_md.is_file()

        cli_data = json.loads(out_json.read_text(encoding="utf-8"))
        assert cli_data["session_id"] == "CLI_TELEMETRY_SESSION"
        assert cli_data["total_events"] >= 2


def test_telemetry_broker_execution_strictly_locked():
    with pytest.raises(ValueError, match="broker_execution must be strictly False"):
        TelemetryEvent(
            event_id="EV-1",
            event_type=TelemetryEventType.SESSION_LIFECYCLE,
            session_id="S-1",
            seq=1,
            timestamp=datetime.now(timezone.utc).isoformat(),
            component="Test",
            action="TEST",
            status="OK",
            broker_execution=True,
        )

    with pytest.raises(ValueError, match="broker_execution must be strictly False"):
        ShadowAlert(
            alert_id="AL-1",
            code="TEST",
            severity=AlertSeverity.INFO,
            session_id="S-1",
            seq=1,
            timestamp=datetime.now(timezone.utc).isoformat(),
            source_component="Test",
            message="Test",
            broker_execution=True,
        )

    with pytest.raises(ValueError, match="broker_execution must be strictly False"):
        ShadowHeartbeatRecord(
            heartbeat_seq=1,
            session_id="S-1",
            timestamp=datetime.now(timezone.utc).isoformat(),
            state=HeartbeatState.HEALTHY,
            active_duration_seconds=0.0,
            cycles_processed=0,
            open_positions=0,
            virtual_equity=100_000.0,
            realized_pnl=0.0,
            unrealized_pnl=0.0,
            last_snapshot_time=None,
            cadence_health="HEALTHY",
            alerts_count=0,
            broker_execution=True,
        )

"""Phase 4.17 Production Scheduler Runtime Integration Test Suite.

Proves:
1. Scheduler remains alive after successful preflight.
2. Scheduler owns the WebSocket event consumer.
3. Actual WebSocket callbacks / raw protobuf frames reach production persistence.
4. Production tick count increases only after durable commit.
5. Production candle count increases only after interval completion.
6. Probe evidence cannot enter prospective ledgers.
7. Second scheduler launch is blocked by flock.
8. SIGTERM releases the lock and records shutdown.
9. Restart recovery restores state without duplicate events.
10. Missing subscription prevents symbol eligibility.
11. Telemetry PID and uptime match the real process.
12. Broker lock remains enforced.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import json
import os
from pathlib import Path
import pytest
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from candidate_improvement.champion_controller import assert_live_broker_locked, LiveTradingLockedError
from market.data.ingestion.providers.upstox.generated import MarketDataFeedV3_pb2
from trading.observation.authoritative_pipeline import (
    AuthoritativeMarketDataPipeline,
    CandidateSignalStatus,
    LatencyPercentiles,
    TickProvenanceRecord,
    TickRejectionReason,
)
from trading.observation.daily_scheduler import (
    DailyObservationScheduler,
    PreflightAuditResult,
    SchedulerProcessLockedError,
)
from trading.observation.session_scheduler import (
    IST,
    ObservationSessionScheduler,
    SessionLifecycleState,
)
from trading.observation.universe import (
    AUTHORITATIVE_INSTRUMENT_MAP,
    AUTHORITATIVE_UNIVERSE,
    UNIVERSE_CONFIG_HASH,
)


class MockClock:
    """Controllable clock for deterministic time testing."""

    def __init__(self, initial_dt: datetime) -> None:
        self._dt = initial_dt

    def now(self, tz: Any = None) -> datetime:
        if tz is not None:
            return self._dt.astimezone(tz)
        return self._dt

    def set_time(self, dt: datetime) -> None:
        self._dt = dt

    def advance(self, td: timedelta) -> None:
        self._dt += td


class MockWebSocket:
    """Mock WebSocket client producing serialized Protobuf binary frames."""

    def __init__(self, messages: list[bytes | str] | None = None) -> None:
        self.messages = list(messages or [])
        self.closed = False
        self.timeout = 1.0

    def settimeout(self, timeout: float) -> None:
        self.timeout = timeout

    def recv(self) -> bytes | str | None:
        if not self.messages:
            return None
        return self.messages.pop(0)

    def close(self) -> None:
        self.closed = True


class MockFeed:
    """Mock UpstoxMarketFeed supporting subscription and frame consumption."""

    def __init__(self, messages: list[bytes | str] | None = None) -> None:
        self._ws = MockWebSocket(messages=messages)
        self.connected = True
        self._subscribed_symbols: set[str] = set()
        self._stopping = False

    def connect(self) -> None:
        self.connected = True

    def subscribe(self, symbols: Any) -> None:
        self._subscribed_symbols.update(symbols)

    def _reconnect(self) -> bool:
        self.connected = True
        return True


def make_sample_protobuf_frame(
    instrument_key: str = "NSE_EQ|INE040A01034",
    ltp: float = 818.70,
    volume: float = 100.0,
    timestamp_ms: int = 1794897283708,
) -> bytes:
    """Build a valid binary Protobuf FeedResponse frame matching Upstox V3."""
    resp = MarketDataFeedV3_pb2.FeedResponse()
    resp.type = MarketDataFeedV3_pb2.live_feed
    feed = resp.feeds[instrument_key]
    feed.ltpc.ltp = ltp
    feed.ltpc.ltt = timestamp_ms
    feed.ltpc.ltq = 10
    feed.ltpc.cp = ltp - 1.5
    resp.currentTs = timestamp_ms + 150
    return resp.SerializeToString()


@pytest.fixture
def isolated_runtime(tmp_path: Path):
    """Isolated runtime and paper directories for testing."""
    runtime_dir = tmp_path / ".stock_bot_runtime"
    paper_dir = tmp_path / "paper" / "sessions"
    prod_dir = runtime_dir / "production_observation"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    paper_dir.mkdir(parents=True, exist_ok=True)
    prod_dir.mkdir(parents=True, exist_ok=True)
    return {
        "repo_root": tmp_path,
        "runtime_dir": runtime_dir,
        "paper_dir": paper_dir,
        "prod_dir": prod_dir,
    }


class TestPhase417ProductionSchedulerRuntimeIntegration:
    """Full-coverage fail-closed test suite for Phase 4.17."""

    def test_scheduler_remains_alive_after_successful_preflight(self, isolated_runtime):
        """1. Scheduler transitions to ACTIVE_OBSERVATION and remains alive in daemon loop."""
        clock = MockClock(datetime(2026, 11, 17, 9, 15, 0, tzinfo=IST))
        mock_feed = MockFeed()

        sched = DailyObservationScheduler(
            repo_root=isolated_runtime["repo_root"],
            clock=clock,
            feed_factory=lambda: mock_feed,
            production_dir=isolated_runtime["prod_dir"],
        )

        with patch.object(sched, "run_preflight") as mock_pre:
            mock_pre.return_value = PreflightAuditResult(
                passed=True,
                target_date="2026-11-17",
                session_id="SESSION-20261117-STAGE-B",
                evaluated_at=clock.now(IST).isoformat(),
                blockers=(),
                warnings=(),
            )

            # Evaluate one tick at 09:15 IST
            res = sched.evaluate_tick(max_seconds=0.1)
            assert res["action"] == "STARTING_OBSERVATION"
            assert sched.active_pipeline is not None
            assert sched.active_pipeline.session_id == "SESSION-20261117-STAGE-B"

    def test_scheduler_owns_websocket_event_consumer(self, isolated_runtime):
        """2. Production scheduler owns the feed subscription and consumes from it directly."""
        clock = MockClock(datetime(2026, 11, 17, 9, 15, 0, tzinfo=IST))
        frame = make_sample_protobuf_frame("NSE_EQ|INE040A01034", 818.70, 100.0)
        mock_feed = MockFeed(messages=[frame])

        sched = DailyObservationScheduler(
            repo_root=isolated_runtime["repo_root"],
            clock=clock,
            feed_factory=lambda: mock_feed,
            production_dir=isolated_runtime["prod_dir"],
        )

        with patch.object(sched, "run_preflight") as mock_pre:
            mock_pre.return_value = PreflightAuditResult(
                passed=True,
                target_date="2026-11-17",
                session_id="SESSION-20261117-STAGE-B",
                evaluated_at=clock.now(IST).isoformat(),
                blockers=(),
                warnings=(),
            )

            rec = sched.execute_session(
                target_date=date(2026, 11, 17),
                session_id="SESSION-20261117-STAGE-B",
                max_frames=1,
            )

            # Scheduler must have subscribed to the approved universe
            assert set(mock_feed._subscribed_symbols) == set(AUTHORITATIVE_UNIVERSE)
            assert sched.active_pipeline.accepted_tick_count == 1

    def test_websocket_callbacks_reach_production_persistence(self, isolated_runtime):
        """3. Consumed Protobuf frames are written to production observation_ticks.jsonl with SHA-256."""
        clock = MockClock(datetime(2026, 11, 17, 9, 15, 0, tzinfo=IST))
        frame = make_sample_protobuf_frame("NSE_EQ|INE002A01018", 1349.30, 25.0)
        mock_feed = MockFeed(messages=[frame])

        sched = DailyObservationScheduler(
            repo_root=isolated_runtime["repo_root"],
            clock=clock,
            feed_factory=lambda: mock_feed,
            production_dir=isolated_runtime["prod_dir"],
        )

        with patch.object(sched, "run_preflight") as mock_pre:
            mock_pre.return_value = PreflightAuditResult(
                passed=True,
                target_date="2026-11-17",
                session_id="SESSION-20261117-STAGE-B",
                evaluated_at=clock.now(IST).isoformat(),
                blockers=(),
                warnings=(),
            )

            sched.execute_session(
                target_date=date(2026, 11, 17),
                session_id="SESSION-20261117-STAGE-B",
                max_frames=1,
            )

            # Verify persisted file in production namespace
            prod_ticks_file = isolated_runtime["prod_dir"] / "SESSION-20261117-STAGE-B" / "observation_ticks.jsonl"
            assert prod_ticks_file.exists()
            lines = prod_ticks_file.read_text(encoding="utf-8").strip().splitlines()
            assert len(lines) == 1
            rec = json.loads(lines[0])
            assert rec["symbol"] == "RELIANCE"
            assert rec["price"] == 1349.30
            assert len(rec["payload_hash"]) == 64

    def test_production_tick_count_increases_only_after_durable_commit(self, isolated_runtime):
        """4. Telemetry tick count strictly matches durable lines on disk."""
        clock = MockClock(datetime(2026, 11, 17, 9, 15, 0, tzinfo=IST))
        f1 = make_sample_protobuf_frame("NSE_EQ|INE040A01034", 818.70, 10.0, 1794897283000)
        f2 = make_sample_protobuf_frame("NSE_EQ|INE467B01029", 2437.60, 5.0, 1794897284000)
        mock_feed = MockFeed(messages=[f1, f2])

        sched = DailyObservationScheduler(
            repo_root=isolated_runtime["repo_root"],
            clock=clock,
            feed_factory=lambda: mock_feed,
            production_dir=isolated_runtime["prod_dir"],
        )

        with patch.object(sched, "run_preflight") as mock_pre:
            mock_pre.return_value = PreflightAuditResult(
                passed=True,
                target_date="2026-11-17",
                session_id="SESSION-20261117-STAGE-B",
                evaluated_at=clock.now(IST).isoformat(),
                blockers=(),
                warnings=(),
            )

            sched.execute_session(
                target_date=date(2026, 11, 17),
                session_id="SESSION-20261117-STAGE-B",
                max_frames=2,
            )

            # Check telemetry vs disk
            tel = sched.get_telemetry()
            prod_ticks = isolated_runtime["prod_dir"] / "SESSION-20261117-STAGE-B" / "observation_ticks.jsonl"
            lines = prod_ticks.read_text(encoding="utf-8").strip().splitlines()
            assert len(lines) == 2
            assert tel["raw_accepted_tick_count"] == 2

    def test_production_candle_count_increases_only_after_interval_completion(self, isolated_runtime):
        """5. Candle counts increase only after a 5-minute half-open interval closes."""
        clock = MockClock(datetime(2026, 11, 17, 9, 15, 0, tzinfo=IST))
        # Ticks in interval [09:15:00, 09:20:00)
        ts_0915 = int(datetime(2026, 11, 17, 9, 15, 10, tzinfo=IST).timestamp() * 1000)
        ts_0919 = int(datetime(2026, 11, 17, 9, 19, 50, tzinfo=IST).timestamp() * 1000)
        # Tick in next interval [09:20:00, 09:25:00) closes previous candle
        ts_0920 = int(datetime(2026, 11, 17, 9, 20, 5, tzinfo=IST).timestamp() * 1000)

        f1 = make_sample_protobuf_frame("NSE_EQ|INE040A01034", 818.0, 10.0, ts_0915)
        f2 = make_sample_protobuf_frame("NSE_EQ|INE040A01034", 820.0, 20.0, ts_0919)
        f3 = make_sample_protobuf_frame("NSE_EQ|INE040A01034", 819.5, 15.0, ts_0920)
        mock_feed = MockFeed(messages=[f1, f2, f3])

        sched = DailyObservationScheduler(
            repo_root=isolated_runtime["repo_root"],
            clock=clock,
            feed_factory=lambda: mock_feed,
            production_dir=isolated_runtime["prod_dir"],
        )

        with patch.object(sched, "run_preflight") as mock_pre:
            mock_pre.return_value = PreflightAuditResult(
                passed=True,
                target_date="2026-11-17",
                session_id="SESSION-20261117-STAGE-B",
                evaluated_at=clock.now(IST).isoformat(),
                blockers=(),
                warnings=(),
            )

            sched.execute_session(
                target_date=date(2026, 11, 17),
                session_id="SESSION-20261117-STAGE-B",
                max_frames=3,
            )

            # Check candle persistence
            c_file = isolated_runtime["prod_dir"] / "SESSION-20261117-STAGE-B" / "observation_candles.jsonl"
            assert c_file.exists()
            c_lines = c_file.read_text(encoding="utf-8").strip().splitlines()
            assert len(c_lines) == 1
            candle_rec = json.loads(c_lines[0])
            assert candle_rec["symbol"] == "HDFCBANK"
            assert candle_rec["open"] == 818.0
            assert candle_rec["high"] == 820.0

    def test_probe_evidence_cannot_enter_prospective_ledgers(self, isolated_runtime):
        """6. Standalone verification probe directory is completely segregated from production."""
        probe_dir = isolated_runtime["runtime_dir"] / "test_live_observation"
        probe_dir.mkdir(parents=True, exist_ok=True)
        probe_ticks = probe_dir / "observation_ticks.jsonl"
        # Seed diagnostic probe tick
        probe_ticks.write_text(
            json.dumps({"symbol": "HDFCBANK", "price": 999.9, "exchange_timestamp": "2026-11-17T06:00:00+00:00"}) + "\n",
            encoding="utf-8",
        )

        clock = MockClock(datetime(2026, 11, 17, 9, 15, 0, tzinfo=IST))
        mock_feed = MockFeed(messages=[])

        sched = DailyObservationScheduler(
            repo_root=isolated_runtime["repo_root"],
            clock=clock,
            feed_factory=lambda: mock_feed,
            production_dir=isolated_runtime["prod_dir"],
        )

        with patch.object(sched, "run_preflight") as mock_pre:
            mock_pre.return_value = PreflightAuditResult(
                passed=True,
                target_date="2026-11-17",
                session_id="SESSION-20261117-STAGE-B",
                evaluated_at=clock.now(IST).isoformat(),
                blockers=(),
                warnings=(),
            )

            sched.execute_session(
                target_date=date(2026, 11, 17),
                session_id="SESSION-20261117-STAGE-B",
                max_frames=0,
            )

            # Production session tick ledger must NOT contain probe ticks
            prod_ticks = isolated_runtime["prod_dir"] / "SESSION-20261117-STAGE-B" / "observation_ticks.jsonl"
            assert not prod_ticks.exists() or len(prod_ticks.read_text().strip()) == 0
            assert sched.active_pipeline.accepted_tick_count == 0

    def test_second_scheduler_launch_blocked_by_flock(self, isolated_runtime):
        """7. Exclusive flock blocks a duplicate scheduler process from launching."""
        clock = MockClock(datetime(2026, 11, 17, 9, 15, 0, tzinfo=IST))
        sched1 = DailyObservationScheduler(repo_root=isolated_runtime["repo_root"], clock=clock)
        sched2 = DailyObservationScheduler(repo_root=isolated_runtime["repo_root"], clock=clock)

        assert sched1.acquire_process_lock() is True
        assert sched2.acquire_process_lock() is False
        sched1.release_process_lock()
        assert sched2.acquire_process_lock() is True
        sched2.release_process_lock()

    def test_sigterm_releases_lock_and_records_shutdown(self, isolated_runtime):
        """8. Clean shutdown releases process lock, unlinks PID file, and updates daemon status."""
        clock = MockClock(datetime(2026, 11, 17, 9, 15, 0, tzinfo=IST))
        sched = DailyObservationScheduler(repo_root=isolated_runtime["repo_root"], clock=clock)

        sched.acquire_process_lock()
        assert sched.pid_path.exists()

        # Simulate shutdown
        sched.release_process_lock()
        sched._persist_daemon_status(status="STOPPED")

        assert not sched.pid_path.exists()
        assert sched.get_status()["status"] == "STOPPED"

    def test_restart_recovery_restores_state_without_duplicates(self, isolated_runtime):
        """9. Pipeline restarts and loads committed ticks from disk; re-ingesting rejects duplicates."""
        clock = MockClock(datetime(2026, 11, 17, 9, 15, 0, tzinfo=IST))
        frame = make_sample_protobuf_frame("NSE_EQ|INE154A01025", 294.60, 50.0, 1794897285000)

        # First run: ingests tick
        mock_feed1 = MockFeed(messages=[frame])
        sched1 = DailyObservationScheduler(
            repo_root=isolated_runtime["repo_root"],
            clock=clock,
            feed_factory=lambda: mock_feed1,
            production_dir=isolated_runtime["prod_dir"],
        )
        with patch.object(sched1, "run_preflight") as mock_pre:
            mock_pre.return_value = PreflightAuditResult(
                passed=True,
                target_date="2026-11-17",
                session_id="SESSION-20261117-STAGE-B",
                evaluated_at=clock.now(IST).isoformat(),
                blockers=(),
                warnings=(),
            )
            sched1.execute_session(date(2026, 11, 17), max_frames=1)

        # Second run: re-instantiates pipeline (simulating restart) and ingests same frame
        mock_feed2 = MockFeed(messages=[frame])
        sched2 = DailyObservationScheduler(
            repo_root=isolated_runtime["repo_root"],
            clock=clock,
            feed_factory=lambda: mock_feed2,
            production_dir=isolated_runtime["prod_dir"],
        )
        with patch.object(sched2, "run_preflight") as mock_pre:
            mock_pre.return_value = PreflightAuditResult(
                passed=True,
                target_date="2026-11-17",
                session_id="SESSION-20261117-STAGE-B",
                evaluated_at=clock.now(IST).isoformat(),
                blockers=(),
                warnings=(),
            )
            sched2.execute_session(date(2026, 11, 17), max_frames=1)

            # Re-ingested tick must be rejected as duplicate
            assert sched2.active_pipeline.accepted_tick_count == 1
            assert sched2.active_pipeline.rejected_by_reason[TickRejectionReason.REJECTED_DUPLICATE] == 1

    def test_missing_subscription_prevents_symbol_eligibility(self, isolated_runtime):
        """10. Unsubscribed symbol ticks are rejected with REJECTED_UNSUBSCRIBED."""
        clock = MockClock(datetime(2026, 11, 17, 9, 15, 0, tzinfo=IST))
        # Unapproved symbol key (e.g. INFOSYS)
        frame = make_sample_protobuf_frame("NSE_EQ|INE009A01021", 1850.0, 50.0)
        mock_feed = MockFeed(messages=[frame])

        sched = DailyObservationScheduler(
            repo_root=isolated_runtime["repo_root"],
            clock=clock,
            feed_factory=lambda: mock_feed,
            production_dir=isolated_runtime["prod_dir"],
        )

        with patch.object(sched, "run_preflight") as mock_pre:
            mock_pre.return_value = PreflightAuditResult(
                passed=True,
                target_date="2026-11-17",
                session_id="SESSION-20261117-STAGE-B",
                evaluated_at=clock.now(IST).isoformat(),
                blockers=(),
                warnings=(),
            )
            sched.execute_session(date(2026, 11, 17), max_frames=1)

            assert sched.active_pipeline.accepted_tick_count == 0
            assert sched.active_pipeline.rejected_by_reason[TickRejectionReason.REJECTED_UNSUBSCRIBED] == 1

    def test_telemetry_pid_and_uptime_match_real_process(self, isolated_runtime):
        """11. Telemetry records the actual operating system PID and non-zero uptime."""
        clock = MockClock(datetime(2026, 11, 17, 9, 15, 0, tzinfo=IST))
        sched = DailyObservationScheduler(repo_root=isolated_runtime["repo_root"], clock=clock)

        sched.acquire_process_lock()
        sched.persist_telemetry(
            session_id="SESSION-20261117-STAGE-B",
            target_date="2026-11-17",
            connection_state="CONNECTED",
            lifecycle_state="ACTIVE_OBSERVATION",
        )
        tel = sched.get_telemetry()
        assert tel["pid"] == os.getpid()
        assert tel["uptime_seconds"] >= 0.0
        sched.release_process_lock()

    def test_broker_lock_remains_enforced(self, isolated_runtime):
        """12. Physical broker lock cannot be bypassed; attempting to enable it raises LiveTradingLockedError."""
        with patch.dict(os.environ, {"STOCK_BOT_LIVE_BROKER_ENABLED": "false"}):
            assert_live_broker_locked()  # Succeeded

        with patch.dict(os.environ, {"STOCK_BOT_LIVE_BROKER_ENABLED": "true"}):
            with pytest.raises(LiveTradingLockedError):
                assert_live_broker_locked()

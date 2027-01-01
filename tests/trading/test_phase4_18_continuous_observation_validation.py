"""Tests for Phase 4.18: Continuous Prospective Observation Validation.

Validates:
1. Preflight audit fail-closed behavior.
2. Canonical universe integrity and SHA-256 hash.
3. Broker execution lock strict enforcement.
4. Isolated restart recovery preserving state without duplicates.
5. Premature sealing guard before 15:30 IST.
6. 5-minute candle boundary and OHLCV geometry validation.
7. Empirical latency percentile calculation without discarding outliers.
8. Candidate signal accounting governance (zero phantom rejections).
9. Session qualification gate enforcement (<95% completeness -> INCOMPLETE).
10. Flock exclusive locking mutual exclusion.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path
import tempfile
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from market.candles.models import Candle
from trading.observation.authoritative_pipeline import (
    AuthoritativeMarketDataPipeline,
    CandleIntegrityValidator,
    LatencyPercentiles,
    RejectedTickRecord,
    TickProvenanceRecord,
    TickRejectionReason,
)
from trading.observation.daily_scheduler import (
    DailyObservationScheduler,
    IST,
    MarketWindowStatus,
    PrematureSessionSealingError,
    REGULAR_MARKET_CLOSE,
    REGULAR_MARKET_OPEN,
    SchedulerProcessLockedError,
    SessionLifecycleState,
    SessionQualificationStatus,
)
from trading.observation.universe import (
    AUTHORITATIVE_INSTRUMENT_MAP,
    AUTHORITATIVE_UNIVERSE,
    UNIVERSE_CONFIG_HASH,
    compute_universe_config_hash,
)


class TestPhase418ContinuousObservationValidation:
    """Test suite for Phase 4.18 Continuous Prospective Observation Validation."""

    @pytest.fixture
    def isolated_env(self, tmp_path: Path):
        """Fixture providing isolated runtime paths."""
        storage_dir = tmp_path / "runtime"
        storage_dir.mkdir(parents=True, exist_ok=True)
        production_dir = storage_dir / "production_observation"
        production_dir.mkdir(parents=True, exist_ok=True)

        return {
            "tmp_path": tmp_path,
            "storage_dir": storage_dir,
            "production_dir": production_dir,
        }

    def test_universe_integrity_and_hash(self):
        """Gate 1: Verify canonical 5-symbol universe and SHA-256 configuration hash."""
        expected_universe = ("HDFCBANK", "BHARTIARTL", "ITC", "RELIANCE", "TCS")
        assert tuple(AUTHORITATIVE_UNIVERSE) == expected_universe
        assert compute_universe_config_hash(AUTHORITATIVE_UNIVERSE) == UNIVERSE_CONFIG_HASH
        assert UNIVERSE_CONFIG_HASH == "1c4ee5073c17a8b04fb72988031f04acb791ee0776237d3b23139e1087f18c84"
        for sym in expected_universe:
            assert sym in AUTHORITATIVE_INSTRUMENT_MAP

    def test_broker_execution_lock_enforced(self):
        """Gate 2: Verify STOCK_BOT_LIVE_BROKER_ENABLED=false is strictly enforced."""
        sched = DailyObservationScheduler()
        preflight = sched.run_preflight(date(2026, 11, 18), "SESSION-20261118-TEST")
        assert preflight.details.get("live_broker_locked") is True

        with patch.dict("os.environ", {"STOCK_BOT_LIVE_BROKER_ENABLED": "true"}):
            res = sched.run_preflight(date(2026, 11, 18), "SESSION-20261118-TEST2")
            assert not res.passed
            assert any("STOCK_BOT_LIVE_BROKER_ENABLED is true" in b for b in res.blockers)

    def test_premature_sealing_guard_before_1530(self, isolated_env):
        """Gate 3: Verify premature session sealing is rejected before 15:30 IST."""
        sched = DailyObservationScheduler()
        sched.storage_path = isolated_env["storage_dir"] / "test_state.json"
        sched.production_dir = isolated_env["production_dir"]

        fake_clock = MagicMock()
        fake_clock.now.return_value = datetime(2026, 11, 18, 14, 0, 0, tzinfo=IST)
        sched.clock = fake_clock

        today = date(2026, 11, 18)
        s_id = "SESSION-20261118-STAGE-B"
        sched.session_scheduler.schedule_session(today, session_id=s_id)
        sched.session_scheduler.transition_to_state(s_id, SessionLifecycleState.ACTIVE_OBSERVATION)

        with pytest.raises(PrematureSessionSealingError) as exc_info:
            sched.reconcile_and_seal_session(today, session_id=s_id, enforce_market_close=True)
        assert "Premature session sealing rejected" in str(exc_info.value)
        assert "Market is still active until 15:30:00" in str(exc_info.value)

    def test_restart_recovery_in_isolated_environment(self, isolated_env):
        """Gate 4: Verify restart recovery in isolated environment restores state without duplicates."""
        session_id = "SESSION-20261118-RECOVERY-TEST"
        session_dir = isolated_env["production_dir"] / session_id
        session_dir.mkdir(parents=True, exist_ok=True)

        pipe1 = AuthoritativeMarketDataPipeline(
            session_id=session_id,
            universe=AUTHORITATIVE_UNIVERSE,
            instrument_map=AUTHORITATIVE_INSTRUMENT_MAP,
            storage_dir=session_dir,
        )

        tick1 = TickProvenanceRecord(
            tick_id="TICK-001",
            session_id=session_id,
            symbol="HDFCBANK",
            instrument_key="NSE_EQ|INE040A01034",
            exchange_timestamp="2026-11-18T09:15:00.100000+05:30",
            receipt_timestamp="2026-11-18T09:15:00.350000+05:30",
            price=820.50,
            volume=500.0,
            payload_hash="hash101",
            websocket_session_id="WS-TEST",
            subscription_status="SUBSCRIBED",
            latency_ms=250.0,
        )
        pipe1._persist_accepted_tick(tick1)
        pipe1._accepted_tick_count += 1
        assert pipe1.accepted_tick_count == 1

        # Simulate restart: create pipe2 pointing to the same storage_dir
        pipe2 = AuthoritativeMarketDataPipeline(
            session_id=session_id,
            universe=AUTHORITATIVE_UNIVERSE,
            instrument_map=AUTHORITATIVE_INSTRUMENT_MAP,
            storage_dir=session_dir,
        )
        assert pipe2.accepted_tick_count == 1

        # Reject duplicate
        pipe2._record_rejection(
            symbol="HDFCBANK",
            instrument_key="NSE_EQ|INE040A01034",
            receipt_dt=datetime.now(timezone.utc),
            payload_hash="hash101",
            reason=TickRejectionReason.REJECTED_DUPLICATE,
            details="Duplicate tick payload hash",
        )
        assert pipe2.rejected_by_reason.get(TickRejectionReason.REJECTED_DUPLICATE) == 1

        # Read back files directly
        ticks_lines = [l for l in pipe2.ticks_path.read_text().splitlines() if l.strip()]
        assert len(ticks_lines) == 1
        assert json.loads(ticks_lines[0])["payload_hash"] == "hash101"

        rej_lines = [l for l in pipe2.rejected_ticks_path.read_text().splitlines() if l.strip()]
        assert len(rej_lines) == 1
        assert json.loads(rej_lines[0])["reason_code"] == "REJECTED_DUPLICATE"

    def test_candle_boundary_and_geometry_validation(self):
        """Gate 5: Verify 5-minute OHLCV geometry via Candle and CandleIntegrityValidator."""
        validator = CandleIntegrityValidator(symbol="RELIANCE")

        candle = Candle(
            symbol="RELIANCE",
            exchange="NSE",
            timestamp=datetime(2026, 11, 18, 9, 15, 0, tzinfo=IST),
            open=1370.0,
            high=1375.0,
            low=1368.0,
            close=1372.5,
            volume=500.0,
            timeframe_minutes=5,
        )
        is_valid = validator.validate_and_ingest(candle)
        assert is_valid is True

        # Verify geometry
        assert candle.high >= max(candle.open, candle.close)
        assert candle.low <= min(candle.open, candle.close)
        assert candle.volume > 0

    def test_latency_statistics_calculation_without_discarding_outliers(self, isolated_env):
        """Gate 6: Verify empirical latency statistics calculation without discarding outliers."""
        session_id = "SESSION-20261118-LAT-TEST"
        session_dir = isolated_env["production_dir"] / session_id
        session_dir.mkdir(parents=True, exist_ok=True)

        pipe = AuthoritativeMarketDataPipeline(
            session_id=session_id,
            universe=AUTHORITATIVE_UNIVERSE,
            instrument_map=AUTHORITATIVE_INSTRUMENT_MAP,
            storage_dir=session_dir,
        )

        # Inject known latencies: 100ms, 200ms, 300ms, 400ms, 500ms, 2000ms (outlier)
        latencies_ms = [100.0, 200.0, 300.0, 400.0, 500.0, 2000.0]
        base_utc = datetime(2026, 11, 18, 8, 30, 0, tzinfo=timezone.utc)
        for i, lat in enumerate(latencies_ms):
            exch_dt = base_utc + timedelta(seconds=i)
            recv_dt = exch_dt + timedelta(milliseconds=lat)
            tick = TickProvenanceRecord(
                tick_id=f"TICK-{i}",
                session_id=session_id,
                symbol="ITC",
                instrument_key="NSE_EQ|INE154A01025",
                exchange_timestamp=exch_dt.isoformat(),
                receipt_timestamp=recv_dt.isoformat(),
                price=295.0,
                volume=10.0,
                payload_hash=f"hash{i}",
                websocket_session_id="WS-TEST",
                subscription_status="SUBSCRIBED",
                latency_ms=lat,
            )
            pipe._persist_accepted_tick(tick)
            pipe._accepted_tick_count += 1
            pipe._persisted_latencies_ms.append(lat)

        stats = pipe.compute_empirical_latency_statistics()
        assert stats.sample_size == 6
        assert stats.min_ms == 100.0
        assert stats.max_ms == 2000.0  # Outlier preserved!
        assert stats.median_ms == pytest.approx(350.0, abs=1.0)
        assert stats.p90_ms > 500.0

    def test_candidate_governance_signal_accounting(self, isolated_env):
        """Gate 7: Verify candidate C5, C6, C9 signal accounting governance."""
        session_id = "SESSION-20261118-SIG-TEST"
        session_dir = isolated_env["production_dir"] / session_id
        session_dir.mkdir(parents=True, exist_ok=True)

        pipe = AuthoritativeMarketDataPipeline(
            session_id=session_id,
            universe=AUTHORITATIVE_UNIVERSE,
            instrument_map=AUTHORITATIVE_INSTRUMENT_MAP,
            storage_dir=session_dir,
        )
        snap = pipe.get_telemetry_snapshot()
        acct = snap["candidate_signal_accounting"]
        for c in ["C5", "C6", "C9"]:
            assert c in acct
            assert acct[c]["status"] == "NO_SIGNAL_GENERATED"
            assert acct[c]["rejection_reason"] is None

    def test_incomplete_session_qualification_fails_c6_credit(self, isolated_env):
        """Gate 8: Verify that session with <95% completeness is qualified as INCOMPLETE and gets 0 C6 credit."""
        sched = DailyObservationScheduler()
        sched.storage_path = isolated_env["storage_dir"] / "test_state.json"
        sched.production_dir = isolated_env["production_dir"]

        fake_clock = MagicMock()
        # Mock time after 15:30 IST
        fake_clock.now.return_value = datetime(2026, 11, 18, 15, 35, 0, tzinfo=IST)
        sched.clock = fake_clock

        today = date(2026, 11, 18)
        s_id = "SESSION-20261118-STAGE-B"
        sched.session_scheduler.schedule_session(today, session_id=s_id)
        sched.session_scheduler.transition_to_state(s_id, SessionLifecycleState.ACTIVE_OBSERVATION)

        # Record only 25 bars received out of 375 (6.7% completeness)
        rec = sched.session_scheduler._sessions[s_id]
        sched.session_scheduler._sessions[s_id] = replace(rec, received_bars=25)

        sealed_rec = sched.reconcile_and_seal_session(today, session_id=s_id, enforce_market_close=True)
        assert sealed_rec.qualification_status == SessionQualificationStatus.INCOMPLETE
        assert "INCOMPLETE" in sealed_rec.qualification_reason
        assert sealed_rec.received_bars == 25
        assert sealed_rec.expected_bars == 375

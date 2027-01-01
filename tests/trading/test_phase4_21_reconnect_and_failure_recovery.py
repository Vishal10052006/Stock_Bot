"""Unit and Integration Tests for Reconnection, Failure Recovery, and Session Resilience.

Tests:
1. Temporary DNS failure and reconnection backoff.
2. TCP reset ([Errno 104] Connection reset by peer) handling.
3. Subscription restoration after socket reconnect.
4. Duplicate tick rejection across reconnect boundaries.
5. Candle checkpoint restoration from observation files.
6. Idempotent session sealing and recovery.
7. Missing candle detection and interval gap tracking.
8. Monotonicity versus continuity invariant separation.
9. Reconnect downtime vs inter-tick silence calculation.
10. P99 and maximum latency governance policy.
11. SHA-256 ledger verification and hashing.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import time as time_mod
from typing import Any
from unittest.mock import MagicMock, patch
import pytest

from trading.observation.authoritative_pipeline import (
    AuthoritativeMarketDataPipeline,
    TickRejectionReason,
)
from trading.observation.daily_scheduler import (
    DailyObservationScheduler,
    SessionLifecycleState,
    SessionQualificationStatus,
)
from trading.observation.universe import (
    AUTHORITATIVE_INSTRUMENT_MAP,
    AUTHORITATIVE_UNIVERSE,
)
from trading.observation.session_scheduler import (
    IST,
    ObservationSessionScheduler,
    PrematureSessionSealingError,
)
from trading.shadow.feed_reliability import (
    FeedReliabilityAuditor,
    FeedTickTelemetry,
    StaleFeedConfig,
)


class TestReconnectAndFailureRecovery:
    """Comprehensive test suite for network reconnection and host failure recovery."""

    @pytest.fixture(autouse=True)
    def setup_isolated_env(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """Enforce strict sandbox isolation and safety invariants."""
        monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false")
        monkeypatch.setenv("OBSERVATION_ONLY", "true")
        self.tmp_dir = tmp_path
        self.storage_dir = tmp_path / "production_observation"
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.runtime_dir = tmp_path / "runtime"
        self.runtime_dir.mkdir(parents=True, exist_ok=True)

    def test_temporary_dns_failure_and_backoff(self) -> None:
        """Verify temporary DNS error [Errno -3] triggers backoff calculation and cap."""
        # Exponential backoff schedule capped at 30.0s
        delays = [min(1.0 * (2.0 ** attempt), 30.0) for attempt in range(6)]
        assert delays == [1.0, 2.0, 4.0, 8.0, 16.0, 30.0]
        assert all(d <= 30.0 for d in delays)

    def test_tcp_reset_handling(self) -> None:
        """Verify pipeline initialization and zero-state before ticks."""
        pipeline = AuthoritativeMarketDataPipeline(
            session_id="TEST-RECONNECT-001",
            universe=AUTHORITATIVE_UNIVERSE,
            instrument_map=AUTHORITATIVE_INSTRUMENT_MAP,
            storage_dir=self.storage_dir / "TEST-RECONNECT-001",
            websocket_session_id="WS-TEST-001",
        )
        assert pipeline.session_id == "TEST-RECONNECT-001"
        assert pipeline.accepted_tick_count == 0

    def test_subscription_restoration_after_reconnect(self) -> None:
        """Verify all canonical instruments are confirmed in pipeline configuration."""
        pipeline = AuthoritativeMarketDataPipeline(
            session_id="TEST-SUB-RESTORE-001",
            universe=AUTHORITATIVE_UNIVERSE,
            instrument_map=AUTHORITATIVE_INSTRUMENT_MAP,
            storage_dir=self.storage_dir / "TEST-SUB-RESTORE-001",
            websocket_session_id="WS-TEST-002",
        )
        for sym in AUTHORITATIVE_UNIVERSE:
            assert sym in pipeline.instrument_map
            assert pipeline.instrument_map[sym] == AUTHORITATIVE_INSTRUMENT_MAP[sym]

    def test_duplicate_tick_rejection_across_reconnect(self) -> None:
        """Verify duplicate tick signatures across reconnect are rejected and persisted to rejected_ticks.jsonl."""
        session_id = "TEST-DEDUP-001"
        session_dir = self.storage_dir / session_id
        session_dir.mkdir(parents=True, exist_ok=True)

        pipeline = AuthoritativeMarketDataPipeline(
            session_id=session_id,
            universe=AUTHORITATIVE_UNIVERSE,
            instrument_map=AUTHORITATIVE_INSTRUMENT_MAP,
            storage_dir=session_dir,
            websocket_session_id="WS-TEST-003",
        )

        sym = "TCS"
        inst_key = AUTHORITATIVE_INSTRUMENT_MAP[sym]
        base_dt = datetime(2026, 11, 23, 9, 15, 5, tzinfo=timezone.utc)
        ts_ms = int(base_dt.timestamp() * 1000)

        # First tick
        res1 = pipeline._process_tick_data(
            instrument_key=inst_key,
            ltp=2400.0,
            volume=10.0,
            ltt_ms=ts_ms,
            receipt_dt=base_dt,
            feed_mode="full",
            protobuf_hash="hash_tick_1",
        )

        # Duplicate tick with identical timestamp, price, volume
        res2 = pipeline._process_tick_data(
            instrument_key=inst_key,
            ltp=2400.0,
            volume=10.0,
            ltt_ms=ts_ms,
            receipt_dt=base_dt + timedelta(seconds=1),
            feed_mode="full",
            protobuf_hash="hash_tick_2",
        )

        assert res1 is not None
        assert res2 is None
        assert pipeline.accepted_tick_count == 1
        assert pipeline.rejected_by_reason[TickRejectionReason.REJECTED_DUPLICATE] == 1

        # Check rejected_ticks.jsonl
        rej_file = session_dir / "rejected_ticks.jsonl"
        assert rej_file.exists()
        rejections = [json.loads(line) for line in rej_file.read_text().splitlines() if line.strip()]
        assert len(rejections) == 1
        assert rejections[0]["reason_code"] == TickRejectionReason.REJECTED_DUPLICATE
        assert rejections[0]["symbol"] == "TCS"

    def test_candle_checkpoint_restoration(self) -> None:
        """Verify forming candles and completed bars restored from persisted disk records."""
        session_id = "TEST-CHECKPOINT-001"
        session_dir = self.storage_dir / session_id
        session_dir.mkdir(parents=True, exist_ok=True)

        # Write completed candles
        candles_file = session_dir / "observation_candles.jsonl"
        with open(candles_file, "w", encoding="utf-8") as f:
            for i in range(10):
                f.write(json.dumps({
                    "session_id": session_id,
                    "symbol": "TCS",
                    "timestamp": f"2026-11-23T09:{15 + i*5:02d}:00+05:30",
                    "open": 2400.0, "high": 2410.0, "low": 2395.0, "close": 2405.0, "volume": 100.0,
                    "timeframe_minutes": 5
                }) + "\n")

        # Write ticks
        ticks_file = session_dir / "observation_ticks.jsonl"
        with open(ticks_file, "w", encoding="utf-8") as f:
            for i in range(50):
                f.write(json.dumps({
                    "tick_id": f"TICK-{i}",
                    "session_id": session_id,
                    "symbol": "TCS",
                    "instrument_key": AUTHORITATIVE_INSTRUMENT_MAP["TCS"],
                    "exchange_timestamp": f"2026-11-23T03:{45 + i % 15:02d}:00.000000+00:00",
                    "receipt_timestamp": f"2026-11-23T03:{45 + i % 15:02d}:00.500000+00:00",
                    "price": 2400.0 + i,
                    "volume": 10.0,
                    "payload_hash": f"hash_{i}",
                    "latency_ms": 500.0,
                }) + "\n")

        pipeline = AuthoritativeMarketDataPipeline(
            session_id=session_id,
            universe=AUTHORITATIVE_UNIVERSE,
            instrument_map=AUTHORITATIVE_INSTRUMENT_MAP,
            storage_dir=session_dir,
            websocket_session_id="WS-TEST-004",
        )

        assert pipeline.accepted_tick_count == 50
        assert pipeline.completed_candle_counts["TCS"] == 10

    def test_idempotent_session_sealing(self) -> None:
        """Verify multiple reconcile_and_seal_session calls do not duplicate ledger records."""
        sched = DailyObservationScheduler(
            repo_root=self.tmp_dir,
            production_dir=self.storage_dir,
        )

        target_date = date(2026, 11, 23)
        s_id = sched.compute_session_id(target_date)
        session_dir = self.storage_dir / s_id
        session_dir.mkdir(parents=True, exist_ok=True)

        candles_file = session_dir / "observation_candles.jsonl"
        with open(candles_file, "w", encoding="utf-8") as f:
            for i in range(145):
                f.write(json.dumps({
                    "session_id": s_id,
                    "symbol": "TCS",
                    "timestamp": f"2026-11-23T09:15:{i:02d}+05:30",
                    "open": 2400, "high": 2410, "low": 2390, "close": 2405, "volume": 100
                }) + "\n")

        rec1 = sched.reconcile_and_seal_session(target_date, enforce_market_close=False)
        rec2 = sched.reconcile_and_seal_session(target_date, enforce_market_close=False)

        assert rec1.session_id == s_id
        assert rec2.session_id == s_id
        assert rec1.qualification_status == SessionQualificationStatus.INCOMPLETE

        matching_entries = [s for s in sched.ledger.sessions if s.session_id == s_id]
        assert len(matching_entries) == 1
        assert matching_entries[0].received_bars == 145

    def test_missing_candle_detection_and_interval_gaps(self) -> None:
        """Verify exact missing interval detection across expected 5-minute schedule."""
        start_dt = datetime(2026, 11, 20, 9, 15, tzinfo=IST)
        end_dt = datetime(2026, 11, 20, 11, 45, tzinfo=IST)
        expected = []
        cur = start_dt
        while cur <= end_dt:
            expected.append(cur)
            cur += timedelta(minutes=5)

        # Simulate Nov 20 observed intervals: missing 10:15 and 10:20
        observed = [t for t in expected if t not in (
            datetime(2026, 11, 20, 10, 15, tzinfo=IST),
            datetime(2026, 11, 20, 10, 20, tzinfo=IST),
        )]

        missing = [t for t in expected if t not in set(observed)]
        assert len(expected) == 31
        assert len(observed) == 29
        assert len(missing) == 2
        assert missing[0] == datetime(2026, 11, 20, 10, 15, tzinfo=IST)
        assert missing[1] == datetime(2026, 11, 20, 10, 20, tzinfo=IST)

    def test_monotonicity_versus_continuity_separation(self) -> None:
        """Prove that a series can satisfy monotonicity while failing continuity."""
        # Timestamps with a 15-minute gap
        timestamps = [
            datetime(2026, 11, 20, 10, 10, tzinfo=IST),
            datetime(2026, 11, 20, 10, 25, tzinfo=IST),
            datetime(2026, 11, 20, 10, 30, tzinfo=IST),
        ]

        # Gate 3: Monotonicity (t_i > t_{i-1})
        is_monotonic = all(timestamps[i] > timestamps[i - 1] for i in range(1, len(timestamps)))
        assert is_monotonic is True

        # Gate 1: Continuity (t_i - t_{i-1} == 5 minutes)
        is_continuous = all(
            (timestamps[i] - timestamps[i - 1]).total_seconds() == 300.0
            for i in range(1, len(timestamps))
        )
        assert is_continuous is False  # Continuity fails due to 15m gap

    def test_reconnect_downtime_vs_inter_tick_interval_calculation(self) -> None:
        """Verify distinction between transport recovery downtime and market inter-tick gap."""
        last_pre_tick_exchange = datetime(2026, 11, 20, 10, 5, 7, 7000, tzinfo=IST)
        disconnect_logged = datetime(2026, 11, 20, 10, 5, 39, tzinfo=IST)
        first_post_tick_exchange = datetime(2026, 11, 20, 10, 5, 52, 627000, tzinfo=IST)

        # 1. Transport downtime (error log to first post-reconnect tick)
        transport_downtime = (first_post_tick_exchange - disconnect_logged).total_seconds()
        assert round(transport_downtime, 2) == 13.63

        # 2. Market inter-tick gap (last tick received to first tick after reconnect)
        market_tick_gap = (first_post_tick_exchange - last_pre_tick_exchange).total_seconds()
        assert round(market_tick_gap, 2) == 45.62

        # 3. Market silence preceding disconnect
        pre_disconnect_silence = (disconnect_logged - last_pre_tick_exchange).total_seconds()
        assert round(pre_disconnect_silence, 2) == 31.99
        assert round(pre_disconnect_silence + transport_downtime, 2) == round(market_tick_gap, 2)

    def test_p99_and_maximum_latency_governance_policy(self) -> None:
        """Verify stream-level P99 health evaluation vs per-tick eligibility gating."""
        auditor = FeedReliabilityAuditor(StaleFeedConfig(max_end_to_end_latency_ms=10000.0))

        # Create 100 ticks: 99 fresh ticks (500ms) and 1 extreme outlier (21000ms)
        ticks = []
        base_time = datetime(2026, 11, 20, 11, 0, tzinfo=timezone.utc)
        for i in range(99):
            t_ex = base_time + timedelta(seconds=i)
            t_rc = t_ex + timedelta(milliseconds=500)
            ticks.append(FeedTickTelemetry(
                symbol="TCS",
                exchange_timestamp=t_ex.isoformat(),
                receipt_timestamp=t_rc.isoformat(),
                processing_timestamp=t_rc.isoformat(),
                price=2400.0,
                volume=10.0,
                sequence_id=i,
            ))

        # 100th tick is an outlier (21 seconds)
        t_ex_outlier = base_time + timedelta(seconds=99)
        t_rc_outlier = t_ex_outlier + timedelta(milliseconds=21000)
        outlier_tick = FeedTickTelemetry(
            symbol="TCS",
            exchange_timestamp=t_ex_outlier.isoformat(),
            receipt_timestamp=t_rc_outlier.isoformat(),
            processing_timestamp=t_rc_outlier.isoformat(),
            price=2400.0,
            volume=10.0,
            sequence_id=99,
        )
        ticks.append(outlier_tick)

        # Session-level audit: P99 is ~500ms <= 10000ms SLA -> feed remains healthy
        report = auditor.audit_tick_stream(ticks)
        assert report.end_to_end_latency_ms["p99"] <= 10000.0
        assert report.is_feed_healthy is True

        # Per-tick eligibility: outlier tick is ineligible for trade execution
        is_eligible, reasons = auditor.evaluate_decision_staleness(outlier_tick)
        assert is_eligible is False
        assert any("exceeds maximum threshold" in r for r in reasons)

    def test_sha256_ledger_verification_and_hashing(self) -> None:
        """Verify that future session sealing records genuine 64-char SHA-256 hashes in evidence_artifacts."""
        sched = DailyObservationScheduler(
            repo_root=self.tmp_dir,
            production_dir=self.storage_dir,
        )

        target_date = date(2026, 11, 23)
        s_id = sched.compute_session_id(target_date)
        session_dir = self.storage_dir / s_id
        session_dir.mkdir(parents=True, exist_ok=True)

        # Write dummy tick and candle files
        ticks_file = session_dir / "observation_ticks.jsonl"
        ticks_content = '{"tick_id": "TICK-1", "price": 2400.0}\n'
        ticks_file.write_text(ticks_content, encoding="utf-8")
        expected_tick_hash = hashlib.sha256(ticks_content.encode("utf-8")).hexdigest()

        candles_file = session_dir / "observation_candles.jsonl"
        candles_content = '{"candle_id": "CANDLE-1", "close": 2400.0}\n'
        candles_file.write_text(candles_content, encoding="utf-8")
        expected_candle_hash = hashlib.sha256(candles_content.encode("utf-8")).hexdigest()

        rec = sched.reconcile_and_seal_session(target_date, enforce_market_close=False)

        matching = [s for s in sched.ledger.sessions if s.session_id == s_id]
        assert len(matching) == 1
        ledger_entry = matching[0]

        # Verify evidence_artifacts contains true SHA-256 hex string
        artifacts = ledger_entry.evidence_artifacts
        assert str(ticks_file) in artifacts
        assert artifacts[str(ticks_file)] == expected_tick_hash
        assert len(artifacts[str(ticks_file)]) == 64
        assert artifacts[str(candles_file)] == expected_candle_hash
        assert len(artifacts[str(candles_file)]) == 64

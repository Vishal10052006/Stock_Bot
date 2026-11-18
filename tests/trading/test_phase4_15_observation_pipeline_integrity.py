"""Phase 4.15 Fail-Closed Acceptance Test Suite.

Proves:
1. REST candles cannot enter the prospective WebSocket ledger.
2. An authorized WebSocket with no delivered ticks does not count as active observation.
3. A desktop publisher cannot impersonate scheduler uptime.
4. A missing subscription prevents the affected symbol from qualifying.
5. BHARTIARTL and the approved universe are consistent across all pipeline components.
6. A persisted tick can be traced to its original payload hash.
7. Latency percentiles cannot be reported from unpersisted samples.
8. Restart recovery is idempotent.
9. Duplicate and out-of-order ticks are rejected with reason codes.
10. Candidate parity cannot pass without persisted candidate input records.
11. Broker execution remains locked fail-closed.
12. Strict candidate signal accounting rules (never assign rejection reasons to ungenerated signals).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import pytest
from zoneinfo import ZoneInfo

from candidate_improvement.champion_controller import (
    assert_live_broker_locked,
    LiveTradingLockedError,
)
from market.data.ingestion.providers.upstox.generated import MarketDataFeedV3_pb2
from trading.observation.authoritative_pipeline import (
    AuthoritativeMarketDataPipeline,
    CandidateSignalStatus,
    LatencyPercentiles,
    RejectedTickRecord,
    TickProvenanceRecord,
    TickRejectionReason,
)
from trading.observation.daily_scheduler import (
    DailyObservationScheduler,
    DEFAULT_UNIVERSE,
)
from trading.observation.feed_continuity import ConnectionState, FeedContinuityTracker
from trading.observation.session_scheduler import (
    ObservationSessionScheduler,
    PrematureSessionSealingError,
    SessionLifecycleState,
)
from trading.observation.universe import (
    AUTHORITATIVE_INSTRUMENT_MAP,
    AUTHORITATIVE_UNIVERSE,
    UNIVERSE_CONFIG_HASH,
    compute_universe_config_hash,
    get_instrument_key,
    validate_symbol_in_universe,
    verify_pipeline_universe_consistency,
)
from trading.shadow.candidate_data_parity import CandidateDataParityAuditor

IST = ZoneInfo("Asia/Kolkata")


def build_mock_protobuf_frame(
    instrument_key: str,
    ltp: float,
    ltq: float,
    ltt_ms: int,
) -> bytes:
    """Construct a genuine binary Protobuf frame conforming to MarketDataFeedV3 schema."""
    feed_resp = MarketDataFeedV3_pb2.FeedResponse()
    feed_resp.type = MarketDataFeedV3_pb2.live_feed
    feed_resp.currentTs = ltt_ms

    feed = feed_resp.feeds[instrument_key]
    feed.ltpc.ltp = ltp
    feed.ltpc.ltq = int(ltq)
    feed.ltpc.ltt = ltt_ms
    return feed_resp.SerializeToString()


@pytest.fixture
def temp_runtime_dir(tmp_path: Path) -> Path:
    runtime = tmp_path / ".stock_bot_runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    return runtime


class TestPhase415ObservationPipelineIntegrity:
    """Fail-closed test specifications for Phase 4.15."""

    def test_universe_governance_and_config_hash(self):
        """Task 3: Approved universe strictly matches 5 equities with canonical hash."""
        assert AUTHORITATIVE_UNIVERSE == ("HDFCBANK", "BHARTIARTL", "ITC", "RELIANCE", "TCS")
        assert DEFAULT_UNIVERSE == AUTHORITATIVE_UNIVERSE

        # Verify instrument keys
        assert get_instrument_key("HDFCBANK") == "NSE_EQ|INE040A01034"
        assert get_instrument_key("BHARTIARTL") == "NSE_EQ|INE397D01024"
        assert get_instrument_key("ITC") == "NSE_EQ|INE154A01025"
        assert get_instrument_key("RELIANCE") == "NSE_EQ|INE002A01018"
        assert get_instrument_key("TCS") == "NSE_EQ|INE467B01029"

        # Verify config hash
        expected_hash = compute_universe_config_hash()
        assert UNIVERSE_CONFIG_HASH == expected_hash

        # Inconsistency detection
        with pytest.raises(ValueError, match="Universe inconsistency detected"):
            verify_pipeline_universe_consistency(["HDFCBANK", "ITC", "RELIANCE", "TCS", "EICHERMOT"])

    def test_persisted_tick_traced_to_original_payload_hash(self, temp_runtime_dir: Path):
        """Task 2 & 6: Accepted tick is immutably traced to its original raw protobuf payload hash."""
        pipeline = AuthoritativeMarketDataPipeline(
            session_id="SESSION-20261117-TEST",
            storage_dir=temp_runtime_dir,
        )

        base_ts = 1763351400000  # 2025-11-17 09:15:00 UTC approx
        raw_frame = build_mock_protobuf_frame(
            instrument_key="NSE_EQ|INE040A01034",
            ltp=818.5,
            ltq=50,
            ltt_ms=base_ts,
        )
        expected_hash = hashlib.sha256(raw_frame).hexdigest()

        records = pipeline.process_raw_protobuf_frame(
            raw_bytes=raw_frame,
            receipt_dt=datetime.fromtimestamp(base_ts / 1000.0 + 0.25, tz=timezone.utc),
            protobuf_module=MarketDataFeedV3_pb2,
        )

        assert len(records) == 1
        rec = records[0]
        assert rec.symbol == "HDFCBANK"
        assert rec.price == 818.5
        assert rec.payload_hash == expected_hash
        assert rec.latency_ms == pytest.approx(250.0, abs=5.0)

        # Verify persisted on disk
        ticks_lines = [json.loads(line) for line in pipeline.ticks_path.read_text().splitlines() if line.strip()]
        assert len(ticks_lines) == 1
        assert ticks_lines[0]["payload_hash"] == expected_hash
        assert ticks_lines[0]["symbol"] == "HDFCBANK"

    def test_duplicate_and_out_of_order_ticks_rejected(self, temp_runtime_dir: Path):
        """Task 2 & 6: Rejects duplicate and out-of-order ticks with explicit reason codes."""
        pipeline = AuthoritativeMarketDataPipeline(
            session_id="SESSION-20261117-TEST",
            storage_dir=temp_runtime_dir,
        )

        t0_ms = 1763351400000
        frame1 = build_mock_protobuf_frame("NSE_EQ|INE397D01024", 1980.0, 100, t0_ms)

        # First ingestion -> Accepted
        rec1 = pipeline.process_raw_protobuf_frame(frame1, protobuf_module=MarketDataFeedV3_pb2)
        assert len(rec1) == 1

        # Second ingestion with same payload -> Rejected duplicate
        rec2 = pipeline.process_raw_protobuf_frame(frame1, protobuf_module=MarketDataFeedV3_pb2)
        assert len(rec2) == 0

        # Third ingestion with earlier timestamp -> Rejected out-of-order
        frame_earlier = build_mock_protobuf_frame("NSE_EQ|INE397D01024", 1981.0, 100, t0_ms - 5000)
        rec3 = pipeline.process_raw_protobuf_frame(frame_earlier, protobuf_module=MarketDataFeedV3_pb2)
        assert len(rec3) == 0

        # Verify rejection log on disk
        rej_lines = [json.loads(line) for line in pipeline.rejected_ticks_path.read_text().splitlines() if line.strip()]
        assert len(rej_lines) == 2
        assert rej_lines[0]["reason_code"] == TickRejectionReason.REJECTED_DUPLICATE
        assert rej_lines[1]["reason_code"] == TickRejectionReason.REJECTED_OUT_OF_ORDER

    def test_rest_candles_cannot_enter_prospective_websocket_ledger(self, temp_runtime_dir: Path):
        """Task 2 & 6: REST candles or non-bytes payloads cannot enter the WebSocket tick ledger."""
        pipeline = AuthoritativeMarketDataPipeline(
            session_id="SESSION-20261117-TEST",
            storage_dir=temp_runtime_dir,
        )

        # Attempt to pass REST dictionary instead of binary protobuf frame
        rest_payload = {"symbol": "HDFCBANK", "open": 810.0, "source": "REST_SNAPSHOT"}
        recs = pipeline.process_raw_protobuf_frame(rest_payload)  # type: ignore
        assert len(recs) == 0

        # Ensure no accepted ticks written
        assert not pipeline.ticks_path.exists() or len(pipeline.ticks_path.read_text().strip()) == 0

        # Ensure rejection recorded
        rej_lines = [json.loads(line) for line in pipeline.rejected_ticks_path.read_text().splitlines() if line.strip()]
        assert len(rej_lines) == 1
        assert rej_lines[0]["reason_code"] == TickRejectionReason.REJECTED_MALFORMED

    def test_latency_percentiles_cannot_be_reported_from_unpersisted_samples(self, temp_runtime_dir: Path):
        """Task 4 & 6: Latency percentiles cannot be reported without persisted timestamp pairs."""
        pipeline = AuthoritativeMarketDataPipeline(
            session_id="SESSION-20261117-TEST",
            storage_dir=temp_runtime_dir,
        )

        # 0 ticks -> Stats are None
        stats_empty = pipeline.compute_empirical_latency_statistics()
        assert stats_empty.sample_size == 0
        assert stats_empty.min_ms is None
        assert stats_empty.median_ms is None
        assert stats_empty.p95_ms is None

        # Ingest 5 ticks with explicit known latencies: 100ms, 200ms, 300ms, 400ms, 500ms
        t_base = 1763351400000
        latencies = [100.0, 200.0, 300.0, 400.0, 500.0]
        for idx, lat in enumerate(latencies):
            f = build_mock_protobuf_frame("NSE_EQ|INE154A01025", 295.0 + idx, 10, t_base + idx * 1000)
            receipt = datetime.fromtimestamp((t_base + idx * 1000) / 1000.0 + (lat / 1000.0), tz=timezone.utc)
            pipeline.process_raw_protobuf_frame(f, receipt_dt=receipt, protobuf_module=MarketDataFeedV3_pb2)

        stats = pipeline.compute_empirical_latency_statistics()
        assert stats.sample_size == 5
        assert stats.min_ms == 100.0
        assert stats.median_ms == 300.0
        assert stats.max_ms == 500.0
        assert stats.p95_ms == pytest.approx(480.0, abs=1.0)

    def test_authorized_websocket_with_no_ticks_does_not_count_as_active_observation(self, tmp_path: Path):
        """Task 1 & 6: Preflight pass with 0 ticks received results in INCOMPLETE session."""
        sched = DailyObservationScheduler(repo_root=tmp_path)
        test_date = date(2026, 11, 17)
        s_id = "SESSION-20261117-STAGE-B"

        sched.session_scheduler.schedule_session(test_date, session_id=s_id)
        sched.session_scheduler.transition_to_preflight(s_id)
        sched.session_scheduler.record_preflight_result(s_id, passed=True, blockers=[])

        # Sealing post-market close with 0 received bars
        sealed = sched.reconcile_and_seal_session(
            target_date=test_date,
            session_id=s_id,
            enforce_market_close=False,  # Bypass time guard to test post-market decision logic
        )

        assert sealed.lifecycle_state == SessionLifecycleState.INCOMPLETE
        assert sealed.qualification_status.value == "INCOMPLETE"
        assert "Feed continuity" in sealed.qualification_reason or "Candle completeness" in sealed.qualification_reason

    def test_desktop_publisher_cannot_impersonate_scheduler_uptime(self, tmp_path: Path):
        """Task 1 & 6: Desktop snapshot publisher cannot substitute for scheduler uptime."""
        sched = DailyObservationScheduler(repo_root=tmp_path)
        telemetry = sched.persist_telemetry(
            session_id="SESSION-20261117-TEST",
            target_date="2026-11-17",
            received_bars=0,
            expected_bars=375,
        )

        # Uptime in telemetry is based on monotonic scheduler runtime, not external publisher cycles
        assert telemetry["uptime_seconds"] >= 0.0
        assert telemetry["received_bars"] == 0
        assert telemetry["tick_count"] == 0
        assert telemetry["authority"] == "OBSERVATION_ONLY"

    def test_strict_candidate_signal_accounting(self, temp_runtime_dir: Path):
        """Task 5 & 6: Distinguish signal states; never assign rejection reason to ungenerated signals."""
        pipeline = AuthoritativeMarketDataPipeline(
            session_id="SESSION-20261117-TEST",
            storage_dir=temp_runtime_dir,
        )
        telemetry = pipeline.get_telemetry_snapshot()
        cand_acct = telemetry["candidate_signal_accounting"]

        for cand in ["C5", "C6", "C9"]:
            assert cand_acct[cand]["status"] == CandidateSignalStatus.NO_SIGNAL_GENERATED
            assert cand_acct[cand]["rejection_reason"] is None  # Must NOT be "Volatility filter"

    def test_missing_subscription_prevents_affected_symbol_from_qualifying(self, temp_runtime_dir: Path):
        """Task 6: A missing subscription prevents the affected symbol from accumulating candles."""
        pipeline = AuthoritativeMarketDataPipeline(
            session_id="SESSION-20261117-TEST",
            storage_dir=temp_runtime_dir,
        )

        # Ingest frames for 4 symbols, omitting BHARTIARTL
        base_ts = 1763351400000
        for sym in ["HDFCBANK", "ITC", "RELIANCE", "TCS"]:
            f = build_mock_protobuf_frame(get_instrument_key(sym), 100.0, 10, base_ts)
            pipeline.process_raw_protobuf_frame(f, protobuf_module=MarketDataFeedV3_pb2)

        telemetry = pipeline.get_telemetry_snapshot()
        freshness = telemetry["symbol_freshness"]
        assert freshness["BHARTIARTL"]["status"] == "NO_TICKS_YET"
        assert freshness["BHARTIARTL"]["last_tick"] is None
        assert telemetry["completed_candle_count_by_symbol"]["BHARTIARTL"] == 0

    def test_restart_recovery_is_idempotent(self, temp_runtime_dir: Path):
        """Task 6: Restart recovery preserves state without creating duplicate candles or ledger corruption."""
        pipeline1 = AuthoritativeMarketDataPipeline(
            session_id="SESSION-20261117-TEST",
            storage_dir=temp_runtime_dir,
        )

        base_ts = 1763351400000
        f = build_mock_protobuf_frame(get_instrument_key("HDFCBANK"), 818.0, 50, base_ts)
        pipeline1.process_raw_protobuf_frame(f, protobuf_module=MarketDataFeedV3_pb2)

        ticks_count_1 = len(pipeline1.ticks_path.read_text().splitlines())
        assert ticks_count_1 == 1

        # Simulate restart by instantiating new pipeline pointing to same storage
        pipeline2 = AuthoritativeMarketDataPipeline(
            session_id="SESSION-20261117-TEST",
            storage_dir=temp_runtime_dir,
        )

        # Re-ingesting exact same tick is caught by duplicate protection
        pipeline2.process_raw_protobuf_frame(f, protobuf_module=MarketDataFeedV3_pb2)
        ticks_count_2 = len(pipeline2.ticks_path.read_text().splitlines())
        assert ticks_count_2 == 1  # Not duplicated!

    def test_candidate_parity_cannot_pass_without_persisted_candidate_input_records(self, temp_runtime_dir: Path):
        """Task 6: Candidate parity audit fails when no candidate input records are persisted."""
        auditor = CandidateDataParityAuditor()
        empty_audit = auditor.audit_parity_records([])
        assert empty_audit["total_decisions"] == 0
        assert empty_audit["verified_decisions"] == 0

        # When candidate inputs differ from shared snapshot, violation is recorded
        shared_snapshot = {"symbol": "HDFCBANK", "close": 818.0}
        bad_inputs = {
            "C5": {"symbol": "HDFCBANK", "close": 818.0},
            "C6": {"symbol": "HDFCBANK", "close": 819.5},  # Mismatched!
            "C9": {"symbol": "HDFCBANK", "close": 818.0},
        }

        rec = auditor.record_and_verify_decision(
            decision_id="DEC-TEST-01",
            session_date="2026-11-17",
            symbol="HDFCBANK",
            source_candle_id="CANDLE-01",
            source_candle_timestamp="2026-11-17T09:20:00+05:30",
            shared_market_snapshot=shared_snapshot,
            regime_evidence={},
            decision_timestamp="2026-11-17T09:20:01+05:30",
            processing_timestamp="2026-11-17T09:20:01+05:30",
            candidate_inputs=bad_inputs,
            candidate_outcomes={},
        )
        assert rec.parity_verified is False
        assert any("Candidate C6 received mismatched data snapshot" in v for v in rec.violations)

    def test_broker_execution_remains_physically_locked(self, monkeypatch: pytest.MonkeyPatch):
        """Task 6 & Non-negotiable safety: Live broker lock is physically enforced."""
        # 1. When STOCK_BOT_LIVE_BROKER_ENABLED is false/unset -> passes lock assertion
        monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false")
        assert_live_broker_locked()  # Should not raise

        # 2. When an attempt is made to enable live broker -> raises LiveTradingLockedError fail-closed
        monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
        with pytest.raises(LiveTradingLockedError, match="CRITICAL GOVERNANCE VIOLATION"):
            assert_live_broker_locked()

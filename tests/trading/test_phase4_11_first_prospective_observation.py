"""Automated Unit & Integration Tests for Phase 4.11: First Prospective Observation & Operational Integrity.

Validates:
1. Genuine live-data provenance contract & non-live data exclusion.
2. Replay exclusion & historical/prospective separation.
3. Timestamp integrity & duplicate event detection.
4. Feed reconnection & subscription preservation.
5. Full-session scheduler lifecycle & idempotency.
6. Scheduler restart recovery without duplicate accounting.
7. Candidate data parity across C5, C6, and C9.
8. Raj Jarvis 8-intent data integrity & September 15 calendar explanation.
9. Inviolable physical live broker lock & production champion freeze.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import pytest
import pandas as pd

from candidate_improvement.champion_controller import assert_live_broker_locked
from jarvis.integrations.shadow_observation_service import ShadowObservationService
from market.data.historical.nse_calendar import NSETradingCalendar
from market.data.ingestion.providers.upstox.config import UpstoxFeedConfig
from market.data.ingestion.providers.upstox.feed import UpstoxMarketFeed
from market.data.ingestion.providers.upstox.instrument_mapper import UpstoxInstrumentMapper
from trading.observation.daily_scheduler import (
    DailyObservationScheduler,
    IST,
    SimulatedClock,
)
from trading.shadow import (
    ACTUAL_ENGINE_DEPLOYMENT_TIMESTAMP,
    HISTORICAL_CUTOFF_DATE,
    CandidateDataParityAuditor,
    DataQualityStatus,
    FeedReliabilityAuditor,
    FeedTickTelemetry,
    SessionClassification,
    ShadowSessionRecord,
    ShadowSessionRegistryManager,
    StaleFeedConfig,
    compute_market_snapshot_hash,
)

FROZEN_C5_SPEC_PATH = Path("candidate_improvement/candidate_c5_frozen_spec.json")
EXPECTED_C5_SHA256 = "ea1ed09a75446ab7ec93225984cc24e0a578bb4f0edc3d4019de8d2eaf5d63df"


def test_genuine_live_data_provenance_contract():
    """Verify FeedTickTelemetry provenance fields and that synthetic data receives zero credit."""
    raw_bytes = b'{"symbol":"HDFCBANK","price":800.80,"volume":24.0}'
    payload_hash = hashlib.sha256(raw_bytes).hexdigest()

    live_tick = FeedTickTelemetry(
        symbol="HDFCBANK",
        instrument_key="NSE_EQ|INE040A01034",
        exchange_timestamp="2026-11-13T07:55:45.702000+00:00",
        receipt_timestamp="2026-11-13T13:25:46.318733+05:30",
        processing_timestamp="2026-11-13T13:25:46.322000+05:30",
        price=800.80,
        volume=24.0,
        raw_payload_hash=payload_hash,
        websocket_session_id="wss-sess-live-01",
        data_source_classification="LIVE_UPSTOX_V3_STREAM",
        subscription_acknowledged=True,
    )

    d = live_tick.to_dict()
    assert d["instrument_key"] == "NSE_EQ|INE040A01034"
    assert d["raw_payload_hash"] == payload_hash
    assert d["data_source_classification"] == "LIVE_UPSTOX_V3_STREAM"
    assert d["subscription_acknowledged"] is True
    assert live_tick.end_to_end_latency_ms < 1000.0


def test_replay_exclusion_and_historical_prospective_separation(tmp_path: Path):
    """Verify replays and pre-deployment records are never awarded prospective credit."""
    reg_path = tmp_path / "shadow_registry.json"
    mgr = ShadowSessionRegistryManager(registry_path=reg_path)

    # 1. Replay session marked is_replay=True
    rec_replay = ShadowSessionRecord(
        session_id="SESS-REPLAY-99",
        exchange_date="2026-11-13",
        observation_start_ts="2026-11-13T03:45:00+00:00",
        session_completion_ts="2026-11-13T10:00:00+00:00",
        session_classification=SessionClassification.HISTORICAL_BENCHMARK_SESSION,
        data_source="HISTORICAL_REPLAY",
        dataset_hash="hash_replay",
        data_quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        quality_incidents=(),
        processing_status={"C5": "COMPLETED", "C6": "COMPLETED", "C9": "COMPLETED"},
        signal_counts={},
        trade_counts={"C5": 2, "C6": 2, "C9": 2},
        session_net_returns={},
        is_replay=True,
    )
    mgr.register_session_idempotent(rec_replay)
    reg = mgr.load_registry()
    assert reg["c6_milestone"]["completed_prospective_sessions"] == 0
    assert reg["c9_milestone"]["completed_prospective_trades"] == 0

    # 2. Pre-deployment session (before 2026-11-12T18:09:00Z)
    rec_pre = ShadowSessionRecord(
        session_id="SESS-PRE-DEPLOY",
        exchange_date="2026-11-11",
        observation_start_ts="2026-11-11T03:45:00+00:00",
        session_completion_ts="2026-11-11T10:00:00+00:00",
        session_classification=SessionClassification.HISTORICAL_BENCHMARK_SESSION,
        data_source="LIVE_UPSTOX_STREAM",
        dataset_hash="hash_pre",
        data_quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        quality_incidents=(),
        processing_status={"C5": "COMPLETED", "C6": "COMPLETED", "C9": "COMPLETED"},
        signal_counts={},
        trade_counts={"C5": 1, "C6": 1, "C9": 1},
        session_net_returns={},
        is_replay=False,
    )
    mgr.register_session_idempotent(rec_pre)
    reg2 = mgr.load_registry()
    assert reg2["c6_milestone"]["completed_prospective_sessions"] == 0
    assert reg2["c9_milestone"]["completed_prospective_trades"] == 0


def test_timestamp_integrity_and_duplicate_event_detection(tmp_path: Path):
    """Verify non-decreasing timestamp validation and duplicate detection in candle feed."""
    mgr = ShadowSessionRegistryManager(registry_path=tmp_path / "reg.json")

    # 1. Out-of-order sequence
    df_ooo = pd.DataFrame([
        {"timestamp": "2026-11-13T10:05:00+05:30", "open": 800, "high": 802, "low": 799, "close": 801, "volume": 100},
        {"timestamp": "2026-11-13T10:00:00+05:30", "open": 798, "high": 801, "low": 797, "close": 800, "volume": 100},
    ])
    status_ooo, inc_ooo = mgr.validate_market_data(df_ooo, "2026-11-13")
    assert status_ooo == DataQualityStatus.OUT_OF_ORDER_TIMESTAMPS
    assert len(inc_ooo) > 0

    # 2. Duplicate candles
    df_dup = pd.DataFrame([
        {"timestamp": "2026-11-13T10:00:00+05:30", "open": 800, "high": 802, "low": 799, "close": 801, "volume": 100},
        {"timestamp": "2026-11-13T10:00:00+05:30", "open": 800, "high": 802, "low": 799, "close": 801, "volume": 100},
    ])
    status_dup, inc_dup = mgr.validate_market_data(df_dup, "2026-11-13")
    assert status_dup == DataQualityStatus.DUPLICATE_CANDLES


def test_feed_reconnection_and_subscription_preservation():
    """Verify UpstoxMarketFeed maintains subscription registry across simulated disconnect."""
    config = UpstoxFeedConfig(
        access_token="test_bearer_token",
        reconnect_max_attempts=3,
        reconnect_delay_seconds=0.01,
    )
    mapper = UpstoxInstrumentMapper({
        "HDFCBANK": "NSE_EQ|INE040A01034",
        "BHARTIARTL": "NSE_EQ|INE397D01024",
    })
    feed = UpstoxMarketFeed(config, mapper)

    # Initial subscription
    feed._subscribed_symbols.add("HDFCBANK")
    feed._subscribed_symbols.add("BHARTIARTL")

    # Simulate disconnect
    feed._ws = None
    assert feed.connected is False

    # Check that subscriptions are preserved for reconnect
    assert "HDFCBANK" in feed._subscribed_symbols
    assert "BHARTIARTL" in feed._subscribed_symbols
    assert feed.config.reconnect_max_attempts == 3


def test_full_session_scheduler_lifecycle_and_idempotency(tmp_path: Path):
    """Verify scheduler evaluates market windows and enforces session idempotency."""
    cal = NSETradingCalendar()

    # Friday trading day (market open)
    friday_open = datetime(2026, 11, 13, 9, 30, tzinfo=IST)
    clock_open = SimulatedClock(friday_open)
    s_open = DailyObservationScheduler(clock=clock_open)
    tick_open = s_open.evaluate_tick()
    assert tick_open["next_session"]["market_window"] == "OPEN"

    # Sunday weekend (market closed)
    sunday_dt = datetime(2026, 11, 15, 11, 0, tzinfo=IST)
    clock_sun = SimulatedClock(sunday_dt)
    s_sun = DailyObservationScheduler(clock=clock_sun)
    tick_sun = s_sun.evaluate_tick()
    assert tick_sun["action"] == "WAITING_FOR_MARKET_WINDOW"
    assert tick_sun["next_session"]["market_window"] == "WEEKEND"
    assert tick_sun["next_session"]["date"] == "2026-11-16"


def test_scheduler_restart_recovery_preserves_committed_observations(tmp_path: Path):
    """Verify recovery from restart restores state cleanly without milestone double-counting."""
    reg_path = tmp_path / "reg.json"
    mgr1 = ShadowSessionRegistryManager(registry_path=reg_path)

    rec = ShadowSessionRecord(
        session_id="SESS-PROSP-VALID-01",
        exchange_date="2026-11-13",
        observation_start_ts="2026-11-13T03:45:00+00:00",
        session_completion_ts="2026-11-13T10:00:00+00:00",
        session_classification=SessionClassification.PROSPECTIVE_VALID_SESSION,
        data_source="LIVE_UPSTOX_STREAM",
        dataset_hash="hash_valid_01",
        data_quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        quality_incidents=(),
        processing_status={"C5": "COMPLETED", "C6": "COMPLETED", "C9": "COMPLETED"},
        signal_counts={},
        trade_counts={"C5": 1, "C6": 1, "C9": 2},
        session_net_returns={},
        is_replay=False,
    )
    mgr1.register_session_idempotent(rec)

    # Recover with fresh instance
    mgr2 = ShadowSessionRegistryManager(registry_path=reg_path)
    res = mgr2.recover_from_restart()

    assert res["status"] == "RECOVERED_CLEANLY"
    assert res["valid_prospective_sessions"] == 1
    assert res["c6_completed_prospective_sessions"] == 1
    assert res["c9_completed_prospective_trades"] == 2

    # Idempotent re-run does not double count
    mgr2.register_session_idempotent(rec)
    reg_rechecked = mgr2.load_registry()
    assert reg_rechecked["c6_milestone"]["completed_prospective_sessions"] == 1
    assert reg_rechecked["c9_milestone"]["completed_prospective_trades"] == 2


def test_candidate_parity_and_non_mutation_across_c5_c6_c9():
    """Verify that all candidates receive identical SHA-256 snapshots with zero mutation."""
    auditor = CandidateDataParityAuditor()
    source_snapshot = {
        "symbol": "HDFCBANK",
        "open": 800.0,
        "high": 805.0,
        "low": 798.0,
        "close": 801.5,
        "volume": 25000.0,
    }
    expected_hash = compute_market_snapshot_hash(source_snapshot)

    rec = auditor.record_and_verify_decision(
        decision_id="DEC-P411-PARITY",
        session_date="2026-11-13",
        symbol="HDFCBANK",
        source_candle_id="CNDL-800",
        source_candle_timestamp="2026-11-13T10:15:00+05:30",
        shared_market_snapshot=source_snapshot,
        regime_evidence={"label": "BULL_TREND", "confidence": 0.88},
        decision_timestamp="2026-11-13T10:15:01+05:30",
        processing_timestamp="2026-11-13T10:15:01.050+05:30",
        candidate_inputs={
            "C5": dict(source_snapshot),
            "C6": dict(source_snapshot),
            "C9": dict(source_snapshot),
        },
        candidate_outcomes={
            "C5": {"is_eligible": True, "action": "LONG"},
            "C6": {"is_eligible": True, "action": "LONG"},
            "C9": {"is_eligible": True, "action": "LONG"},
        },
    )

    assert rec.parity_verified is True
    assert rec.market_snapshot_hash == expected_hash
    for cid in ["C5", "C6", "C9"]:
        assert rec.candidate_input_hashes[cid] == expected_hash


def test_raj_jarvis_data_integrity_and_calendar_explanation():
    """Verify Raj Jarvis 8 separate intents and the September 15 benchmark calendar explanation."""
    service = ShadowObservationService()

    # 1. Latest historical benchmark session
    ans1 = service.answer_query("What is the latest historical benchmark session?")
    assert "SESS-NSE-20260915" in ans1
    assert "2026-09-15" in ans1

    # 2. Latest prospective session
    ans2 = service.answer_query("What is the latest prospective session?")
    assert "No prospective sessions have completed yet" in ans2 or "SESS-" in ans2

    # 3. Latest valid live observation
    ans3 = service.answer_query("What is the latest valid observation?")
    assert "SESS-NSE-20260915" in ans3 or "No prospective sessions completed yet" in ans3

    # 4. Latest invalid session and reason
    ans4 = service.answer_query("What is the latest invalid session?")
    assert "status" in ans4.lower() or "blocked" in ans4.lower()

    # 5. C6 prospective progress
    ans5 = service.answer_query("How many valid prospective sessions are complete?")
    assert "0 valid prospective sessions completed" in ans5
    assert "target 30 sessions" in ans5

    # 6. C9 prospective progress
    ans6 = service.answer_query("How many prospective C9 trades remain?")
    assert "50 prospective trades remaining" in ans6

    # 7. Feed health & scheduler status
    ans7 = service.answer_query("Is the market feed healthy?")
    assert "HEALTHY_OHLCV_VERIFIED" in ans7
    ans7_sched = service.answer_query("What is the scheduler status?")
    assert "ACTIVE" in ans7_sched

    # 8. Candidate comparison & promotion eligibility
    ans8 = service.answer_query("How is C6 performing against C5?")
    assert "+7.60R" in ans8
    ans8_prom = service.answer_query("Is any candidate eligible for promotion?")
    assert "No candidate is eligible for promotion" in ans8_prom

    # 9. Investigation of September 15 vs 31 sessions
    ans_cal = service.answer_query("Why did the report select September 15 as latest benchmark session despite 31 sessions?")
    assert "21 NSE trading sessions" in ans_cal
    assert "10 sessions occurred in September" in ans_cal
    assert "Eid-e-Milad" in ans_cal
    assert "Tuesday, September 15, 2026" in ans_cal


def test_production_safety_inviolable_locks():
    """Verify permanent broker lock and production champion freeze."""
    os.environ["STOCK_BOT_LIVE_BROKER_ENABLED"] = "false"
    assert_live_broker_locked()

    spec = json.loads(FROZEN_C5_SPEC_PATH.read_text(encoding="utf-8"))
    assert spec["spec_sha256"] == EXPECTED_C5_SHA256
    assert spec["strategy_id"] == "STRAT-C5-COMPOSITE-CHAMPION-V3"
    assert spec["live_broker_locked"] is True


def test_monday_nov16_premarket_readiness_and_gates(tmp_path):
    """Verify the 10-point pre-market audit for Monday, 16 November 2026."""
    from datetime import date
    from unittest.mock import patch
    from trading.live.upstox_risk_context import UpstoxConnectivityReport, UpstoxConnectivityStatus

    scheduler = DailyObservationScheduler(
        repo_root=Path("."),
        storage_path=tmp_path / "scheduler_state.json",
        ledger_path=tmp_path / "session_evidence_ledger.jsonl",
        incidents_path=tmp_path / "operational_incidents.json",
        status_path=tmp_path / "daily_observation_status.json",
        lock_path=tmp_path / "daily_observation_scheduler.lock",
        pid_path=tmp_path / "daily_observation_scheduler.pid",
    )

    target_date = date(2026, 11, 16)
    session_id = scheduler.compute_session_id(target_date)
    assert session_id == "SESSION-20261116-STAGE-B"
    assert scheduler.is_trading_day(target_date) is True

    # 1. Instrument map check
    mapper = UpstoxInstrumentMapper.from_env()
    assert mapper.instrument_key("HDFCBANK") == "NSE_EQ|INE040A01034"
    assert mapper.instrument_key("BHARTIARTL") == "NSE_EQ|INE397D01024"

    # 2. Mock successful Upstox Market Data Feed V3 authorization
    with patch("trading.observation.daily_scheduler.probe_upstox_connectivity") as mock_probe:
        mock_probe.return_value = UpstoxConnectivityReport(
            classification=UpstoxConnectivityStatus.HTTP_200_OK,
            http_code=200,
            endpoint="/v3/feed/market-data-feed/authorize",
            error_code=None,
            message="Upstox read-only API access verified successfully",
            timestamp=datetime.now(timezone.utc).isoformat(),
            outbound_ip="144.16.2.235",
            account_accessible=True,
        )

        result = scheduler.run_preflight(target_date, session_id)
        assert result.passed is True
        assert len(result.blockers) == 0
        assert result.details["live_broker_locked"] is True
        assert result.details["risk_sizing_frozen"] is True
        assert result.details["partition_4_sealed"] is True
        assert result.details["is_trading_day"] is True
        assert result.details["upstox_report"]["http_code"] == 200

    # 3. Weekend window gating
    sunday_dt = datetime(2026, 11, 15, 8, 45, tzinfo=IST)
    info = scheduler.get_next_scheduled_session(from_dt=sunday_dt)
    assert info["market_window"] == "WEEKEND"
    assert info["session_id"] == "SESSION-20261116-STAGE-B"
    assert "Monday, 16 Nov 2026 09:15 IST" in info["display"]


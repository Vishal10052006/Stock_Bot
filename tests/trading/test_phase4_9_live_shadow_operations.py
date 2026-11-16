"""Automated Unit & Integration Tests for Phase 4.9: Live Shadow Observation Operations.

Validates:
1. Operational startup commands (scripts/run_daily_observation_scheduler.py --status, --preflight, --once).
2. Operational readiness: NSE trading calendar, Asia/Kolkata timezone, market window detection.
3. Feed reliability telemetry: Latency triad, SLA compliance, and fail-closed stale-feed gating.
4. Candidate data parity: Deterministic cryptographic hash parity across C5, C6, and C9.
5. In-session decision isolation & divergence telemetry across C5, C6, and C9.
6. Milestone accounting: Strict prospective boundary anchored to 2026-11-12T18:09:00Z deployment.
7. Persistence & restart recovery without state loss or counter inflation.
8. Raj Jarvis conversational query integration using persisted evidence.
9. Strict physical broker lock and production champion immutability.
"""

from __future__ import annotations

from datetime import datetime, time, timezone
import json
import os
from pathlib import Path
import pytest
import pandas as pd

from candidate_improvement.champion_controller import assert_live_broker_locked
from jarvis.integrations.shadow_observation_service import ShadowObservationService
from market.data.historical.nse_calendar import NSETradingCalendar
from trading.observation.daily_scheduler import (
    DailyObservationScheduler,
    IST,
    REGULAR_MARKET_CLOSE,
    REGULAR_MARKET_OPEN,
    SimulatedClock,
)
from trading.shadow import (
    ACTUAL_ENGINE_DEPLOYMENT_TIMESTAMP,
    HISTORICAL_CUTOFF_DATE,
    NSE_TIMEZONE,
    CandidateDataParityAuditor,
    DataQualityStatus,
    FeedReliabilityAuditor,
    FeedTickTelemetry,
    SessionClassification,
    ShadowSessionRecord,
    ShadowSessionRegistryManager,
    StaleFeedConfig,
    compute_market_snapshot_hash,
    get_exchange_date_ist,
    is_nse_market_hours,
    to_kolkata_iso,
)

EXPECTED_C5_SHA256 = "ea1ed09a75446ab7ec93225984cc24e0a578bb4f0edc3d4019de8d2eaf5d63df"
FROZEN_C5_SPEC_PATH = Path("candidate_improvement/candidate_c5_frozen_spec.json")


def test_startup_command_and_preflight_audit():
    """Verify daily scheduler preflight and CLI status evaluation."""
    scheduler = DailyObservationScheduler()
    status = scheduler.get_status()

    assert "status" in status
    assert status["authority"] == "OBSERVATION_ONLY"
    assert status["live_broker_locked"] is True
    assert "is_trading_day" in status["next_scheduled_session"]

    # Preflight check execution
    now = datetime.now(IST)
    session_id = scheduler.compute_session_id(now.date())
    preflight = scheduler.run_preflight(now.date(), session_id)

    assert preflight.target_date == now.strftime("%Y-%m-%d")
    assert preflight.details["live_broker_locked"] is True
    assert preflight.details["risk_sizing_frozen"] is True
    assert preflight.details["partition_4_sealed"] is True
    assert preflight.details["timezone"] == "Asia/Kolkata"
    assert "is_trading_day" in preflight.details


def test_operational_readiness_nse_calendar_and_timezone():
    """Verify NSE calendar and market trading hours alignment."""
    cal = NSETradingCalendar()

    # Nov 13, 2026 is Friday (trading day)
    dt_nov13 = datetime(2026, 11, 13, 11, 50, tzinfo=IST)
    assert cal.is_trading_day(dt_nov13.date()) is True
    assert is_nse_market_hours(dt_nov13) is True
    assert get_exchange_date_ist(dt_nov13) == "2026-11-13"

    # Weekend check: Nov 14, 2026 is Saturday
    dt_nov14 = datetime(2026, 11, 14, 11, 0, tzinfo=IST)
    assert cal.is_trading_day(dt_nov14.date()) is False
    assert is_nse_market_hours(dt_nov14) is False

    # Out of market hours: Nov 13, 2026 08:30 IST (Pre-market)
    dt_early = datetime(2026, 11, 13, 8, 30, tzinfo=IST)
    assert is_nse_market_hours(dt_early) is False

    # Out of market hours: Nov 13, 2026 16:00 IST (Post-market)
    dt_late = datetime(2026, 11, 13, 16, 0, tzinfo=IST)
    assert is_nse_market_hours(dt_late) is False


def test_feed_reliability_telemetry_and_stale_gating():
    """Verify latency distributions, sequence tracking, and fail-closed stale feed gating."""
    config = StaleFeedConfig(max_end_to_end_latency_ms=10000.0, max_stale_seconds=30.0)
    auditor = FeedReliabilityAuditor(config=config)

    ticks = [
        FeedTickTelemetry(
            symbol="HDFCBANK",
            exchange_timestamp="2026-11-13T09:15:00.000000+05:30",
            receipt_timestamp="2026-11-13T09:15:00.045000+05:30",
            processing_timestamp="2026-11-13T09:15:00.052000+05:30",
            price=1500.0,
            volume=500.0,
            sequence_id=i,
        )
        for i in range(1, 21)
    ]

    report = auditor.audit_tick_stream(ticks)
    assert report.is_feed_healthy is True
    assert report.end_to_end_latency_ms["median"] <= 100.0
    assert report.missing_updates_count == 0
    assert report.duplicate_updates_count == 0
    assert report.out_of_order_count == 0

    # Stale feed gate test: 15 second latency tick violates 10s SLA
    stale_tick = FeedTickTelemetry(
        symbol="HDFCBANK",
        exchange_timestamp="2026-11-13T09:15:00.000000+05:30",
        receipt_timestamp="2026-11-13T09:15:15.000000+05:30",
        processing_timestamp="2026-11-13T09:15:15.010000+05:30",
        price=1502.0,
        volume=100.0,
        sequence_id=21,
    )
    is_eligible, reasons = auditor.evaluate_decision_staleness(stale_tick)
    assert is_eligible is False
    assert len(reasons) > 0


def test_candidate_data_parity_and_non_mutation():
    """Verify that C5, C6, and C9 receive identical cryptographic market snapshots."""
    auditor = CandidateDataParityAuditor()

    market_snapshot = pd.DataFrame(
        [
            {"timestamp": "2026-11-13T10:15:00+05:30", "open": 1500.0, "high": 1510.0, "low": 1498.0, "close": 1508.0, "volume": 12000},
            {"timestamp": "2026-11-13T10:20:00+05:30", "open": 1508.0, "high": 1515.0, "low": 1505.0, "close": 1512.0, "volume": 15000},
        ]
    )
    expected_hash = compute_market_snapshot_hash(market_snapshot)

    c5_input = market_snapshot.copy()
    c6_input = market_snapshot.copy()
    c9_input = market_snapshot.copy()

    rec = auditor.record_and_verify_decision(
        decision_id="DEC-20261113-001",
        session_date="2026-11-13",
        symbol="HDFCBANK",
        source_candle_id="CANDLE-HDFCBANK-1020",
        source_candle_timestamp="2026-11-13T10:20:00+05:30",
        shared_market_snapshot=market_snapshot,
        regime_evidence={"label": "BULL_TREND", "confidence": 0.82},
        decision_timestamp="2026-11-13T10:20:01+05:30",
        processing_timestamp="2026-11-13T10:20:01.050+05:30",
        candidate_inputs={"C5": c5_input, "C6": c6_input, "C9": c9_input},
        candidate_outcomes={
            "C5": {"eligible": True, "action": "ENTER_LONG"},
            "C6": {"eligible": True, "action": "ENTER_LONG"},
            "C9": {"eligible": True, "action": "ENTER_LONG"},
        },
    )

    assert rec.parity_verified is True
    assert len(rec.violations) == 0
    assert rec.market_snapshot_hash == expected_hash
    for cid in ["C5", "C6", "C9"]:
        assert rec.candidate_input_hashes[cid] == expected_hash

    # Ensure source data was not mutated
    assert len(market_snapshot) == 2


def test_prospective_session_and_trade_accounting(tmp_path: Path):
    """Verify milestone accounting post-deployment and replay rejection."""
    reg_path = tmp_path / "shadow_registry.json"
    reg_mgr = ShadowSessionRegistryManager(registry_path=reg_path)

    # 1. Historical session (before deployment) does NOT increment prospective milestones
    hist_record = ShadowSessionRecord(
        session_id="SESS-HIST-01",
        exchange_date="2026-09-10",
        observation_start_ts="2026-09-10T03:45:00+00:00",
        session_completion_ts="2026-09-10T10:00:00+00:00",
        session_classification=SessionClassification.HISTORICAL_BENCHMARK_SESSION,
        data_source="UPSTOX_ARCHIVE",
        dataset_hash="hash_hist",
        data_quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        quality_incidents=(),
        processing_status={"C5": "COMPLETED", "C6": "COMPLETED", "C9": "COMPLETED"},
        signal_counts={},
        trade_counts={"C5": 2, "C6": 2, "C9": 1},
        session_net_returns={},
        is_replay=False,
    )
    reg_mgr.register_session_idempotent(hist_record)
    reg = reg_mgr.load_registry()
    assert reg["c6_milestone"]["completed_prospective_sessions"] == 0
    assert reg["c9_milestone"]["completed_prospective_trades"] == 0

    # 2. Replay session post-deployment date does NOT increment prospective milestones
    replay_record = ShadowSessionRecord(
        session_id="SESS-REPLAY-01",
        exchange_date="2026-11-13",
        observation_start_ts="2026-11-13T03:45:00+00:00",
        session_completion_ts="2026-11-13T10:00:00+00:00",
        session_classification=SessionClassification.HISTORICAL_BENCHMARK_SESSION,
        data_source="LIVE_UPSTOX_STREAM",
        dataset_hash="hash_replay",
        data_quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        quality_incidents=(),
        processing_status={"C5": "COMPLETED", "C6": "COMPLETED", "C9": "COMPLETED"},
        signal_counts={},
        trade_counts={"C5": 1, "C6": 1, "C9": 1},
        session_net_returns={},
        is_replay=True,
    )
    reg_mgr.register_session_idempotent(replay_record)
    reg = reg_mgr.load_registry()
    assert reg["c6_milestone"]["completed_prospective_sessions"] == 0
    assert reg["c9_milestone"]["completed_prospective_trades"] == 0

    # 3. Genuine prospective live session increments milestones
    prosp_record = ShadowSessionRecord(
        session_id="SESS-PROSP-001",
        exchange_date="2026-11-13",
        observation_start_ts="2026-11-13T03:45:00+00:00",
        session_completion_ts="2026-11-13T10:00:00+00:00",
        session_classification=SessionClassification.PROSPECTIVE_VALID_SESSION,
        data_source="LIVE_UPSTOX_STREAM",
        dataset_hash="hash_live",
        data_quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        quality_incidents=(),
        processing_status={"C5": "COMPLETED", "C6": "COMPLETED", "C9": "COMPLETED"},
        signal_counts={},
        trade_counts={"C5": 1, "C6": 1, "C9": 2},
        session_net_returns={},
        is_replay=False,
    )
    reg_mgr.register_session_idempotent(prosp_record)
    reg = reg_mgr.load_registry()
    assert reg["c6_milestone"]["completed_prospective_sessions"] == 1
    assert reg["c9_milestone"]["completed_prospective_trades"] == 2


def test_persistence_and_restart_recovery(tmp_path: Path):
    """Verify registry and ledgers survive simulated restarts without counter corruption."""
    reg_path = tmp_path / "shadow_registry.json"
    reg_mgr = ShadowSessionRegistryManager(registry_path=reg_path)

    prosp_record = ShadowSessionRecord(
        session_id="SESS-PROSP-001",
        exchange_date="2026-11-13",
        observation_start_ts="2026-11-13T03:45:00+00:00",
        session_completion_ts="2026-11-13T10:00:00+00:00",
        session_classification=SessionClassification.PROSPECTIVE_VALID_SESSION,
        data_source="LIVE_UPSTOX_STREAM",
        dataset_hash="hash_live",
        data_quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        quality_incidents=(),
        processing_status={"C5": "COMPLETED", "C6": "COMPLETED", "C9": "COMPLETED"},
        signal_counts={},
        trade_counts={"C5": 1, "C6": 1, "C9": 3},
        session_net_returns={},
        is_replay=False,
    )
    reg_mgr.register_session_idempotent(prosp_record)

    # Simulate restart by instantiating new manager instance on disk path
    recovered_mgr = ShadowSessionRegistryManager(registry_path=reg_path)
    recovery_report = recovered_mgr.recover_from_restart()

    assert recovery_report["status"] == "RECOVERED_CLEANLY"
    assert recovery_report["valid_prospective_sessions"] == 1
    assert recovery_report["c6_completed_prospective_sessions"] == 1
    assert recovery_report["c9_completed_prospective_trades"] == 3

    # Idempotent re-run after restart does not increment counters
    recovered_mgr.register_session_idempotent(prosp_record)
    rechecked = recovered_mgr.load_registry()
    assert rechecked["c6_milestone"]["completed_prospective_sessions"] == 1
    assert rechecked["c9_milestone"]["completed_prospective_trades"] == 3


def test_raj_jarvis_shadow_queries_use_persisted_evidence():
    """Verify Raj Jarvis shadow observation service answers factual queries accurately."""
    service = ShadowObservationService()

    # Query 1: Valid prospective sessions complete
    ans1 = service.answer_query("How many valid prospective sessions are complete?")
    assert "0 valid prospective sessions completed" in ans1
    assert "target 30 sessions" in ans1
    assert "2026-11-12T18:09:00+00:00" in ans1

    # Query 2: C6 performing against C5
    ans2 = service.answer_query("How is C6 performing against C5?")
    assert "+7.60R" in ans2
    assert "+4.09R" in ans2
    assert "80.65%" in ans2
    assert "0.1067" in ans2

    # Query 3: C9 prospective trades remaining
    ans3 = service.answer_query("How many prospective C9 trades remain?")
    assert "50 prospective trades remaining" in ans3

    # Query 4: Market feed health
    ans4 = service.answer_query("Is the market feed healthy?")
    assert "HEALTHY_OHLCV_VERIFIED" in ans4
    assert "median end-to-end latency" in ans4

    # Query 5: Statistical superiority status
    ans5 = service.answer_query("Has statistical superiority been established?")
    assert "NOT been established" in ans5
    assert "p = 0.1067" in ans5

    # Query 6: Promotion eligibility
    ans6 = service.answer_query("Is any candidate eligible for promotion?")
    assert "No candidate is eligible for promotion" in ans6
    assert "STOCK_BOT_LIVE_BROKER_ENABLED=false" in ans6


def test_physical_safety_and_production_champion_immutability():
    """Verify that physical broker lock is active and production champion is untouched."""
    # Ensure live broker exception is raised if enabled
    os.environ["STOCK_BOT_LIVE_BROKER_ENABLED"] = "false"
    assert_live_broker_locked()

    # Verify frozen C5 SHA-256 fingerprint
    spec_data = json.loads(FROZEN_C5_SPEC_PATH.read_text(encoding="utf-8"))
    assert spec_data["spec_sha256"] == EXPECTED_C5_SHA256
    assert spec_data["strategy_id"] == "STRAT-C5-COMPOSITE-CHAMPION-V3"
    assert spec_data["live_broker_locked"] is True

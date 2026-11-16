"""Automated Unit & Integration Tests for Phase 4.8.

Validates:
1. Prospective session accounting & milestone counters.
2. Deployment timestamp enforcement.
3. Replay exclusion.
4. Duplicate session prevention & idempotency.
5. Restart recovery without state loss or counter inflation.
6. Feed reliability & latency SLA auditing.
7. Stale-feed gating blocking invalid observations.
8. Candidate data parity & source snapshot non-mutation.
9. C6 paired session statistics & tied session preservation.
10. C9 prospective trade accounting & silent soak.
11. Raj Jarvis queries with persisted evidence.
12. Raj Jarvis orchestrator & tool handler integration.
13. Production champion immutability & broker safety locks.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import pytest
import numpy as np
import pandas as pd

from jarvis.integrations.shadow_observation_service import ShadowObservationService
from jarvis.integrations.trading_assistant import TradingAssistantService
from trading.shadow import (
    ACTUAL_ENGINE_DEPLOYMENT_TIMESTAMP,
    HISTORICAL_CUTOFF_DATE,
    HISTORICAL_CUTOFF_TIMESTAMP,
    NSE_TIMEZONE,
    CandleFormationTelemetry,
    CandidateDataParityAuditor,
    CandidateDataParityRecord,
    DataQualityStatus,
    FeedQualityReport,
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

FROZEN_C5_SPEC_PATH = Path("candidate_improvement/candidate_c5_frozen_spec.json")
EXPECTED_C5_SHA256 = "ea1ed09a75446ab7ec93225984cc24e0a578bb4f0edc3d4019de8d2eaf5d63df"


def test_prospective_session_accounting_and_milestones(tmp_path: Path):
    """Verify that prospective valid sessions increment counters accurately."""
    reg_path = tmp_path / "registry.json"
    reg_mgr = ShadowSessionRegistryManager(registry_path=reg_path)

    # Register prospective valid session
    rec_prosp = ShadowSessionRecord(
        session_id="SESS-PROSP-001",
        exchange_date="2026-11-13",
        observation_start_ts="2026-11-13T03:45:00+00:00",
        session_completion_ts="2026-11-13T10:00:00+00:00",
        session_classification=SessionClassification.PROSPECTIVE_VALID_SESSION,
        data_source="LIVE_UPSTOX_STREAM",
        dataset_hash="hash_001",
        data_quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        quality_incidents=(),
        processing_status={"C5": "COMPLETED", "C6": "COMPLETED", "C9": "COMPLETED"},
        signal_counts={},
        trade_counts={"C5": 1, "C6": 1, "C9": 2},
        session_net_returns={},
        is_replay=False,
    )
    reg = reg_mgr.register_session_idempotent(rec_prosp)

    assert reg["c6_milestone"]["completed_prospective_sessions"] == 1
    assert reg["c9_milestone"]["completed_prospective_trades"] == 2
    assert reg["first_completed_prospective_session"] == "SESS-PROSP-001"


def test_deployment_timestamp_enforcement(tmp_path: Path):
    """Verify that observations before the deployment timestamp cannot be prospective."""
    reg_path = tmp_path / "registry.json"
    reg_mgr = ShadowSessionRegistryManager(registry_path=reg_path)

    # Observation timestamp before deployment (2026-11-12T18:09:00Z)
    classification = reg_mgr.classify_session(
        exchange_date="2026-10-28",
        quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        is_replay=False,
        observation_start_ts="2026-10-28T03:45:00+00:00",
    )
    assert classification == SessionClassification.HISTORICAL_BENCHMARK_SESSION


def test_replay_exclusion(tmp_path: Path):
    """Verify that historical replay is permanently excluded from prospective counts."""
    reg_path = tmp_path / "registry.json"
    reg_mgr = ShadowSessionRegistryManager(registry_path=reg_path)

    rec_replay = ShadowSessionRecord(
        session_id="SESS-REPLAY-999",
        exchange_date="2026-11-20",
        observation_start_ts="2026-11-20T03:45:00+00:00",
        session_completion_ts="2026-11-20T10:00:00+00:00",
        session_classification=SessionClassification.HISTORICAL_BENCHMARK_SESSION,
        data_source="HISTORICAL_REPLAY",
        dataset_hash="hash_replay",
        data_quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        quality_incidents=(),
        processing_status={},
        signal_counts={},
        trade_counts={"C5": 3, "C6": 3, "C9": 3},
        session_net_returns={},
        is_replay=True,
    )
    reg = reg_mgr.register_session_idempotent(rec_replay)
    assert reg["c6_milestone"]["completed_prospective_sessions"] == 0
    assert reg["c9_milestone"]["completed_prospective_trades"] == 0


def test_duplicate_session_prevention_and_idempotency(tmp_path: Path):
    """Verify that re-registering sessions replaces records in place without inflating counters."""
    reg_path = tmp_path / "registry.json"
    reg_mgr = ShadowSessionRegistryManager(registry_path=reg_path)

    rec = ShadowSessionRecord(
        session_id="SESS-PROSP-DUP",
        exchange_date="2026-11-13",
        observation_start_ts="2026-11-13T03:45:00+00:00",
        session_completion_ts="2026-11-13T10:00:00+00:00",
        session_classification=SessionClassification.PROSPECTIVE_VALID_SESSION,
        data_source="LIVE_UPSTOX_STREAM",
        dataset_hash="hash_dup",
        data_quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        quality_incidents=(),
        processing_status={},
        signal_counts={},
        trade_counts={"C5": 1, "C6": 1, "C9": 1},
        session_net_returns={},
    )

    reg_mgr.register_session_idempotent(rec)
    reg_mgr.register_session_idempotent(rec)
    reg = reg_mgr.register_session_idempotent(rec)

    assert len(reg["daily_sessions"]) == 1
    assert reg["c6_milestone"]["completed_prospective_sessions"] == 1
    assert reg["c9_milestone"]["completed_prospective_trades"] == 1


def test_restart_recovery(tmp_path: Path):
    """Verify that recover_from_restart recovers state cleanly from disk."""
    reg_path = tmp_path / "registry.json"
    reg_mgr = ShadowSessionRegistryManager(registry_path=reg_path)

    rec = ShadowSessionRecord(
        session_id="SESS-RESTART-01",
        exchange_date="2026-11-13",
        observation_start_ts="2026-11-13T03:45:00+00:00",
        session_completion_ts="2026-11-13T10:00:00+00:00",
        session_classification=SessionClassification.PROSPECTIVE_VALID_SESSION,
        data_source="LIVE_UPSTOX_STREAM",
        dataset_hash="hash_restart",
        data_quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        quality_incidents=(),
        processing_status={},
        signal_counts={},
        trade_counts={"C5": 1, "C6": 1, "C9": 2},
        session_net_returns={},
    )
    reg_mgr.register_session_idempotent(rec)

    # Simulate restart with a new manager instance on the same file
    reg_mgr_restarted = ShadowSessionRegistryManager(registry_path=reg_path)
    recovery_result = reg_mgr_restarted.recover_from_restart()

    assert recovery_result["status"] == "RECOVERED_CLEANLY"
    assert recovery_result["valid_prospective_sessions"] == 1
    assert recovery_result["c6_completed_prospective_sessions"] == 1
    assert recovery_result["c9_completed_prospective_trades"] == 2


def test_feed_reliability_and_latency_sla():
    """Verify latency percentiles and candle delay checks."""
    auditor = FeedReliabilityAuditor()
    ticks = [
        FeedTickTelemetry(
            symbol="HDFCBANK",
            exchange_timestamp="2026-11-13T09:15:00.000000+05:30",
            receipt_timestamp="2026-11-13T09:15:00.050000+05:30",
            processing_timestamp="2026-11-13T09:15:00.055000+05:30",
            price=1650.0,
            volume=1000.0,
        )
        for _ in range(50)
    ]
    report = auditor.audit_tick_stream(ticks)
    assert report.is_feed_healthy is True
    assert report.end_to_end_latency_ms["median"] == 55.0
    assert report.end_to_end_latency_ms["p99"] == 55.0


def test_stale_feed_gating_blocks_observation():
    """Verify that stale ticks fail eligibility checks."""
    config = StaleFeedConfig(max_end_to_end_latency_ms=10000.0, max_stale_seconds=30.0)
    auditor = FeedReliabilityAuditor(config=config)

    tick_stale = FeedTickTelemetry(
        symbol="HDFCBANK",
        exchange_timestamp="2026-11-13T09:15:00+05:30",
        receipt_timestamp="2026-11-13T09:15:45+05:30",  # 45s latency
        processing_timestamp="2026-11-13T09:15:45.01+05:30",
        price=1650.0,
        volume=1000.0,
    )
    is_eligible, reasons = auditor.evaluate_decision_staleness(tick_stale)
    assert is_eligible is False
    assert len(reasons) > 0


def test_candidate_parity_and_non_mutation():
    """Verify that all candidates receive identical inputs without mutation."""
    auditor = CandidateDataParityAuditor()
    snapshot = {"open": 1650.0, "high": 1655.0, "low": 1648.0, "close": 1652.0, "volume": 5000.0}

    inputs = {"C5": dict(snapshot), "C6": dict(snapshot), "C9": dict(snapshot)}
    rec = auditor.record_and_verify_decision(
        decision_id="DEC-TEST",
        session_date="2026-11-13",
        symbol="HDFCBANK",
        source_candle_id="CNDL-TEST",
        source_candle_timestamp="2026-11-13T09:15:00+05:30",
        shared_market_snapshot=snapshot,
        regime_evidence={"detected_regime": "BULLISH"},
        decision_timestamp="2026-11-13T09:15:01+05:30",
        processing_timestamp="2026-11-13T09:15:01.050+05:30",
        candidate_inputs=inputs,
        candidate_outcomes={"C5": {"is_eligible": True}, "C6": {"is_eligible": True}, "C9": {"is_eligible": False}},
    )
    assert rec.parity_verified is True
    assert len(rec.violations) == 0


def test_c6_paired_statistics_and_tied_sessions():
    """Verify paired comparison on the 31-session historical benchmark."""
    service = ShadowObservationService()
    comp = service.get_c6_vs_c5_comparison()
    hb = comp["historical_benchmark"]

    assert hb["total_sessions"] == 31
    assert hb["tied_sessions"] == 25
    assert hb["tied_session_pct"] == 80.65
    assert hb["c6_outperformed_sessions"] == 4
    assert hb["c6_underperformed_sessions"] == 2
    assert hb["net_delta_r"] == pytest.approx(3.5109, abs=0.01)
    assert hb["paired_t_p_value_onesided"] > 0.05
    assert comp["statistical_superiority_established"] is False


def test_c9_trade_accounting_and_silent_soak():
    """Verify C9 milestone tracking towards 50 prospective trades."""
    service = ShadowObservationService()
    p = service.get_prospective_trade_progress()

    assert p["candidate"] == "C9"
    assert p["historical_benchmark_trades"] == 13
    assert p["completed_prospective_trades"] == 0
    assert p["target_prospective_trades"] == 50
    assert p["remaining_prospective_trades"] == 50
    assert p["status"] == "SILENT_OBSERVATION"


def test_raj_jarvis_queries_with_persisted_evidence():
    """Verify that Raj Jarvis natural language query answers match persisted evidence."""
    service = ShadowObservationService()

    # Query 1
    ans1 = service.answer_query("How many valid prospective sessions are complete?")
    assert "0 valid prospective sessions" in ans1
    assert "30 sessions" in ans1

    # Query 2
    ans2 = service.answer_query("How is C6 performing against C5?")
    assert "+7.60R" in ans2 or "+7.6" in ans2
    assert "25 of 31 sessions" in ans2 or "80.65%" in ans2

    # Query 3
    ans3 = service.answer_query("How many prospective C9 trades remain?")
    assert "50 prospective trades remaining" in ans3

    # Query 4
    ans4 = service.answer_query("Is the market feed healthy?")
    assert "healthy and verified" in ans4 or "HEALTHY_OHLCV_VERIFIED" in ans4

    # Query 5
    ans5 = service.answer_query("Has statistical superiority been established?")
    assert "Statistical superiority has NOT been established" in ans5

    # Query 6
    ans6 = service.answer_query("Is any candidate eligible for promotion?")
    assert "No candidate is eligible for promotion" in ans6


def test_raj_jarvis_trading_assistant_tool_integration():
    """Verify that TradingAssistantService and tools dispatch shadow observation queries."""
    trading_assistant = TradingAssistantService()

    reg_status = trading_assistant.get_shadow_registry_status()
    assert reg_status["completed_prospective_sessions"] == 0
    assert reg_status["target_prospective_sessions"] == 30

    sup_status = trading_assistant.get_statistical_superiority_status()
    assert sup_status["statistical_superiority_established"] is False

    promo_status = trading_assistant.get_promotion_eligibility()
    assert promo_status["is_any_candidate_eligible"] is False

    ans_dict = trading_assistant.answer_shadow_query("How many prospective C9 trades remain?")
    assert "50 prospective trades remaining" in ans_dict["answer"]


def test_production_champion_and_broker_safety_locks():
    """Verify live broker lock is active and benchmark C5 fingerprint matches expected SHA-256."""
    import os
    live_broker_enabled = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "true"
    assert live_broker_enabled is False, "STOCK_BOT_LIVE_BROKER_ENABLED must be false"

    assert FROZEN_C5_SPEC_PATH.exists()
    spec = json.loads(FROZEN_C5_SPEC_PATH.read_text(encoding="utf-8"))
    assert spec.get("live_broker_locked") is True
    assert spec.get("spec_sha256") == EXPECTED_C5_SHA256

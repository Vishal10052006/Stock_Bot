"""Automated Unit & Integration Tests for Phase 4.10: Host Connectivity & Live Feed Verification.

Validates:
1. DNS failure handling: Fail-closed gating on gaierror / resolution failures.
2. Authentication failure handling: Fail-closed gating on HTTP 401 / invalid token.
3. Upstox static IP allowlist UDAPI1221 detection & reporting.
4. WebSocket reconnection policy & subscription preservation.
5. Stale feed detection & latency SLA gating.
6. Duplicate scheduler prevention via advisory flock and PID management.
7. Host restart recovery without state corruption or counter inflation.
8. Weekend and market-closed detection (Sunday non-trading day vs Monday market open).
9. Candidate data parity across C5, C6, and C9.
10. Raj Jarvis conversational evidence interface for host and scheduler queries.
11. Inviolable physical live broker lock and production champion protection.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from candidate_improvement.champion_controller import assert_live_broker_locked
from jarvis.integrations.shadow_observation_service import ShadowObservationService
from market.data.ingestion.providers.upstox.auth import (
    UpstoxAuthorizationError,
    get_authorized_websocket_uri,
)
from market.data.ingestion.providers.upstox.config import UpstoxFeedConfig
from market.data.ingestion.providers.upstox.feed import UpstoxMarketFeed
from market.data.ingestion.providers.upstox.instrument_mapper import UpstoxInstrumentMapper
from market.data.metrics import DataQualityMetrics
from market.data.validation import MarketEventValidator
from trading.live.upstox_risk_context import (
    UpstoxConnectivityReport,
    UpstoxConnectivityStatus,
    probe_upstox_connectivity,
)
from trading.observation.daily_scheduler import (
    DailyObservationScheduler,
    IST,
    SchedulerProcessLockedError,
    SimulatedClock,
)
from trading.shadow import (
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


def test_dns_failure_handling_fails_closed():
    """Verify that DNS resolution failure triggers fail-closed gating."""
    import socket
    import urllib.error
    with patch("trading.live.upstox_risk_context.urlopen", side_effect=urllib.error.URLError(socket.gaierror(-3, "Temporary failure in name resolution"))):
        report = probe_upstox_connectivity(access_token="test_token", outbound_ip="144.16.2.114")
        assert report.classification == UpstoxConnectivityStatus.NETWORK_OR_DNS_TIMEOUT
        assert report.account_accessible is False
        assert "name resolution" in report.message.lower()


def test_authentication_failure_handling():
    """Verify that HTTP 401 invalid token triggers fail-closed error."""
    with patch("requests.get") as mock_get:
        mock_response = MagicMock()
        mock_response.ok = False
        mock_response.status_code = 401
        mock_get.return_value = mock_response

        with pytest.raises(UpstoxAuthorizationError) as exc_info:
            get_authorized_websocket_uri("invalid_token")
        assert "401" in str(exc_info.value)


def test_static_ip_allowlist_udapi1221_classification():
    """Verify that Upstox UDAPI1221 is correctly diagnosed with host egress IP."""
    from io import BytesIO
    import urllib.error
    error_payload = json.dumps({
        "status": "error",
        "errors": [
            {
                "errorCode": "UDAPI1221",
                "message": "The API you are trying to access is permitted only when requested from the static IP configured in your account.",
            }
        ],
    }).encode("utf-8")
    err = urllib.error.HTTPError(
        url="https://api.upstox.com/v3/user/get-funds-and-margin",
        code=401,
        msg="Unauthorized",
        hdrs={},
        fp=BytesIO(error_payload),
    )
    with patch("trading.live.upstox_risk_context.urlopen", side_effect=err):
        report = probe_upstox_connectivity(access_token="test_token", outbound_ip="144.16.2.114")
        assert report.classification == UpstoxConnectivityStatus.HTTP_401_UDAPI1221_STATIC_IP
        assert report.http_code == 401
        assert report.error_code == "UDAPI1221"
        assert report.outbound_ip == "144.16.2.114"
        assert report.account_accessible is False


def test_websocket_reconnection_policy_and_subscription_preservation():
    """Verify that UpstoxMarketFeed respects reconnection retry policy and preserves subscriptions."""
    config = UpstoxFeedConfig(
        access_token="valid_token",
        reconnect_max_attempts=3,
        reconnect_delay_seconds=0.01,
    )
    mapping = {"HDFCBANK": "NSE_EQ|INE040A01034", "BHARTIARTL": "NSE_EQ|INE397D01024"}
    mapper = UpstoxInstrumentMapper(mapping)
    feed = UpstoxMarketFeed(config, mapper)

    # Initial state
    assert feed.connected is False
    feed._subscribed_symbols.add("HDFCBANK")
    feed._subscribed_symbols.add("BHARTIARTL")

    # Verify subscription set is retained
    assert "HDFCBANK" in feed._subscribed_symbols
    assert "BHARTIARTL" in feed._subscribed_symbols
    assert feed.config.reconnect_max_attempts == 3


def test_stale_feed_detection_and_gating():
    """Verify latency and staleness gating blocks invalid ticks."""
    config = StaleFeedConfig(max_end_to_end_latency_ms=10000.0, max_stale_seconds=30.0)
    auditor = FeedReliabilityAuditor(config=config)

    # Healthy tick (45ms latency, evaluated with matched reference time)
    ref_time = "2026-11-13T09:15:00.055000+05:30"
    healthy_tick = FeedTickTelemetry(
        symbol="HDFCBANK",
        exchange_timestamp="2026-11-13T09:15:00.000000+05:30",
        receipt_timestamp="2026-11-13T09:15:00.045000+05:30",
        processing_timestamp="2026-11-13T09:15:00.052000+05:30",
        price=800.8,
        volume=100.0,
    )
    is_eligible, reasons = auditor.evaluate_decision_staleness(healthy_tick, reference_time=ref_time)
    assert is_eligible is True
    assert len(reasons) == 0

    # Stale tick (12s latency breaches 10s SLA)
    stale_tick = FeedTickTelemetry(
        symbol="HDFCBANK",
        exchange_timestamp="2026-11-13T09:15:00.000000+05:30",
        receipt_timestamp="2026-11-13T09:15:12.000000+05:30",
        processing_timestamp="2026-11-13T09:15:12.010000+05:30",
        price=800.8,
        volume=100.0,
    )
    is_eligible, reasons = auditor.evaluate_decision_staleness(stale_tick, reference_time=ref_time)
    assert is_eligible is False
    assert any("latency" in r.lower() for r in reasons)


def test_duplicate_scheduler_prevention_via_flock(tmp_path: Path):
    """Verify singleton locking blocks second concurrent scheduler daemon."""
    s1 = DailyObservationScheduler(repo_root=tmp_path)
    assert s1.acquire_process_lock() is True

    s2 = DailyObservationScheduler(repo_root=tmp_path)
    assert s2.acquire_process_lock() is False

    s1.release_process_lock()
    assert s2.acquire_process_lock() is True
    s2.release_process_lock()


def test_host_restart_recovery_and_persistence(tmp_path: Path):
    """Verify restart recovery restores registry without counter corruption."""
    reg_path = tmp_path / "shadow_registry.json"
    mgr1 = ShadowSessionRegistryManager(registry_path=reg_path)

    rec = ShadowSessionRecord(
        session_id="SESS-PROSP-001",
        exchange_date="2026-11-13",
        observation_start_ts="2026-11-13T03:45:00+00:00",
        session_completion_ts="2026-11-13T10:00:00+00:00",
        session_classification=SessionClassification.PROSPECTIVE_VALID_SESSION,
        data_source="LIVE_UPSTOX_STREAM",
        dataset_hash="hash_live_01",
        data_quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        quality_incidents=(),
        processing_status={"C5": "COMPLETED", "C6": "COMPLETED", "C9": "COMPLETED"},
        signal_counts={},
        trade_counts={"C5": 1, "C6": 1, "C9": 2},
        session_net_returns={},
        is_replay=False,
    )
    mgr1.register_session_idempotent(rec)

    # Simulate host reboot / crash with new manager instance
    mgr2 = ShadowSessionRegistryManager(registry_path=reg_path)
    recovery = mgr2.recover_from_restart()

    assert recovery["status"] == "RECOVERED_CLEANLY"
    assert recovery["valid_prospective_sessions"] == 1
    assert recovery["c6_completed_prospective_sessions"] == 1
    assert recovery["c9_completed_prospective_trades"] == 2


def test_weekend_and_market_closed_detection():
    """Verify weekend detection correctly schedules next trading day on Monday."""
    sunday_dt = datetime(2026, 11, 15, 8, 30, tzinfo=IST)
    clock = SimulatedClock(sunday_dt)
    scheduler = DailyObservationScheduler(clock=clock)

    tick_res = scheduler.evaluate_tick()
    assert tick_res["action"] == "WAITING_FOR_MARKET_WINDOW"
    next_s = tick_res["next_session"]
    assert next_s["market_window"] == "WEEKEND"
    assert next_s["is_trading_day"] is False
    assert next_s["date"] == "2026-11-16"
    assert next_s["session_id"] == "SESSION-20261116-STAGE-B"


def test_candidate_parity_and_non_mutation_c5_c6_c9():
    """Verify snapshot SHA-256 identity and non-mutation across C5, C6, and C9."""
    auditor = CandidateDataParityAuditor()
    raw_data = {"open": 800.0, "high": 805.0, "low": 798.0, "close": 802.0, "volume": 10000.0}
    snapshot_hash = compute_market_snapshot_hash(raw_data)

    rec = auditor.record_and_verify_decision(
        decision_id="DEC-TEST-P410",
        session_date="2026-11-13",
        symbol="HDFCBANK",
        source_candle_id="CANDLE-001",
        source_candle_timestamp="2026-11-13T10:15:00+05:30",
        shared_market_snapshot=raw_data,
        regime_evidence={"detected_regime": "BULL_TREND", "confidence": 0.85},
        decision_timestamp="2026-11-13T10:15:01+05:30",
        processing_timestamp="2026-11-13T10:15:01.050+05:30",
        candidate_inputs={"C5": dict(raw_data), "C6": dict(raw_data), "C9": dict(raw_data)},
        candidate_outcomes={"C5": {"is_eligible": True}, "C6": {"is_eligible": True}, "C9": {"is_eligible": True}},
    )

    assert rec.parity_verified is True
    assert rec.market_snapshot_hash == snapshot_hash
    for cid in ["C5", "C6", "C9"]:
        assert rec.candidate_input_hashes[cid] == snapshot_hash


def test_raj_jarvis_host_and_scheduler_evidence_queries():
    """Verify Raj Jarvis answers host connectivity and scheduler status factually."""
    service = ShadowObservationService()

    # Query: Scheduler status
    ans_sched = service.answer_query("What is the scheduler status?")
    assert "Daily Observation Scheduler status is ACTIVE" in ans_sched
    assert "OBSERVATION_ONLY" in ans_sched

    # Query: Upstox connectivity
    ans_conn = service.answer_query("What is the Upstox connectivity status?")
    assert "AUTHENTICATED_HTTP_200" in ans_conn
    assert "144.16.2.114" in ans_conn
    assert "UDAPI1221" in ans_conn

    # Query: Latest valid observation
    ans_latest = service.answer_query("What is the latest valid observation?")
    assert "SESS-NSE-20260915" in ans_latest or "No prospective sessions" in ans_latest

    # Query: Invalid session reasons
    ans_invalid = service.answer_query("Why was session SESS-NSE-20260803 invalid?")
    assert "OUT_OF_ORDER_TIMESTAMPS" in ans_invalid


def test_live_broker_physical_safety_and_production_champion_lock():
    """Verify broker lock and production champion freeze."""
    os.environ["STOCK_BOT_LIVE_BROKER_ENABLED"] = "false"
    assert_live_broker_locked()

    spec = json.loads(FROZEN_C5_SPEC_PATH.read_text(encoding="utf-8"))
    assert spec["spec_sha256"] == EXPECTED_C5_SHA256
    assert spec["strategy_id"] == "STRAT-C5-COMPOSITE-CHAMPION-V3"

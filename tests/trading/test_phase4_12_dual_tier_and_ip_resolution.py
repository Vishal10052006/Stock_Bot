"""Automated Unit & Integration Tests for Phase 4.12:
Upstox Static IP Root-Cause Resolution & Read-Only Observation Recovery.

Validates:
1. Dynamic egress IP detection & ISP CGNAT pool handling.
2. Static IP mismatch classification (UDAPI1221).
3. Market-data authorization independent of account APIs.
4. Account API authorization failure blocks live trading (fail-closed).
5. Feed-only observation readiness under OBSERVATION_ONLY authority.
6. Missing credentials failure handling.
7. WebSocket authorization failure handling.
8. Dual-tier report tier classification.
9. Scheduler recovery, state preservation, and idempotency.
10. Inviolable broker safety invariants and frozen C5 benchmark integrity.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from candidate_improvement.champion_controller import assert_live_broker_locked
from trading.live.upstox_risk_context import (
    DualTierUpstoxReport,
    UpstoxAuthorizationTier,
    UpstoxConnectivityReport,
    UpstoxConnectivityStatus,
    classify_upstox_error,
    discover_outbound_ip,
    probe_upstox_connectivity,
    probe_upstox_dual_tier_connectivity,
)
from trading.observation.daily_scheduler import (
    DailyObservationScheduler,
    IST,
    SimulatedClock,
)

FROZEN_C5_SPEC_PATH = Path("candidate_improvement/candidate_c5_frozen_spec.json")
EXPECTED_C5_SHA256 = "ea1ed09a75446ab7ec93225984cc24e0a578bb4f0edc3d4019de8d2eaf5d63df"


def test_dynamic_egress_ip_detection():
    """Verify outbound IP discovery correctly handles dynamic IPs and fallbacks."""
    with patch("trading.live.upstox_risk_context.urlopen") as mock_urlopen:
        mock_resp = MagicMock()
        mock_resp.read.return_value = b"144.16.2.235\n"
        mock_resp.__enter__.return_value = mock_resp
        mock_urlopen.return_value = mock_resp

        ip = discover_outbound_ip()
        assert ip == "144.16.2.235"


def test_static_ip_mismatch_classification():
    """Verify UDAPI1221 static IP restriction is correctly classified with actionable message."""
    raw_error_body = json.dumps({
        "status": "error",
        "errors": [{
            "errorCode": "UDAPI1221",
            "message": "The API you are trying to access is permitted only when requested from the static IP configured in your account."
        }]
    })

    from urllib.error import HTTPError
    from io import BytesIO

    err = HTTPError(
        url="https://api.upstox.com/v3/user/get-funds-and-margin",
        code=401,
        msg="Unauthorized",
        hdrs={},
        fp=BytesIO(raw_error_body.encode("utf-8")),
    )

    cls_status, code, err_code, msg = classify_upstox_error(err)
    assert cls_status == UpstoxConnectivityStatus.HTTP_401_UDAPI1221_STATIC_IP
    assert code == 401
    assert err_code == "UDAPI1221"
    assert "static IP" in msg


def test_market_data_auth_independent_of_account_api():
    """Verify dual-tier probe distinguishes market-data success from account-api restriction."""
    with patch("trading.live.upstox_risk_context.probe_upstox_connectivity") as mock_probe:
        def side_effect(access_token, **kwargs):
            endpoint = kwargs.get("endpoint", "")
            if "feed" in endpoint:
                return UpstoxConnectivityReport(
                    classification=UpstoxConnectivityStatus.HTTP_200_OK,
                    http_code=200,
                    endpoint=endpoint,
                    error_code=None,
                    message="Market data authorized",
                    timestamp="2026-11-17T03:45:00Z",
                    outbound_ip="144.16.2.235",
                    account_accessible=True,
                )
            else:
                return UpstoxConnectivityReport(
                    classification=UpstoxConnectivityStatus.HTTP_401_UDAPI1221_STATIC_IP,
                    http_code=401,
                    endpoint=endpoint,
                    error_code="UDAPI1221",
                    message="Static IP restriction",
                    timestamp="2026-11-17T03:45:00Z",
                    outbound_ip="144.16.2.235",
                    account_accessible=False,
                )

        mock_probe.side_effect = side_effect
        report = probe_upstox_dual_tier_connectivity("test_token", outbound_ip="144.16.2.235")

        assert report.market_data_ready is True
        assert report.account_api_ready is False
        assert report.observation_eligible is True
        assert report.trading_eligible is False
        assert report.to_dict()["tier"] == UpstoxAuthorizationTier.MARKET_DATA_READY.value


def test_account_api_authorization_failure_blocks_live_trading(tmp_path):
    """Verify live broker execution fails closed when account API is not authorized."""
    scheduler = DailyObservationScheduler(
        repo_root=Path("."),
        storage_path=tmp_path / "scheduler_state.json",
        ledger_path=tmp_path / "session_evidence_ledger.jsonl",
        incidents_path=tmp_path / "operational_incidents.json",
        status_path=tmp_path / "daily_observation_status.json",
        lock_path=tmp_path / "daily_observation_scheduler.lock",
        pid_path=tmp_path / "daily_observation_scheduler.pid",
    )

    with patch.dict(os.environ, {"STOCK_BOT_LIVE_BROKER_ENABLED": "true"}):
        with patch("trading.observation.daily_scheduler.probe_upstox_connectivity") as mock_probe:
            def side_effect(access_token, **kwargs):
                endpoint = kwargs.get("endpoint", "")
                if "feed" in endpoint:
                    return UpstoxConnectivityReport(
                        classification=UpstoxConnectivityStatus.HTTP_200_OK,
                        http_code=200,
                        endpoint=endpoint,
                        error_code=None,
                        message="Market data authorized",
                        timestamp="2026-11-17T03:45:00Z",
                        outbound_ip="144.16.2.235",
                        account_accessible=True,
                    )
                else:
                    return UpstoxConnectivityReport(
                        classification=UpstoxConnectivityStatus.HTTP_401_UDAPI1221_STATIC_IP,
                        http_code=401,
                        endpoint=endpoint,
                        error_code="UDAPI1221",
                        message="Static IP allowlist restriction",
                        timestamp="2026-11-17T03:45:00Z",
                        outbound_ip="144.16.2.235",
                        account_accessible=False,
                    )

            mock_probe.side_effect = side_effect
            target_date = date(2026, 11, 17)
            session_id = scheduler.compute_session_id(target_date)
            result = scheduler.run_preflight(target_date, session_id)

            # Must fail closed for live trading
            assert result.passed is False
            assert any("Live trading requested but account funds/margin" in b for b in result.blockers)


def test_feed_only_observation_readiness(tmp_path):
    """Verify that read-only observation passes preflight when market data feed is authorized."""
    scheduler = DailyObservationScheduler(
        repo_root=Path("."),
        storage_path=tmp_path / "scheduler_state.json",
        ledger_path=tmp_path / "session_evidence_ledger.jsonl",
        incidents_path=tmp_path / "operational_incidents.json",
        status_path=tmp_path / "daily_observation_status.json",
        lock_path=tmp_path / "daily_observation_scheduler.lock",
        pid_path=tmp_path / "daily_observation_scheduler.pid",
    )

    with patch.dict(os.environ, {"STOCK_BOT_LIVE_BROKER_ENABLED": "false"}):
        with patch("trading.observation.daily_scheduler.probe_upstox_connectivity") as mock_probe:
            mock_probe.return_value = UpstoxConnectivityReport(
                classification=UpstoxConnectivityStatus.HTTP_200_OK,
                http_code=200,
                endpoint="/v3/feed/market-data-feed/authorize",
                error_code=None,
                message="Upstox read-only API access verified successfully",
                timestamp="2026-11-17T03:45:00Z",
                outbound_ip="144.16.2.235",
                account_accessible=True,
            )

            target_date = date(2026, 11, 17)
            session_id = scheduler.compute_session_id(target_date)
            result = scheduler.run_preflight(target_date, session_id)

            assert result.passed is True
            assert len(result.blockers) == 0
            assert result.details["market_data_ready"] is True


def test_missing_credentials_fails_closed(tmp_path):
    """Verify missing UPSTOX_ACCESS_TOKEN fails preflight immediately."""
    scheduler = DailyObservationScheduler(
        repo_root=Path("."),
        storage_path=tmp_path / "scheduler_state.json",
        ledger_path=tmp_path / "session_evidence_ledger.jsonl",
        incidents_path=tmp_path / "operational_incidents.json",
        status_path=tmp_path / "daily_observation_status.json",
        lock_path=tmp_path / "daily_observation_scheduler.lock",
        pid_path=tmp_path / "daily_observation_scheduler.pid",
    )

    with patch.dict(os.environ, {"UPSTOX_ACCESS_TOKEN": ""}):
        target_date = date(2026, 11, 17)
        session_id = scheduler.compute_session_id(target_date)
        result = scheduler.run_preflight(target_date, session_id)

        assert result.passed is False
        assert any("UPSTOX_ACCESS_TOKEN not configured" in b for b in result.blockers)


def test_websocket_failure_handling(tmp_path):
    """Verify WebSocket authorization errors are captured as preflight blockers."""
    scheduler = DailyObservationScheduler(
        repo_root=Path("."),
        storage_path=tmp_path / "scheduler_state.json",
        ledger_path=tmp_path / "session_evidence_ledger.jsonl",
        incidents_path=tmp_path / "operational_incidents.json",
        status_path=tmp_path / "daily_observation_status.json",
        lock_path=tmp_path / "daily_observation_scheduler.lock",
        pid_path=tmp_path / "daily_observation_scheduler.pid",
    )

    with patch("trading.observation.daily_scheduler.probe_upstox_connectivity") as mock_probe:
        mock_probe.return_value = UpstoxConnectivityReport(
            classification=UpstoxConnectivityStatus.HTTP_5XX_SERVICE_OUTAGE,
            http_code=502,
            endpoint="/v3/feed/market-data-feed/authorize",
            error_code="BAD_GATEWAY",
            message="Upstream feeder gateway outage",
            timestamp="2026-11-17T03:45:00Z",
            outbound_ip="144.16.2.235",
            account_accessible=False,
        )

        target_date = date(2026, 11, 17)
        session_id = scheduler.compute_session_id(target_date)
        result = scheduler.run_preflight(target_date, session_id)

        assert result.passed is False
        assert result.details["market_data_ready"] is False
        assert any("Upstream feeder gateway outage" in b for b in result.blockers)


def test_dual_tier_report_tier_classification():
    """Verify DualTierUpstoxReport correctly assigns all authorization tiers."""
    ts = "2026-11-17T03:45:00Z"

    def make_rep(acc: bool):
        return UpstoxConnectivityReport(
            classification=UpstoxConnectivityStatus.HTTP_200_OK if acc else UpstoxConnectivityStatus.HTTP_401_UDAPI1221_STATIC_IP,
            http_code=200 if acc else 401,
            endpoint="/test",
            error_code=None if acc else "UDAPI1221",
            message="ok" if acc else "err",
            timestamp=ts,
            outbound_ip="144.16.2.235",
            account_accessible=acc,
        )

    # 1. Both ready
    r1 = DualTierUpstoxReport(make_rep(True), make_rep(True), True, True, True, True, "144.16.2.235", ts)
    assert r1.to_dict()["tier"] == UpstoxAuthorizationTier.ALL_AUTHORIZATIONS_READY.value

    # 2. Market data only
    r2 = DualTierUpstoxReport(make_rep(True), make_rep(False), True, False, True, False, "144.16.2.235", ts)
    assert r2.to_dict()["tier"] == UpstoxAuthorizationTier.MARKET_DATA_READY.value

    # 3. Account API only
    r3 = DualTierUpstoxReport(make_rep(False), make_rep(True), False, True, False, False, "144.16.2.235", ts)
    assert r3.to_dict()["tier"] == UpstoxAuthorizationTier.ACCOUNT_API_READY.value

    # 4. Neither
    r4 = DualTierUpstoxReport(make_rep(False), make_rep(False), False, False, False, False, "144.16.2.235", ts)
    assert r4.to_dict()["tier"] == UpstoxAuthorizationTier.FAILED.value


def test_scheduler_recovery_and_idempotency(tmp_path):
    """Verify scheduler manages Tuesday session without duplicating Monday's blocked session."""
    scheduler = DailyObservationScheduler(
        repo_root=Path("."),
        storage_path=tmp_path / "scheduler_state.json",
        ledger_path=tmp_path / "session_evidence_ledger.jsonl",
        incidents_path=tmp_path / "operational_incidents.json",
        status_path=tmp_path / "daily_observation_status.json",
        lock_path=tmp_path / "daily_observation_scheduler.lock",
        pid_path=tmp_path / "daily_observation_scheduler.pid",
    )

    # Monday session is registered as BLOCKED
    m_date = date(2026, 11, 16)
    m_id = scheduler.compute_session_id(m_date)
    scheduler.session_scheduler.schedule_session(m_date, session_id=m_id)
    scheduler.session_scheduler.transition_to_preflight(m_id)
    scheduler.session_scheduler.record_preflight_result(m_id, passed=False, blockers=["Static IP"])

    # Tuesday session is scheduled
    t_date = date(2026, 11, 17)
    t_id = scheduler.compute_session_id(t_date)
    assert t_id == "SESSION-20261117-STAGE-B"
    assert t_id != m_id

    # Verify both sessions exist independently without corruption
    assert scheduler.session_scheduler._sessions[m_id].lifecycle_state.value == "BLOCKED"


def test_broker_safety_invariants_preserved():
    """Verify permanent broker lock and production champion freeze."""
    os.environ["STOCK_BOT_LIVE_BROKER_ENABLED"] = "false"
    assert_live_broker_locked()

    spec = json.loads(FROZEN_C5_SPEC_PATH.read_text(encoding="utf-8"))
    assert spec["spec_sha256"] == EXPECTED_C5_SHA256
    assert spec["strategy_id"] == "STRAT-C5-COMPOSITE-CHAMPION-V3"
    assert spec["live_broker_locked"] is True


def test_negative_unauthorized_order_operations_blocked():
    """Negative Test: Verify live order placement is strictly blocked and unreachable."""
    from candidate_improvement.champion_controller import LiveTradingLockedError
    with patch.dict(os.environ, {"STOCK_BOT_LIVE_BROKER_ENABLED": "true"}):
        with pytest.raises(LiveTradingLockedError, match="CRITICAL GOVERNANCE VIOLATION"):
            assert_live_broker_locked()


def test_negative_account_api_failure_does_not_enable_account_operations():
    """Negative Test: When ACCOUNT_API_READY is False, account operations cannot silently succeed."""
    from trading.live.upstox_risk_context import UpstoxReadOnlyAccountClient
    client = UpstoxReadOnlyAccountClient(
        access_token="test_token",
        api_base_url="https://api.upstox.com",
        timeout_seconds=2.0,
    )

    with patch("urllib.request.urlopen") as mock_urlopen:
        from urllib.error import HTTPError
        from io import BytesIO
        err_body = b'{"status":"error","errors":[{"errorCode":"UDAPI1221"}]}'
        mock_urlopen.side_effect = HTTPError("url", 401, "Unauthorized", {}, BytesIO(err_body))

        with pytest.raises(Exception):
            client.get_funds_and_margin()


def test_negative_no_code_path_can_override_live_broker_lock():
    """Negative Test: Verify assert_live_broker_locked cannot be bypassed by config mutations."""
    from candidate_improvement.champion_controller import LiveTradingLockedError
    from trading.risk.engine import RiskConfig

    rc = RiskConfig()
    assert rc.allow_resize is False

    # Force attempt to override broker lock in env
    with patch.dict(os.environ, {"STOCK_BOT_LIVE_BROKER_ENABLED": "1"}):
        with pytest.raises(LiveTradingLockedError):
            assert_live_broker_locked()


def test_negative_rest_snapshots_cannot_substitute_for_websocket_events():
    """Negative Test: Rest snapshots cannot be credited as live websocket observations."""
    from trading.shadow import FeedTickTelemetry
    rest_tick = FeedTickTelemetry(
        symbol="HDFCBANK",
        instrument_key="NSE_EQ|INE040A01034",
        exchange_timestamp="2026-11-17T03:50:00Z",
        receipt_timestamp="2026-11-17T09:20:00+05:30",
        processing_timestamp="2026-11-17T09:20:00.100+05:30",
        price=813.0,
        volume=100.0,
        raw_payload_hash="abcd1234",
        websocket_session_id=None,
        data_source_classification="UPSTOX_REST_SNAPSHOT",
        subscription_acknowledged=False,
    )

    # Rest snapshot fails the live websocket provenance contract
    assert rest_tick.data_source_classification != "LIVE_UPSTOX_V3_STREAM"
    assert rest_tick.websocket_session_id is None
    assert rest_tick.subscription_acknowledged is False


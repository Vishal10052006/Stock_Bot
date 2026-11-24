"""
tests/trading/test_scheduler_preflight_resilience.py

Unit tests for preflight resilience, retry with backoff, and two-tier coverage telemetry:
1. probe_upstox_connectivity retries on transient network/DNS timeout and recovers.
2. probe_upstox_connectivity fails closed immediately on permanent HTTP 401/403/UDAPI1221 without retrying.
3. DailyObservationScheduler.persist_telemetry emits two-tier coverage metrics.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch
from urllib.error import URLError
import socket
import pytest

from trading.live.upstox_risk_context import (
    UpstoxConnectivityStatus,
    probe_upstox_connectivity,
)
from trading.observation.daily_scheduler import DailyObservationScheduler
from trading.observation.universe import FULL_11_INSTRUMENT_UNIVERSE


def test_probe_upstox_connectivity_recovers_after_transient_dns_failure():
    """Verify preflight retries on transient DNS resolution errors and recovers."""
    dns_error = URLError(socket.gaierror(-3, "Temporary failure in name resolution"))

    mock_resp = MagicMock()
    mock_resp.read.return_value = b'{"status": "success", "data": {"user_id": "TEST_USER"}}'
    mock_resp.__enter__.return_value = mock_resp

    # First attempt fails with DNS, second attempt succeeds
    side_effects = [dns_error, mock_resp]

    with patch("trading.live.upstox_risk_context.urlopen", side_effect=side_effects):
        report = probe_upstox_connectivity(
            access_token="test-token-123",
            max_retries=3,
            retry_delay_seconds=0.01,
        )

    assert report.account_accessible is True
    assert report.classification == UpstoxConnectivityStatus.HTTP_200_OK


def test_probe_upstox_connectivity_fails_fast_on_udapi1221():
    """Verify preflight does not waste retries when encountering permanent IP restriction UDAPI1221."""
    from urllib.error import HTTPError
    from io import BytesIO

    err_body = b'{"status": "error", "errors": [{"errorCode": "UDAPI1221", "message": "Static IP allowlist restriction"}]}'
    http_401 = HTTPError("https://api.upstox.com", 401, "Unauthorized", {}, BytesIO(err_body))

    with patch("trading.live.upstox_risk_context.urlopen", side_effect=http_401) as mock_urlopen:
        report = probe_upstox_connectivity(
            access_token="test-token-123",
            max_retries=3,
            retry_delay_seconds=0.01,
        )

    # Must fail on attempt 1 without retrying
    assert mock_urlopen.call_count == 1
    assert report.account_accessible is False
    assert report.error_code == "UDAPI1221"
    assert report.classification == UpstoxConnectivityStatus.HTTP_401_UDAPI1221_STATIC_IP


def test_daily_scheduler_telemetry_two_tier_coverage_metrics(tmp_path):
    """Verify DailyObservationScheduler persists two-tier coverage metrics."""
    sched = DailyObservationScheduler(
        repo_root=tmp_path,
        universe=FULL_11_INSTRUMENT_UNIVERSE,
    )

    # Case: 5 symbols observed with 29 bars each = 145 bars out of 825 expected
    candle_counts = {
        "HDFCBANK": 29,
        "BHARTIARTL": 29,
        "ITC": 29,
        "RELIANCE": 29,
        "TCS": 29,
        "AXISBANK": 0,
        "ICICIBANK": 0,
        "INFY": 0,
        "LT": 0,
        "SBIN": 0,
        "NIFTY 50": 0,
    }

    telemetry = sched.persist_telemetry(
        session_id="SESSION-20261120-TEST",
        target_date="2026-11-20",
        received_bars=145,
        expected_bars=825,
        candle_counts_by_symbol=candle_counts,
    )

    # 1. Subscription coverage: 145 / 825 = 17.58%
    assert telemetry["subscription_coverage_pct"] == 17.58
    # 2. Universe coverage: 5 / 11 = 45.45%
    assert telemetry["universe_coverage_pct"] == 45.45
    assert telemetry["observed_instruments_count"] == 5
    assert telemetry["total_required_instruments"] == 11
    # 3. Full universe candle coverage: 145 / 825 = 17.58%
    assert telemetry["full_universe_candle_coverage_pct"] == 17.58

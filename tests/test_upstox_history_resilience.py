"""Tests for UpstoxHistoryProvider transient error resilience, bounded retries, and auth failure diagnostics."""

from __future__ import annotations

import pandas as pd
import pytest
import requests

from market.data.ingestion.providers.upstox.instrument_mapper import UpstoxInstrumentMapper
from trading.paper.upstox_history import UpstoxHistoryError, UpstoxHistoryProvider


class DummyResponse:
    def __init__(self, status_code: int, payload: dict | None = None) -> None:
        self.status_code = status_code
        self._payload = payload or {}

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 400

    def json(self) -> dict:
        return self._payload


def _create_provider(max_retries: int = 3, retry_delay_seconds: float = 0.0) -> UpstoxHistoryProvider:
    mapper = UpstoxInstrumentMapper({"RELIANCE": "NSE_EQ|INE002A01018"})
    return UpstoxHistoryProvider(
        access_token="test_secret_token_12345",
        instrument_mapper=mapper,
        lookback_days=5,
        max_retries=max_retries,
        retry_delay_seconds=retry_delay_seconds,
    )


def test_transient_connection_error_retries_and_succeeds(monkeypatch) -> None:
    provider = _create_provider(max_retries=3, retry_delay_seconds=0.0)
    attempts = 0

    def mock_get(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise requests.exceptions.ConnectionError("Connection refused by peer")
        return DummyResponse(
            200,
            {
                "status": "success",
                "data": {
                    "candles": [
                        ["2026-10-23T09:15:00+05:30", 100, 105, 99, 102, 5000, 0]
                    ]
                },
            },
        )

    monkeypatch.setattr(requests, "get", mock_get)

    cutoff = pd.Timestamp("2026-10-23 15:30:00+05:30")
    frame = provider.frame("RELIANCE", cutoff)

    assert attempts == 3
    assert len(frame) == 1
    assert frame.iloc[0]["close"] == 102.0


def test_transient_connection_error_exhausts_retries(monkeypatch) -> None:
    provider = _create_provider(max_retries=3, retry_delay_seconds=0.0)
    attempts = 0

    def mock_get(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        raise requests.exceptions.ConnectionError("Network is unreachable")

    monkeypatch.setattr(requests, "get", mock_get)

    cutoff = pd.Timestamp("2026-10-23 15:30:00+05:30")
    with pytest.raises(UpstoxHistoryError, match="failed after 3 attempts: ConnectionError") as exc_info:
        provider.frame("RELIANCE", cutoff)

    assert attempts == 3
    # Ensure secret token is NEVER present in exception message
    assert "test_secret_token_12345" not in str(exc_info.value)
    assert isinstance(exc_info.value.__cause__, requests.exceptions.ConnectionError)


def test_auth_failure_401_fails_immediately_without_retrying(monkeypatch) -> None:
    provider = _create_provider(max_retries=3, retry_delay_seconds=0.0)
    attempts = 0

    def mock_get(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        return DummyResponse(401, {"status": "error", "message": "Invalid token"})

    monkeypatch.setattr(requests, "get", mock_get)

    cutoff = pd.Timestamp("2026-10-23 15:30:00+05:30")
    with pytest.raises(UpstoxHistoryError, match="Upstox authentication failed with HTTP 401") as exc_info:
        provider.frame("RELIANCE", cutoff)

    # Must NOT retry authentication errors!
    assert attempts == 1
    assert "test_secret_token_12345" not in str(exc_info.value)


def test_auth_failure_403_fails_immediately_without_retrying(monkeypatch) -> None:
    provider = _create_provider(max_retries=3, retry_delay_seconds=0.0)
    attempts = 0

    def mock_get(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        return DummyResponse(403, {"status": "error", "message": "Forbidden"})

    monkeypatch.setattr(requests, "get", mock_get)

    cutoff = pd.Timestamp("2026-10-23 15:30:00+05:30")
    with pytest.raises(UpstoxHistoryError, match="Upstox authentication failed with HTTP 403") as exc_info:
        provider.frame("RELIANCE", cutoff)

    assert attempts == 1
    assert "test_secret_token_12345" not in str(exc_info.value)


def test_rate_limit_429_retries_and_succeeds(monkeypatch) -> None:
    provider = _create_provider(max_retries=3, retry_delay_seconds=0.0)
    attempts = 0

    def mock_get(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts < 2:
            return DummyResponse(429, {"status": "error", "message": "Rate limit exceeded"})
        return DummyResponse(
            200,
            {
                "status": "success",
                "data": {
                    "candles": [
                        ["2026-10-23T09:15:00+05:30", 100, 105, 99, 102, 5000, 0]
                    ]
                },
            },
        )

    monkeypatch.setattr(requests, "get", mock_get)

    cutoff = pd.Timestamp("2026-10-23 15:30:00+05:30")
    frame = provider.frame("RELIANCE", cutoff)

    assert attempts == 2
    assert len(frame) == 1


def test_server_error_503_retries_and_exhausts(monkeypatch) -> None:
    provider = _create_provider(max_retries=2, retry_delay_seconds=0.0)
    attempts = 0

    def mock_get(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        return DummyResponse(503, {"status": "error", "message": "Service Unavailable"})

    monkeypatch.setattr(requests, "get", mock_get)

    cutoff = pd.Timestamp("2026-10-23 15:30:00+05:30")
    with pytest.raises(UpstoxHistoryError, match="failed with HTTP 503 after 2 attempts"):
        provider.frame("RELIANCE", cutoff)

    assert attempts == 2


def test_malformed_json_raises_clear_error(monkeypatch) -> None:
    provider = _create_provider(max_retries=1, retry_delay_seconds=0.0)

    class BadJsonResponse(DummyResponse):
        def json(self) -> dict:
            raise ValueError("Expecting value: line 1 column 1 (char 0)")

    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: BadJsonResponse(200))

    cutoff = pd.Timestamp("2026-10-23 15:30:00+05:30")
    with pytest.raises(UpstoxHistoryError, match="not valid JSON"):
        provider.frame("RELIANCE", cutoff)


def test_unsuccessful_status_raises_error(monkeypatch) -> None:
    provider = _create_provider(max_retries=1, retry_delay_seconds=0.0)

    monkeypatch.setattr(
        requests,
        "get",
        lambda *args, **kwargs: DummyResponse(200, {"status": "error"}),
    )

    cutoff = pd.Timestamp("2026-10-23 15:30:00+05:30")
    with pytest.raises(UpstoxHistoryError, match="was unsuccessful"):
        provider.frame("RELIANCE", cutoff)


def test_client_error_400_fails_immediately_without_retrying(monkeypatch) -> None:
    provider = _create_provider(max_retries=3, retry_delay_seconds=0.0)
    attempts = 0

    def mock_get(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        return DummyResponse(400, {"status": "error", "message": "Bad Request: invalid date format"})

    monkeypatch.setattr(requests, "get", mock_get)

    cutoff = pd.Timestamp("2026-10-23 15:30:00+05:30")
    with pytest.raises(UpstoxHistoryError, match="failed with HTTP 400"):
        provider.frame("RELIANCE", cutoff)

    assert attempts == 1


def test_client_error_404_fails_immediately_without_retrying(monkeypatch) -> None:
    provider = _create_provider(max_retries=3, retry_delay_seconds=0.0)
    attempts = 0

    def mock_get(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        return DummyResponse(404, {"status": "error", "message": "Not Found"})

    monkeypatch.setattr(requests, "get", mock_get)

    cutoff = pd.Timestamp("2026-10-23 15:30:00+05:30")
    with pytest.raises(UpstoxHistoryError, match="failed with HTTP 404"):
        provider.frame("RELIANCE", cutoff)

    assert attempts == 1


def test_transient_timeout_retries_and_succeeds(monkeypatch) -> None:
    provider = _create_provider(max_retries=3, retry_delay_seconds=0.0)
    attempts = 0

    def mock_get(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts < 2:
            raise requests.exceptions.Timeout("Read timeout")
        return DummyResponse(
            200,
            {
                "status": "success",
                "data": {
                    "candles": [
                        ["2026-10-23T09:15:00+05:30", 100, 105, 99, 102, 5000, 0]
                    ]
                },
            },
        )

    monkeypatch.setattr(requests, "get", mock_get)

    cutoff = pd.Timestamp("2026-10-23 15:30:00+05:30")
    frame = provider.frame("RELIANCE", cutoff)

    assert attempts == 2
    assert len(frame) == 1


def test_intraday_fetch_retries_transient_connection_error(monkeypatch) -> None:
    provider = _create_provider(max_retries=3, retry_delay_seconds=0.0)
    attempts = 0

    def mock_get(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts < 2:
            raise requests.exceptions.ConnectionError("Connection reset")
        return DummyResponse(
            200,
            {
                "status": "success",
                "data": {
                    "candles": [
                        ["2026-10-23T09:15:00+05:30", 100, 105, 99, 102, 5000, 0]
                    ]
                },
            },
        )

    monkeypatch.setattr(requests, "get", mock_get)

    frame = provider.intraday_frame("RELIANCE")
    assert attempts == 2
    assert len(frame) == 1


def test_upstox_history_error_subclasses_runtime_error() -> None:
    assert issubclass(UpstoxHistoryError, RuntimeError)


# =============================================================================
# Additional Comprehensive Acceptance & Regression Tests
# =============================================================================

from datetime import datetime, timezone
from maahi.hardening import CircuitBreaker, CircuitOpenError, CircuitState
from maahi.market_feed import MaahiMarketFeed
from market.data.ingestion.providers.upstox.diagnostics import (
    ConnectivityDiagnostic,
    ConnectivityErrorCategory,
    classify_connectivity_error,
)
from desktop.read_models import build_market_dashboard


def test_classify_dns_resolution_failure() -> None:
    """DNS resolution errors are classified with actionable guidance distinguishing external infrastructure."""
    raw_error = (
        "HTTPSConnectionPool(host='api.upstox.com', port=443): Max retries exceeded with url: "
        "/v3/historical-candle/NSE_EQ%7CINE002A01018/minutes/5/2026-10-15/2026-10-08 "
        '(Caused by NameResolutionError("HTTPSConnection(host=\'api.upstox.com\', port=443): '
        'Failed to resolve \'api.upstox.com\' ([Errno -3] Temporary failure in name resolution)"))'
    )
    diag = classify_connectivity_error(raw_error)
    assert diag.category == ConnectivityErrorCategory.DNS_RESOLUTION_FAILURE
    assert diag.is_transient is True
    assert diag.is_external_infrastructure is True
    assert "DNS resolution failure" in diag.summary
    assert "external DNS/network infrastructure failure" in diag.actionable_guidance
    assert "application code defect" in diag.actionable_guidance


def test_classify_all_connectivity_error_categories() -> None:
    """Every error condition produces distinct categories, transient flags, and guidance."""
    # 1. Timeout
    timeout_diag = classify_connectivity_error(requests.exceptions.ConnectTimeout("Connect timed out"))
    assert timeout_diag.category == ConnectivityErrorCategory.CONNECTION_TIMEOUT
    assert timeout_diag.is_transient is True
    assert timeout_diag.is_external_infrastructure is True

    # 2. Connection Refused
    refused_diag = classify_connectivity_error("ConnectionRefusedError: [Errno 111] Connection refused")
    assert refused_diag.category == ConnectivityErrorCategory.CONNECTION_REFUSED
    assert refused_diag.is_transient is True
    assert refused_diag.is_external_infrastructure is True

    # 3. Authentication 401
    auth_401 = classify_connectivity_error("Unauthorized", status_code=401)
    assert auth_401.category == ConnectivityErrorCategory.AUTHENTICATION_FAILURE
    assert auth_401.is_transient is False
    assert auth_401.is_external_infrastructure is False
    assert "expired" in auth_401.actionable_guidance.lower()

    # 4. Authentication 403
    auth_403 = classify_connectivity_error("Forbidden", status_code=403)
    assert auth_403.category == ConnectivityErrorCategory.AUTHENTICATION_FAILURE
    assert auth_403.is_transient is False

    # 5. Rate limit 429
    rate_diag = classify_connectivity_error("Too Many Requests", status_code=429)
    assert rate_diag.category == ConnectivityErrorCategory.RATE_LIMIT
    assert rate_diag.is_transient is True
    assert rate_diag.is_external_infrastructure is True

    # 6. Server error 503
    server_diag = classify_connectivity_error("Service Unavailable", status_code=503)
    assert server_diag.category == ConnectivityErrorCategory.SERVER_ERROR
    assert server_diag.is_transient is True
    assert server_diag.is_external_infrastructure is True

    # 7. Invalid JSON response
    json_diag = classify_connectivity_error("JSONDecodeError: Expecting value: line 1 column 1")
    assert json_diag.category == ConnectivityErrorCategory.INVALID_RESPONSE
    assert json_diag.is_transient is False

    # 8. Circuit Breaker OPEN
    cb_diag = classify_connectivity_error("Circuit 'market_feed' is OPEN. Fast-failing to protect provider.")
    assert cb_diag.category == ConnectivityErrorCategory.CIRCUIT_OPEN
    assert cb_diag.is_transient is True


def test_circuit_breaker_full_lifecycle_and_recovery_without_restart(monkeypatch) -> None:
    """Verify CLOSED -> OPEN (on threshold) -> HALF_OPEN (after cooldown) -> CLOSED (on successful probe)."""
    current_time = 1000.0
    monkeypatch.setattr("time.monotonic", lambda: current_time)

    cb = CircuitBreaker("market_test", failure_threshold=2, recovery_timeout_seconds=10.0)
    assert cb.state == CircuitState.CLOSED

    # Failure 1
    with pytest.raises(ValueError):
        cb.call(lambda: (_ for _ in ()).throw(ValueError("Call 1 failed")))
    assert cb.state == CircuitState.CLOSED

    # Failure 2 trips to OPEN
    with pytest.raises(ValueError):
        cb.call(lambda: (_ for _ in ()).throw(ValueError("Call 2 failed")))
    assert cb.state == CircuitState.OPEN

    # While OPEN and within cooldown, fast-fails immediately without executing target function
    calls_executed = 0
    def target_fn():
        nonlocal calls_executed
        calls_executed += 1
        return "success"

    with pytest.raises(CircuitOpenError):
        cb.call(target_fn)
    assert calls_executed == 0
    assert cb.state == CircuitState.OPEN

    # Advance time past cooldown
    current_time += 10.5
    assert cb.state == CircuitState.HALF_OPEN

    # In HALF_OPEN, successful probe resets to CLOSED without restarting application
    result = cb.call(target_fn)
    assert result == "success"
    assert calls_executed == 1
    assert cb.state == CircuitState.CLOSED


def test_circuit_breaker_failed_probe_trips_back_to_open(monkeypatch) -> None:
    """If recovery probe fails in HALF_OPEN, circuit immediately returns to OPEN."""
    current_time = 1000.0
    monkeypatch.setattr("time.monotonic", lambda: current_time)

    cb = CircuitBreaker("market_test", failure_threshold=2, recovery_timeout_seconds=10.0)
    # Trip circuit
    for _ in range(2):
        try:
            cb.call(lambda: (_ for _ in ()).throw(requests.exceptions.ConnectionError("DNS failed")))
        except Exception:
            pass
    assert cb.state == CircuitState.OPEN

    # Advance past cooldown
    current_time += 10.5
    assert cb.state == CircuitState.HALF_OPEN

    # Probe fails
    with pytest.raises(requests.exceptions.ConnectionError):
        cb.call(lambda: (_ for _ in ()).throw(requests.exceptions.ConnectionError("DNS still down")))

    # Must immediately trip back to OPEN
    assert cb.state == CircuitState.OPEN


def test_maahi_market_feed_circuit_breaker_and_recovery(monkeypatch) -> None:
    """MaahiMarketFeed fast-fails when circuit is OPEN, prevents redundant requests, and recovers seamlessly."""
    current_time = 1000.0
    monkeypatch.setattr("time.monotonic", lambda: current_time)

    mock_session = requests.Session()
    cb = CircuitBreaker("test_feed_cb", failure_threshold=2, recovery_timeout_seconds=10.0)
    feed = MaahiMarketFeed(access_token="valid_secret_token", session=mock_session, circuit_breaker=cb)

    network_calls = 0
    def mock_get(*args, **kwargs):
        nonlocal network_calls
        network_calls += 1
        raise requests.exceptions.ConnectionError(
            "HTTPSConnectionPool(host='api.upstox.com', port=443): Failed to resolve 'api.upstox.com' "
            "([Errno -3] Temporary failure in name resolution)"
        )

    monkeypatch.setattr(mock_session, "get", mock_get)

    # 1. First call fails
    quotes = feed.fetch_quotes(["ITC"])
    assert quotes == {}
    assert feed.healthy is False
    assert network_calls == 1
    assert cb.state == CircuitState.CLOSED

    # 2. Second call fails -> trips circuit breaker to OPEN
    quotes = feed.fetch_quotes(["ITC"])
    assert quotes == {}
    assert feed.healthy is False
    assert network_calls == 2
    assert cb.state == CircuitState.OPEN
    assert "DNS_RESOLUTION_FAILURE" in str(feed.last_error_category)
    assert feed.last_error_is_external is True

    # 3. Third call while OPEN: FAST FAILS. Zero additional network calls!
    quotes = feed.fetch_quotes(["ITC"])
    assert quotes == {}
    assert network_calls == 2  # Did NOT call network! Duplicate requests prevented!

    # 4. Advance time past cooldown -> HALF_OPEN
    current_time += 10.5
    assert cb.state == CircuitState.HALF_OPEN

    # 5. Restore network: next call succeeds as canary probe
    def mock_get_success(*args, **kwargs):
        nonlocal network_calls
        network_calls += 1
        return DummyResponse(
            200,
            {
                "status": "success",
                "data": {
                    "NSE_EQ|INE154A01025": {"last_price": 260.50},
                },
            },
        )

    monkeypatch.setattr(mock_session, "get", mock_get_success)

    # Recovery probe executed
    quotes = feed.fetch_quotes(["ITC"])
    assert quotes == {"ITC": 260.50}
    assert network_calls == 3
    # Circuit recovered to CLOSED without restart!
    assert cb.state == CircuitState.CLOSED
    assert feed.healthy is True
    assert feed.last_error is None


def test_dashboard_reflects_circuit_breaker_states_and_guidance() -> None:
    """Dashboard read model accurately distinguishes OPEN, HALF_OPEN (RECOVERING), and CONNECTED."""
    now = datetime(2026, 10, 26, 5, 0, 0, tzinfo=timezone.utc)

    # 1. Circuit OPEN: feed_status is CIRCUIT_OPEN, price is UNVERIFIED_FALLBACK
    open_market = {
        "symbol": "ITC",
        "price": 259.0,
        "status": "FEED_ERROR: Circuit breaker OPEN: DNS_RESOLUTION_FAILURE",
        "metadata": {
            "provider_health": {
                "healthy": False,
                "circuit_state": "OPEN",
                "error_category": "DNS_RESOLUTION_FAILURE",
                "operational_guidance": "External DNS resolution failed. Check /etc/resolv.conf.",
            },
            "freshness_state": "UNAVAILABLE",
        },
    }
    state_open = build_market_dashboard(market=open_market, now=now)
    assert state_open.feed_status == "CIRCUIT_OPEN"
    assert state_open.freshness_state == "UNAVAILABLE"
    assert state_open.price_status == "UNVERIFIED_FALLBACK"
    assert any("Circuit breaker OPEN (DNS_RESOLUTION_FAILURE)" in r for r in state_open.diagnostic_reasons)
    assert any("Check /etc/resolv.conf" in r for r in state_open.diagnostic_reasons)

    # 2. Circuit HALF_OPEN: feed_status is RECOVERING
    recovering_market = {
        "symbol": "ITC",
        "price": 259.0,
        "status": "FEED_ERROR: Circuit breaker HALF_OPEN (probing recovery)",
        "metadata": {
            "provider_health": {
                "healthy": False,
                "circuit_state": "HALF_OPEN",
                "error_category": "DNS_RESOLUTION_FAILURE",
            },
            "freshness_state": "UNAVAILABLE",
        },
    }
    state_rec = build_market_dashboard(market=recovering_market, now=now)
    assert state_rec.feed_status == "RECOVERING"
    assert state_rec.freshness_state == "UNAVAILABLE"
    assert state_rec.price_status == "UNVERIFIED_FALLBACK"
    assert any("Circuit breaker HALF_OPEN" in r for r in state_rec.diagnostic_reasons)

    # 3. Recovered CLOSED: feed_status is CONNECTED
    closed_market = {
        "symbol": "ITC",
        "price": 260.5,
        "status": "LIVE_MARKET_OBSERVED",
        "candle_time": now.isoformat(),
        "metadata": {
            "provider_health": {
                "healthy": True,
                "circuit_state": "CLOSED",
            },
            "freshness_state": "LIVE",
        },
    }
    state_closed = build_market_dashboard(market=closed_market, now=now)
    assert state_closed.feed_status == "CONNECTED"
    assert state_closed.freshness_state == "LIVE"
    assert state_closed.price_status == "VERIFIED_LIVE"


def test_secrets_never_exposed_in_diagnostics_or_errors() -> None:
    """Access tokens, API keys, and bearer tokens are strictly redacted from all error messages."""
    secret = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.secretpayload.signature12345"
    err_text = f"ConnectionError to https://api.upstox.com with Bearer {secret} failed"
    diag = classify_connectivity_error(err_text)

    assert secret not in diag.summary
    assert secret not in diag.actionable_guidance
    assert secret not in diag.original_error
    assert "***REDACTED" in diag.original_error


def test_risk_panel_feed_error_circuit_open_diagnostics() -> None:
    """Risk dashboard read model preserves explicit unavailable/unknown states during circuit breaker OPEN."""
    from desktop.read_models import build_risk_panel

    raw_err = (
        "Feed error: Circuit breaker OPEN: ConnectionError: HTTPSConnectionPool(host='api.upstox.com', port=443): "
        "Max retries exceeded with url: /v3/historical-candle/NSE_EQ%7CINE002A01018/minutes/5/2026-10-26/2026-10-19 "
        "(Caused by NameResolutionError(\"HTTPSConnection(host='api.upstox.com', port=443): Failed to resolve 'api.upstox.com' "
        "([Errno -3] Temporary failure in name resolution)\"))"
    )

    risk_dict = {
        "status": "WAIT",
        "reason": raw_err,
        "exposure": None,
        "daily_loss": None,
        "kill_switch": "UNKNOWN",
        "provider_health": {
            "healthy": False,
            "circuit_state": "OPEN",
            "consecutive_failures": 3,
        },
        "last_successful_update": "2026-10-23T12:05:00+05:30",
        "data_freshness": "UNAVAILABLE",
    }

    panel = build_risk_panel(risk_dict, safety={"status": "LOCKED", "decision": "OBSERVATION_ONLY"})

    assert panel.status == "WAIT"
    # Never fabricate values!
    assert panel.exposure is None
    assert panel.daily_loss is None
    assert panel.kill_switch == "UNKNOWN"
    assert panel.safety_state == "LOCKED"
    assert panel.authority == "RISK_ENGINE"
    assert panel.recovery_status == "OPEN (FAIL_CLOSED)"
    assert panel.data_freshness == "UNAVAILABLE"
    assert panel.last_successful_update == "2026-10-23T12:05:00+05:30"

    # Reason is formatted concisely rather than overflowing with raw urllib3 traceback
    assert "DNS_RESOLUTION_FAILURE" in str(panel.rejection_reason)
    assert "DNS resolution failure" in str(panel.rejection_reason)
    assert "HTTPSConnectionPool" not in str(panel.rejection_reason)

    # Diagnostic details include actionable guidance
    diag = panel.diagnostic_details
    assert diag.get("category") == "DNS_RESOLUTION_FAILURE"
    assert diag.get("is_external_infrastructure") is True
    assert "resolv.conf" in diag.get("actionable_guidance", "")


def test_risk_panel_never_fabricates_exposure_or_kill_switch() -> None:
    """Missing or None risk inputs fail closed and must not fabricate zero balances or safe kill-switch."""
    from desktop.read_models import build_risk_panel

    empty_panel = build_risk_panel({})
    assert empty_panel.status == "UNKNOWN"
    assert empty_panel.exposure is None
    assert empty_panel.daily_loss is None
    assert empty_panel.kill_switch == "UNKNOWN"
    assert empty_panel.safety_state == "LOCKED"
    assert empty_panel.authority == "RISK_ENGINE"

    none_panel = build_risk_panel(None)
    assert none_panel.status == "UNKNOWN"
    assert none_panel.exposure is None
    assert none_panel.daily_loss is None
    assert none_panel.kill_switch == "UNKNOWN"
    assert none_panel.safety_state == "LOCKED"





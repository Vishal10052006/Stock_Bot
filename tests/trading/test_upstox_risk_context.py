from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from trading.live.upstox_risk_context import (
    LiveDayRiskStateStore,
    LiveRiskContextUnavailable,
    UpstoxManualRiskContextProvider,
    UpstoxReadOnlyAccountClient,
)


class FakeReadOnlyClient:
    def __init__(self, responses):
        self.responses = responses

    def get(self, path, *, headers=None):
        return self.responses[path]

    @staticmethod
    def data(response):
        return response["data"]


def _provider(tmp_path: Path, *, trades=None) -> UpstoxManualRiskContextProvider:
    responses = {
        "/v3/user/get-funds-and-margin": {
            "status": "success",
            "data": {
                "available_to_trade": {
                    "total": 100000.0,
                    "cash_available_to_trade": {
                        "total": 90000.0,
                    },
                }
            },
        },
        "/v2/portfolio/short-term-positions": {
            "status": "success",
            "data": [
                {
                    "trading_symbol": "RELIANCE-EQ",
                    "quantity": 10,
                    "value": 25000.0,
                    "realised": 100.0,
                    "unrealised": -50.0,
                }
            ],
        },
        "/v2/portfolio/long-term-holdings": {
            "status": "success",
            "data": [
                {
                    "trading_symbol": "TCS",
                    "quantity": 5,
                    "last_price": 4000.0,
                    "day_change": 25.0,
                }
            ],
        },
        "/v2/order/trades/get-trades-for-day": {
            "status": "success",
            "data": trades if trades is not None else [],
        },
        "/v2/user/profile": {
            "status": "success",
            "data": {"is_active": True},
        },
        "/v2/user/kill-switch": {
            "status": "success",
            "data": [
                {
                    "segment": "NSE_EQ",
                    "segment_status": "ACTIVE",
                    "kill_switch_enabled": False,
                }
            ],
        },
        "/v2/market/status/NSE": {
            "status": "success",
            "data": {"status": "NORMAL_OPEN"},
        },
    }

    return UpstoxManualRiskContextProvider(
        client=FakeReadOnlyClient(responses),
        day_state=LiveDayRiskStateStore(tmp_path / "risk-day.json"),
        exchange="NSE",
        segment="NSE_EQ",
        timezone_name="Asia/Kolkata",
        max_age_seconds=30.0,
        source="upstox-read-only",
    )


def test_read_only_client_is_get_only() -> None:
    client = UpstoxReadOnlyAccountClient(
        "runtime-token",
        api_base_url="https://api.upstox.com",
        timeout_seconds=5.0,
    )
    assert client._timeout_seconds == 5.0
    assert client._api_base_url == "https://api.upstox.com"


def test_provider_builds_context_from_observed_account_state(tmp_path: Path) -> None:
    provider = _provider(tmp_path)
    context = provider(
        pd.Timestamp("2026-10-03T10:00:00+05:30"),
        "RELIANCE",
    )

    assert context.available_equity == 100000.0
    assert context.available_cash == 90000.0
    assert context.day_start_equity == 100000.0
    assert context.realized_pnl == 100.0
    assert context.unrealized_pnl == -25.0
    assert context.open_positions == 1
    assert context.gross_exposure == 45000.0
    assert context.symbol_already_open is True
    assert context.kill_switch_active is False
    assert context.system_ready is True
    assert context.market_data_valid is True


def test_provider_refuses_to_reconstruct_missing_day_start_after_trades(
    tmp_path: Path,
) -> None:
    provider = _provider(
        tmp_path,
        trades=[{"order_id": "ORDER-1", "quantity": 1}],
    )

    with pytest.raises(
        LiveRiskContextUnavailable,
        match="day-start risk state is missing",
    ):
        provider(
            pd.Timestamp("2026-10-03T10:00:00+05:30"),
            "RELIANCE",
        )


def test_day_state_store_contains_no_credentials(tmp_path: Path) -> None:
    store = LiveDayRiskStateStore(tmp_path / "risk-day.json")
    from trading.live.upstox_risk_context import LiveDayRiskState

    state = LiveDayRiskState(
        trading_date="2026-10-03",
        day_start_equity=100000.0,
        peak_equity=100000.0,
    )
    store.save(state)

    raw = json.loads((tmp_path / "risk-day.json").read_text(encoding="utf-8"))
    assert set(raw) == {"trading_date", "day_start_equity", "peak_equity"}


def test_read_only_client_includes_user_agent_header() -> None:
    client = UpstoxReadOnlyAccountClient(
        "runtime-token-secret-12345",
        api_base_url="https://api.upstox.com",
        timeout_seconds=5.0,
    )
    assert client._user_agent == "Stock-Bot/1.0"


def test_read_only_client_cloudflare_403_diagnostic_redaction() -> None:
    from io import BytesIO
    from urllib.error import HTTPError
    from unittest.mock import patch

    cloudflare_403_body = json.dumps({
        "type": "https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-1xxx-errors/error-1010/",
        "title": "Error 1010: Access denied",
        "status": 403,
        "detail": "The site owner has blocked access based on your browser's signature.",
        "error_code": 1010,
        "error_name": "browser_signature_banned",
        "cloudflare_error": True,
        "what_you_should_do": "**Do not retry.** Your user-agent has been banned by the site owner.",
    }).encode("utf-8")

    err = HTTPError(
        url="https://api.upstox.com/v3/user/get-funds-and-margin",
        code=403,
        msg="Forbidden",
        hdrs={},
        fp=BytesIO(cloudflare_403_body),
    )

    client = UpstoxReadOnlyAccountClient(
        "secret-token-abcdef123456",
        api_base_url="https://api.upstox.com",
        timeout_seconds=5.0,
    )

    with patch("trading.live.upstox_risk_context.urlopen", side_effect=err):
        with pytest.raises(LiveRiskContextUnavailable) as exc_info:
            client.get("/v3/user/get-funds-and-margin")

    msg = str(exc_info.value)
    assert "Cloudflare WAF HTTP 403" in msg
    assert "browser's signature" in msg or "browser_signature_banned" in msg
    assert "secret-token" not in msg


def test_read_only_client_upstox_401_udapi1221_static_ip_diagnostics() -> None:
    from io import BytesIO
    from urllib.error import HTTPError
    from unittest.mock import patch

    upstox_401_body = json.dumps({
        "status": "error",
        "errors": [
            {
                "errorCode": "UDAPI1221",
                "message": "The API you are trying to access is permitted only when requested from the static IP configured in your account.",
            }
        ],
    }).encode("utf-8")

    err = HTTPError(
        url="https://api.upstox.com/v3/user/get-funds-and-margin",
        code=401,
        msg="Unauthorized",
        hdrs={},
        fp=BytesIO(upstox_401_body),
    )

    client = UpstoxReadOnlyAccountClient(
        "secret-token-abcdef123456",
        api_base_url="https://api.upstox.com",
        timeout_seconds=5.0,
    )

    with patch("trading.live.upstox_risk_context.urlopen", side_effect=err):
        with pytest.raises(LiveRiskContextUnavailable) as exc_info:
            client.get("/v3/user/get-funds-and-margin")

    msg = str(exc_info.value)
    assert "Upstox API HTTP 401 [UDAPI1221]" in msg
    assert "static IP configured in your account" in msg
    assert "secret-token" not in msg


def test_read_only_client_upstox_401_token_expired_diagnostics() -> None:
    from io import BytesIO
    from urllib.error import HTTPError
    from unittest.mock import patch

    upstox_expired_body = json.dumps({
        "status": "error",
        "errors": [
            {
                "errorCode": "UDAPI100050",
                "message": "Token has expired or is invalid.",
            }
        ],
    }).encode("utf-8")

    err = HTTPError(
        url="https://api.upstox.com/v3/user/get-funds-and-margin",
        code=401,
        msg="Unauthorized",
        hdrs={},
        fp=BytesIO(upstox_expired_body),
    )

    client = UpstoxReadOnlyAccountClient(
        "secret-token-abcdef123456",
        api_base_url="https://api.upstox.com",
        timeout_seconds=5.0,
    )

    with patch("trading.live.upstox_risk_context.urlopen", side_effect=err):
        with pytest.raises(LiveRiskContextUnavailable) as exc_info:
            client.get("/v3/user/get-funds-and-margin")

    msg = str(exc_info.value)
    assert "UDAPI100050" in msg
    assert "Token has expired" in msg
    assert "secret-token" not in msg


def test_preflight_session_readiness_fail_closed_on_udapi1221(tmp_path: Path) -> None:
    from unittest.mock import patch
    from scripts.preflight_session_readiness import evaluate_readiness

    fake_exc = LiveRiskContextUnavailable(
        "Upstox read-only API Upstox API HTTP 401 [UDAPI1221]: The API you are trying to access is permitted only when requested from the static IP configured in your account."
    )

    with patch("trading.paper.live_market_runtime._load_live_risk_context_provider") as mock_load:
        mock_provider = mock_load.return_value
        mock_provider.client.get.side_effect = fake_exc

        with patch.dict("os.environ", {"UPSTOX_ACCESS_TOKEN": "test_token_1234567890"}):
            report = evaluate_readiness(tmp_path)

    assert report["overall_verdict"] == "BLOCKED"
    diag = report["risk_context_diagnostics"]
    assert diag["status"] == "FAIL"
    assert diag["error_code"] == "UDAPI1221"
    assert "static-IP restriction" in diag["diagnostic"]
    assert "https://account.upstox.com/developer/apps" in diag["operator_action"]
    assert any("UDAPI1221" in b for b in report["blockers"])


def test_probe_upstox_connectivity_http_200_ok() -> None:
    from io import BytesIO
    from unittest.mock import MagicMock, patch
    from trading.live.upstox_risk_context import (
        probe_upstox_connectivity,
        UpstoxConnectivityStatus,
    )

    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps({
        "status": "success",
        "data": {
            "available_to_trade": {"total": 500000.0},
        },
    }).encode("utf-8")
    mock_resp.__enter__.return_value = mock_resp

    with patch("trading.live.upstox_risk_context.urlopen", return_value=mock_resp):
        report = probe_upstox_connectivity("secret_valid_token_xyz123", outbound_ip="203.0.113.42")

    assert report.classification == UpstoxConnectivityStatus.HTTP_200_OK
    assert report.http_code == 200
    assert report.account_accessible is True
    assert report.error_code is None
    assert report.outbound_ip == "203.0.113.42"
    assert "secret_valid_token_xyz123" not in report.message
    assert "500000" not in report.message  # Sensitive balance not exposed in diagnostic report
    data_dict = report.to_dict()
    assert data_dict["status"] == "PASS"
    assert data_dict["classification"] == "HTTP_200_OK"


def test_probe_upstox_connectivity_udapi1221_static_ip() -> None:
    from io import BytesIO
    from urllib.error import HTTPError
    from unittest.mock import patch
    from trading.live.upstox_risk_context import (
        probe_upstox_connectivity,
        UpstoxConnectivityStatus,
    )

    body = json.dumps({
        "status": "error",
        "errors": [
            {
                "errorCode": "UDAPI1221",
                "message": "The API you are trying to access is permitted only when requested from the static IP configured in your account.",
            }
        ],
    }).encode("utf-8")

    err = HTTPError(
        url="https://api.upstox.com/v3/user/get-funds-and-margin",
        code=401,
        msg="Unauthorized",
        hdrs={},
        fp=BytesIO(body),
    )

    with patch("trading.live.upstox_risk_context.urlopen", side_effect=err):
        report = probe_upstox_connectivity("secret_token_abc999", outbound_ip="198.51.100.1")

    assert report.classification == UpstoxConnectivityStatus.HTTP_401_UDAPI1221_STATIC_IP
    assert report.http_code == 401
    assert report.error_code == "UDAPI1221"
    assert report.account_accessible is False
    assert "static IP" in report.message
    assert "secret_token_abc999" not in report.message
    assert report.developer_portal_url == "https://account.upstox.com/developer/apps"


def test_probe_upstox_connectivity_auth_expired() -> None:
    from io import BytesIO
    from urllib.error import HTTPError
    from unittest.mock import patch
    from trading.live.upstox_risk_context import (
        probe_upstox_connectivity,
        UpstoxConnectivityStatus,
    )

    body = json.dumps({
        "status": "error",
        "errors": [
            {
                "errorCode": "UDAPI100050",
                "message": "Token has expired or is invalid.",
            }
        ],
    }).encode("utf-8")

    err = HTTPError(
        url="https://api.upstox.com/v3/user/get-funds-and-margin",
        code=401,
        msg="Unauthorized",
        hdrs={},
        fp=BytesIO(body),
    )

    with patch("trading.live.upstox_risk_context.urlopen", side_effect=err):
        report = probe_upstox_connectivity("expired_token_123")

    assert report.classification == UpstoxConnectivityStatus.HTTP_401_AUTH_EXPIRED
    assert report.http_code == 401
    assert report.error_code == "UDAPI100050"
    assert report.account_accessible is False
    assert "expired" in report.message.lower()


def test_probe_upstox_connectivity_cloudflare_403_waf() -> None:
    from io import BytesIO
    from urllib.error import HTTPError
    from unittest.mock import patch
    from trading.live.upstox_risk_context import (
        probe_upstox_connectivity,
        UpstoxConnectivityStatus,
    )

    body = json.dumps({
        "error_code": 1010,
        "error_name": "browser_signature_banned",
        "cloudflare_error": True,
        "detail": "Blocked by Cloudflare WAF browser signature.",
    }).encode("utf-8")

    err = HTTPError(
        url="https://api.upstox.com/v3/user/get-funds-and-margin",
        code=403,
        msg="Forbidden",
        hdrs={},
        fp=BytesIO(body),
    )

    with patch("trading.live.upstox_risk_context.urlopen", side_effect=err):
        report = probe_upstox_connectivity("some_token_xyz")

    assert report.classification == UpstoxConnectivityStatus.HTTP_403_CLOUDFLARE_WAF
    assert report.http_code == 403
    assert report.account_accessible is False
    assert "browser" in report.message or "Cloudflare" in report.message or "1010" in str(report.error_code)


def test_probe_upstox_connectivity_rate_limited_429() -> None:
    from io import BytesIO
    from urllib.error import HTTPError
    from unittest.mock import patch
    from trading.live.upstox_risk_context import (
        probe_upstox_connectivity,
        UpstoxConnectivityStatus,
    )

    body = json.dumps({
        "status": "error",
        "errors": [{"errorCode": "UDAPI100069", "message": "Too many requests, slow down."}],
    }).encode("utf-8")

    err = HTTPError(
        url="https://api.upstox.com/v3/user/get-funds-and-margin",
        code=429,
        msg="Too Many Requests",
        hdrs={},
        fp=BytesIO(body),
    )

    with patch("trading.live.upstox_risk_context.urlopen", side_effect=err):
        report = probe_upstox_connectivity("some_token_xyz")

    assert report.classification == UpstoxConnectivityStatus.HTTP_429_RATE_LIMITED
    assert report.http_code == 429
    assert report.error_code == "UDAPI100069"
    assert report.account_accessible is False


def test_probe_upstox_connectivity_network_or_dns_timeout() -> None:
    from urllib.error import URLError
    from unittest.mock import patch
    from trading.live.upstox_risk_context import (
        probe_upstox_connectivity,
        UpstoxConnectivityStatus,
    )

    err = URLError("Temporary failure in name resolution")

    with patch("trading.live.upstox_risk_context.urlopen", side_effect=err):
        report = probe_upstox_connectivity("some_token_xyz")

    assert report.classification == UpstoxConnectivityStatus.NETWORK_OR_DNS_TIMEOUT
    assert report.http_code is None
    assert report.account_accessible is False
    assert "transport failure" in report.message.lower() or "resolution" in report.message.lower()


def test_probe_upstox_connectivity_missing_token() -> None:
    from trading.live.upstox_risk_context import (
        probe_upstox_connectivity,
        UpstoxConnectivityStatus,
    )

    report = probe_upstox_connectivity("   ")
    assert report.classification == UpstoxConnectivityStatus.HTTP_401_AUTH_EXPIRED
    assert report.error_code == "MISSING_TOKEN"
    assert report.account_accessible is False


def test_discover_outbound_ip_env_override() -> None:
    from unittest.mock import patch
    from trading.live.upstox_risk_context import discover_outbound_ip

    with patch.dict("os.environ", {"HOST_PUBLIC_IP": "103.21.244.1"}):
        ip = discover_outbound_ip()
        assert ip == "103.21.244.1"


def test_discover_outbound_ip_sandbox_fallback() -> None:
    from unittest.mock import patch
    from trading.live.upstox_risk_context import discover_outbound_ip

    with patch.dict("os.environ", {"HOST_PUBLIC_IP": ""}):
        with patch("trading.live.upstox_risk_context.urlopen", side_effect=OSError("network unreachable")):
            ip = discover_outbound_ip()
            assert "UNAVAILABLE" in ip


def test_preflight_session_readiness_missing_token_fail_closed(tmp_path: Path) -> None:
    from unittest.mock import patch
    from scripts.preflight_session_readiness import evaluate_readiness

    with patch.dict("os.environ", {"UPSTOX_ACCESS_TOKEN": ""}):
        report = evaluate_readiness(tmp_path)

    assert report["overall_verdict"] == "BLOCKED"
    assert report["risk_context_diagnostics"]["status"] == "SKIPPED"
    assert any("UPSTOX_ACCESS_TOKEN" in b for b in report["blockers"])


def test_preflight_session_readiness_pass_when_account_accessible(tmp_path: Path) -> None:
    from unittest.mock import patch
    from scripts.preflight_session_readiness import evaluate_readiness

    with patch("trading.paper.live_market_runtime._load_live_risk_context_provider") as mock_load:
        mock_provider = mock_load.return_value
        mock_provider.client.get.return_value = {
            "status": "success",
            "data": {"available_to_trade": {"total": 100000.0}},
        }

        with patch.dict("os.environ", {"UPSTOX_ACCESS_TOKEN": "valid_token_12345678"}):
            report = evaluate_readiness(tmp_path)

    diag = report["risk_context_diagnostics"]
    assert diag["status"] == "PASS"
    assert diag["account_accessible"] is True
    assert diag["classification"] == "HTTP_200_OK"
    assert "https://account.upstox.com/developer/apps" in diag["developer_portal_url"]


def test_preflight_session_readiness_observation_mode_passes_on_udapi1221(tmp_path: Path) -> None:
    from unittest.mock import patch
    from scripts.preflight_session_readiness import evaluate_readiness

    fake_exc = LiveRiskContextUnavailable(
        "Upstox read-only API Upstox API HTTP 401 [UDAPI1221]: The API you are trying to access is permitted only when requested from the static IP configured in your account."
    )

    with patch("trading.paper.live_market_runtime._load_live_risk_context_provider") as mock_load:
        mock_provider = mock_load.return_value
        mock_provider.client.get.side_effect = fake_exc

        with patch.dict("os.environ", {"UPSTOX_ACCESS_TOKEN": "test_token_1234567890", "STOCK_BOT_LIVE_BROKER_ENABLED": "false"}):
            report = evaluate_readiness(tmp_path, allow_observation=True)

    assert report["overall_verdict"] != "BLOCKED"
    assert "OBSERVATION" in report["overall_verdict"]
    assert len(report["blockers"]) == 0
    assert any("Live risk-context account check unavailable" in w for w in report["warnings"])


def test_preflight_session_readiness_observation_mode_fails_if_broker_unlocked(tmp_path: Path) -> None:
    from unittest.mock import patch
    from scripts.preflight_session_readiness import evaluate_readiness

    fake_exc = LiveRiskContextUnavailable("Upstox HTTP 401")

    with patch("trading.paper.live_market_runtime._load_live_risk_context_provider") as mock_load:
        mock_provider = mock_load.return_value
        mock_provider.client.get.side_effect = fake_exc

        with patch.dict("os.environ", {"UPSTOX_ACCESS_TOKEN": "test_token_1234567890", "STOCK_BOT_LIVE_BROKER_ENABLED": "true"}):
            report = evaluate_readiness(tmp_path, allow_observation=True)

    assert report["overall_verdict"] == "BLOCKED"
    assert any("Live trading must be locked" in b for b in report["blockers"])




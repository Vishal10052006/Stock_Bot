"""Unit tests for the Authoritative Premarket Readiness Checker."""

from datetime import date
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from scripts.check_premarket_readiness import (
    PremarketReadinessReport,
    check_dns_resolution,
    check_sqlite_integrity,
    evaluate_premarket_readiness,
)
from trading.live.upstox_risk_context import UpstoxConnectivityReport, UpstoxConnectivityStatus


def test_sqlite_integrity_absent_and_valid(tmp_path: Path) -> None:
    # Absent database is non-blocking (optional runtime db)
    absent_db = tmp_path / "nonexistent.db"
    ok, res = check_sqlite_integrity(absent_db)
    assert ok is True
    assert res == "ABSENT_NOT_REQUIRED"

    # Valid database
    valid_db = tmp_path / "test.db"
    import sqlite3
    with sqlite3.connect(valid_db) as conn:
        conn.execute("CREATE TABLE foo (id INT);")
    ok, res = check_sqlite_integrity(valid_db)
    assert ok is True
    assert res == "ok"


def test_broker_unlocked_triggers_critical_blocker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
    report = evaluate_premarket_readiness()
    assert report.broker_locked is False
    assert report.overall_verdict == "BLOCKED"
    assert any("CRITICAL SECURITY INVARIANT" in b for b in report.blockers)


def test_udapi1221_triggers_blocked_with_operator_guidance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false")
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "mock_token_123")
    monkeypatch.setenv("HOST_PUBLIC_IP", "152.58.86.12")

    mock_report = UpstoxConnectivityReport(
        classification=UpstoxConnectivityStatus.HTTP_401_UDAPI1221_STATIC_IP,
        http_code=401,
        endpoint="/v3/feed/market-data-feed/authorize",
        error_code="UDAPI1221",
        message="The API you are trying to access is permitted only when requested from the static IP configured in your account.",
        timestamp="2026-11-23T09:00:00Z",
        outbound_ip="152.58.86.12",
        account_accessible=False,
    )

    with patch("scripts.check_premarket_readiness.check_dns_resolution", return_value=(True, "RESOLVED: 104.18.40.77")), \
         patch("scripts.check_premarket_readiness.probe_upstox_connectivity", return_value=mock_report):
        report = evaluate_premarket_readiness(target_date=date(2026, 11, 23))

        assert report.overall_verdict == "BLOCKED"
        assert any("UDAPI1221" in b for b in report.blockers)
        # Verify operator action is provided
        upstox_check = next(c for c in report.checks if c.name == "upstox_authorization")
        assert upstox_check.operator_action is not None
        assert "152.58.86.12" in upstox_check.operator_action
        assert "https://account.upstox.com/developer/apps" in upstox_check.operator_action


def test_optimal_premarket_window_returns_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false")
    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "valid_test_token")
    monkeypatch.setenv("HOST_PUBLIC_IP", "103.21.244.2")

    mock_report = UpstoxConnectivityReport(
        classification=UpstoxConnectivityStatus.HTTP_200_OK,
        http_code=200,
        endpoint="/v3/feed/market-data-feed/authorize",
        error_code=None,
        message="Upstox read-only API access verified successfully",
        timestamp="2026-11-23T08:45:00Z",
        outbound_ip="103.21.244.2",
        account_accessible=True,
    )

    with patch("scripts.check_premarket_readiness.check_dns_resolution", return_value=(True, "RESOLVED: 104.18.40.77")), \
         patch("scripts.check_premarket_readiness.probe_upstox_connectivity", return_value=mock_report), \
         patch("scripts.check_premarket_readiness.os.kill", return_value=None), \
         patch("pathlib.Path.exists", return_value=True), \
         patch("pathlib.Path.read_text", return_value="2302"):
        report = evaluate_premarket_readiness(target_date=date(2026, 11, 23))
        assert report.broker_locked is True
        upstox_check = next(c for c in report.checks if c.name == "upstox_authorization")
        assert upstox_check.status == "PASS"
        assert upstox_check.operator_action is None

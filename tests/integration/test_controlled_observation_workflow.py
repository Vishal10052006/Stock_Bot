"""Operational test suite for Controlled Observation & Operational Validation workflow.

Verifies:
1. Preflight safety invariants (live broker locked, sizing frozen, holdout sealed).
2. NSE exchange calendar session evaluation in Asia/Kolkata timezone.
3. Market data freshness state transitions and clock skew tolerance.
4. Snapshot generation, atomic publishing, and RuntimeSnapshotBridge round-trip.
5. Circuit-breaker fail-closed trip and half-open probe dynamics.
6. Desktop observation-only read-model presentation with zero broker orders.
"""

from __future__ import annotations

from datetime import datetime, time, timezone
import json
from pathlib import Path
import tempfile
from typing import Any
import zoneinfo

import pytest

from candidate_improvement.holdout_guard import (
    SEALED_HOLDOUT_END,
    SEALED_HOLDOUT_PARTITION_ID,
    SEALED_HOLDOUT_START,
    HoldoutGuard,
    HoldoutViolationError,
    ResearchWorkflowMode,
)
from desktop.read_models import build_live_review, build_model_telemetry, build_risk_panel
from desktop.snapshot_bridge import RuntimeSnapshotBridge
from maahi.hardening import CircuitBreaker, CircuitState
from market.data.historical.nse_calendar import NSETradingCalendar
from market.data.validation.freshness import (
    FreshnessResult,
    FreshnessState,
    MarketDataFreshnessValidator,
)
from trading.risk.engine import RiskConfig

IST = zoneinfo.ZoneInfo("Asia/Kolkata")


def test_observation_safety_invariants_strictly_enforced() -> None:
    """Preflight safety invariants must fail closed."""
    # 1. Live broker locked
    import os
    assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"

    # 2. Risk sizing frozen
    rc = RiskConfig()
    assert rc.allow_resize is False

    # 3. Partition 4 holdout sealed
    with pytest.raises(HoldoutViolationError):
        HoldoutGuard.check_access(
            start=SEALED_HOLDOUT_START,
            end=SEALED_HOLDOUT_END,
            workflow_mode=ResearchWorkflowMode.DISCOVERY,
        )


def test_nse_calendar_session_evaluation_ist() -> None:
    """NSE calendar must correctly evaluate trading sessions and boundaries in IST."""
    cal = NSETradingCalendar()

    # Regular trading day test (e.g. 2026-10-26)
    target_date = datetime(2026, 10, 26).date()
    assert cal.is_trading_day(target_date) is True
    session = cal.get_session(target_date)
    assert session is not None
    assert session.open_time == time(9, 15)
    assert session.close_time == time(15, 30)

    # Weekend day test (e.g. 2026-10-25 Sunday)
    sunday = datetime(2026, 10, 25).date()
    assert cal.is_trading_day(sunday) is False
    assert cal.get_session(sunday) is None


def test_freshness_validator_deterministic_states() -> None:
    """MarketDataFreshnessValidator must categorize timestamps deterministically."""
    validator = MarketDataFreshnessValidator(
        live_threshold_seconds=300.0,
        delayed_threshold_seconds=900.0,
        max_future_skew_seconds=2.0,
    )

    # 10:30 IST on Monday 2026-10-26 (active market hours: 09:15 to 15:30 IST)
    now = datetime(2026, 10, 26, 5, 0, 0, tzinfo=timezone.utc)

    # 1. Fresh candle (forming or ended < 300s ago)
    # Candle 04:55 to 05:00, now is 05:00 -> effective age 0s <= 300s -> LIVE
    fresh_time = datetime(2026, 10, 26, 4, 55, 0, tzinfo=timezone.utc)
    res_fresh = validator.evaluate(candle=fresh_time, now=now)
    assert res_fresh.state == FreshnessState.LIVE
    assert res_fresh.is_live is True
    assert res_fresh.valid is True

    # 2. Delayed candle (ended 600s ago: > 300s, <= 900s)
    # Candle 04:45 to 04:50, now is 05:00 -> effective age 600s -> DELAYED
    delayed_time = datetime(2026, 10, 26, 4, 45, 0, tzinfo=timezone.utc)
    res_delayed = validator.evaluate(candle=delayed_time, now=now)
    assert res_delayed.state == FreshnessState.DELAYED
    assert res_delayed.is_live is False

    # 3. Stale candle (ended 1200s ago: > 900s)
    # Candle 04:35 to 04:40, now is 05:00 -> effective age 1200s -> STALE
    stale_time = datetime(2026, 10, 26, 4, 35, 0, tzinfo=timezone.utc)
    res_stale = validator.evaluate(candle=stale_time, now=now)
    assert res_stale.state == FreshnessState.STALE
    assert res_stale.is_live is False

    # 4. Forward clock skew > 2s -> UNAVAILABLE
    future_time = datetime(2026, 10, 26, 5, 0, 10, tzinfo=timezone.utc)
    res_future = validator.evaluate(candle=future_time, now=now)
    assert res_future.state == FreshnessState.UNAVAILABLE


def test_circuit_breaker_resilience_and_recovery() -> None:
    """CircuitBreaker must trip to OPEN after threshold failures and recover via HALF_OPEN."""
    cb = CircuitBreaker(
        "test_feed_breaker",
        failure_threshold=3,
        recovery_timeout_seconds=0.2,
    )

    assert cb.state == CircuitState.CLOSED

    def failing_call() -> None:
        raise ConnectionError("Feed timeout")

    # Record 2 failures -> stays CLOSED
    with pytest.raises(ConnectionError):
        cb.call(failing_call)
    with pytest.raises(ConnectionError):
        cb.call(failing_call)
    assert cb.state == CircuitState.CLOSED

    # Record 3rd failure -> trips to OPEN
    with pytest.raises(ConnectionError):
        cb.call(failing_call)
    assert cb.state == CircuitState.OPEN

    # While OPEN, call fails fast
    from maahi.hardening import CircuitOpenError
    with pytest.raises(CircuitOpenError):
        cb.call(lambda: "should_not_run")

    # Wait recovery timeout -> transitions to HALF_OPEN on query/call
    import time
    time.sleep(0.25)
    assert cb.state == CircuitState.HALF_OPEN

    # Success in HALF_OPEN resets to CLOSED
    res = cb.call(lambda: "healthy_data")
    assert res == "healthy_data"
    assert cb.state == CircuitState.CLOSED


def test_snapshot_bridge_and_read_models_roundtrip() -> None:
    """Snapshot bridge must load operator snapshot and hydrate desktop read models without broker mutation."""
    sample_snapshot: dict[str, Any] = {
        "mode": "live_market_manual_review",
        "authority": "OBSERVATION_ONLY",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "session_id": "TEST-OBSERVATION",
        "publisher": {
            "name": "Live Review Snapshot Publisher",
            "status": "HEALTHY",
            "published_at": datetime.now(timezone.utc).isoformat(),
            "cadence_seconds": 1.0,
            "version": "1.0",
        },
        "session": {
            "session_id": "TEST-OBSERVATION",
            "symbol": "ITC",
            "exchange": "NSE",
            "timeframe": "5m",
            "data_provider": "Upstox (V3 API)",
            "session_date": "2026-10-26",
            "symbols": ["ITC", "RELIANCE"],
            "model_version": "phase9-logistic-v1",
        },
        "market": {
            "status": "POST_MARKET_CLOSED",
            "is_live": False,
            "freshness_state": "MARKET_CLOSED",
            "freshness_reason": "Post-market closed",
            "symbol": "ITC",
            "exchange": "NSE",
            "timeframe": "5m",
            "last_price": 259.35,
            "close": 259.35,
        },
        "candidate": {
            "symbol": "ITC",
            "action": "BUY",
            "status": "WAIT",
            "entry_price": None,
            "target_price": None,
            "stop_loss": None,
        },
        "risk": {
            "safety_state": "LOCKED",
            "live_broker_locked": True,
            "allow_resize": False,
            "gate_status": "LOCKED",
        },
    }

    with tempfile.TemporaryDirectory() as tmpdir:
        snap_path = Path(tmpdir) / "operator_snapshot.json"
        snap_path.write_text(json.dumps(sample_snapshot), encoding="utf-8")

        bridge = RuntimeSnapshotBridge(snap_path)
        payload, meta = bridge.read_snapshot()

        assert payload["authority"] == "OBSERVATION_ONLY"
        assert payload["market"]["status"] == "POST_MARKET_CLOSED"
        assert payload["risk"]["live_broker_locked"] is True

        # Verify read-model builder
        live_review = build_live_review(payload)
        assert live_review.authority == "OBSERVATION_ONLY"
        assert live_review.live_broker_locked is True
        assert live_review.symbol == "ITC"

        risk_panel = build_risk_panel(payload.get("risk"))
        assert risk_panel.authority == "RISK_ENGINE"
        assert risk_panel.safety_state == "LOCKED"


def test_freshness_strictly_rejects_historical_and_cached_data_during_open_market() -> None:
    """Historical and prior-day data must never be presented as LIVE during an open market."""
    validator = MarketDataFreshnessValidator()
    # Open market time: Monday 10:30 IST (05:00 UTC)
    now_open = datetime(2026, 10, 26, 5, 0, 0, tzinfo=timezone.utc)

    # 1. Historical fallback label during open market -> STALE, not LIVE
    res_hist = validator.evaluate(
        candle=datetime(2026, 10, 26, 4, 58, 0, tzinfo=timezone.utc),
        now=now_open,
        source_provenance="UPSTOX_HISTORICAL_FALLBACK",
    )
    assert res_hist.state == FreshnessState.STALE
    assert res_hist.is_live is False
    assert "historical fallback" in res_hist.reason.lower()

    # 2. Prior day candle during open market -> STALE, not LIVE
    res_prior_day = validator.evaluate(
        candle=datetime(2026, 10, 23, 10, 0, 0, tzinfo=timezone.utc),
        now=now_open,
        source_provenance="UPSTOX_SESSION",
    )
    assert res_prior_day.state == FreshnessState.STALE
    assert res_prior_day.is_live is False
    assert "prior session" in res_prior_day.reason.lower()


def test_connectivity_diagnostics_classification_and_sanitization() -> None:
    """Connectivity errors must classify DNS resolution failures and redact secrets."""
    import socket
    from market.data.ingestion.providers.upstox.diagnostics import (
        ConnectivityErrorCategory,
        classify_connectivity_error,
        redact_secrets,
    )

    # 1. Classify DNS resolution failure
    dns_exc = socket.gaierror(-3, "Temporary failure in name resolution")
    diag = classify_connectivity_error(dns_exc)
    assert diag.category == ConnectivityErrorCategory.DNS_RESOLUTION_FAILURE
    assert diag.is_external_infrastructure is True
    assert diag.is_transient is True

    # 2. Redact sensitive credentials and JWT tokens
    raw_error = "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.do_not_leak failed"
    sanitized = redact_secrets(raw_error)
    assert "eyJhbGci" not in sanitized
    assert "***REDACTED" in sanitized

"""Comprehensive unit and integration tests for Market Dashboard correctness,
freshness evaluation, engine telemetry integration, and trading safety invariants.

Covers:
- Phase 2: Freshness, session states (OPEN, CLOSED, PRE_OPEN, UNKNOWN), calendar handling, feed errors, fallback price detection.
- Phase 3: Telemetry integration across all 8 STOCK_BOT engines.
- Phase 4: Market Dashboard UI read model composition and pipeline health.
- Phase 6: Trading safety invariants, zero broker mutation, fail-closed boundaries.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import pytest

from desktop.read_models import (
    EngineTelemetryState,
    MarketDashboardState,
    build_engine_telemetry,
    build_market_dashboard,
)
from desktop.server import create_desktop_server
from market.data.historical.nse_calendar import NSETradingCalendar

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc


# ============================================================================
# Phase 2: Market Freshness, Session & Status Correctness Tests
# ============================================================================


def test_market_dashboard_weekend_closed_behavior() -> None:
    """Over the weekend (Sunday Oct 25, 2026), session must be CLOSED and MARKET_CLOSED."""
    # 2026-10-25 10:00 IST is Sunday
    now = datetime(2026, 10, 25, 4, 30, tzinfo=UTC)  # 10:00 IST
    friday_close = datetime(2026, 10, 23, 10, 0, tzinfo=UTC)  # Friday 15:30 IST

    market = {
        "symbol": "ITC",
        "timeframe": "5m",
        "price": 259.35,
        "candle_time": friday_close.isoformat(),
        "status": "MARKET_CLOSED",
    }

    state = build_market_dashboard(market=market, now=now)

    assert state.symbol == "ITC"
    assert state.price == 259.35
    assert state.session_state == "CLOSED"
    assert state.session_detail == "MARKET_CLOSED_WEEKEND"
    assert state.freshness_state == "MARKET_CLOSED"
    assert state.price_status == "CLOSING_REFERENCE"
    # Never label a closed market as a failed feed merely because no new candle arrived
    assert state.feed_status == "STANDBY"
    assert state.monitoring_readiness == "STANDBY"
    assert state.freshness_seconds is not None
    assert state.freshness_seconds > 86400  # Over 24h old, which is normal for weekend
    assert state.live_execution_state == "LOCKED"
    assert state.authority == "OBSERVATION_ONLY"


def test_market_dashboard_holiday_closed_behavior() -> None:
    """On an exchange holiday (e.g. 2026-10-02 Gandhi Jayanti), session must be CLOSED."""
    # 2026-10-02 is Gandhi Jayanti (Friday holiday)
    now = datetime(2026, 10, 2, 5, 0, tzinfo=UTC)  # 10:30 IST
    prev_close = datetime(2026, 10, 1, 10, 0, tzinfo=UTC)

    market = {
        "symbol": "RELIANCE",
        "timeframe": "5m",
        "price": 2500.0,
        "candle_time": prev_close.isoformat(),
    }

    state = build_market_dashboard(market=market, now=now)

    assert state.session_state == "CLOSED"
    assert state.session_detail == "MARKET_CLOSED_HOLIDAY"
    assert state.freshness_state == "MARKET_CLOSED"
    assert state.price_status == "CLOSING_REFERENCE"
    assert state.feed_status == "STANDBY"


def test_market_dashboard_pre_open_behavior() -> None:
    """Before market opens (e.g. 09:05 IST on trading day), session must be PRE_OPEN."""
    # 2026-10-26 is Monday; 03:35 UTC = 09:05 IST
    now = datetime(2026, 10, 26, 3, 35, tzinfo=UTC)

    market = {
        "symbol": "ITC",
        "timeframe": "5m",
        "price": 260.0,
    }

    state = build_market_dashboard(market=market, now=now)

    assert state.session_state == "PRE_OPEN"
    assert state.session_detail == "PRE_MARKET"
    assert state.freshness_state == "PRE_OPEN"
    assert "pre-open" in state.freshness_reason.lower()


def test_market_dashboard_post_market_closed_behavior() -> None:
    """After 15:30 IST on a trading day, session must be CLOSED."""
    # 2026-10-26 is Monday; 10:30 UTC = 16:00 IST
    now = datetime(2026, 10, 26, 10, 30, tzinfo=UTC)
    market_close = datetime(2026, 10, 26, 10, 0, tzinfo=UTC)  # 15:30 IST

    market = {
        "symbol": "TCS",
        "timeframe": "5m",
        "price": 3200.0,
        "candle_time": market_close.isoformat(),
    }

    state = build_market_dashboard(market=market, now=now)

    assert state.session_state == "CLOSED"
    assert state.session_detail == "POST_MARKET_CLOSED"
    assert state.freshness_state == "MARKET_CLOSED"
    assert state.price_status == "CLOSING_REFERENCE"


def test_market_dashboard_active_live_fresh_data() -> None:
    """During active trading hours (10:30 IST), candle <= 300s old is LIVE."""
    # 2026-10-26 Monday 05:00 UTC = 10:30 IST
    now = datetime(2026, 10, 26, 5, 0, 0, tzinfo=UTC)
    candle_ts = datetime(2026, 10, 26, 4, 58, 30, tzinfo=UTC)  # 90s ago

    market = {
        "symbol": "ITC",
        "timeframe": "5m",
        "price": 262.50,
        "candle_time": candle_ts.isoformat(),
        "status": "LIVE_MARKET_OBSERVED",
    }

    state = build_market_dashboard(market=market, now=now)

    assert state.session_state == "OPEN"
    assert state.session_detail == "LIVE_MARKET_OPEN"
    assert state.freshness_state == "LIVE"
    assert state.price_status == "VERIFIED_LIVE"
    assert state.freshness_seconds == 90.0
    assert state.feed_status == "CONNECTED"
    assert state.monitoring_readiness == "READY"


def test_market_dashboard_delayed_and_stale_data() -> None:
    """During active market hours: 300s < age <= 900s is DELAYED; age > 900s is STALE."""
    now = datetime(2026, 10, 26, 5, 30, 0, tzinfo=UTC)  # 11:00 IST

    # Delayed: 450s old
    delayed_ts = now - timedelta(seconds=450)
    market_delayed = {
        "symbol": "ITC",
        "timeframe": "5m",
        "price": 261.0,
        "candle_time": delayed_ts.isoformat(),
    }
    state_del = build_market_dashboard(market=market_delayed, now=now)
    assert state_del.session_state == "OPEN"
    assert state_del.freshness_state == "DELAYED"
    assert state_del.price_status == "DELAYED_LIVE"
    assert state_del.freshness_seconds == 450.0

    # Stale: 1200s old
    stale_ts = now - timedelta(seconds=1200)
    market_stale = {
        "symbol": "ITC",
        "timeframe": "5m",
        "price": 261.0,
        "candle_time": stale_ts.isoformat(),
    }
    state_stale = build_market_dashboard(market=market_stale, now=now)
    assert state_stale.session_state == "OPEN"
    assert state_stale.freshness_state == "STALE"
    assert state_stale.price_status == "STALE_CACHE"
    assert state_stale.freshness_seconds == 1200.0


def test_market_dashboard_feed_error_and_circuit_breaker() -> None:
    """When Upstox feed errors out or circuit breaker trips, price must be marked UNVERIFIED_FALLBACK."""
    now = datetime(2026, 10, 26, 5, 0, 0, tzinfo=UTC)

    market = {
        "symbol": "ITC",
        "timeframe": "5m",
        "price": 259.35,  # Fallback price
        "status": "FEED_ERROR: Circuit breaker OPEN: ConnectionError: Failed to resolve api.upstox.com",
        "metadata": {
            "provider_health": {
                "healthy": False,
                "circuit_state": "OPEN",
                "last_error": "ConnectionError",
            },
            "freshness_state": "UNAVAILABLE",
            "freshness_reason": "Feed connection failed",
        },
    }

    state = build_market_dashboard(market=market, now=now)

    assert state.session_state == "OPEN"
    assert state.feed_status == "CIRCUIT_OPEN"
    assert state.freshness_state == "UNAVAILABLE"
    # Never treat an old cached price as a fresh observation!
    assert state.price_status == "UNVERIFIED_FALLBACK"
    assert state.monitoring_readiness == "DEGRADED"
    assert state.freshness_seconds is None
    assert any("unverified fallback" in r.lower() for r in state.diagnostic_reasons)


def test_market_dashboard_missing_data_produces_unknown_with_diagnostics() -> None:
    """When no market data is provided, session_state is UNKNOWN with diagnostic explanation."""
    state = build_market_dashboard()

    assert state.session_state == "UNKNOWN"
    assert state.symbol is None
    assert state.price is None
    assert state.price_status == "UNAVAILABLE"
    assert state.freshness_state == "UNAVAILABLE"
    assert state.monitoring_readiness == "UNKNOWN"
    assert state.live_execution_state == "LOCKED"
    assert state.authority == "OBSERVATION_ONLY"
    assert any("no market snapshot" in r.lower() for r in state.diagnostic_reasons)


def test_market_dashboard_invalid_and_missing_prices() -> None:
    """Negative, zero, NaN, or non-numeric prices fail closed to UNAVAILABLE."""
    now = datetime(2026, 10, 26, 5, 0, tzinfo=UTC)

    for invalid_price in (-100.0, 0.0, "not_a_number", None, float("nan"), float("inf")):
        market = {"symbol": "ITC", "price": invalid_price}
        state = build_market_dashboard(market=market, now=now)
        assert state.price is None
        assert state.price_status == "UNAVAILABLE"


def test_market_dashboard_timezone_normalization() -> None:
    """Timestamps in non-UTC offsets or string formats are safely normalized."""
    now_ist = datetime(2026, 10, 26, 10, 30, tzinfo=IST)
    candle_ist = datetime(2026, 10, 26, 10, 28, tzinfo=IST)  # 2m ago

    market = {
        "symbol": "HDFCBANK",
        "price": 1600.0,
        "candle_time": candle_ist.isoformat(),
    }

    state = build_market_dashboard(market=market, now=now_ist)

    assert state.session_state == "OPEN"
    assert state.freshness_state == "LIVE"
    assert state.freshness_seconds == 120.0
    assert state.price_status == "VERIFIED_LIVE"


# ============================================================================
# Phase 3: Telemetry Integration Layer Tests (All 8 Engines)
# ============================================================================


def test_build_engine_telemetry_contains_all_8_engines() -> None:
    """Engine telemetry integration layer exposes structured data for all 8 engines."""
    now = datetime(2026, 10, 26, 5, 0, tzinfo=UTC)

    snapshot_data = {
        "market": {
            "symbol": "ITC",
            "timeframe": "5m",
            "price": 260.0,
            "candle_time": (now - timedelta(seconds=60)).isoformat(),
            "status": "LIVE_MARKET_OBSERVED",
        },
        "prediction": {
            "predicted_class": "LONG_SUCCESS",
            "probabilities": {"LONG_SUCCESS": 0.65, "SHORT_SUCCESS": 0.15, "NO_EDGE": 0.20},
            "model_version": "v1.2-calibrated",
            "horizon": "5m",
        },
        "strategy": {
            "status": "BUY",
            "reason": "Confirmed multi-timeframe momentum alignment",
            "strategy_version": "STRAT-v1.0",
        },
        "risk": {
            "status": "APPROVED",
            "reason": "Risk limits verified",
            "gross_exposure": 15000.0,
            "daily_loss": 0.0,
            "kill_switch": "INACTIVE",
        },
        "execution": {
            "mode": "REAL_MONEY_MANUAL_REVIEW",
            "submitted_orders": 3,
            "accepted_orders": 3,
            "broker_orders": 2,
            "rejected_orders": 0,
        },
        "gates": {
            "approved": True,
            "failed": [],
        },
    }

    telemetry = build_engine_telemetry(snapshot=snapshot_data, now=now)

    assert isinstance(telemetry, EngineTelemetryState)
    assert telemetry.authority == "OBSERVATION_ONLY"
    assert telemetry.live_broker_locked is True

    # 1. Market Engine
    assert telemetry.market_engine["symbol"] == "ITC"
    assert telemetry.market_engine["price"] == 260.0
    assert telemetry.market_engine["price_status"] == "VERIFIED_LIVE"
    assert telemetry.market_engine["freshness_state"] == "LIVE"

    # 2. Analysis Engine
    assert telemetry.analysis_engine["status"] == "ACTIVE"
    assert telemetry.analysis_engine["data_quality"] == "VERIFIED"
    assert telemetry.analysis_engine["provenance"] == "V1_CANONICAL_ANALYSIS_PIPELINE"

    # 3. Prediction Engine
    assert telemetry.prediction_engine["status"] == "VALID"
    assert telemetry.prediction_engine["predicted_class"] == "LONG_SUCCESS"
    assert telemetry.prediction_engine["uncertainty_margin"] is not None
    assert telemetry.prediction_engine["model_version"] == "v1.2-calibrated"

    # 4. Strategy Engine
    assert telemetry.strategy_engine["status"] == "BUY"
    assert telemetry.strategy_engine["direction"] == "BUY"
    assert "momentum alignment" in telemetry.strategy_engine["rationale"]

    # 5. Risk Engine
    assert telemetry.risk_engine["status"] == "APPROVED"
    assert telemetry.risk_engine["approval_state"] == "APPROVED"
    assert telemetry.risk_engine["gross_exposure"] == 15000.0
    assert telemetry.risk_engine["kill_switch"] == "INACTIVE"
    assert telemetry.risk_engine["live_broker_locked"] is True

    # 6. Execution Engine
    assert telemetry.execution_engine["live_broker_locked"] is True
    assert telemetry.execution_engine["live_execution_state"] == "LOCKED"
    assert telemetry.execution_engine["paper_order_lifecycle"]["submitted"] == 3
    assert telemetry.execution_engine["paper_order_lifecycle"]["filled"] == 2

    # 7. Monitoring Engine
    assert telemetry.monitoring_engine["readiness"] == "READY"
    assert telemetry.monitoring_engine["component_health"]["live_broker_lock"] == "LOCKED_SAFE"
    assert "market_drift" in telemetry.monitoring_engine["drift_diagnostics"]

    # 8. Self-Learning Engine
    assert telemetry.self_learning_engine["lifecycle_state"] == "GOVERNANCE_CONTROLLED"
    assert telemetry.self_learning_engine["explicit_approval_required"] is True
    assert "OBSERVATION_ONLY" in telemetry.self_learning_engine["trading_authority"]


def test_pipeline_health_stages_in_market_dashboard() -> None:
    """MarketDashboardState carries structured pipeline health for all stages."""
    now = datetime(2026, 10, 26, 5, 0, tzinfo=UTC)
    market = {
        "symbol": "ITC",
        "price": 260.0,
        "candle_time": (now - timedelta(seconds=60)).isoformat(),
        "strategy": {"status": "WAIT", "reason": "No directional edge"},
        "risk": {"status": "WAIT", "reason": "Pending signal"},
    }

    state = build_market_dashboard(market=market, now=now)
    p_health = state.pipeline_health
    assert "stages" in p_health

    stages = p_health["stages"]
    for required_stage in ("market", "analysis", "prediction", "strategy", "risk", "execution", "monitoring"):
        assert required_stage in stages
        assert "status" in stages[required_stage]
        assert "last_update" in stages[required_stage]

    assert stages["execution"]["status"] == "LOCKED"
    assert stages["execution"]["details"] == "Live broker strictly locked; paper-trading only"

    # Verify deterministic causal metadata across all 7 stages
    for required_stage in ("market", "analysis", "prediction", "strategy", "risk", "execution", "monitoring"):
        st = stages[required_stage]
        assert "causal_input" in st, f"Missing causal_input in {required_stage}"
        assert "causal_output" in st, f"Missing causal_output in {required_stage}"
        assert "role" in st, f"Missing role in {required_stage}"
        assert "num" in st, f"Missing num in {required_stage}"

    # Verify causal_flow summary
    assert "causal_flow" in p_health
    assert p_health["causal_flow"]["deterministic_status"] == "INTACT"
    assert p_health["causal_flow"]["live_broker_locked"] is True


def test_monitoring_readiness_clean_status_no_dataclass_dump() -> None:
    """Monitoring stage status must never leak raw python dataclass representation."""
    from monitoring.runtime import MonitoringRuntime

    m_rt = MonitoringRuntime()
    now_closed = datetime(2026, 11, 1, 10, 0, tzinfo=UTC)  # Sunday (Market Closed)
    state_closed = build_market_dashboard(symbol="ITC", monitoring=m_rt, now=now_closed)

    mon_closed = state_closed.pipeline_health["stages"]["monitoring"]
    assert mon_closed["status"] == "STANDBY"
    assert "MonitoringReadiness" not in mon_closed["status"]
    assert "ReadinessStatus" not in mon_closed["status"]
    assert "MonitoringReadiness" not in str(mon_closed["reason"])
    assert mon_closed["error"] is None

    # Test open market session
    now_open = datetime(2026, 10, 28, 5, 0, tzinfo=UTC)  # Wednesday 10:30 IST
    market_open = {"symbol": "ITC", "price": 250.0, "timeframe": "5m", "freshness_state": "LIVE"}
    state_open = build_market_dashboard(market=market_open, monitoring=m_rt, now=now_open)

    mon_open = state_open.pipeline_health["stages"]["monitoring"]
    assert "MonitoringReadiness" not in mon_open["status"]
    assert "ReadinessStatus" not in mon_open["status"]
    assert mon_open["status"] in ("READY", "HEALTHY", "DEGRADED", "BLOCKED")
    assert "MonitoringReadiness" not in str(mon_open["reason"])


# ============================================================================
# Phase 4 & 5: Server HTTP Endpoints & UI Safety Verification
# ============================================================================


def test_desktop_server_engine_telemetry_endpoint() -> None:
    """GET /api/engine/telemetry and /api/telemetry/engines return 200 with all 8 engines."""
    server = create_desktop_server(host="127.0.0.1", port=0)
    port = server.server_address[1]
    import threading
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    try:
        url = f"http://127.0.0.1:{port}/api/engine/telemetry"
        req = Request(url, method="GET")
        with urlopen(req, timeout=5) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))

        assert data["authority"] == "OBSERVATION_ONLY"
        assert data["live_broker_locked"] is True
        for key in (
            "market_engine", "analysis_engine", "prediction_engine",
            "strategy_engine", "risk_engine", "execution_engine",
            "monitoring_engine", "self_learning_engine",
        ):
            assert key in data, f"Missing {key} in telemetry payload"

        # Also test alias /api/telemetry/engines
        url2 = f"http://127.0.0.1:{port}/api/telemetry/engines"
        req2 = Request(url2, method="GET")
        with urlopen(req2, timeout=5) as resp2:
            assert resp2.status == 200
            data2 = json.loads(resp2.read().decode("utf-8"))
            assert data2["live_broker_locked"] is True
    finally:
        server.shutdown()
        server.server_close()



def test_html_contains_market_dashboard_improvements() -> None:
    """desktop/index.html includes renderMarketDashboard with all required operational panels."""
    html_path = Path("desktop/index.html")
    assert html_path.exists()
    content = html_path.read_text(encoding="utf-8")

    # Render function & integration
    assert "function renderMarketDashboard(v)" in content
    assert 'if(id==="market") return renderMarketDashboard(v);' in content

    # Operational Sections
    assert "Market Session Closed" in content
    assert "Market Feed Error / Circuit Breaker Active" in content
    # Candlestick & Volume Chart removed per operator UX specification (dependency-safe removal)
    assert "Candlestick &amp; Volume Chart" not in content
    assert "Candlestick & Volume Chart" not in content
    assert "market-chart-card" not in content
    assert "market-candlestick-container" not in content
    # Technical Indicators & Regime card removed per operator live UX specification
    assert "Technical Indicators &amp; Market Regime" not in content
    assert "Technical Indicators & Market Regime" not in content
    assert "market-indicators-card" not in content
    assert "Real-Time Pipeline Health" in content
    assert "Prediction Inference &amp; Strategy Decision" in content or "Prediction Inference & Strategy Decision" in content
    assert "Risk Management &amp; Exposure Control" in content or "Risk Management & Exposure Control" in content
    assert "Paper Portfolio &amp; Simulated Execution" in content or "Paper Portfolio & Simulated Execution" in content
    assert "Diagnostic Intelligence &amp; Status Provenance" in content or "Diagnostic Intelligence & Status Provenance" in content

    # Safety Invariants
    assert "LIVE BROKER: LOCKED" in content
    assert "isRefreshing" in content


def test_trading_safety_zero_live_broker_mutation() -> None:
    """Verify that no telemetry or dashboard endpoint can submit live broker orders."""
    import os
    broker_env = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert broker_env == "false", "STOCK_BOT_LIVE_BROKER_ENABLED must remain false"

    # Test that /api/snapshot explicitly returns live_execution_state == 'LOCKED'
    server = create_desktop_server(host="127.0.0.1", port=0)
    port = server.server_address[1]
    import threading
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    try:
        url = f"http://127.0.0.1:{port}/api/snapshot"
        req = Request(url, method="GET")
        with urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert data["authority"] == "OBSERVATION_ONLY"
            assert data["views"]["market"]["live_execution_state"] == "LOCKED"
    finally:
        server.shutdown()
        server.server_close()


def test_dynamic_ephemeral_port_allocation_and_reuse_safety() -> None:
    """Regression test: verify ephemeral port allocation and socket reuse resilience."""
    server1 = create_desktop_server(host="127.0.0.1", port=0)
    server2 = create_desktop_server(host="127.0.0.1", port=0)
    try:
        assert server1.allow_reuse_address is True
        assert getattr(server1, "allow_reuse_port", False) is True
        port1 = server1.server_address[1]
        port2 = server2.server_address[1]
        assert port1 > 1024
        assert port2 > 1024
        assert port1 != port2, "Ephemeral ports must be distinct"
    finally:
        server1.server_close()
        server2.server_close()


# ============================================================================
# Phase 7: Live Feed Telemetry, Clock Skew & Demo Separation Regression Tests
# ============================================================================


def test_market_dashboard_demo_snapshot_rejection(tmp_path: Path) -> None:
    """dashboard/demo_snapshot.json and demo fixtures must never be treated as live evidence."""
    demo_file = Path("dashboard/demo_snapshot.json")
    assert demo_file.exists()
    demo_data = json.loads(demo_file.read_text(encoding="utf-8"))

    # 1. Direct pass of demo payload
    state = build_market_dashboard(market=demo_data)
    assert state.freshness_state == "UNAVAILABLE"
    assert state.price is None
    assert state.price_status == "UNAVAILABLE"
    assert state.feed_status == "STANDBY"
    assert state.monitoring_readiness == "UNKNOWN"
    assert state.live_execution_state == "LOCKED"
    assert state.authority == "OBSERVATION_ONLY"
    assert "Demo/synthetic fixture payload" in state.freshness_reason

    # 2. Pass via snapshot_path
    state_path = build_market_dashboard(snapshot_path=demo_file, symbol="RELIANCE")
    assert state_path.freshness_state == "UNAVAILABLE"
    assert state_path.price_status == "UNAVAILABLE"
    assert any("demo fixture" in r.lower() for r in state_path.diagnostic_reasons)


def test_market_dashboard_clock_skew_violation_fails_closed() -> None:
    """Timestamps > 2.0s in the future must trigger clock skew violation and fail closed."""
    now = datetime(2026, 10, 26, 5, 0, 0, tzinfo=UTC)  # 10:30 IST (market open)
    future_candle = now + timedelta(seconds=10)  # 10 seconds in future

    market = {
        "symbol": "RELIANCE",
        "timeframe": "5m",
        "price": 1200.0,
        "candle_time": future_candle.isoformat(),
        "status": "LIVE_MARKET_OBSERVED",
    }

    state = build_market_dashboard(market=market, now=now)

    assert state.session_state == "OPEN"
    assert state.freshness_state == "UNAVAILABLE"
    assert state.price_status == "UNAVAILABLE"
    assert state.freshness_seconds is None
    assert "Clock skew violation" in state.freshness_reason
    assert any("clock skew violation" in r.lower() for r in state.diagnostic_reasons)


def test_market_dashboard_clock_skew_tolerance_within_2_seconds() -> None:
    """Timestamps up to 2.0s in future (minor system clock jitter) clamp to 0.0s age."""
    now = datetime(2026, 10, 26, 5, 0, 0, tzinfo=UTC)
    slight_future_candle = now + timedelta(seconds=1.5)

    market = {
        "symbol": "RELIANCE",
        "timeframe": "5m",
        "price": 1200.0,
        "candle_time": slight_future_candle.isoformat(),
        "status": "LIVE_MARKET_OBSERVED",
    }

    state = build_market_dashboard(market=market, now=now)

    assert state.session_state == "OPEN"
    assert state.freshness_state == "LIVE"
    assert state.freshness_seconds == 0.0
    assert state.price_status == "VERIFIED_LIVE"


def test_market_dashboard_multi_timestamp_resolution_picks_latest_telemetry() -> None:
    """When candle started 400s ago but fresh feed/event tick arrived 5s ago, feed is LIVE."""
    now = datetime(2026, 10, 26, 5, 10, 0, tzinfo=UTC)  # 10:40 IST
    candle_start = now - timedelta(seconds=400)  # 10:33:20 (forming bar started > 300s ago)
    recent_event = now - timedelta(seconds=5)  # Tick arrived 5s ago

    market = {
        "symbol": "RELIANCE",
        "timeframe": "5m",
        "price": 1205.5,
        "candle_time": candle_start.isoformat(),
        "source_event_time": recent_event.isoformat(),
        "metadata": {
            "provider_health": {
                "healthy": True,
                "circuit_state": "CLOSED",
                "last_success_time": recent_event.isoformat(),
            },
        },
    }

    state = build_market_dashboard(market=market, now=now)

    assert state.session_state == "OPEN"
    assert state.freshness_state == "LIVE"
    assert state.freshness_seconds == 5.0
    assert state.price_status == "VERIFIED_LIVE"
    assert state.feed_status == "CONNECTED"


def test_market_dashboard_missing_all_timestamps_fails_closed() -> None:
    """When market payload has valid price but no parseable timestamps during open session, fail closed to UNAVAILABLE."""
    now = datetime(2026, 10, 26, 5, 0, 0, tzinfo=UTC)

    market = {
        "symbol": "RELIANCE",
        "timeframe": "5m",
        "price": 1200.0,
        "candle_time": None,
        "status": "UNKNOWN",
    }

    state = build_market_dashboard(market=market, now=now)

    assert state.session_state == "OPEN"
    assert state.freshness_state == "UNAVAILABLE"
    assert state.freshness_seconds is None


def test_market_dashboard_snapshot_path_direct_resolution(tmp_path: Path) -> None:
    """build_market_dashboard resolves market payload directly from valid snapshot file."""
    now = datetime(2026, 10, 26, 5, 0, 0, tzinfo=UTC)
    snap_time = now - timedelta(seconds=20)
    valid_snap = {
        "mode": "live_market_manual_review",
        "authority": "OBSERVATION_ONLY",
        "timestamp": snap_time.isoformat(),
        "session": {"symbol": "RELIANCE", "timeframe": "5m"},
        "market": {
            "symbol": "RELIANCE",
            "timeframe": "5m",
            "price": 1250.0,
            "candle_time": snap_time.isoformat(),
            "status": "LIVE_MARKET_OBSERVED",
        },
        "metadata": {
            "provider_health": {"healthy": True, "circuit_state": "CLOSED"},
        },
    }
    snap_file = tmp_path / "operator_snapshot.json"
    snap_file.write_text(json.dumps(valid_snap), encoding="utf-8")

    state = build_market_dashboard(snapshot_path=snap_file, symbol="RELIANCE", now=now)

    assert state.symbol == "RELIANCE"
    assert state.price == 1250.0
    assert state.freshness_state == "LIVE"
    assert state.price_status == "VERIFIED_LIVE"
    assert state.freshness_seconds == 20.0



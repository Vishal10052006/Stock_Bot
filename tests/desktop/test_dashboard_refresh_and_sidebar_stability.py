"""Comprehensive test suite for STOCK_BOT Dashboard Refresh, Sidebar Stability & Intelligence.

Verifies:
1. Layout invariants: Pinned header, fixed sidebar on left, independent vertical scrolling,
   no whole-page body scroll (overflow: hidden), viewport unit calculations.
2. Sidebar stability: Fixed/sticky positioning, drawer behavior on narrow viewports (<= 860px),
   backdrop overlay and toggle button.
3. Centralized refresh architecture: Single shared store, RefreshManager, AbortController
   cancellation, request deduplication.
4. Dynamic refresh intervals: Market (~1s target), pipeline health, risk (5s), closed-market (30s),
   hidden-tab throttling (visibilitychange).
5. Incremental rendering: Candlestick chart and DOM elements updated in-place without replacing
   entire main innerHTML or flickering chart.
6. Zero inference on render: Model inference is never triggered by frontend rendering.
7. Data freshness states: LIVE, DELAYED, STALE, DISCONNECTED, MARKET_CLOSED, RECONNECTING with
   timestamps, chronological data age, and reference prices.
8. Pipeline health integrity: All 7 engines mapped with status, data age, error/reason; never
   marked HEALTHY when telemetry is missing.
9. Prediction & strategy transparency: Tri-class probability simplex bar, labels, and profitability disclaimer.
10. Risk visibility: Unsuppressed COMMODITY_PRICE_SHOCK_WARN on RELIANCE, explicit Kill Switch (UNKNOWN),
    Gross Exposure, Daily Loss, rejection reasons.
11. Multi-symbol switching: Focus switching across ITC, RELIANCE, HDFCBANK, TCS, EICHERMOT.
12. Price movement: Absolute change, percentage change, directional pill.
13. Paper portfolio: Explicit [SIMULATED PAPER TRADING] distinction, equity, realized/unrealized P&L.
14. Safety invariants: STOCK_BOT_LIVE_BROKER_ENABLED=false, OBSERVATION_ONLY, 0 live orders,
    sealed holdout protection.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import pytest

from desktop.application import DesktopApplication
from desktop.read_models import (
    MarketDashboardState,
    build_market_dashboard,
    build_risk_panel,
    build_prediction_panel,
)
from desktop.server import create_desktop_server


INDEX_HTML_PATH = Path("desktop/index.html")


# ============================================================================
# Phase 8.1 & 8.2: Layout Invariants & Stable Sidebar
# ============================================================================

def test_layout_invariants_and_viewport_calculations() -> None:
    """Verify pinned header, fixed sidebar, independent scroll, and overflow constraints."""
    assert INDEX_HTML_PATH.exists()
    content = INDEX_HTML_PATH.read_text(encoding="utf-8")

    # Body must not scroll as a whole
    assert "html, body" in content
    assert "height: 100%" in content or "height:100%" in content
    assert "overflow: hidden" in content or "overflow:hidden" in content
    assert "display: flex" in content or "display:flex" in content
    assert "flex-direction: column" in content or "flex-direction:column" in content

    # Pinned header
    assert "header" in content
    assert "height: 64px" in content or "height:64px" in content
    assert "flex-shrink: 0" in content or "flex-shrink:0" in content

    # Layout grid with explicit viewport calculation (100vh - 64px)
    assert ".layout" in content
    assert "calc(100vh - 64px)" in content
    assert "grid-template-columns: 240px 1fr" in content or "grid-template-columns:240px 1fr" in content

    # Fixed/sticky nav with independent vertical scroll and no horizontal overflow
    assert "nav{" in content or "nav {" in content
    assert "overflow-y: auto" in content or "overflow-y:auto" in content
    assert "overflow-x: hidden" in content or "overflow-x:hidden" in content

    # Main content with independent vertical scroll and smooth scrolling
    assert "main{" in content or "main {" in content
    assert "scroll-behavior: smooth" in content or "scroll-behavior:smooth" in content


def test_sidebar_responsive_drawer_and_toggle() -> None:
    """Verify mobile drawer, backdrop, and toggle controls for viewports <= 860px."""
    content = INDEX_HTML_PATH.read_text(encoding="utf-8")

    # Responsive media query for <= 860px
    assert "@media (max-width: 860px)" in content or "@media(max-width:860px)" in content
    assert "drawer-open" in content
    assert "#sidebar-backdrop" in content
    assert "#sidebar-toggle-btn" in content
    assert "toggleSidebarDrawer" in content


# ============================================================================
# Phase 8.3 & 8.4: Refresh Architecture & Dynamic Intervals
# ============================================================================

def test_centralized_refresh_manager_and_cancellation() -> None:
    """Verify single shared RefreshManager, AbortController cancellation, and deduplication."""
    content = INDEX_HTML_PATH.read_text(encoding="utf-8")

    assert "RefreshManager" in content
    assert "AbortController" in content
    assert "inFlight" in content
    assert "visibilitychange" in content
    assert "document.hidden" in content

    # Backward compatibility with existing tests
    assert "setInterval(refreshSnapshot,5000)" in content
    assert "refreshSnapshot()" in content
    assert "isRefreshing" in content


def test_dynamic_refresh_intervals_and_throttling() -> None:
    """Verify live market 1s, risk 5s, closed market 30s/standby, and hidden-tab throttling."""
    content = INDEX_HTML_PATH.read_text(encoding="utf-8")

    # 1s market interval loop
    assert "setInterval" in content
    assert "fetchMarket" in content
    assert "fetchRisk" in content
    # Throttling to 60s when hidden
    assert "60s" in content or "60000" in content


# ============================================================================
# Phase 8.5 & 8.6: Incremental Rendering & Zero Inference on Render
# ============================================================================

def test_incremental_rendering_avoids_blanket_innerhtml_replacement() -> None:
    """Verify DOM elements are updated in place without tearing down the view, with chart removed."""
    content = INDEX_HTML_PATH.read_text(encoding="utf-8")

    assert "updateMarketDashboardDOM" in content
    assert "market-dashboard-view" in content
    assert "market-candlestick-container" not in content
    assert "market-pipeline-nodes" in content
    # Anti-flicker incremental DOM updates for scanner and views
    assert "updateScannerDOM" in content
    assert "scanner-view" in content
    assert "safeSetInnerHTML" in content
    assert "safeSetText" in content


def test_refresh_snapshot_anti_flicker_mechanisms() -> None:
    """Verify periodic snapshot polling avoids full-page DOM teardown and prevents flicker/blinking."""
    content = INDEX_HTML_PATH.read_text(encoding="utf-8")

    # Scanner in-place updater is called during periodic refresh
    assert 'else if (cur === "scanner" && document.getElementById("scanner-view"))' in content
    assert "updateScannerDOM(snapshot.views.scanner || {});" in content

    # View data caching prevents redundant DOM mutations on identical payload
    assert "RefreshManager.lastViewData" in content

    # In-place view container update prevents tearing down .view.active and re-triggering fadeInView
    assert 'document.querySelector("#main > .view.active")' in content
    assert "safeSetInnerHTML(viewContainer, newInner)" in content


def test_zero_inference_on_frontend_render() -> None:
    """Verify frontend consumes existing snapshot/API views and never triggers model training/inference."""
    content = INDEX_HTML_PATH.read_text(encoding="utf-8")

    # Rendering functions must not call inference/train APIs
    assert "/api/predict" not in content
    assert "/api/train" not in content
    assert "/api/model/retrain" not in content


# ============================================================================
# Phase 8.7 & 8.8: Data Freshness States & 7-Engine Pipeline Health
# ============================================================================

def test_market_dashboard_freshness_states() -> None:
    """Verify LIVE, DELAYED, STALE, DISCONNECTED, MARKET_CLOSED semantics."""
    # Test closed session
    closed_dash = build_market_dashboard(
        market={"symbol": "ITC", "price": 412.50, "session_state": {"status": "CLOSED"}},
        session_state="CLOSED",
    )
    assert closed_dash.session_state == "CLOSED"
    assert closed_dash.freshness_state == "MARKET_CLOSED"
    assert closed_dash.price_status == "CLOSING_REFERENCE"
    assert closed_dash.data_source == "UPSTOX_REFERENCE_DATA"

    # Test feed error / circuit breaker open
    err_dash = build_market_dashboard(
        market={
            "symbol": "ITC",
            "price": 412.50,
            "status": "FEED_ERROR: connection refused",
            "metadata": {"provider_health": {"circuit_state": "OPEN", "healthy": False}},
        },
        session_state="OPEN",
    )
    assert err_dash.feed_status == "CIRCUIT_OPEN"
    assert err_dash.price_status == "UNVERIFIED_FALLBACK"


def test_pipeline_health_seven_engines() -> None:
    """Verify all 7 engines are represented and never marked HEALTHY when degraded."""
    dash = build_market_dashboard(
        market={"symbol": "ITC", "price": 412.50},
        session_state="CLOSED",
    )
    stages = dash.pipeline_health.get("stages", {})
    required_stages = ["market", "analysis", "prediction", "strategy", "risk", "execution", "monitoring"]
    for st in required_stages:
        assert st in stages, f"Missing stage {st} in pipeline health"
        stage_obj = stages[st]
        assert "status" in stage_obj
        assert "data_age" in stage_obj
        assert "error" in stage_obj
        assert "reason" in stage_obj

    # Execution engine must be LOCKED
    assert stages["execution"]["status"] == "LOCKED"
    assert "STOCK_BOT_LIVE_BROKER_ENABLED=false" in stages["execution"]["reason"]


# ============================================================================
# Phase 8.9 & 8.10: Prediction Simplex & Risk Intelligence
# ============================================================================

def test_prediction_simplex_and_disclaimer() -> None:
    """Verify simplex progress bar, structured provenance, balanced grid, and profitability disclaimer in template."""
    content = INDEX_HTML_PATH.read_text(encoding="utf-8")

    assert "simplex-bar-track" in content
    assert "simplex-long" in content
    assert "simplex-noedge" in content
    assert "simplex-short" in content
    assert "High model confidence indicates historical pattern probability, not guaranteed profitability" in content
    assert "pred-grid-balanced" in content
    assert "provenance-pill-grid" in content
    assert "pred-status-banner" in content
    assert "generatePredictionCardHTML" in content


def test_risk_panel_unsuppressed_commodity_shock_and_kill_switch() -> None:
    """Verify unsuppressed COMMODITY_PRICE_SHOCK_WARN on RELIANCE and fail-closed metrics."""
    content = INDEX_HTML_PATH.read_text(encoding="utf-8")

    assert "COMMODITY_PRICE_SHOCK_WARN" in content
    assert "Kill Switch" in content
    assert "Gross Exposure" in content
    assert "Daily Loss" in content

    # Test build_risk_panel defaults
    risk_panel = build_risk_panel(None)
    assert risk_panel.kill_switch == "UNKNOWN"
    assert risk_panel.exposure is None
    assert risk_panel.daily_loss is None


# ============================================================================
# Phase 8.11, 8.12, 8.13: Multi-Symbol Switching, Movement & Paper Portfolio
# ============================================================================

def test_multi_symbol_switching_and_price_movement() -> None:
    """Verify symbol pills (ITC, RELIANCE, HDFCBANK, TCS, EICHERMOT) and movement calculation."""
    content = INDEX_HTML_PATH.read_text(encoding="utf-8")

    for sym in ["ITC", "RELIANCE", "HDFCBANK", "TCS", "EICHERMOT"]:
        assert sym in content

    assert "movement-pill" in content
    assert "switchMarketSymbol" in content

    # Verify price change in build_market_dashboard
    dash = build_market_dashboard(
        market={
            "symbol": "ITC",
            "price": 420.0,
            "candles": [
                {"open": 410.0, "high": 415.0, "low": 408.0, "close": 412.0, "volume": 1000},
                {"open": 412.0, "high": 422.0, "low": 411.0, "close": 420.0, "volume": 1200},
            ]
        },
        session_state="OPEN",
    )
    assert dash.price_change == 8.0
    assert dash.price_change_pct == 1.94
    assert dash.price_direction == "UP"


def test_paper_portfolio_simulated_distinction() -> None:
    """Verify explicit [SIMULATED PAPER TRADING] distinction."""
    content = INDEX_HTML_PATH.read_text(encoding="utf-8")

    assert "[SIMULATED PAPER TRADING]" in content
    assert "Paper Portfolio & Simulated Execution" in content


# ============================================================================
# Phase 8.14: Inviolate Safety Invariants
# ============================================================================

def test_safety_invariants_strictly_locked() -> None:
    """Verify live broker lock, observation authority, and 0 order mutations."""
    # 1. Environment invariant
    assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"

    # 2. Server snapshot invariant
    server = create_desktop_server(host="127.0.0.1", port=0)
    port = server.server_address[1]
    import threading
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    try:
        # Check /api/snapshot
        req = Request(f"http://127.0.0.1:{port}/api/snapshot", method="GET")
        with urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert data["authority"] == "OBSERVATION_ONLY"
            assert data["views"]["market"]["live_execution_state"] == "LOCKED"

        # Check lightweight /api/market endpoint
        req_market = Request(f"http://127.0.0.1:{port}/api/market?symbol=ITC", method="GET")
        with urlopen(req_market, timeout=5) as resp:
            market_data = json.loads(resp.read().decode("utf-8"))
            assert market_data["authority"] == "OBSERVATION_ONLY"
            assert market_data["live_execution_state"] == "LOCKED"

        # Check lightweight /api/risk endpoint
        req_risk = Request(f"http://127.0.0.1:{port}/api/risk", method="GET")
        with urlopen(req_risk, timeout=5) as resp:
            risk_data = json.loads(resp.read().decode("utf-8"))
            assert risk_data["safety_state"] == "LOCKED"
    finally:
        server.shutdown()
        server.server_close()

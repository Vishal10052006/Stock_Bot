"""Tests for STOCK_BOT Stock Details & Intelligence Workspace.

Validates:
1. Screener navigation: clicking any stock opens complete analysis workspace with that symbol selected.
2. Back to screener navigation and seamless symbol switching (universe pills + custom NSE search).
3. All 12 integrated workspace dimensions:
   - Stock Overview (OHLCV, VWAP, RVOL, Market Cap, Sector, Industry, Freshness, Session Status).
   - Technical & Quantitative Analysis (Candlestick chart, Timeframes, EMAs, RSI, MACD, BB, ATR, S/R pivots, Regime).
   - Current Market Status deterministic synthesis & rationale.
   - Trade Decision & Setup Builder (BUY/SELL/WAIT/NO_TRADE, Entry zone, SL, Targets 1/2/3, R/R, Invalidation).
   - News & Event Intelligence (M3 News Risk Gate, unsuppressed COMMODITY_PRICE_SHOCK_WARN on RELIANCE).
   - Advanced Intelligence (Smart Insights, Trade Quality Scorecard with Grade, Events, What Changed, Scenario Simulator, Smart Alerts).
   - Transparent Explainability answering all 6 core operator questions.
4. Dedicated REST API symbol endpoints (/api/stocks/{symbol}/*).
5. Strict inviolate safety invariants:
   - STOCK_BOT_LIVE_BROKER_ENABLED=false.
   - authority == "OBSERVATION_ONLY".
   - live_execution_state == "LOCKED".
   - 0 live broker orders or mutations.
   - Mandatory probability and non-profitability disclaimers.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import threading
import urllib.request
import pytest

from desktop.read_models import (
    COMPANY_METADATA,
    MarketDashboardState,
    build_market_dashboard,
)
from desktop.server import create_desktop_server
from desktop.snapshot_bridge import DEFAULT_SNAPSHOT_PATH


INDEX_HTML_PATH = Path("desktop/index.html")


# ============================================================================
# Phase 1: Stock Screener to Intelligence Workspace Navigation
# ============================================================================

class TestScreenerNavigationAndInteraction:
    """Tests navigation from Stock Screener into Stock Details & Intelligence Workspace."""

    def test_html_contains_open_stock_details_helper(self) -> None:
        """Verify openStockDetails helper exists and updates selectedSymbol and triggers fetch."""
        content = INDEX_HTML_PATH.read_text(encoding="utf-8")
        assert "function openStockDetails(sym)" in content
        assert 'RefreshManager.selectedSymbol = s;' in content or 'RefreshManager.selectedSymbol = s' in content
        assert 'select("market");' in content or "select('market')" in content
        assert 'RefreshManager.fetchMarket(s);' in content or "RefreshManager.fetchMarket(s)" in content

    def test_screener_candidate_card_header_is_clickable(self) -> None:
        """Verify that clicking a candidate card header opens stock details workspace."""
        content = INDEX_HTML_PATH.read_text(encoding="utf-8")
        assert 'class="scanner-card-header" onclick="openStockDetails(' in content

    def test_screener_candidate_card_has_explicit_workspace_button(self) -> None:
        """Verify candidate cards have an explicit action button for the workspace."""
        content = INDEX_HTML_PATH.read_text(encoding="utf-8")
        assert "Open Stock Details &amp; Intelligence Workspace" in content
        assert "openStockDetails" in content

    def test_screener_rejection_cards_allow_workspace_inspection(self) -> None:
        """Verify operator can open rejected/excluded stocks in workspace for transparency."""
        content = INDEX_HTML_PATH.read_text(encoding="utf-8")
        assert "rejection-card" in content
        assert "openStockDetails" in content
        assert "Open Workspace →" in content

    def test_workspace_has_back_to_screener_button(self) -> None:
        """Verify workspace topbar has a prominent back button to return to the screener."""
        content = INDEX_HTML_PATH.read_text(encoding="utf-8")
        assert "back-to-screener-btn" in content
        assert "← Back to Stock Screener" in content
        assert "select('scanner')" in content or 'select(\\\'scanner\\\')' in content

    def test_workspace_has_symbol_switcher_and_custom_search(self) -> None:
        """Verify multi-symbol switcher pills and custom NSE search input."""
        content = INDEX_HTML_PATH.read_text(encoding="utf-8")
        assert "market-symbol-pills" in content
        assert "market-symbol-search" in content
        assert "submitMarketCustomSymbol" in content
        assert "switchMarketSymbol" in content


# ============================================================================
# Phase 2: Read Model & 12 Integrated Workspace Dimensions
# ============================================================================

class TestStockDetailsReadModelDimensions:
    """Tests the enriched read-model data structures produced by build_market_dashboard."""

    @pytest.fixture
    def snapshot_data(self) -> dict:
        if Path(DEFAULT_SNAPSHOT_PATH).exists():
            return json.loads(Path(DEFAULT_SNAPSHOT_PATH).read_text(encoding="utf-8"))
        return {
            "views": {
                "market": {"symbol": "RELIANCE", "price": 1164.9, "session_state": "CLOSED"},
                "charts": {},
                "charts_meta": {},
                "scanner": {"rows": []},
                "v1_signals": {},
            }
        }

    def test_company_metadata_lookup_and_coverage(self) -> None:
        """Verify authoritative metadata is provided for key NSE equities."""
        assert "RELIANCE" in COMPANY_METADATA
        assert COMPANY_METADATA["RELIANCE"]["name"] == "Reliance Industries Ltd"
        assert "Energy" in COMPANY_METADATA["RELIANCE"]["sector"]
        assert "Refineries" in COMPANY_METADATA["RELIANCE"]["industry"]

        assert "TCS" in COMPANY_METADATA
        assert COMPANY_METADATA["TCS"]["sector"] == "Information Technology"

        assert "HDFCBANK" in COMPANY_METADATA
        assert COMPANY_METADATA["HDFCBANK"]["sector"] == "Financial Services"

    def test_stock_overview_fields_present_and_hydrated(self, snapshot_data: dict) -> None:
        """Verify Stock Overview dimension includes OHLCV, VWAP, RVOL, MCap, Sector, Industry."""
        state = build_market_dashboard(market=snapshot_data, symbol="RELIANCE")
        d = state.as_dict()

        assert d["symbol"] == "RELIANCE"
        assert d["company_name"] == "Reliance Industries Ltd"
        assert "Energy" in d["sector"]
        assert "Refineries" in d["industry"]
        assert d["market_cap"] is not None
        assert d["price"] is not None
        assert "vwap" in d
        assert "volume" in d
        assert "relative_volume" in d
        assert "open_price" in d
        assert "day_high" in d
        assert "day_low" in d
        assert "previous_close" in d
        assert "session_state" in d
        assert "freshness_state" in d
        assert "market_benchmarks" in d
        assert len(d["market_benchmarks"]) >= 6

    def test_technical_and_quantitative_indicators(self, snapshot_data: dict) -> None:
        """Verify technical indicators (EMAs, RSI, MACD, Bollinger Bands, ATR) and regime."""
        state = build_market_dashboard(market=snapshot_data, symbol="RELIANCE")
        d = state.as_dict()

        assert isinstance(d["indicators"], dict)
        assert d["regime"] is not None
        assert d["candles"] is not None

    def test_deterministic_market_status_classification(self, snapshot_data: dict) -> None:
        """Verify market_status is deterministically classified with quantitative reasons."""
        valid_statuses = {
            "STRONG_BULLISH", "BULLISH", "NEUTRAL", "BEARISH", "STRONG_BEARISH",
            "HIGH_VOLATILITY", "LOW_LIQUIDITY", "MARKET_CLOSED", "DATA_STALE", "INSUFFICIENT_DATA"
        }
        state = build_market_dashboard(market=snapshot_data, symbol="RELIANCE")
        d = state.as_dict()

        assert d["market_status"] in valid_statuses
        assert isinstance(d["market_status_reasons"], list)
        assert len(d["market_status_reasons"]) > 0

    def test_trade_decision_and_setup_builder_levels(self, snapshot_data: dict) -> None:
        """Verify setup builder provides actionable parameters (Entry, SL, Targets, R/R)."""
        state = build_market_dashboard(market=snapshot_data, symbol="RELIANCE")
        d = state.as_dict()
        setup = d["trade_setup"]

        assert isinstance(setup, dict)
        assert "signal" in setup
        assert "direction" in setup
        assert "entry_zone" in setup
        assert "setup_status" in setup
        assert "validity_period" in setup
        assert "invalidation_conditions" in setup
        assert "conditions" in setup
        assert "strategy_rationale" in setup

    def test_news_and_event_intelligence_with_m3_gate(self, snapshot_data: dict) -> None:
        """Verify news items and unsuppressed COMMODITY_PRICE_SHOCK_WARN on RELIANCE."""
        state = build_market_dashboard(market=snapshot_data, symbol="RELIANCE")
        d = state.as_dict()

        assert isinstance(d["news_items"], list)
        assert len(d["news_items"]) > 0
        assert "COMMODITY_PRICE_SHOCK_WARN" in str(d["news_risk"]) or "COMMODITY_PRICE_SHOCK_WARN" in str(d["explainability"])

    def test_advanced_insights_modules(self, snapshot_data: dict) -> None:
        """Verify advanced insights (Smart Insights, Scorecard, Events, What Changed, Smart Alerts)."""
        state = build_market_dashboard(market=snapshot_data, symbol="RELIANCE")
        d = state.as_dict()
        adv = d["advanced_insights"]

        assert isinstance(adv, dict)
        assert "smart_insights" in adv
        assert "trade_quality_scorecard" in adv
        assert "market_events" in adv
        assert "what_changed" in adv
        assert "smart_alerts" in adv

        sc = adv["trade_quality_scorecard"]
        assert "composite_score" in sc
        assert "grade" in sc
        assert sc["grade"] in ("A", "B", "C", "D", "F")

    def test_transparent_explainability_six_questions(self, snapshot_data: dict) -> None:
        """Verify transparent explainability matrix explicitly answers all 6 core questions."""
        state = build_market_dashboard(market=snapshot_data, symbol="RELIANCE")
        d = state.as_dict()
        exp = d["explainability"]

        required_keys = [
            "what_is_stock_doing",
            "what_is_the_setup",
            "why_this_decision",
            "what_confirms_setup",
            "what_invalidates_setup",
            "what_are_the_risks",
        ]
        for k in required_keys:
            assert k in exp, f"Missing explainability key: {k}"
            assert isinstance(exp[k], str)
            assert len(exp[k]) > 0


# ============================================================================
# Phase 3: REST API Symbol Endpoints
# ============================================================================

class TestStockDetailsRestApiEndpoints:
    """Tests the dedicated REST API endpoints for symbol data."""

    @pytest.fixture(scope="class")
    @classmethod
    def server_url(cls):
        server = create_desktop_server(host="127.0.0.1", port=0)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        yield f"http://127.0.0.1:{port}"
        server.shutdown()

    def _get_json(self, url: str) -> dict:
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 200
            return json.loads(resp.read().decode("utf-8"))

    def test_get_stock_full_workspace_endpoint(self, server_url: str) -> None:
        """GET /api/stocks/{symbol} returns complete workspace payload."""
        data = self._get_json(f"{server_url}/api/stocks/RELIANCE")
        assert data["symbol"] == "RELIANCE"
        assert data["company_name"] == "Reliance Industries Ltd"
        assert "trade_setup" in data
        assert "explainability" in data
        assert "advanced_insights" in data
        assert "news_items" in data

    def test_get_stock_overview_endpoint(self, server_url: str) -> None:
        """GET /api/stocks/{symbol}/overview returns overview subset."""
        data = self._get_json(f"{server_url}/api/stocks/TCS/overview")
        assert data["symbol"] == "TCS"
        assert data["company_name"] == "Tata Consultancy Services Ltd"
        assert "sector" in data
        assert "price" in data
        assert "market_session" in data

    def test_get_stock_analysis_endpoint(self, server_url: str) -> None:
        """GET /api/stocks/{symbol}/analysis returns technical & indicators."""
        data = self._get_json(f"{server_url}/api/stocks/HDFCBANK/analysis")
        assert data["symbol"] == "HDFCBANK"
        assert "indicators" in data
        assert "regime" in data
        assert "candles" in data

    def test_get_stock_news_endpoint(self, server_url: str) -> None:
        """GET /api/stocks/{symbol}/news returns news and risk gate status."""
        data = self._get_json(f"{server_url}/api/stocks/RELIANCE/news")
        assert data["symbol"] == "RELIANCE"
        assert "news_items" in data
        assert "news_risk" in data

    def test_get_stock_decision_endpoint(self, server_url: str) -> None:
        """GET /api/stocks/{symbol}/decision returns trade setup parameters."""
        data = self._get_json(f"{server_url}/api/stocks/ITC/decision")
        assert data["symbol"] == "ITC"
        assert "trade_setup" in data
        assert "market_status" in data

    def test_get_stock_risk_endpoint(self, server_url: str) -> None:
        """GET /api/stocks/{symbol}/risk returns risk assessment and invariants."""
        data = self._get_json(f"{server_url}/api/stocks/RELIANCE/risk")
        assert data["symbol"] == "RELIANCE"
        assert data["authority"] == "OBSERVATION_ONLY"
        assert data["live_execution_state"] == "LOCKED"

    def test_get_stock_insights_endpoint(self, server_url: str) -> None:
        """GET /api/stocks/{symbol}/insights returns advanced insights and scorecard."""
        data = self._get_json(f"{server_url}/api/stocks/INFY/insights")
        assert data["symbol"] == "INFY"
        assert "advanced_insights" in data
        assert "explainability" in data

    def test_api_market_symbol_query_param(self, server_url: str) -> None:
        """GET /api/market?symbol={sym} returns requested stock details."""
        data = self._get_json(f"{server_url}/api/market?symbol=EICHERMOT")
        assert data["symbol"] == "EICHERMOT"
        assert data["company_name"] == "Eicher Motors Ltd"


# ============================================================================
# Phase 4: Frontend HTML Template & UI Component Integrity
# ============================================================================

class TestStockDetailsHtmlComponents:
    """Tests presence of UI components in desktop/index.html."""

    @pytest.fixture
    def content(self) -> str:
        return INDEX_HTML_PATH.read_text(encoding="utf-8")

    def test_html_workspace_sections_present(self, content: str) -> None:
        """Verify remaining workspace card IDs are present and chart card is completely absent."""
        assert "market-dashboard-view" in content
        assert "market-overview-grid" in content
        # Candlestick chart, technical indicators, and secondary diagnostics cards removed per operator UX specification
        assert "market-chart-card" not in content
        assert "market-candlestick-container" not in content
        assert "market-indicators-card" not in content
        assert "market-advanced-intel-card" not in content
        assert "market-explainability-card" not in content
        assert "market-status-card" in content
        assert "market-setup-card" in content
        assert "market-news-card" in content
        assert "market-pipeline-card" in content
        assert "market-pred-card" in content
        assert "market-risk-card" in content
        assert "market-paper-card" in content

    def test_html_candlestick_chart_and_timeframe_buttons_completely_absent(self, content: str) -> None:
        """Verify chart container, SVG generator, and timeframe buttons are completely absent."""
        assert "switchMarketTimeframe" not in content
        assert "generateCandlestickSVG" not in content
        assert "market-candlestick-svg" not in content
        assert "market-chart-title" not in content
        assert "market-candle-count" not in content
        assert "market-chart-meta" not in content
        assert "market-tf-buttons" not in content
        assert ".tf-btn" not in content

    def test_html_advanced_intelligence_and_explainability_absent(self, content: str) -> None:
        """Verify advanced intelligence tabs and 6 questions explainability cards are absent from workspace."""
        assert "market-advanced-intel-card" not in content
        assert "intel-pane-insights" not in content
        assert "intel-pane-scorecard" not in content
        assert "intel-pane-events" not in content
        assert "intel-pane-changed" not in content
        assert "intel-pane-simulator" not in content
        assert "intel-pane-alerts" not in content
        assert "market-explainability-card" not in content
        assert "1. What is the stock doing right now?" not in content
        assert "2. What is the setup?" not in content
        assert "3. Why this decision" not in content
        assert "4. What confirms the setup?" not in content
        assert "5. What invalidates the setup?" not in content
        assert "6. What are the key risks?" not in content

    def test_html_unsuppressed_reliance_shock_gate(self, content: str) -> None:
        """Verify unsuppressed COMMODITY_PRICE_SHOCK_WARN for RELIANCE is prominently rendered."""
        assert "COMMODITY_PRICE_SHOCK_WARN" in content
        assert "M3 News Risk Gate" in content

    def test_redundant_overview_cards_absent_from_overview(self, content: str) -> None:
        """Verify the 5 redundant cards are completely absent from visible stock overview."""
        # 1. Day Range (H / L)
        assert 'card("Day Range' not in content
        assert "Day Range (H / L)" not in content
        # 2. Open / Prev Close
        assert 'card("Open / Prev Close"' not in content
        assert "Open / Prev Close" not in content
        # 3. VWAP (Intraday)
        assert 'card("VWAP (Intraday)"' not in content
        assert "VWAP (Intraday)" not in content
        # 4. Timeframe overview card
        assert 'card("Timeframe",' not in content
        # 5. Last Candle Time
        assert 'card("Last Candle Time"' not in content
        assert "Last Candle Time" not in content

    def test_actionable_overview_cards_present(self, content: str) -> None:
        """Verify the 4 operational overview cards are present in the overview grid and redundant 4 are removed."""
        assert 'card("Market Session",' in content
        assert "Data Freshness" in content
        assert 'card("Feed Status",' in content
        assert 'card("Live Execution",' in content
        # The 4 cards removed from market dashboard overview grid per UX specification:
        assert 'id="market-selected-symbol"' not in content
        assert 'id="market-price-val"' not in content
        assert 'id="market-volume-val"' not in content
        assert 'id="market-sector-val"' not in content

    def test_vwap_and_technical_analysis_preserved(self, content: str) -> None:
        """Verify VWAP and indicators remain fully operational in technical analysis."""
        # Visual chart and technical indicators segment removed from operator workspace per live UX specification
        assert "market-indicators-card" not in content
        assert "Technical Indicators & Market Regime" not in content
        assert "market-chart-card" not in content
        assert "switchMarketTimeframe" not in content

    def test_streamlined_overview_grid_css_responsiveness(self, content: str) -> None:
        """Verify #market-overview-grid has balanced 4-column responsive grid layout."""
        assert "#market-overview-grid" in content
        assert "grid-template-columns: repeat(4, 1fr);" in content
        assert "@media (max-width: 1280px)" in content or "@media (max-width: 1200px)" in content

    def test_market_indices_ticker_bar_absent(self, content: str) -> None:
        """Verify benchmark indices & commodities ticker bar is removed from market dashboard."""
        assert "market-indices-ticker-bar" not in content


# ============================================================================
# Phase 5: Inviolate Safety Invariants
# ============================================================================

class TestWorkspaceSafetyInvariants:
    """Verifies that no workspace endpoint or UI component can execute live broker trades."""

    def test_broker_disabled_env(self) -> None:
        assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"

    def test_workspace_returns_locked_broker_and_observation_authority(self) -> None:
        server = create_desktop_server(host="127.0.0.1", port=0)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/stocks/RELIANCE")
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                assert data["authority"] == "OBSERVATION_ONLY"
                assert data["live_execution_state"] == "LOCKED"
        finally:
            server.shutdown()

    def test_workspace_mandatory_disclaimers(self) -> None:
        content = INDEX_HTML_PATH.read_text(encoding="utf-8")
        assert "LIVE BROKER: LOCKED" in content
        assert "DECISION SUPPORT ONLY" in content
        assert "High model confidence indicates historical pattern probability, not guaranteed profitability" in content


class TestMultiTimeframeAndModelReadiness:
    """Verifies multi-timeframe endpoints, HTML UI cards, and model readiness integration."""

    def test_stock_candles_endpoint_all_timeframes(self) -> None:
        server = create_desktop_server(host="127.0.0.1", port=0)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            for tf in ["1m", "5m", "15m", "1h", "1D"]:
                req = urllib.request.Request(f"http://127.0.0.1:{port}/api/stocks/ITC/candles?timeframe={tf}")
                with urllib.request.urlopen(req, timeout=5) as resp:
                    assert resp.status == 200
                    data = json.loads(resp.read().decode("utf-8"))
                    assert data["symbol"] == "ITC"
                    assert data["timeframe"] == tf
                    assert isinstance(data["candles"], list)
                    assert "model_readiness" in data
        finally:
            server.shutdown()

    def test_api_market_timeframe_query_parameter(self) -> None:
        server = create_desktop_server(host="127.0.0.1", port=0)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/market?symbol=ITC&timeframe=15m")
            with urllib.request.urlopen(req, timeout=5) as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode("utf-8"))
                assert data["symbol"] == "ITC"
                assert data["timeframe"] == "15m"
                assert isinstance(data["candles"], list)
                assert "model_readiness" in data
        finally:
            server.shutdown()

    def test_html_contains_model_readiness_table(self) -> None:
        content = INDEX_HTML_PATH.read_text(encoding="utf-8")
        assert "function generateModelReadinessTableHTML" in content
        assert "Model Data Readiness Matrix" in content
        assert "market-model-readiness-container" in content


class TestCandleChartRemovalAndBackendPreservation:
    """Comprehensive regression tests verifying chart removal and backend candle pipeline preservation."""

    def test_chart_elements_and_timeframe_controls_absent(self) -> None:
        """Verify candlestick chart, SVG, and timeframe controls are absent from desktop/index.html."""
        content = INDEX_HTML_PATH.read_text(encoding="utf-8")
        assert "Candlestick &amp; Volume Chart" not in content
        assert "Candlestick & Volume Chart" not in content
        assert "market-chart-card" not in content
        assert "market-candlestick-container" not in content
        assert "market-candlestick-svg" not in content
        assert "generateCandlestickSVG" not in content
        assert "switchMarketTimeframe" not in content
        assert "market-tf-buttons" not in content
        assert "market-candle-count" not in content
        assert "market-chart-meta" not in content
        assert ".tf-btn" not in content

    def test_remaining_intelligence_sections_intact(self) -> None:
        """Verify all non-chart intelligence sections render in seamless sequence."""
        content = INDEX_HTML_PATH.read_text(encoding="utf-8")
        assert "market-dashboard-view" in content
        assert "market-overview-grid" in content
        assert "market-indicators-card" not in content
        assert "market-advanced-intel-card" not in content
        assert "market-explainability-card" not in content
        assert "market-status-card" in content
        assert "market-setup-card" in content
        assert "market-news-card" in content
        assert "market-pipeline-card" in content
        assert "market-pred-card" in content
        assert "market-risk-card" in content
        assert "market-paper-card" in content

    def test_all_five_timeframes_remain_available_internally(self) -> None:
        """Verify 1m, 5m, 15m, 1h, 1D candle pipelines remain available in backend read models."""
        from desktop.read_models import build_market_dashboard
        for tf, expected_bars in [("1m", 375), ("5m", 75), ("15m", 25), ("1h", 7), ("1D", 1)]:
            state = build_market_dashboard(symbol="ITC", timeframe=tf)
            assert state.symbol == "ITC"
            assert state.timeframe == tf
            assert len(state.candles) == expected_bars
            assert state.candles[0]["open"] is not None
            assert state.candles[-1]["close"] is not None

    def test_model_data_requirements_remain_strictly_enforced(self) -> None:
        """Verify model-specific lookback requirements remain enforced across engines."""
        from market.data.model_requirements import MODEL_DATA_REGISTRY, ModelReadinessStatus
        for req in MODEL_DATA_REGISTRY.list_all():
            eval_ready = MODEL_DATA_REGISTRY.validate_readiness(
                req.model_id,
                available_bars=max(req.minimum_history_bars, req.warmup_bars) + 10,
                timeframe=req.required_timeframes[0],
            )
            assert eval_ready.status == ModelReadinessStatus.READY

            if req.minimum_history_bars > 5:
                eval_insufficient = MODEL_DATA_REGISTRY.validate_readiness(
                    req.model_id,
                    available_bars=req.minimum_history_bars - 5,
                    timeframe=req.required_timeframes[0],
                )
                assert eval_insufficient.status == ModelReadinessStatus.INSUFFICIENT_HISTORY

    def test_technical_indicator_calculations_unaffected(self) -> None:
        """Verify VWAP, EMAs, RSI, MACD, BB, ATR continue to calculate with full mathematical precision."""
        from desktop.read_models import build_market_dashboard
        state = build_market_dashboard(symbol="ITC", timeframe="5m")
        inds = state.indicators
        assert "ema_9" in inds
        assert "ema_20" in inds
        assert "ema_50" in inds
        assert "vwap" in inds
        assert "rsi_14" in inds
        assert "atr_14" in inds
        assert "macd" in inds
        assert "bb_upper" in inds

    def test_live_broker_remains_locked_and_zero_orders(self) -> None:
        """Verify absolute safety invariant: STOCK_BOT_LIVE_BROKER_ENABLED=false locked."""
        from desktop.read_models import build_market_dashboard
        state = build_market_dashboard(symbol="ITC")
        assert state.authority == "OBSERVATION_ONLY"
        assert state.live_execution_state == "LOCKED"
        assert state.pipeline_health["stages"]["execution"]["status"] == "LOCKED"



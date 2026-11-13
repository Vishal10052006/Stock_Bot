"""Integration tests for Desktop Top 3 Intraday Stock Selection Dashboard.

Validates:
1. StockScannerPanelState exposure of top_candidates, rejections, evaluated_count,
   qualified_count, and ranking_status.
2. build_stock_scanner() automated integration with TopIntradaySelectionEngine.
3. DesktopApplication snapshot composition with top selection fields.
4. HTTP API /api/snapshot serving top selection state.
5. HTML template compliance for:
   - "TOP 3 INTRADAY PICKS" header
   - "NO QUALIFIED INTRADAY OPPORTUNITY" banner
   - Rank badges (#1 TOP SELECTION, #2 RUNNER UP, #3 THIRD CANDIDATE)
   - Opportunity scores and score explanations
   - Universe Evaluation & Rejection Audit table
   - OBSERVATION_ONLY authority and LIVE BROKER: LOCKED safety controls
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.request import Request, urlopen
import pytest

from desktop.application import DesktopApplication
from desktop.read_models import StockScannerPanelState, build_stock_scanner
from desktop.server import create_desktop_server


class TestTop3ScannerReadModelIntegration:
    """Verify read-model contracts and automated candidate ranking integration."""

    def test_build_stock_scanner_empty_has_safe_defaults(self) -> None:
        state = build_stock_scanner(None)
        assert isinstance(state, StockScannerPanelState)
        assert state.status == "NO_DATA"
        assert state.authority == "OBSERVATION_ONLY"
        assert state.top_candidates == ()
        assert state.rejections == ()
        assert state.evaluated_count == 0
        assert state.qualified_count == 0
        assert state.ranking_status == "NO_DATA"
        d = state.as_dict()
        assert d["top_candidates"] == []
        assert d["rejections"] == []
        assert d["qualified_count"] == 0

    def test_build_stock_scanner_hydrates_top_selection_from_rows(self) -> None:
        as_of = "2026-10-28T04:30:00+00:00"
        payload = {
            "timestamp": as_of,
            "status": "READY",
            "authority": "OBSERVATION_ONLY",
            "rows": [
                # RELIANCE: qualified LONG setup
                {
                    "symbol": "RELIANCE",
                    "timestamp": as_of,
                    "price": 2500.0,
                    "strategy": "LONG",
                    "display_signal": "BUY",
                    "predicted_class": "LONG_SUCCESS",
                    "risk_status": "APPROVED",
                    "entry_reference": 2490.0,
                    "stop_reference": 2470.0,
                    "target_reference": 2540.0,
                    "long_success": 0.70,
                    "short_success": 0.10,
                    "no_edge": 0.20,
                    "confidence": 0.85,
                },
                # TCS: qualified SHORT setup
                {
                    "symbol": "TCS",
                    "timestamp": as_of,
                    "price": 3800.0,
                    "strategy": "SHORT",
                    "display_signal": "SELL",
                    "predicted_class": "SHORT_SUCCESS",
                    "risk_status": "APPROVED",
                    "entry_reference": 3810.0,
                    "stop_reference": 3840.0,
                    "target_reference": 3720.0,
                    "long_success": 0.15,
                    "short_success": 0.65,
                    "no_edge": 0.20,
                    "confidence": 0.80,
                },
                # ITC: unapproved NO_TRADE setup
                {
                    "symbol": "ITC",
                    "timestamp": as_of,
                    "price": 450.0,
                    "strategy": "NO_TRADE",
                    "display_signal": "WAIT",
                    "predicted_class": "NO_EDGE",
                    "risk_status": "UNKNOWN",
                    "long_success": 0.33,
                    "short_success": 0.33,
                    "no_edge": 0.34,
                },
            ],
        }

        state = build_stock_scanner(payload)
        assert state.status == "READY"
        assert state.authority == "OBSERVATION_ONLY"
        assert state.evaluated_count == 3
        assert state.qualified_count == 2
        assert state.ranking_status == "QUALIFIED_PICKS_FOUND"
        assert len(state.top_candidates) == 2
        assert len(state.rejections) == 1

        top_syms = [c["symbol"] for c in state.top_candidates]
        assert "RELIANCE" in top_syms
        assert "TCS" in top_syms
        assert state.rejections[0]["symbol"] == "ITC"
        assert state.rejections[0]["reason_code"] == "STRATEGY_NO_TRADE"

    def test_build_stock_scanner_zero_opportunity_state(self) -> None:
        as_of = "2026-10-28T04:30:00+00:00"
        payload = {
            "timestamp": as_of,
            "status": "READY",
            "authority": "OBSERVATION_ONLY",
            "rows": [
                {
                    "symbol": "ITC",
                    "timestamp": as_of,
                    "price": 450.0,
                    "strategy": "NO_TRADE",
                    "predicted_class": "NO_EDGE",
                },
                {
                    "symbol": "HDFCBANK",
                    "timestamp": as_of,
                    "price": 1650.0,
                    "strategy": "NO_TRADE",
                    "predicted_class": "NO_EDGE",
                },
            ],
        }
        state = build_stock_scanner(payload)
        assert state.qualified_count == 0
        assert state.ranking_status == "NO_QUALIFIED_OPPORTUNITY"
        assert len(state.top_candidates) == 0
        assert len(state.rejections) == 2


class TestTop3DesktopServerAndSnapshot:
    """Verify application snapshot and HTTP server serialization."""

    def test_desktop_application_snapshot_includes_top_selection(self) -> None:
        app = DesktopApplication()
        snap = app.snapshot()
        sc = snap.views["scanner"]
        assert "top_candidates" in sc
        assert "rejections" in sc
        assert "evaluated_count" in sc
        assert "qualified_count" in sc
        assert "ranking_status" in sc
        assert sc["authority"] == "OBSERVATION_ONLY"

    def test_http_snapshot_endpoint_exposes_top_selection(self) -> None:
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
                sc = data["views"]["scanner"]
                assert "top_candidates" in sc
                assert "rejections" in sc
                assert "evaluated_count" in sc
                assert "qualified_count" in sc
        finally:
            server.shutdown()
            server.server_close()


class TestTop3HtmlTemplateIntegrity:
    """Verify desktop/index.html UI components for Top 3 Intraday Selection."""

    @pytest.fixture
    def html_content(self) -> str:
        html_path = Path("desktop/index.html")
        assert html_path.exists(), "desktop/index.html must exist"
        return html_path.read_text(encoding="utf-8")

    def test_top3_header_and_title_present(self, html_content: str) -> None:
        assert "TOP 3 INTRADAY PICKS" in html_content
        assert "top3-header-card" in html_content
        assert "top3-rank-badge" in html_content
        assert "top3-rank-1" in html_content
        assert "top3-rank-2" in html_content
        assert "top3-rank-3" in html_content

    def test_zero_opportunity_banner_present(self, html_content: str) -> None:
        assert "NO QUALIFIED INTRADAY OPPORTUNITY" in html_content
        assert "no-opportunity-banner" in html_content
        assert "PREDICTIVE EDGE GATE: ≥50% OVER NEUTRAL" in html_content
        assert "QUALITY OVER QUANTITY" in html_content

    def test_rank_badges_and_medals_present(self, html_content: str) -> None:
        assert "#1 TOP SELECTION" in html_content
        assert "#2 RUNNER UP" in html_content
        assert "#3 THIRD CANDIDATE" in html_content

    def test_rejection_audit_section_present(self, html_content: str) -> None:
        assert "rejection-section" in html_content
        assert "rejection-grid" in html_content
        assert "rejection-card" in html_content
        assert "Universe Evaluation &amp; Rejection Audit" in html_content or "Universe Evaluation & Rejection Audit" in html_content

    def test_safety_and_broker_lock_present(self, html_content: str) -> None:
        assert "OBSERVATION_ONLY AUTHORITY" in html_content
        assert "LIVE BROKER: LOCKED" in html_content

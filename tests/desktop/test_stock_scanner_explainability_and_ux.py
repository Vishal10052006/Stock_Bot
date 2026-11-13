"""Comprehensive regression tests for Stock Scanner Explainability & Decision UX Upgrade.

Validates:
1. Executive Scanner Summary computation: total symbols scanned, valid opportunities,
   no-edge symbols, risk-blocked symbols, stale-data symbols, virtual orders generated.
2. Read-model contracts: build_stock_scanner, StockScannerPanelState, summary integration,
   fail-closed validation, and OBSERVATION_ONLY authority enforcement.
3. Human-readable decision explanations: translation of technical states
   (NO_EDGE, WAIT, PAPER ORDER NONE, OBSERVATION_ONLY) without data fabrication.
4. Trading plan visualization: Entry, Stop-Loss, Target, Risk/Reward, Position Sizing,
   with explicit "Not Available" fallbacks when unsupported.
5. Decision details expandable trace: prediction rationale, strategy rationale,
   risk rejection reasons, provenance, model versions, and indicators.
6. HTML/JS frontend template integrity, design system compliance, and safety locks.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import pytest

from desktop.application import DesktopApplication
from desktop.read_models import (
    StockScannerPanelState,
    build_stock_scanner,
    compute_scanner_summary,
)
from desktop.server import create_desktop_server


class TestScannerSummaryComputation:
    """Validate executive scanner metric calculation across diverse symbol states."""

    def test_empty_rows_produces_zeroed_summary(self) -> None:
        summary = compute_scanner_summary(())
        assert summary == {
            "total_scanned": 0,
            "valid_opportunities": 0,
            "no_edge_symbols": 0,
            "risk_blocked_symbols": 0,
            "stale_data_symbols": 0,
            "invalid_data_symbols": 0,
            "virtual_orders_generated": 0,
        }

    def test_multi_symbol_realistic_summary_breakdown(self) -> None:
        as_of = "2026-10-31T10:05:00+00:00"
        rows = [
            # 1. Valid opportunity (LONG, APPROVED, FILLED, fresh)
            {
                "symbol": "RELIANCE",
                "timestamp": "2026-10-31T10:04:45+00:00",  # 15s ago -> fresh
                "price": 2500.0,
                "strategy": "LONG",
                "display_signal": "BUY",
                "predicted_class": "LONG_SUCCESS",
                "risk_status": "APPROVED",
                "risk_reason": "Risk limits passed",
                "paper_order_status": "FILLED",
                "trade_id": "TR-001",
                "long_success": 0.68,
                "short_success": 0.12,
                "no_edge": 0.20,
            },
            # 2. Valid opportunity (SHORT, APPROVED, SUBMITTED, fresh)
            {
                "symbol": "TCS",
                "timestamp": "2026-10-31T10:04:30+00:00",  # 30s ago -> fresh
                "price": 3800.0,
                "strategy": "SHORT",
                "display_signal": "SELL",
                "predicted_class": "SHORT_SUCCESS",
                "risk_status": "APPROVED",
                "risk_reason": "Risk limits passed",
                "paper_order_status": "SUBMITTED",
                "trade_id": "TR-002",
                "long_success": 0.15,
                "short_success": 0.70,
                "no_edge": 0.15,
            },
            # 3. No-edge symbol (NO_TRADE, NO_EDGE, no orders, fresh)
            {
                "symbol": "ITC",
                "timestamp": "2026-10-31T10:04:50+00:00",  # 10s ago -> fresh
                "price": 450.0,
                "strategy": "NO_TRADE",
                "display_signal": "WAIT",
                "predicted_class": "NO_EDGE",
                "risk_status": "UNKNOWN",
                "risk_reason": "",
                "paper_order_status": "NONE",
                "trade_id": None,
                "long_success": 0.33,
                "short_success": 0.33,
                "no_edge": 0.34,
            },
            # 4. Risk-blocked symbol (Attempted LONG, risk REJECTED, fresh)
            {
                "symbol": "INFY",
                "timestamp": "2026-10-31T10:04:40+00:00",  # 20s ago -> fresh
                "price": 1850.0,
                "strategy": "LONG",
                "display_signal": "BUY",
                "predicted_class": "LONG_SUCCESS",
                "risk_status": "REJECTED",
                "risk_reason": "Daily maximum loss ceiling reached (₹2,000 threshold)",
                "paper_order_status": "NONE",
                "trade_id": None,
                "long_success": 0.62,
                "short_success": 0.18,
                "no_edge": 0.20,
            },
            # 5. Stale-data symbol (age = 400s > 300s, WAIT, no order)
            {
                "symbol": "HDFCBANK",
                "timestamp": "2026-10-31T09:58:20+00:00",  # 400s ago -> STALE
                "price": 1650.0,
                "strategy": "NO_TRADE",
                "display_signal": "WAIT",
                "predicted_class": "NO_EDGE",
                "risk_status": "WAIT",
                "risk_reason": "Awaiting market confirmation",
                "paper_order_status": None,
                "trade_id": None,
                "long_success": 0.30,
                "short_success": 0.30,
                "no_edge": 0.40,
            },
        ]

        summary = compute_scanner_summary(rows, as_of=as_of)
        assert summary["total_scanned"] == 5
        assert summary["valid_opportunities"] == 2  # RELIANCE, TCS
        assert summary["no_edge_symbols"] == 1      # ITC only (HDFCBANK is stale, mutually exclusive)
        assert summary["risk_blocked_symbols"] == 1  # INFY
        assert summary["stale_data_symbols"] == 1    # HDFCBANK (>300s)
        assert summary["invalid_data_symbols"] == 0
        assert summary["virtual_orders_generated"] == 2  # RELIANCE, TCS
        # Mutual exclusivity invariant:
        assert (
            summary["valid_opportunities"]
            + summary["no_edge_symbols"]
            + summary["risk_blocked_symbols"]
            + summary["stale_data_symbols"]
            + summary["invalid_data_symbols"]
            == summary["total_scanned"]
        )

    def test_six_invalid_symbols_produce_zero_actionable_opportunities(self) -> None:
        """Reproduce and certify the November 2 live audit scenario:
        Six symbols with missing/invalid timestamps must strictly yield zero valid opportunities
        and exactly six invalid data counts, rejecting READY status to DATA_INVALID.
        """
        as_of = "2026-11-02T04:15:19.179727+00:00"
        rows = [
            {"symbol": "RELIANCE", "price": 1239.4, "display_signal": "BUY", "risk_status": "APPROVED", "predicted_class": "LONG_SUCCESS", "timestamp": None},
            {"symbol": "ITC", "price": 269.05, "display_signal": "BUY", "risk_status": "APPROVED", "predicted_class": "LONG_SUCCESS", "timestamp": None},
            {"symbol": "HDFCBANK", "price": 694.0, "display_signal": "BUY", "risk_status": "APPROVED", "predicted_class": "LONG_SUCCESS", "timestamp": None},
            {"symbol": "TCS", "price": 2537.4, "display_signal": "BUY", "risk_status": "APPROVED", "predicted_class": "LONG_SUCCESS", "timestamp": None},
            {"symbol": "EICHERMOT", "price": 7169.5, "display_signal": "WAIT", "risk_status": "WAIT", "predicted_class": "NO_EDGE", "timestamp": None},
            {"symbol": "INFY", "price": 1181.6, "display_signal": "WAIT", "risk_status": "WAIT", "predicted_class": "NO_EDGE", "timestamp": None},
        ]
        payload = {
            "status": "READY",
            "timestamp": as_of,
            "authority": "OBSERVATION_ONLY",
            "rows": rows,
        }
        state = build_stock_scanner(payload)
        summary = state.summary

        # Assert total consistency between summary, candidate ranking, and operational status:
        assert summary["total_scanned"] == 6
        assert summary["valid_opportunities"] == 0
        assert summary["invalid_data_symbols"] == 6
        assert summary["stale_data_symbols"] == 0
        assert summary["no_edge_symbols"] == 0
        assert summary["risk_blocked_symbols"] == 0
        assert (
            summary["valid_opportunities"]
            + summary["no_edge_symbols"]
            + summary["risk_blocked_symbols"]
            + summary["stale_data_symbols"]
            + summary["invalid_data_symbols"]
            == summary["total_scanned"]
        )
        # Scanner MUST NOT be READY when all 6 symbols have invalid timestamps!
        assert state.status == "DATA_INVALID"
        assert state.qualified_count == 0
        assert len(state.top_candidates) == 0
        assert len(state.rejections) == 6
        for rej in state.rejections:
            assert rej["reason_code"] == "INVALID_TIMESTAMP"
            assert "Observation timestamp is missing or malformed" in rej["reason_description"]

    def test_timestamp_integrity_and_timezone_handling(self) -> None:
        """Validate timestamp conversion across naive, timezone-aware, future, and malformed values."""
        as_of = "2026-11-02T10:00:00+05:30"
        rows = [
            # 1. Valid timezone-aware IST timestamp (fresh)
            {
                "symbol": "RELIANCE",
                "price": 1250.0,
                "timestamp": "2026-11-02T09:59:30+05:30",  # 30s ago
                "strategy": "LONG",
                "predicted_class": "LONG_SUCCESS",
                "risk_status": "APPROVED",
                "entry_reference": 1248.0,
                "stop_reference": 1240.0,
                "target_reference": 1264.0,
                "long_success": 0.65,
                "no_edge": 0.15,
            },
            # 2. Valid timezone-aware UTC timestamp (fresh)
            {
                "symbol": "TCS",
                "price": 2500.0,
                "timestamp": "2026-11-02T04:29:45+00:00",  # 15s ago (10:00 IST is 04:30 UTC)
                "strategy": "SHORT",
                "predicted_class": "SHORT_SUCCESS",
                "risk_status": "APPROVED",
                "entry_reference": 2502.0,
                "stop_reference": 2515.0,
                "target_reference": 2476.0,
                "short_success": 0.68,
                "no_edge": 0.12,
            },
            # 3. Future lookahead timestamp (> 2.0s skew)
            {
                "symbol": "INFY",
                "price": 1200.0,
                "timestamp": "2026-11-02T10:05:00+05:30",  # 300s in future
                "strategy": "LONG",
                "predicted_class": "LONG_SUCCESS",
                "risk_status": "APPROVED",
                "entry_reference": 1198.0,
                "stop_reference": 1190.0,
                "target_reference": 1214.0,
            },
            # 4. Malformed timestamp string
            {
                "symbol": "ITC",
                "price": 270.0,
                "timestamp": "INVALID-DATE-STRING",
                "strategy": "LONG",
                "predicted_class": "LONG_SUCCESS",
                "risk_status": "APPROVED",
            },
            # 5. Stale timestamp (> 300s)
            {
                "symbol": "HDFCBANK",
                "price": 700.0,
                "timestamp": "2026-11-02T09:50:00+05:30",  # 600s ago
                "strategy": "LONG",
                "predicted_class": "LONG_SUCCESS",
                "risk_status": "APPROVED",
            },
            # 6. Missing timestamp (None)
            {
                "symbol": "EICHERMOT",
                "price": 7200.0,
                "timestamp": None,
                "strategy": "SHORT",
                "predicted_class": "SHORT_SUCCESS",
                "risk_status": "APPROVED",
            },
        ]
        summary = compute_scanner_summary(rows, as_of=as_of)
        assert summary["total_scanned"] == 6
        assert summary["valid_opportunities"] == 2  # RELIANCE, TCS
        assert summary["stale_data_symbols"] == 1    # HDFCBANK (>300s)
        assert summary["invalid_data_symbols"] == 3  # INFY (future), ITC (malformed), EICHERMOT (missing)
        assert summary["no_edge_symbols"] == 0
        assert summary["risk_blocked_symbols"] == 0
        assert (
            summary["valid_opportunities"]
            + summary["stale_data_symbols"]
            + summary["invalid_data_symbols"]
            + summary["no_edge_symbols"]
            + summary["risk_blocked_symbols"]
            == summary["total_scanned"]
        )


class TestStockScannerReadModelContracts:
    """Validate read-model integration and fail-closed safety constraints."""

    def test_build_stock_scanner_none_input(self) -> None:
        state = build_stock_scanner(None)
        assert state.status == "NO_DATA"
        assert state.timestamp is None
        assert state.rows == ()
        assert state.authority == "OBSERVATION_ONLY"
        assert state.summary is not None
        assert state.summary["total_scanned"] == 0
        assert state.summary["valid_opportunities"] == 0

    def test_build_stock_scanner_hydrates_summary(self) -> None:
        payload = {
            "status": "READY",
            "timestamp": "2026-10-31T10:05:00+00:00",
            "authority": "OBSERVATION_ONLY",
            "rows": [
                {
                    "symbol": "RELIANCE",
                    "timestamp": "2026-10-31T10:05:00+00:00",
                    "price": 2500.0,
                    "strategy": "LONG",
                    "risk_status": "APPROVED",
                    "predicted_class": "LONG_SUCCESS",
                    "paper_order_status": "FILLED",
                    "trade_id": "TR-001",
                }
            ],
        }
        state = build_stock_scanner(payload)
        assert state.status == "READY"
        assert state.authority == "OBSERVATION_ONLY"
        assert len(state.rows) == 1
        assert state.summary["total_scanned"] == 1
        assert state.summary["valid_opportunities"] == 1
        assert state.summary["virtual_orders_generated"] == 1

        # as_dict includes summary
        d = state.as_dict()
        assert d["summary"]["total_scanned"] == 1
        assert d["authority"] == "OBSERVATION_ONLY"

    def test_build_stock_scanner_rejects_non_observational_authority(self) -> None:
        payload = {
            "status": "READY",
            "authority": "LIVE_TRADING_AUTHORIZED",
            "rows": [],
        }
        with pytest.raises(ValueError, match="authority must remain observational"):
            build_stock_scanner(payload)

    def test_build_stock_scanner_rejects_invalid_status(self) -> None:
        payload = {
            "status": "UNKNOWN_MALFORMED",
            "authority": "OBSERVATION_ONLY",
            "rows": [],
        }
        with pytest.raises(ValueError, match="invalid stock scanner status"):
            build_stock_scanner(payload)


class TestStockScannerHtmlTemplateIntegrity:
    """Verify desktop/index.html UI components, explainability elements, and design rules."""

    @pytest.fixture
    def html_content(self) -> str:
        html_path = Path("desktop/index.html")
        assert html_path.exists(), "desktop/index.html must exist"
        return html_path.read_text(encoding="utf-8")

    def test_executive_summary_elements_present(self, html_content: str) -> None:
        assert "function renderScanner(v)" in html_content
        assert "scanner-summary-grid" in html_content
        assert "Total Scanned" in html_content
        assert "Valid Opportunities" in html_content
        assert "No-Edge Symbols" in html_content
        assert "Risk-Blocked" in html_content
        assert "Stale Data" in html_content
        assert "Virtual Orders" in html_content

    def test_human_readable_decision_explanations_present(self, html_content: str) -> None:
        # Mandatory translations from user requirements:
        assert "No sufficiently strong predictive advantage identified." in html_content
        assert "Trading is blocked or postponed;" in html_content
        assert "No virtual order generated." in html_content
        assert "System is restricted to observation." in html_content

    def test_stock_decision_card_elements_present(self, html_content: str) -> None:
        assert "scanner-card" in html_content
        assert "scanner-sym-name" in html_content
        assert "scanner-co-name" in html_content
        assert "SCANNER_COMPANY_NAMES" in html_content
        assert "Reliance Industries Ltd" in html_content
        assert "Tata Consultancy Services Ltd" in html_content

        # 4 decision pillars
        assert "Model Prediction" in html_content
        assert "Strategy Status" in html_content
        assert "Risk Approval Status" in html_content
        assert "Virtual Order Status" in html_content
        assert "Model Confidence" in html_content

    def test_prediction_probabilities_and_visual_bar_present(self, html_content: str) -> None:
        assert "PREDICTION PROBABILITIES WITH ACTUAL CLASS LABELS" in html_content
        assert "prob-bar" in html_content
        assert "prob-segment-long" in html_content
        assert "prob-segment-short" in html_content
        assert "prob-segment-noedge" in html_content
        assert "Long Success (Bullish)" in html_content
        assert "Short Success (Bearish)" in html_content
        assert "No Edge (Neutral / Stand Aside)" in html_content

    def test_trading_plan_visualization_present(self, html_content: str) -> None:
        assert "Trading Plan Visualization" in html_content
        assert "Entry Reference" in html_content
        assert "Stop-Loss" in html_content
        assert "Target Price" in html_content
        assert "Risk / Reward" in html_content
        assert "Position Sizing" in html_content
        # Explicit Not Available fallback
        assert "Not Available" in html_content

    def test_decision_details_accordion_present(self, html_content: str) -> None:
        assert "Decision Details &amp; Technical Audit Trace" in html_content or "Decision Details & Technical Audit Trace" in html_content
        assert "Prediction &amp; Strategy Rationale" in html_content or "Prediction & Strategy Rationale" in html_content
        assert "Risk Verification &amp; Order State" in html_content or "Risk Verification & Order State" in html_content
        assert "Provenance &amp; Telemetry Trace" in html_content or "Provenance & Telemetry Trace" in html_content
        assert "Relevant Technical Indicators" in html_content
        assert "Audit Fingerprint" in html_content

    def test_data_freshness_badge_policy_enforced(self, html_content: str) -> None:
        assert "LIVE FRESH" in html_content
        assert "DELAYED" in html_content
        assert "STALE" in html_content
        assert "UNAVAILABLE" in html_content

    def test_visual_design_system_tokens(self, html_content: str) -> None:
        assert "#ffd60a" in html_content  # Yellow primary
        assert "#ff3b4e" in html_content  # Red primary
        assert "#10b981" in html_content  # Green approved
        assert "badge-approved" in html_content
        assert "badge-blocked" in html_content
        assert "badge-wait" in html_content
        assert "badge-neutral" in html_content

    def test_safety_invariants_and_authority_locks(self, html_content: str) -> None:
        assert "OBSERVATION_ONLY AUTHORITY" in html_content
        assert "LIVE BROKER: LOCKED" in html_content


class TestDesktopServerScannerIntegration:
    """Verify desktop application snapshot exposes the scanner with summary metrics."""

    def test_desktop_application_snapshot_includes_scanner_with_summary(self) -> None:
        app = DesktopApplication()
        snap = app.snapshot()
        assert "scanner" in snap.views
        scanner_view = snap.views["scanner"]
        assert scanner_view["status"] == "NO_DATA"
        assert scanner_view["authority"] == "OBSERVATION_ONLY"
        assert "summary" in scanner_view
        assert scanner_view["summary"]["total_scanned"] == 0

    def test_http_server_serves_scanner_in_snapshot(self) -> None:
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
                assert "scanner" in data["views"]
                sc = data["views"]["scanner"]
                assert sc["authority"] == "OBSERVATION_ONLY"
                assert "summary" in sc
        finally:
            server.shutdown()
            server.server_close()

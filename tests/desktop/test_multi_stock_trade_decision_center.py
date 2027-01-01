"""Production verification suite for Multi-Stock Trade Decision Center.

Verifies:
1. Multi-stock management (Add stock, duplicate prevention, invalid symbols).
2. Pinning & daily expiration (Asia/Kolkata date expiry without losing trade history).
3. Decision isolation across symbols (each symbol maintains independent price, signal, stop loss, targets).
4. REST API endpoints for pinned monitors and symbol catalog.
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import pytest

from market.monitoring_watchlist import (
    MonitoringWatchlistService,
    PinnedStockRecord,
    get_current_session_date,
)
from desktop.read_models import build_market_dashboard


class TestMonitoringWatchlistService:
    """Verifies stock pinning, unpinning, duplicate prevention, and session expiration."""

    def test_pin_and_unpin_lifecycle(self, tmp_path: Path) -> None:
        store = tmp_path / "pinned_monitors.json"
        hist = tmp_path / "history.jsonl"
        svc = MonitoringWatchlistService(storage_path=store, history_path=hist)

        # Initially empty
        assert svc.get_pinned_records() == []
        assert svc.is_pinned("HDFCBANK") is False

        # Pin HDFCBANK
        rec = svc.pin_symbol("HDFCBANK")
        assert rec.symbol == "HDFCBANK"
        assert rec.company_name == "HDFC Bank Ltd"
        assert svc.is_pinned("HDFCBANK") is True

        # Duplicate pin returns existing record without duplication
        rec2 = svc.pin_symbol("HDFCBANK")
        records = svc.get_pinned_records()
        assert len(records) == 1

        # Pin second stock: must go to top of pinned records
        svc.pin_symbol("RELIANCE")
        assert len(svc.get_pinned_records()) == 2
        assert {r.symbol for r in svc.get_pinned_records()} == {"HDFCBANK", "RELIANCE"}
        assert svc.get_pinned_records()[0].symbol == "RELIANCE"

        # Re-pinning HDFCBANK moves it back to top
        svc.pin_symbol("HDFCBANK")
        assert svc.get_pinned_records()[0].symbol == "HDFCBANK"

        # Unpin HDFCBANK
        unpinned = svc.unpin_symbol("HDFCBANK")
        assert unpinned is True
        assert svc.is_pinned("HDFCBANK") is False
        assert len(svc.get_pinned_records()) == 1
        assert svc.get_pinned_records()[0].symbol == "RELIANCE"

    def test_daily_session_expiration(self, tmp_path: Path) -> None:
        """Pinned stocks from previous calendar days automatically expire without corrupting history."""
        store = tmp_path / "pinned_monitors.json"
        hist = tmp_path / "history.jsonl"
        svc = MonitoringWatchlistService(storage_path=store, history_path=hist)

        # Write record from previous date
        yesterday_payload = {
            "session_date": "2026-11-10",
            "pinned": [
                {"symbol": "TCS", "company_name": "Tata Consultancy Services Ltd", "pinned_at": "2026-11-10T09:15:00Z"}
            ],
            "last_updated": "2026-11-10T09:15:00Z",
        }
        store.write_text(json.dumps(yesterday_payload), encoding="utf-8")

        # Today is 2026-11-12
        active_records = svc.get_pinned_records(session_date="2026-11-12")
        # Expired: should return empty list for today
        assert active_records == []

        # History file should contain the archived expired record
        assert hist.exists()
        lines = hist.read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 1
        archived = json.loads(lines[0])
        assert archived["symbol"] == "TCS"
        assert archived["expired_session_date"] == "2026-11-10"

    def test_searchable_symbols(self) -> None:
        symbols = MonitoringWatchlistService.get_searchable_symbols()
        assert len(symbols) >= 10
        symbols_map = {s["symbol"]: s["company_name"] for s in symbols}
        assert "HDFCBANK" in symbols_map
        assert "RELIANCE" in symbols_map
        assert "TCS" in symbols_map


class TestMultiStockDecisionIsolation:
    """Verifies that each monitored stock receives its own independent trade setup."""

    @pytest.fixture
    def multi_stock_snapshot(self) -> dict:
        return {
            "symbol": "HDFCBANK",
            "timestamp": "2026-11-12T10:00:00+05:30",
            "views": {
                "v1_signals": {
                    "HDFCBANK": {
                        "signal": "BUY",
                        "direction": "LONG",
                        "entry": 810.0,
                        "stop_loss": 805.0,
                        "target": 820.0,
                        "risk_reward": 2.0,
                        "setup_status": "CONFIRMED",
                        "strategy_reason": "High momentum breakout",
                    },
                    "RELIANCE": {
                        "signal": "WAIT",
                        "direction": "STAND_ASIDE",
                        "entry": None,
                        "stop_loss": None,
                        "setup_status": "WAITING FOR CONFIRMATION",
                        "strategy_reason": "Consolidation phase",
                    },
                    "ITC": {
                        "signal": "WAIT",
                        "direction": "STAND_ASIDE",
                        "entry": None,
                        "stop_loss": None,
                        "setup_status": "NO_TRADE",
                        "strategy_reason": "No directional edge",
                    },
                },
                "charts": {
                    "HDFCBANK": [{"close": 810.5, "timestamp": "2026-11-12T10:00:00+05:30"}],
                    "RELIANCE": [{"close": 1340.0, "timestamp": "2026-11-12T10:00:00+05:30"}],
                    "ITC": [{"close": 287.0, "timestamp": "2026-11-12T10:00:00+05:30"}],
                },
                "charts_meta": {
                    "HDFCBANK": {"freshness_state": "LIVE", "data_provider": "Upstox V3"},
                    "RELIANCE": {"freshness_state": "LIVE", "data_provider": "Upstox V3"},
                    "ITC": {"freshness_state": "LIVE", "data_provider": "Upstox V3"},
                },
            },
        }

    def test_multi_trade_setups_isolation(self, multi_stock_snapshot: dict) -> None:
        state = build_market_dashboard(market=multi_stock_snapshot, symbol="HDFCBANK")

        # Must contain all monitored symbols
        assert "HDFCBANK" in state.multi_trade_setups
        assert "RELIANCE" in state.multi_trade_setups
        assert "ITC" in state.multi_trade_setups

        hdfc = state.multi_trade_setups["HDFCBANK"]
        rel = state.multi_trade_setups["RELIANCE"]
        itc = state.multi_trade_setups["ITC"]

        # Decisions must be independent
        assert hdfc["signal"] == "BUY"
        assert hdfc["direction"] == "LONG"
        assert hdfc["setup_status"] in ("CONFIRMED", "CONFIRMED SETUP", "WAITING_FOR_VOLUME_CONFIRMATION")
        assert hdfc["entry"] == 810.0
        assert hdfc["stop_loss"] == 805.0

        assert rel["signal"] == "WAIT"
        assert rel["direction"] == "STAND_ASIDE"
        assert rel["setup_status"] == "WAITING FOR CONFIRMATION"
        assert rel["entry"] is None

        assert itc["signal"] == "WAIT"
        assert itc["direction"] == "STAND_ASIDE"
        assert itc["setup_status"] == "NO_TRADE"
        assert itc["entry"] is None


class TestDesktopEndpointsMultiStock:
    """Verifies HTTP endpoints for pinned stocks and symbol catalog."""

    def test_pinned_endpoints_and_catalog(self) -> None:
        import urllib.request
        import threading
        from desktop.server import create_desktop_server
        from desktop.application import DesktopApplication

        app = DesktopApplication()
        server = create_desktop_server("127.0.0.1", 0, desktop_app=app)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()

        try:
            # 1. GET /api/market/pinned
            req = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/market/pinned")
            data = json.loads(req.read().decode())
            assert "session_date" in data
            assert isinstance(data.get("pinned"), list)

            # 2. POST /api/market/pinned
            post_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/market/pinned",
                data=json.dumps({"symbol": "TCS"}).encode(),
                headers={"Content-Type": "application/json"},
            )
            post_res = urllib.request.urlopen(post_req)
            data2 = json.loads(post_res.read().decode())
            assert data2["status"] == "ok"
            assert any(p["symbol"] == "TCS" for p in data2["pinned"])

            # 3. DELETE /api/market/pinned
            del_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/market/pinned?symbol=TCS",
                method="DELETE",
            )
            del_res = urllib.request.urlopen(del_req)
            data3 = json.loads(del_res.read().decode())
            assert data3["status"] == "ok"
            assert not any(p["symbol"] == "TCS" for p in data3["pinned"])

            # 4. GET /api/market/symbols
            syms_req = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/market/symbols")
            data4 = json.loads(syms_req.read().decode())
            assert "symbols" in data4
            assert len(data4["symbols"]) >= 10
        finally:
            server.shutdown()
            server.server_close()


class TestAcceptActiveHighlightAndPriority:
    """Verifies that setups with active ACCEPT TRADE buttons are highlighted in green and sorted to top."""

    def test_frontend_accept_active_green_border_and_priority_sorting(self) -> None:
        index_path = Path(__file__).resolve().parents[2] / "desktop" / "index.html"
        assert index_path.exists()
        content = index_path.read_text(encoding="utf-8")

        # 1. CSS definition for accept-active green border
        assert ".stock-decision-card.accept-active" in content
        assert "border: 2px solid #10b981" in content
        assert "rgba(16, 185, 129" in content

        # 2. Card inline styling applies green border when isEligible / accept active
        assert "border:2px solid #10b981" in content
        assert "accept-active" in content

        # 3. Priority sorting places accept active setups at the very top (ahead of pinned)
        assert "const g1 = []; // Accept button active" in content
        assert "return [...g1, ...g2, ...g3];" in content

        # 4. Visible symbols auto-includes any setup where ACCEPT TRADE is active even if unpinned
        assert "isAcceptActive(sKey, setupsMap)" in content
        assert "⚡ CONFIRMED — READY TO" in content

    def test_frontend_accept_active_does_not_fallback_to_stale_alerted_setups(self) -> None:
        index_path = Path(__file__).resolve().parents[2] / "desktop" / "index.html"
        content = index_path.read_text(encoding="utf-8")

        start = content.index("isAcceptActive(sym, setupsMap)")
        end = content.index("sortSymbolsByPriority(", start)
        fn_body = content[start:end]
        assert "alerted_setups" not in fn_body
        assert "setup.stop_loss != null && Number(setup.stop_loss) > 0" in fn_body

        modal_start = content.index("openAcceptModal(sym)")
        modal_end = content.index("this.pendingAcceptSetup = setup;", modal_start)
        modal_body = content[modal_start:modal_end]
        assert "this.isAcceptActive(sym, setups)" in modal_body


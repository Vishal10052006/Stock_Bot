"""Comprehensive tests for Paper Account Desktop Dashboard integration (Module Group D / A01-A02 / H01).

Validates:
1. Read model correctness: build_paper_account with None, PaperTradingRuntime, mapping/snapshot, and session orders.
2. Zero vs unavailable distinction.
3. Statistics & P&L calculation: equity, cash, realized/unrealized P&L, win rate, fees, slippage.
4. Snapshot bridge extraction: extract_paper_payload from views, root, or session orders.json.
5. Application snapshot hydration: automatic session paper hydration.
6. HTTP server endpoints: GET /api/paper and POST /api/paper/refresh.
7. Safety invariants: observation-only authority, live broker locked permanently.
8. Template integrity: renderPaper, filter controls, position/order tables, and safety notice.
"""

from __future__ import annotations

import json
from pathlib import Path
import threading
from urllib.request import Request, urlopen

import pandas as pd
import pytest

from desktop.application import DesktopApplication, JarvisDesktopApplication
from desktop.read_models import PaperAccountState, build_paper_account
from desktop.server import create_desktop_server
from desktop.snapshot_bridge import RuntimeSnapshotBridge
from paper.runtime import (
    PaperOrder,
    PaperOrderStatus,
    PaperPosition,
    PaperTradingConfig,
    PaperTradingRuntime,
)
from trading.strategy.models import StrategyDirection


class TestPaperAccountReadModel:
    """Test suite for build_paper_account read model."""

    def test_missing_paper_runtime_returns_safe_unavailable_state(self) -> None:
        state = build_paper_account()
        assert isinstance(state, PaperAccountState)
        assert state.execution_state == "IDLE"
        assert state.status == "UNAVAILABLE"
        assert state.data_source == "NOT_CONNECTED"
        assert state.positions == ()
        assert state.orders == ()
        assert state.authority == "OBSERVATION_ONLY"
        assert state.live_broker_locked is True
        assert state.error is not None
        assert "No paper runtime" in state.error

    def test_build_paper_account_with_runtime_instance(self) -> None:
        cfg = PaperTradingConfig(initial_equity=50_000.0, slippage_bps=5.0, fee_bps=2.0)
        runtime = PaperTradingRuntime(config=cfg)

        # Populate a position and order
        pos = PaperPosition(
            symbol="ITC",
            direction=StrategyDirection.LONG,
            quantity=100.0,
            average_price=250.0,
            realized_pnl=50.0,
        )
        runtime._positions["ITC"] = pos
        order = PaperOrder(
            timestamp=pd.Timestamp("2026-10-26 10:00:00+05:30"),
            symbol="ITC",
            direction=StrategyDirection.LONG,
            requested_price=250.0,
            fill_price=250.12,
            quantity=100.0,
            status=PaperOrderStatus.FILLED,
            fees=5.0,
            slippage_cost=12.0,
            reason="Signal buy triggered",
        )
        runtime._journal.append(order)

        prices = {"ITC": 260.0}
        state = build_paper_account(runtime, prices=prices)

        assert state.status == "ACTIVE"
        assert state.execution_state == "PAPER_ONLY"
        assert state.authority == "OBSERVATION_ONLY"
        assert state.live_broker_locked is True
        assert state.data_source == "PAPER_RUNTIME"
        assert state.initial_equity == 50_000.0
        assert len(state.positions) == 1
        assert state.positions[0]["symbol"] == "ITC"
        assert len(state.orders) == 1
        assert state.orders[0]["symbol"] == "ITC"
        # Unrealized P&L: (260 - 250) * 100 = 1000
        assert state.unrealized_pnl == 1000.0
        # Exposure: 260 * 100 = 26000
        assert state.gross_exposure == 26000.0
        # Stats
        assert state.session_statistics["orders"] == 1
        assert state.session_statistics["open_positions"] == 1
        assert state.session_statistics["total_fees"] == 5.0
        assert state.session_statistics["total_slippage"] == 12.0

    def test_build_paper_account_with_missing_mark_price_falls_back_gracefully(self) -> None:
        cfg = PaperTradingConfig(initial_equity=100_000.0)
        runtime = PaperTradingRuntime(config=cfg)
        runtime._positions["RELIANCE"] = PaperPosition(
            symbol="RELIANCE",
            direction=StrategyDirection.LONG,
            quantity=10.0,
            average_price=2400.0,
        )
        # Empty prices dictionary - should not raise ValueError
        state = build_paper_account(runtime, prices={})
        assert state.status == "ACTIVE"
        assert len(state.positions) == 1
        assert state.positions[0]["symbol"] == "RELIANCE"

    def test_build_paper_account_from_dictionary_payload(self) -> None:
        payload = {
            "status": "READY",
            "execution_state": "PAPER_ONLY",
            "data_source": "RUNTIME_SNAPSHOT",
            "initial_equity": 100_000.0,
            "cash": 95_000.0,
            "equity": 105_000.0,
            "realized_pnl": 5_000.0,
            "unrealized_pnl": 5_000.0,
            "gross_exposure": 10_000.0,
            "positions": [
                {
                    "symbol": "TCS",
                    "direction": "LONG",
                    "quantity": 10.0,
                    "average_price": 3500.0,
                    "unrealized_pnl": 500.0,
                }
            ],
            "orders": [
                {
                    "order_id": "ORD-001",
                    "symbol": "TCS",
                    "side": "BUY",
                    "quantity": 10.0,
                    "filled_price": 3500.0,
                    "status": "FILLED",
                    "fee": 7.0,
                    "slippage": 15.0,
                }
            ],
        }
        state = build_paper_account(payload)
        assert state.status == "READY"
        assert state.cash == 95_000.0
        assert state.equity == 105_000.0
        assert state.realized_pnl == 5_000.0
        assert state.unrealized_pnl == 5_000.0
        assert state.gross_exposure == 10_000.0
        assert len(state.positions) == 1
        assert len(state.orders) == 1
        assert state.session_statistics["total_fees"] == 7.0
        assert state.session_statistics["total_slippage"] == 15.0

    def test_build_paper_account_from_session_orders_list(self) -> None:
        orders = [
            {
                "order_id": "ORD-1",
                "symbol": "ITC",
                "side": "BUY",
                "quantity": 100.0,
                "requested_price": 260.0,
                "filled_price": 260.1,
                "fee": 5.2,
                "slippage": 10.0,
                "status": "FILLED",
            },
            {
                "order_id": "ORD-2",
                "symbol": "ITC",
                "side": "SELL",
                "quantity": 100.0,
                "entry_price": 260.1,
                "exit_price": 262.5,
                "net_pnl": 234.8,
                "fee": 5.2,
                "status": "SQUARED_OFF",
            },
        ]
        state = build_paper_account(session_orders=orders)
        assert state.status == "ACTIVE"
        assert state.realized_pnl == 234.8
        assert state.cash == 100_234.8
        assert state.equity == 100_234.8
        assert state.session_statistics["closed_trades"] == 1
        assert state.session_statistics["winning_trades"] == 1
        assert state.session_statistics["win_rate"] == 100.0


class TestSnapshotBridgePaperExtraction:
    """Test suite for RuntimeSnapshotBridge.extract_paper_payload."""

    def test_extract_paper_payload_from_views(self) -> None:
        data = {
            "views": {
                "paper": {
                    "equity": 102_000.0,
                    "realized_pnl": 2_000.0,
                    "orders": [{"symbol": "ITC", "status": "FILLED"}],
                }
            }
        }
        res = RuntimeSnapshotBridge.extract_paper_payload(data)
        assert res is not None
        assert res["equity"] == 102_000.0

    def test_extract_paper_payload_from_root(self) -> None:
        data = {
            "paper": {
                "equity": 98_000.0,
                "realized_pnl": -2_000.0,
                "positions": [],
            }
        }
        res = RuntimeSnapshotBridge.extract_paper_payload(data)
        assert res is not None
        assert res["equity"] == 98_000.0

    def test_extract_paper_payload_hydrates_from_session_orders_file(self, tmp_path: Path) -> None:
        sess_dir = tmp_path / "sessions" / "TEST-SESS"
        sess_dir.mkdir(parents=True)
        orders_file = sess_dir / "orders.json"
        orders_file.write_text(
            json.dumps([
                {"symbol": "SBIN", "side": "BUY", "quantity": 50, "status": "FILLED"}
            ]),
            encoding="utf-8",
        )
        res = RuntimeSnapshotBridge.extract_paper_payload(
            {"session_id": "TEST-SESS"},
            session_id="TEST-SESS",
            base_dir=tmp_path,
        )
        assert res is not None
        assert len(res["orders"]) == 1
        assert res["orders"][0]["symbol"] == "SBIN"
        assert res["status"] == "ACTIVE"


class TestDesktopApplicationPaperHydration:
    """Test suite for desktop application paper hydration."""

    def test_snapshot_includes_paper_view_with_authoritative_contract(self) -> None:
        app = DesktopApplication()
        snap = app.snapshot()
        assert "paper" in snap.views
        paper = snap.views["paper"]
        assert "execution_state" in paper
        assert "equity" in paper
        assert "cash" in paper
        assert "realized_pnl" in paper
        assert "unrealized_pnl" in paper
        assert "positions" in paper
        assert "orders" in paper
        assert "authority" in paper
        assert paper["authority"] == "OBSERVATION_ONLY"
        assert paper["live_broker_locked"] is True


class TestDesktopServerPaperEndpoints:
    """Test suite for DesktopServer /api/paper and /api/paper/refresh HTTP endpoints."""

    def test_get_paper_endpoint(self) -> None:
        app = JarvisDesktopApplication(include_unified=True)
        server = create_desktop_server(desktop_app=app, host="127.0.0.1", port=0)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            req = Request(f"http://127.0.0.1:{port}/api/paper")
            with urlopen(req, timeout=5) as response:
                assert response.status == 200
                data = json.loads(response.read().decode("utf-8"))
                assert "execution_state" in data
                assert "authority" in data
                assert data["authority"] == "OBSERVATION_ONLY"
                assert data["live_broker_locked"] is True
                assert "session_statistics" in data
        finally:
            server.shutdown()
            server.server_close()

    def test_post_paper_refresh_endpoint(self) -> None:
        app = JarvisDesktopApplication(include_unified=True)
        server = create_desktop_server(desktop_app=app, host="127.0.0.1", port=0)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            req = Request(f"http://127.0.0.1:{port}/api/paper/refresh", data=b"{}", method="POST")
            with urlopen(req, timeout=5) as response:
                assert response.status == 200
                data = json.loads(response.read().decode("utf-8"))
                assert "execution_state" in data
                assert data["live_broker_locked"] is True
        finally:
            server.shutdown()
            server.server_close()


class TestDesktopTemplateIntegrity:
    """Test suite for desktop/index.html UI rendering and safety guarantees."""

    def test_index_html_contains_paper_components(self) -> None:
        html = Path("desktop/index.html").read_text(encoding="utf-8")
        assert "renderPaper" in html
        assert "refreshPaperAccount" in html
        assert "updatePaperFilters" in html
        assert "LIVE BROKER LOCKED" in html
        assert "OBSERVATION_ONLY" in html
        assert "Open Paper Positions" in html
        assert "Paper Orders &amp; Execution History" in html or "Paper Orders & Execution History" in html
        assert "Paper Trading Safety Boundary &amp; Governance Invariants" in html or "Paper Trading Safety Boundary & Governance Invariants" in html

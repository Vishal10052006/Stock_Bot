"""Integration tests for Desktop Server Trading Assistant and Recommendation APIs."""

import json
from pathlib import Path
import pytest
from urllib.request import Request, urlopen

from desktop.application import DesktopApplication
from desktop.server import create_desktop_server
from jarvis.core.adapters import register_all_roadmap_tools
from jarvis.core.audit import AuditLog
from jarvis.core.orchestrator import JarvisOrchestrator
from jarvis.core.permissions import PermissionManager
from jarvis.core.tools import ToolRegistry
from journal.user_trading.models import UserTradeRecord
from journal.user_trading.reconciliation import UserTradeReconciliationService
from trading.recommendation.models import (
    RecommendationDirection,
    RecommendationRecord,
    RecommendationStatus,
)
from trading.recommendation.store import RecommendationStore


@pytest.fixture
def running_server(tmp_path):
    rec_store = RecommendationStore(storage_dir=tmp_path / "recommendations")
    reconciliation = UserTradeReconciliationService(
        storage_dir=tmp_path / "user_trades",
        recommendation_store=rec_store,
    )

    # Seed one recommendation
    rec = RecommendationRecord(
        recommendation_id="REC-RELIANCE-201",
        symbol="RELIANCE",
        exchange="NSE",
        decision_timestamp="2026-11-11T09:30:00+05:30",
        market_timeframe="15m",
        recommended_direction=RecommendationDirection.BUY,
        entry_price=2450.0,
        entry_zone_low=2448.0,
        entry_zone_high=2452.0,
        stop_loss_price=2430.0,
        target_1=2480.0,
        target_2=2500.0,
        target_3=None,
        expected_risk_reward=1.5,
        expected_return=0.012,
        directional_probability=0.68,
        probability_calibrated=True,
        prediction_uncertainty=0.008,
        strategy_name="TrendBreakoutStrategy",
        strategy_version="v1.2",
        model_name="EnsemblePredictor",
        model_version="v2.0-calibrated",
        market_regime="TRENDING_BULLISH",
        regime_confidence=0.85,
        supporting_evidence=("Strong momentum",),
        invalidation_conditions=("SL hit",),
        expiry_time="2026-11-11T15:15:00+05:30",
        risk_assessment_status="APPROVE",
        risk_reason_code="APPROVED",
        suggested_quantity=25.0,
        reference_capital=100000.0,
        estimated_capital_required=61250.0,
        estimated_max_loss=500.0,
        estimated_charges=15.0,
        estimated_slippage_bps=2.0,
    )
    rec_store.save(rec)

    registry = ToolRegistry()
    register_all_roadmap_tools(registry)

    from jarvis.integrations.trading_assistant import TradingAssistantAdapter, TradingAssistantService
    svc = TradingAssistantService(recommendation_store=rec_store, reconciliation_service=reconciliation)
    TradingAssistantAdapter(svc).register_tools(registry)

    pm = PermissionManager()
    audit = AuditLog()
    orch = JarvisOrchestrator(tool_registry=registry, permission_manager=pm, audit_log=audit)

    server = create_desktop_server(
        host="127.0.0.1",
        port=0,
        orchestrator=orch,
        desktop_app=DesktopApplication(),
        index_html_path=Path("desktop/index.html"),
    )
    # Inject test service into server handler
    server.RequestHandlerClass.trading_assistant_service = svc

    import threading
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    host, port = server.server_address
    base_url = f"http://{host}:{port}"
    yield base_url, svc, rec

    server.shutdown()
    server.server_close()


def test_get_recommendations_endpoint(running_server):
    base_url, svc, rec = running_server
    req = Request(f"{base_url}/api/trading/recommendations")
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert data["count"] >= 1
        assert data["recommendations"][0]["symbol"] == "RELIANCE"


def test_screenshot_upload_endpoint(running_server):
    base_url, _, _ = running_server
    payload = {
        "raw_text": "Groww Orders History RELIANCE BUY Avg Price: 2450.50 Qty: 25 Charges: 18.50",
        "filename": "groww_sample.png",
    }
    req = Request(
        f"{base_url}/api/trading/screenshots/upload",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert data["broker_detected"] == "Groww"
        assert data["symbol"]["value"] == "RELIANCE"
        assert data["actual_entry_price"]["value"] == 2450.50


def test_confirm_trade_and_daily_report_endpoints(running_server):
    base_url, _, rec = running_server

    # Confirm trade
    trade_payload = {
        "trade_id": "TRD-CONFIRM-1",
        "symbol": "RELIANCE",
        "direction": "BUY",
        "actual_entry_price": 2450.0,
        "actual_exit_price": 2480.0,
        "quantity": 25.0,
        "charges": 20.0,
        "entry_timestamp": "2026-11-11T09:35:00+05:30",
        "recommendation_id": rec.recommendation_id,
    }
    req = Request(
        f"{base_url}/api/trading/trades/confirm",
        data=json.dumps(trade_payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert data["trade_id"] == "TRD-CONFIRM-1"
        assert data["outcome_status"] == "WIN"
        assert data["net_pnl"] == 730.0

    # Query trades
    req_trades = Request(f"{base_url}/api/trading/trades")
    with urlopen(req_trades) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert data["count"] >= 1

    # Daily report
    req_report = Request(f"{base_url}/api/trading/reports/daily?date=2026-11-11")
    with urlopen(req_report) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert data["report_date"] == "2026-11-11"
        assert data["winning_trades"] >= 1
        assert data["net_pnl"] >= 730.0


def test_investigate_sl_endpoint(running_server):
    base_url, svc, _ = running_server

    # Add losing trade
    losing_trade = UserTradeRecord(
        trade_id="TRD-LOSS-99",
        symbol="INFY",
        direction="SHORT",
        actual_entry_price=1420.0,
        actual_exit_price=1435.0,
        quantity=30.0,
        entry_timestamp="2026-11-11T10:00:00+05:30",
        exit_timestamp="2026-11-11T10:30:00+05:30",
        charges=15.0,
    )
    svc.reconciliation.record_user_trade(losing_trade)

    req = Request(
        f"{base_url}/api/trading/investigate_sl",
        data=json.dumps({"trade_id": "TRD-LOSS-99"}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert data["trade_id"] == "TRD-LOSS-99"
        assert "classification" in data
        assert "finding_summary" in data


def test_chat_conversational_api(running_server):
    base_url, _, _ = running_server

    chat_payload = {
        "message": "Show today's stock recommendations.",
        "conversation_id": "conv_test",
    }
    req = Request(
        f"{base_url}/api/chat",
        data=json.dumps(chat_payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert data["intent_type"] == "RECOMMENDATIONS_QUERY"
        assert "RELIANCE" in data["response_text"]

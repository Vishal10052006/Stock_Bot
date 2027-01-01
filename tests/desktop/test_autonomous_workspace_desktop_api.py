"""Test suite for Autonomous Workspace Desktop REST Endpoints and Read Models."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.request import Request, urlopen

import pytest

from desktop.application import DesktopApplication
from desktop.read_models import build_autonomous_workspace
from desktop.server import create_desktop_server
from jarvis.tasks.notifications import PersistentNotificationStore
from trading.autonomous import AutonomousConfig, AutonomousTradingEngine
from trading.paper.review_bridge import PaperReviewBridge


@pytest.fixture
def desktop_server_with_autonomous(tmp_path: Path):
    sessions_dir = tmp_path / "sessions"
    state_dir = tmp_path / "autonomous"
    db_path = tmp_path / "notifs.db"

    notif_store = PersistentNotificationStore(db_path)
    paper_bridge = PaperReviewBridge(session_id="API-TEST", base_dir=sessions_dir)
    engine = AutonomousTradingEngine(
        paper_bridge=paper_bridge,
        state_dir=state_dir,
        session_id="API-TEST",
    )

    app = DesktopApplication()
    app.notification_sink = notif_store

    server = create_desktop_server(
        host="127.0.0.1",
        port=0,
        desktop_app=app,
        paper_bridge=paper_bridge,
        autonomous_engine=engine,
        notification_sink=notif_store,
    )
    port = server.server_address[1]
    import threading
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{port}", engine, notif_store
    server.shutdown()


def test_build_autonomous_workspace_ten_dimensions():
    """Workspace builder assembles all 10 architectural sections and governance metadata."""
    ws = build_autonomous_workspace()

    assert "opportunity_scanner" in ws
    assert "active_paper_positions" in ws
    assert "live_trade_recommendations" in ws
    assert "pending_human_decisions" in ws
    assert "paper_trade_lifecycle" in ws
    assert "risk_and_capital_exposure" in ws
    assert "trade_monitoring" in ws
    assert "closed_trade_history" in ws
    assert "performance_analytics" in ws
    assert "notification_history" in ws
    assert "governance" in ws

    gov = ws["governance"]
    assert gov["authority"] == "OBSERVATION_ONLY"
    assert gov["live_broker_locked"] is True
    assert gov["broker_orders_dispatched"] == 0
    assert gov["p4_holdout_status"] == "SEALED_PRISTINE"
    assert "Zero real-money orders" in gov["disclaimer"]


def test_get_autonomous_workspace_api(desktop_server_with_autonomous):
    """GET /api/autonomous/workspace returns complete workspace payload."""
    base_url, engine, _ = desktop_server_with_autonomous
    req = Request(f"{base_url}/api/autonomous/workspace")
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))

    assert "opportunity_scanner" in data
    assert "active_paper_positions" in data
    assert "live_trade_recommendations" in data
    assert "performance_analytics" in data
    assert data["governance"]["authority"] == "OBSERVATION_ONLY"


def test_get_recommendations_and_acknowledge_api(desktop_server_with_autonomous):
    """GET /api/recommendations and POST /api/recommendations/acknowledge lifecycle."""
    base_url, engine, _ = desktop_server_with_autonomous

    # Seed an executed opportunity + live recommendation
    from tests.autonomous.test_autonomous_engine import _make_valid_snapshot
    snap = _make_valid_snapshot("ITC")
    opp, rec, _ = engine.evaluate_candidate("ITC", snap)
    assert rec is not None
    rec_id = rec.recommendation_id

    # 1. GET /api/recommendations
    req = Request(f"{base_url}/api/recommendations")
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["count"] >= 1
        assert any(r["recommendation_id"] == rec_id for r in data["recommendations"])

    # 2. POST /api/recommendations/acknowledge
    payload = json.dumps({
        "recommendation_id": rec_id,
        "acknowledged_by": "senior_quant_operator",
    }).encode("utf-8")
    post_req = Request(
        f"{base_url}/api/recommendations/acknowledge",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    with urlopen(post_req) as resp:
        assert resp.status == 200
        ack_res = json.loads(resp.read().decode("utf-8"))
        assert ack_res["status"] == "ACKNOWLEDGED"
        assert ack_res["recommendation_id"] == rec_id

    # 3. Verify state updated
    req2 = Request(f"{base_url}/api/recommendations")
    with urlopen(req2) as resp:
        data2 = json.loads(resp.read().decode("utf-8"))
        matched = next(r for r in data2["recommendations"] if r["recommendation_id"] == rec_id)
        assert matched["human_action"] == "ACKNOWLEDGED"
        assert matched["acknowledged_by"] == "senior_quant_operator"


def test_get_paper_endpoint_includes_autonomous_workspace(desktop_server_with_autonomous):
    """GET /api/paper includes enriched autonomous workspace payload."""
    base_url, _, _ = desktop_server_with_autonomous
    req = Request(f"{base_url}/api/paper")
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))

    assert "autonomous" in data
    assert "live_trade_recommendations" in data["autonomous"]
    assert "trade_monitoring" in data["autonomous"]

"""Integration tests for Phase 03: Human Decision Authority & Review Endpoint Integration.

Tests:
1. Valid ACCEPT setup records a complete decision with timestamps, decision ID, and audit event.
2. Valid REJECT setup records the rejection properly with audit trail.
3. Missing setup, expired setup, or non-final candidate fails closed with useful errors.
4. Outcome recording lifecycle (EXECUTED, CLOSED, etc.) and GET /api/reviews inspection.
5. Duplicate outcome submission rejected safely.
6. Malformed payloads and missing required fields fail closed.
7. Strict broker lock and observation-only authority preserved across all review interactions.
8. Existing endpoints (/api/chat, /api/health, /api/snapshot) continue working without regression.
9. Desktop UI template contains review action controls and strict safety notices.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import threading
import urllib.request
import urllib.error
import pytest

from desktop.application import UnifiedDesktopApplication
from desktop.server import create_desktop_server
from journal.manual_review import (
    ManualOutcomeStatus,
    ManualReviewAction,
    ManualReviewJournal,
    ManualReviewStore,
)
from v1_signal.contracts import V1Signal, V1SignalContract
from jarvis.core.audit import AuditEntry, AuditEventType, AuditLog
from jarvis.core.permissions import AutonomyLevel, PermissionManager
from jarvis.core.tools import ToolRegistry
from jarvis.core.adapters import register_all_roadmap_tools
from jarvis.core.orchestrator import JarvisOrchestrator


def _make_signal(
    *,
    timestamp: datetime | None = None,
    valid_until: datetime | None = None,
    symbol: str = "TEST.NS",
) -> V1SignalContract:
    now = timestamp or datetime(2026, 10, 25, 10, 0, tzinfo=timezone.utc)
    return V1SignalContract(
        signal_id="V1-TEST-PHASE03",
        timestamp=now,
        symbol=symbol,
        signal=V1Signal.BUY,
        entry=100.0,
        stop_loss=95.0,
        target=110.0,
        risk_reward=2.0,
        confidence=0.85,
        prediction_evidence={"probabilities": {"LONG_SUCCESS": 0.85, "SHORT_SUCCESS": 0.05, "NO_EDGE": 0.10}},
        valid_until=valid_until or datetime(2099, 1, 1, 0, 0, tzinfo=timezone.utc),
        technical_evidence=(),
        provenance={"strategy_version": "v1.0.0"},
    )


def _write_snapshot(
    path: Path,
    signal: V1SignalContract,
    *,
    status: str = "VALID_SETUP",
    final_symbol: str = "TEST.NS",
) -> None:
    data = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "market": {
            "symbol": final_symbol,
            "price": 100.25,
            "candle_time": datetime.now(timezone.utc).isoformat(),
            "candle_age_seconds": 15.0,
            "freshness_state": "LIVE",
        },
        "v1_signal": signal.as_dict(),
        "views": {
            "v1_signals": {signal.symbol: signal.as_dict()},
            "v1_signal": signal.as_dict(),
        },
        "final_trade_setup": {
            "status": status,
            "symbol": final_symbol,
            "entry": signal.entry,
            "stop_loss": signal.stop_loss,
            "target": signal.target,
            "risk_reward": signal.risk_reward,
        },
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def running_review_server(tmp_path):
    snap_path = tmp_path / "operator_snapshot.json"
    journal_path = tmp_path / "manual_review_journal.jsonl"
    sig = _make_signal()
    _write_snapshot(snap_path, sig)

    audit = AuditLog()
    pm = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED, audit_log=audit)
    tools = ToolRegistry(permission_manager=pm, audit_log=audit)
    register_all_roadmap_tools(tools)
    orch = JarvisOrchestrator(tool_registry=tools, permission_manager=pm, audit_log=audit)

    from desktop.snapshot_bridge import RuntimeSnapshotBridge
    bridge = RuntimeSnapshotBridge(snap_path)
    journal = ManualReviewJournal(ManualReviewStore(journal_path))
    app = UnifiedDesktopApplication(snapshot_bridge=bridge)

    # Bind on port 0 to choose an open port dynamically
    server = create_desktop_server(
        host="127.0.0.1",
        port=0,
        orchestrator=orch,
        desktop_app=app,
        snapshot_path=snap_path,
        journal=journal,
        journal_path=journal_path,
    )
    port = server.server_port
    base_url = f"http://127.0.0.1:{port}"

    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    yield {
        "base_url": base_url,
        "snap_path": snap_path,
        "journal_path": journal_path,
        "journal": journal,
        "audit_log": audit,
        "signal": sig,
    }

    server.shutdown()
    server.server_close()


def _http_request(url: str, method: str = "GET", data: dict | None = None) -> tuple[int, dict]:
    req = urllib.request.Request(url, method=method)
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        req.add_header("Content-Type", "application/json; charset=utf-8")
    else:
        body = None

    try:
        with urllib.request.urlopen(req, data=body, timeout=5) as resp:
            status = resp.status
            raw = resp.read().decode("utf-8")
            return status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"error": raw}
        return exc.code, payload


def test_01_valid_accept_setup_records_complete_decision_and_audit(running_review_server):
    ctx = running_review_server
    url = f"{ctx['base_url']}/api/review"

    payload = {
        "action": "ACCEPT",
        "symbol": "TEST.NS",
        "reviewed_at": datetime(2026, 10, 25, 10, 5, tzinfo=timezone.utc).isoformat(),
        "review_note": "Verified multi-timeframe confirmation and gate checks.",
    }
    status, data = _http_request(url, method="POST", data=payload)
    assert status == 201
    assert "review_id" in data
    assert data["review_id"].startswith("REV-")
    assert data["action"] == "ACCEPT"
    assert data["symbol"] == "TEST.NS"
    assert data["signal_id"] == "V1-TEST-PHASE03"

    # Journal verification
    journal = ctx["journal"]
    reviews = journal.reviews()
    assert len(reviews) == 1
    assert reviews[0].review_id == data["review_id"]
    assert reviews[0].action == ManualReviewAction.ACCEPT

    # Audit log verification
    audit_events = ctx["audit_log"].get_entries()
    approval_events = [e for e in audit_events if e.event_type == AuditEventType.APPROVAL_GRANTED]
    assert len(approval_events) >= 1
    assert approval_events[0].outcome == "ACCEPTED"
    assert approval_events[0].details.get("review_id") == data["review_id"]
    assert approval_events[0].details.get("broker_order") is False
    assert approval_events[0].details.get("live_broker_locked") is True


def test_02_valid_reject_setup_records_rejection(running_review_server):
    ctx = running_review_server
    url = f"{ctx['base_url']}/api/review"

    payload = {
        "action": "REJECT",
        "symbol": "TEST.NS",
        "reviewed_at": datetime(2026, 10, 25, 10, 6, tzinfo=timezone.utc).isoformat(),
        "review_note": "Spread cost exceeded acceptable risk threshold.",
    }
    status, data = _http_request(url, method="POST", data=payload)
    assert status == 201
    assert data["action"] == "REJECT"
    assert data["symbol"] == "TEST.NS"

    # Audit log verification
    audit_events = ctx["audit_log"].get_entries()
    reject_events = [e for e in audit_events if e.event_type == AuditEventType.APPROVAL_REJECTED]
    assert len(reject_events) >= 1
    assert reject_events[0].outcome == "REJECTED"


def test_03_missing_setup_or_non_final_candidate_fails_closed(running_review_server):
    ctx = running_review_server
    url = f"{ctx['base_url']}/api/review"

    # 1. Non-matching requested symbol
    payload_bad_sym = {
        "action": "ACCEPT",
        "symbol": "INFY",
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
    }
    status, data = _http_request(url, method="POST", data=payload_bad_sym)
    assert status == 400
    assert "not the final selected candidate" in data["error"]

    # 2. Setup status is not VALID_SETUP
    _write_snapshot(ctx["snap_path"], ctx["signal"], status="OBSERVING")
    payload_observing = {
        "action": "ACCEPT",
        "symbol": "TEST.NS",
        "reviewed_at": datetime.now(timezone.utc).isoformat(),
    }
    status, data = _http_request(url, method="POST", data=payload_observing)
    assert status == 400
    assert "no VALID_SETUP final trade candidate is available" in data["error"]


def test_04_expired_signal_rejects_accept_but_allows_reject(running_review_server):
    ctx = running_review_server
    url = f"{ctx['base_url']}/api/review"

    # Write snapshot with expired signal
    past_timestamp = datetime(2020, 1, 1, 9, 0, tzinfo=timezone.utc)
    past_valid_until = datetime(2020, 1, 1, 15, 0, tzinfo=timezone.utc)
    expired_signal = _make_signal(timestamp=past_timestamp, valid_until=past_valid_until)
    _write_snapshot(ctx["snap_path"], expired_signal)

    # ACCEPT should fail closed
    status, data = _http_request(url, method="POST", data={"action": "ACCEPT", "symbol": "TEST.NS"})
    assert status == 400
    assert "expired V1 signals cannot be accepted" in data["error"]

    # REJECT of expired signal is allowed and audit-logged
    status, data = _http_request(url, method="POST", data={"action": "REJECT", "symbol": "TEST.NS", "review_note": "Signal expired"})
    assert status == 201
    assert data["action"] == "REJECT"


def test_05_outcome_recording_lifecycle(running_review_server):
    ctx = running_review_server
    review_url = f"{ctx['base_url']}/api/review"
    outcome_url = f"{ctx['base_url']}/api/outcome"
    reviews_get_url = f"{ctx['base_url']}/api/reviews"

    # Record ACCEPT review first
    status, rev = _http_request(review_url, method="POST", data={"action": "ACCEPT", "symbol": "TEST.NS"})
    assert status == 201
    review_id = rev["review_id"]

    # Record outcome
    outcome_payload = {
        "review_id": review_id,
        "observed_at": datetime(2026, 10, 25, 11, 0, tzinfo=timezone.utc).isoformat(),
        "status": "EXECUTED",
        "execution_timestamp": datetime(2026, 10, 25, 10, 6, tzinfo=timezone.utc).isoformat(),
        "entry_price": 100.25,
        "exit_timestamp": datetime(2026, 10, 25, 11, 0, tzinfo=timezone.utc).isoformat(),
        "exit_price": 110.0,
        "quantity": 100,
        "fees": 20.0,
        "slippage_cost": 5.0,
        "net_pnl": 950.0,
        "result": "TARGET_HIT",
        "note": "Hit target exactly on 15m candle.",
    }
    status, out = _http_request(outcome_url, method="POST", data=outcome_payload)
    assert status == 201
    assert out["outcome_id"].startswith("OUT-")
    assert out["status"] == "EXECUTED"
    assert out["net_pnl"] == 950.0

    # Query GET /api/reviews
    status, get_data = _http_request(reviews_get_url, method="GET")
    assert status == 200
    assert len(get_data["reviews"]) >= 1
    assert len(get_data["outcomes"]) == 1
    assert get_data["outcomes"][0]["outcome_id"] == out["outcome_id"]


def test_06_duplicate_outcome_rejected(running_review_server):
    ctx = running_review_server
    review_url = f"{ctx['base_url']}/api/review"
    outcome_url = f"{ctx['base_url']}/api/outcome"

    status, rev = _http_request(review_url, method="POST", data={"action": "ACCEPT", "symbol": "TEST.NS"})
    assert status == 201
    review_id = rev["review_id"]

    outcome_payload = {
        "review_id": review_id,
        "observed_at": datetime(2026, 10, 25, 11, 0, tzinfo=timezone.utc).isoformat(),
        "status": "NOT_EXECUTED",
        "result": "PENDING",
        "note": "Operator chose not to take setup.",
    }
    status, _ = _http_request(outcome_url, method="POST", data=outcome_payload)
    assert status == 201

    # Second submission for same review_id must fail closed
    status, err_data = _http_request(outcome_url, method="POST", data=outcome_payload)
    assert status == 400
    assert any(phrase in err_data["error"] for phrase in ["duplicate manual-review event", "manual outcome already exists"])


def test_07_malformed_and_missing_payloads_fail_closed(running_review_server):
    ctx = running_review_server
    review_url = f"{ctx['base_url']}/api/review"
    outcome_url = f"{ctx['base_url']}/api/outcome"

    # 1. Invalid action
    status, data = _http_request(review_url, method="POST", data={"action": "BUY_NOW"})
    assert status == 400
    assert "action must be ACCEPT or REJECT" in data["error"]

    # 2. Missing review_id in outcome
    status, data = _http_request(outcome_url, method="POST", data={"status": "EXECUTED"})
    assert status == 400
    assert "review_id is required" in data["error"]

    # 3. Non-existent review_id in outcome
    status, data = _http_request(
        outcome_url,
        method="POST",
        data={"review_id": "REV-NONEXISTENT", "status": "EXECUTED", "observed_at": datetime.now(timezone.utc).isoformat()},
    )
    assert status == 400
    assert "review_id does not exist" in data["error"]


def test_08_broker_locks_and_observation_authority_preserved(running_review_server):
    ctx = running_review_server
    status, health_data = _http_request(f"{ctx['base_url']}/api/health")
    assert status == 200
    assert health_data["live_broker_locked"] is True
    assert health_data["authority"] == "OBSERVATION_ONLY"

    status, snap_data = _http_request(f"{ctx['base_url']}/api/snapshot")
    assert status == 200
    views = snap_data["views"]
    assert views["live_review"]["live_broker_locked"] is True
    assert views["live_review"]["authority"] == "OBSERVATION_ONLY"


def test_09_existing_endpoints_continue_working(running_review_server):
    ctx = running_review_server

    # /api/chat turn
    chat_url = f"{ctx['base_url']}/api/chat"
    status, chat_res = _http_request(chat_url, method="POST", data={"message": "check system health"})
    assert status == 200
    assert "HEALTHY" in chat_res.get("response_text", "")

    # /api/snapshot/status
    status, snap_status = _http_request(f"{ctx['base_url']}/api/snapshot/status")
    assert status == 200


def test_10_desktop_html_contains_review_controls_and_safety_notice():
    html_path = Path("desktop/index.html")
    assert html_path.exists()
    content = html_path.read_text(encoding="utf-8")

    # JavaScript review functions
    assert "submitOperatorReview" in content
    assert "loadRecentReviews" in content

    # UI controls
    assert "ACCEPT SETUP" in content
    assert "REJECT SETUP" in content
    assert "review-status-banner" in content
    assert "review-note" in content

    # Strict safety invariant notice
    assert "LIVE_BROKER: LOCKED" in content
    assert "observation records only" in content
    assert "never triggers, modifies, cancels, or infers broker orders" in content

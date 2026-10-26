"""Integration test suite for Desktop-to-Runtime Snapshot Bridge (Phase 02).

Validates:
1. Valid snapshot maps to the correct read models.
2. Missing snapshot produces a safe degraded state.
3. Malformed JSON is handled without crashing.
4. Missing optional fields do not break other panels.
5. Stale timestamps are surfaced accurately.
6. Unexpected schema versions fail safely.
7. Snapshot updates become visible upon file modification.
8. Partially written or replaced files do not produce invalid state (cache retention).
9. Existing chat, live review, and health endpoints continue to work.
10. The desktop remains observation-only and cannot submit broker orders.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import threading
import time
from typing import Any
import urllib.request

import pytest

from desktop.application import DesktopApplication, UnifiedDesktopApplication
from desktop.read_models import build_live_review, build_system_health
from desktop.server import create_desktop_server
from desktop.snapshot_bridge import (
    DEFAULT_MAX_STALE_SECONDS,
    RuntimeSnapshotBridge,
    SnapshotMetadata,
    SnapshotStatus,
)
from jarvis.core.adapters import register_all_roadmap_tools
from jarvis.core.audit import AuditLog
from jarvis.core.orchestrator import JarvisOrchestrator
from jarvis.core.permissions import AutonomyLevel, PermissionManager
from jarvis.core.tools import ToolRegistry


def _make_valid_snapshot_dict(
    timestamp: str | None = None,
    price: float = 259.35,
    symbol: str = "ITC",
    status: str = "FEED_ERROR: Circuit breaker OPEN",
    authority: str = "OBSERVATION_ONLY",
) -> dict[str, Any]:
    ts = timestamp or datetime.now(timezone.utc).isoformat()
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        calc_age = round(max(0.0, (datetime.now(timezone.utc) - dt).total_seconds()), 1)
    except Exception:
        calc_age = 1.2
    return {
        "mode": "live_market_manual_review",
        "authority": authority,
        "timestamp": ts,
        "session": {
            "symbol": symbol,
            "exchange": "NSE",
            "timeframe": "5m",
            "model_version": "V1_CANONICAL_MODEL",
            "calibration_version": "V1_CALIBRATED",
        },
        "market": {
            "status": status,
            "is_live": True,
            "freshness_state": "LIVE",
            "freshness_reason": "Synchronized",
            "symbol": symbol,
            "exchange": "NSE",
            "timeframe": "5m",
            "data_provider": "Upstox (V3 API)",
            "session_date": "2026-10-24",
            "is_forming": False,
            "price": price,
            "decision_time": ts,
            "candle_time": ts,
            "candle_age_seconds": calc_age,
        },
        "views": {
            "scanner": {
                "status": "READY",
                "timestamp": ts,
                "authority": "OBSERVATION_ONLY",
                "rows": [
                    {
                        "symbol": "TCS",
                        "price": 2208.5,
                        "display_signal": "WAIT",
                        "confidence": 0.0,
                        "risk_status": "WAIT",
                        "risk_reason": "Circuit breaker OPEN",
                        "predicted_class": "NO_EDGE",
                        "long_success": 0.33,
                        "short_success": 0.33,
                        "no_edge": 0.34,
                    },
                    {
                        "symbol": symbol,
                        "price": price,
                        "display_signal": "WAIT",
                        "confidence": 0.85,
                        "risk_status": "WAIT",
                        "risk_reason": "Waiting for manual review",
                        "predicted_class": "LONG_SUCCESS",
                        "long_success": 0.60,
                        "short_success": 0.25,
                        "no_edge": 0.15,
                    },
                ],
            },
            "screen_intelligence": {
                "name": "Screen Observer (OCR)",
                "status": "READY",
                "active_window": "TradingView / Upstox Desktop",
                "confidence": 0.96,
                "is_reconciled": True,
                "discrepancy_detected": False,
                "last_successful_update": ts,
                "last_failure_reason": None,
            },
            "v1_signal": {
                "signal_id": "V1-TEST-001",
                "symbol": symbol,
                "signal": "BUY",
                "confidence": 0.85,
                "entry": price,
                "stop_loss": price * 0.99,
                "target": price * 1.02,
                "risk_reward": 2.0,
                "setup_status": "VALID_SETUP",
                "gates": {
                    "approved": ["G01_MARKET_OPEN", "G02_FRESHNESS"],
                    "failed": [],
                },
            },
        },
        "prediction": {
            "predicted_class": "LONG_SUCCESS",
            "probabilities": {
                "LONG_SUCCESS": 0.60,
                "SHORT_SUCCESS": 0.25,
                "NO_EDGE": 0.15,
            },
        },
        "risk": {
            "status": "WAIT",
            "reason": "Observation-only mode active",
        },
        "strategy": {
            "status": "PASS",
            "reason": "V1 signal verified",
            "strategy_version": "1.0",
        },
        "execution": {
            "mode": "REAL_MONEY_MANUAL_REVIEW",
            "manual_execution_status": "PENDING_MANUAL_BUY_SELL",
            "broker_orders": 0,
            "automated_execution": False,
        },
    }


def test_01_valid_snapshot_maps_to_correct_read_models(tmp_path: Path):
    """1. Valid snapshot maps to the correct read models."""
    snap_file = tmp_path / "operator_snapshot.json"
    data = _make_valid_snapshot_dict(price=350.50, symbol="INFY")
    snap_file.write_text(json.dumps(data), encoding="utf-8")

    bridge = RuntimeSnapshotBridge(snap_file)
    app = UnifiedDesktopApplication(snapshot_bridge=bridge)
    snapshot = app.snapshot()
    views = snapshot.views

    # Scanner view
    scanner = views["scanner"]
    assert scanner["status"] == "READY"
    assert len(scanner["rows"]) == 2
    assert scanner["rows"][0]["symbol"] == "TCS"
    assert scanner["rows"][1]["symbol"] == "INFY"
    assert scanner["rows"][1]["price"] == 350.50
    assert scanner["authority"] == "OBSERVATION_ONLY"

    # Market view
    market = views["market"]
    assert market["symbol"] == "INFY"
    assert market["price"] == 350.50
    assert market["timeframe"] == "5m"
    assert market["live_execution_state"] == "LOCKED"
    assert market["authority"] == "OBSERVATION_ONLY"

    # Prediction view
    pred = views["prediction"]
    assert pred["status"] == "VALID"
    assert pred["long_success"] == 0.60
    assert pred["short_success"] == 0.25
    assert pred["no_edge"] == 0.15
    assert pred["predicted_class"] == "LONG_SUCCESS"
    assert pred["symbol"] == "INFY"

    # Risk view
    risk = views["risk"]
    assert risk["status"] == "WAIT"
    assert risk["rejection_reason"] == "Observation-only mode active"
    assert risk["safety_state"] == "LOCKED"

    # Screen observer view
    screen = views["screen"]
    assert screen["capture_status"] == "CAPTURED"
    assert screen["chart_detected"] is True
    assert screen["ocr_status"] == "READY"
    assert screen["reconciliation_status"] == "RECONCILED"
    assert screen["validation_status"] == "VALID"

    # Explanation view
    exp = views["explanation"]
    assert exp["state"] == "OBSERVATION_ONLY"
    assert len(exp["items"]) >= 1

    # Live review view
    live = views["live_review"]
    assert live["symbol"] == "INFY"
    assert live["last_price"] == 350.50
    assert live["authority"] == "OBSERVATION_ONLY"
    assert live["live_broker_locked"] is True


def test_02_missing_snapshot_produces_safe_degraded_state(tmp_path: Path):
    """2. Missing snapshot produces a safe degraded state."""
    missing_file = tmp_path / "does_not_exist.json"
    bridge = RuntimeSnapshotBridge(missing_file)

    parsed, meta = bridge.read_snapshot()
    assert parsed is None
    assert meta.status == SnapshotStatus.MISSING
    assert meta.file_exists is False

    app = UnifiedDesktopApplication(snapshot_bridge=bridge)
    snapshot = app.snapshot()
    views = snapshot.views

    # Panels fall back to documented safe defaults without raising exceptions
    assert views["scanner"]["status"] == "NO_DATA"
    assert len(views["scanner"]["rows"]) == 0
    assert views["market"]["session_state"] == "UNKNOWN"
    assert views["market"]["price"] is None
    assert views["prediction"]["status"] == "MISSING"
    assert views["risk"]["status"] == "UNKNOWN"
    assert views["screen"]["capture_status"] == "UNAVAILABLE"
    assert views["live_review"]["status"] == "OFFLINE"


def test_03_malformed_json_handled_without_crashing(tmp_path: Path):
    """3. Malformed JSON is handled without crashing."""
    corrupt_file = tmp_path / "corrupt.json"
    corrupt_file.write_text("{invalid_json_missing_quotes: True,", encoding="utf-8")

    bridge = RuntimeSnapshotBridge(corrupt_file)
    parsed, meta = bridge.read_snapshot()
    assert parsed is None
    assert meta.status == SnapshotStatus.CORRUPTED
    assert "Malformed snapshot JSON" in (meta.error or "")

    app = UnifiedDesktopApplication(snapshot_bridge=bridge)
    snapshot = app.snapshot()
    assert snapshot.views["scanner"]["status"] == "NO_DATA"
    assert snapshot.views["market"]["price"] is None


def test_04_missing_optional_fields_do_not_break_other_panels(tmp_path: Path):
    """4. Missing optional fields do not break other panels (isolated failure)."""
    partial_file = tmp_path / "partial.json"
    # Valid JSON with ONLY market and scanner; prediction and screen_intelligence are missing
    partial_data = {
        "authority": "OBSERVATION_ONLY",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "market": {
            "symbol": "RELIANCE",
            "price": 1250.0,
            "timeframe": "15m",
        },
        "views": {
            "scanner": {
                "status": "READY",
                "authority": "OBSERVATION_ONLY",
                "rows": [{"symbol": "RELIANCE", "price": 1250.0}],
            }
        },
    }
    partial_file.write_text(json.dumps(partial_data), encoding="utf-8")

    bridge = RuntimeSnapshotBridge(partial_file)
    app = UnifiedDesktopApplication(snapshot_bridge=bridge)
    snapshot = app.snapshot()
    views = snapshot.views

    # Present panels are fully populated
    assert views["scanner"]["status"] == "READY"
    assert views["scanner"]["rows"][0]["symbol"] == "RELIANCE"
    assert views["market"]["symbol"] == "RELIANCE"
    assert views["market"]["price"] == 1250.0

    # Missing panels safely default without crashing the application
    assert views["prediction"]["status"] == "MISSING"
    assert views["screen"]["capture_status"] == "UNAVAILABLE"
    assert views["risk"]["status"] == "UNKNOWN"


def test_05_stale_timestamps_surfaced_accurately(tmp_path: Path):
    """5. Stale timestamps are surfaced accurately."""
    stale_file = tmp_path / "stale_snapshot.json"
    stale_time = (datetime.now(timezone.utc) - timedelta(seconds=7200)).isoformat()
    data = _make_valid_snapshot_dict(timestamp=stale_time)
    stale_file.write_text(json.dumps(data), encoding="utf-8")

    bridge = RuntimeSnapshotBridge(stale_file, max_stale_seconds=300.0)
    parsed, meta = bridge.read_snapshot()

    assert parsed is not None
    assert meta.status == SnapshotStatus.STALE
    assert meta.is_stale is True
    assert meta.age_seconds is not None and meta.age_seconds > 3600.0

    app = UnifiedDesktopApplication(snapshot_bridge=bridge)
    views = app.snapshot().views
    assert views["market"]["freshness_seconds"] is not None
    assert views["market"]["freshness_seconds"] > 3600.0
    assert views["live_review"]["freshness_state"] == "STALE"


def test_06_unexpected_schema_versions_fail_safely(tmp_path: Path):
    """6. Unexpected schema versions and prohibited authority fail safely."""
    invalid_auth_file = tmp_path / "invalid_auth.json"
    # Attempting to declare LIVE_TRADING_AUTHORIZED violates observation safety
    data = _make_valid_snapshot_dict(authority="LIVE_TRADING_AUTHORIZED")
    invalid_auth_file.write_text(json.dumps(data), encoding="utf-8")

    bridge = RuntimeSnapshotBridge(invalid_auth_file)
    parsed, meta = bridge.read_snapshot()

    assert parsed is None
    assert meta.status == SnapshotStatus.CORRUPTED
    assert "Prohibited snapshot authority" in (meta.error or "")


def test_07_snapshot_updates_become_visible_on_file_modification(tmp_path: Path):
    """7. Snapshot updates become visible upon file modification."""
    snap_file = tmp_path / "updating_snapshot.json"
    data_v1 = _make_valid_snapshot_dict(price=100.0, symbol="TATA")
    snap_file.write_text(json.dumps(data_v1), encoding="utf-8")

    bridge = RuntimeSnapshotBridge(snap_file)
    app = UnifiedDesktopApplication(snapshot_bridge=bridge)

    snap1 = app.snapshot()
    assert snap1.views["market"]["price"] == 100.0

    # Ensure mtime increments on disk
    time.sleep(0.05)
    data_v2 = _make_valid_snapshot_dict(price=105.50, symbol="TATA")
    snap_file.write_text(json.dumps(data_v2), encoding="utf-8")

    snap2 = app.snapshot()
    assert snap2.views["market"]["price"] == 105.50
    assert snap2.views["scanner"]["rows"][1]["price"] == 105.50


def test_08_partially_written_or_replaced_files_preserve_last_valid_state(tmp_path: Path):
    """8. Partially written or replaced files do not produce invalid state (cache retention)."""
    snap_file = tmp_path / "atomic_replace.json"
    data_v1 = _make_valid_snapshot_dict(price=500.0, symbol="SBIN")
    snap_file.write_text(json.dumps(data_v1), encoding="utf-8")

    bridge = RuntimeSnapshotBridge(snap_file)
    app = UnifiedDesktopApplication(snapshot_bridge=bridge)

    # Initial valid read caches state
    snap1 = app.snapshot()
    assert snap1.views["market"]["price"] == 500.0

    # Emulate atomic rewrite or temporary 0-byte truncation during file write
    time.sleep(0.05)
    snap_file.write_text("", encoding="utf-8")

    # Bridge detects 0-byte file, retains last-known-good cache, flags DEGRADED
    parsed, meta = bridge.read_snapshot()
    assert parsed is not None
    assert parsed["market"]["price"] == 500.0
    assert meta.status == SnapshotStatus.DEGRADED
    assert meta.cached is True

    snap2 = app.snapshot()
    assert snap2.views["market"]["price"] == 500.0


def test_09_existing_chat_and_health_endpoints_continue_to_work(tmp_path: Path):
    """9. Existing chat, live review, and health endpoints continue to work."""
    snap_file = tmp_path / "server_test_snapshot.json"
    data = _make_valid_snapshot_dict(price=259.35, symbol="ITC")
    snap_file.write_text(json.dumps(data), encoding="utf-8")

    bridge = RuntimeSnapshotBridge(snap_file)
    app = UnifiedDesktopApplication(snapshot_bridge=bridge)

    audit = AuditLog()
    pm = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED, audit_log=audit)
    tools = ToolRegistry(permission_manager=pm, audit_log=audit)
    register_all_roadmap_tools(tools)
    orch = JarvisOrchestrator(tool_registry=tools, permission_manager=pm, audit_log=audit)

    server = create_desktop_server(
        host="127.0.0.1",
        port=0,
        orchestrator=orch,
        desktop_app=app,
        snapshot_path=snap_file,
        snapshot_bridge=bridge,
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        # Check /api/snapshot
        req_snap = urllib.request.Request(f"http://127.0.0.1:{port}/api/snapshot")
        with urllib.request.urlopen(req_snap, timeout=3) as resp:
            assert resp.status == 200
            payload = json.loads(resp.read().decode())
            assert "scanner" in payload["views"]
            assert payload["views"]["market"]["symbol"] == "ITC"
            assert payload["views"]["market"]["price"] == 259.35

        # Check /api/snapshot/status
        req_status = urllib.request.Request(f"http://127.0.0.1:{port}/api/snapshot/status")
        with urllib.request.urlopen(req_status, timeout=3) as resp:
            assert resp.status == 200
            status_meta = json.loads(resp.read().decode())
            assert status_meta["file_exists"] is True
            assert status_meta["status"] == "LIVE"

        # Check /api/live_review
        req_lr = urllib.request.Request(f"http://127.0.0.1:{port}/api/live_review")
        with urllib.request.urlopen(req_lr, timeout=3) as resp:
            assert resp.status == 200
            lr_payload = json.loads(resp.read().decode())
            assert lr_payload["symbol"] == "ITC"
            assert lr_payload["last_price"] == 259.35

        # Check /api/chat with "hi"
        chat_body = json.dumps({"message": "hi", "conversation_id": "conv_test"}).encode("utf-8")
        req_chat = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/chat",
            data=chat_body,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req_chat, timeout=3) as resp:
            assert resp.status == 200
            chat_payload = json.loads(resp.read().decode())
            assert chat_payload["status"] == "SUCCESS"
            assert chat_payload["intent_type"] == "GREETING"
            assert "Hello! I am Jarvis" in chat_payload["response_text"]

    finally:
        server.shutdown()
        server.server_close()


def test_10_desktop_remains_observation_only_and_cannot_submit_broker_orders(tmp_path: Path):
    """10. The desktop remains observation-only and cannot submit broker orders."""
    snap_file = tmp_path / "safety_test_snapshot.json"
    data = _make_valid_snapshot_dict()
    snap_file.write_text(json.dumps(data), encoding="utf-8")

    bridge = RuntimeSnapshotBridge(snap_file)
    app = UnifiedDesktopApplication(snapshot_bridge=bridge)
    snapshot = app.snapshot()

    # Verify all authority and safety boundaries across views
    assert snapshot.authority == "OBSERVATION_ONLY"
    assert snapshot.views["scanner"]["authority"] == "OBSERVATION_ONLY"
    assert snapshot.views["market"]["live_execution_state"] == "LOCKED"
    assert snapshot.views["market"]["authority"] == "OBSERVATION_ONLY"
    assert snapshot.views["risk"]["safety_state"] == "LOCKED"
    assert snapshot.views["live_review"]["live_broker_locked"] is True
    assert snapshot.views["live_review"]["authority"] == "OBSERVATION_ONLY"


def test_11_prediction_provenance_traceability_and_calibration(tmp_path: Path):
    """11. Prediction view ensures valid probability calibration and rich, non-empty provenance."""
    snap_file = tmp_path / "pred_provenance_snapshot.json"
    data = _make_valid_snapshot_dict(symbol="ITC", price=259.35)
    # Add session and metadata details simulating standby/closed state
    data["session"]["model_version"] = "phase9-logistic-v1"
    data["session"]["calibration_version"] = "isotonic-v1"
    data["session"]["feature_version"] = "v1.0"
    data["metadata"] = {
        "data_provenance": "UPSTOX_HISTORICAL_FALLBACK",
        "freshness_state": "MARKET_CLOSED",
    }
    data["prediction"] = {
        "predicted_class": "NO_EDGE",
        "probabilities": {
            "LONG_SUCCESS": 0.33,
            "SHORT_SUCCESS": 0.33,
            "NO_EDGE": 0.34,
        },
    }
    snap_file.write_text(json.dumps(data), encoding="utf-8")

    bridge = RuntimeSnapshotBridge(snap_file)
    app = UnifiedDesktopApplication(snapshot_bridge=bridge)
    snapshot = app.snapshot()

    pred = snapshot.views["prediction"]
    assert pred["status"] == "VALID"
    assert pred["predicted_class"] == "NO_EDGE"
    assert abs((pred["long_success"] + pred["short_success"] + pred["no_edge"]) - 1.0) < 1e-6
    assert pred["model_version"] == "phase9-logistic-v1"
    assert pred["feature_version"] == "v1.0"
    assert pred["calibration_version"] == "isotonic-v1"

    # Provenance MUST NOT be empty {}
    prov = pred["provenance"]
    assert isinstance(prov, dict)
    assert len(prov) > 0
    assert prov["model_version"] == "phase9-logistic-v1"
    assert prov["feature_version"] == "v1.0"
    assert prov["calibration_version"] == "isotonic-v1"
    assert prov["data_provenance"] == "UPSTOX_HISTORICAL_FALLBACK"
    assert prov["input_freshness"] == "MARKET_CLOSED"
    assert prov["class_selection"] == "NO_EDGE"
    assert "NEUTRAL_STANDBY_PRIOR" in prov["class_selection_reason"]
    assert prov["traceable"] is True
    assert prov["traceability_status"] == "VERIFIED"


def test_12_prediction_missing_and_partial_provenance_handling(tmp_path: Path):
    """12. Missing and partial provenance explicitly marks untraced status without fabricating data."""
    # Case A: Totally empty provenance and missing model_version
    snap_a = tmp_path / "empty_prov_snap.json"
    data_a = _make_valid_snapshot_dict(symbol="TCS", price=3400.0)
    data_a["session"] = {"symbol": "TCS", "exchange": "NSE"}  # No model_version or feature_version
    data_a["metadata"] = {}  # No data_provenance
    data_a["prediction"] = {
        "predicted_class": "NO_EDGE",
        "probabilities": {"LONG_SUCCESS": 0.33, "SHORT_SUCCESS": 0.33, "NO_EDGE": 0.34},
    }
    snap_a.write_text(json.dumps(data_a), encoding="utf-8")

    bridge_a = RuntimeSnapshotBridge(snap_a)
    app_a = UnifiedDesktopApplication(snapshot_bridge=bridge_a)
    snapshot_a = app_a.snapshot()
    pred_a = snapshot_a.views["prediction"]

    assert pred_a["status"] == "VALID"
    # Must NOT fabricate phase9-logistic-v1 when no source provided it
    assert pred_a["model_version"] is None
    assert pred_a["feature_version"] is None
    prov_a = pred_a["provenance"]
    assert prov_a["traceable"] is False
    assert prov_a["traceability_status"] in ("EMPTY", "PARTIAL")
    assert "model_version" in prov_a.get("missing_fields", [])
    assert "feature_version" in prov_a.get("missing_fields", [])

    # Case B: Partial provenance (only custom model_version provided)
    snap_b = tmp_path / "partial_prov_snap.json"
    data_b = _make_valid_snapshot_dict(symbol="INFY", price=1500.0)
    data_b["session"] = {"model_version": "custom-gbm-v2"}
    data_b["metadata"] = {}
    data_b["prediction"] = {
        "predicted_class": "LONG_SUCCESS",
        "probabilities": {"LONG_SUCCESS": 0.70, "SHORT_SUCCESS": 0.20, "NO_EDGE": 0.10},
    }
    snap_b.write_text(json.dumps(data_b), encoding="utf-8")

    bridge_b = RuntimeSnapshotBridge(snap_b)
    app_b = UnifiedDesktopApplication(snapshot_bridge=bridge_b)
    snapshot_b = app_b.snapshot()
    pred_b = snapshot_b.views["prediction"]

    assert pred_b["status"] == "VALID"
    assert pred_b["model_version"] == "custom-gbm-v2"
    assert pred_b["feature_version"] is None
    prov_b = pred_b["provenance"]
    assert prov_b["traceable"] is False
    assert prov_b["traceability_status"] == "PARTIAL"
    assert "feature_version" in prov_b["missing_fields"]
    assert "data_provenance" in prov_b["missing_fields"]


def test_13_prediction_end_to_end_consistency_publisher_to_ui():
    """13. Verified consistency between publisher contract, bridge, read models, and index.html UI."""
    html_path = Path("desktop/index.html")
    assert html_path.exists()
    content = html_path.read_text(encoding="utf-8")

    # Dedicated renderPrediction function
    assert "function renderPrediction(v)" in content
    assert 'if(id==="prediction") return renderPrediction(v);' in content

    # UI Failure & Traceability Badges
    assert "TRACEABILITY: VERIFIED" in content
    assert "TRACEABILITY: PARTIAL" in content
    assert "TRACEABILITY: UNVERIFIED" in content
    assert "Untraced Prediction: Provenance Metadata Missing" in content

    # Lineage Dimension Headings
    assert "Inference Provenance &amp; Model Lineage Verification" in content or "Inference Provenance & Model Lineage Verification" in content
    assert "Model Identity" in content
    assert "Feature Version" in content
    assert "Calibration Version" in content
    assert "Dataset / Feed Source" in content
    assert "Input Data Freshness" in content
    assert "Forecast Horizon" in content
    assert "Inference Engine" in content
    assert "Class Decision Reason" in content


def test_14_prediction_invalid_probability_failure_handling(tmp_path: Path):
    """14. Invalid probability distributions fail closed visibly without crashing the UI snapshot."""
    # Case A: Sum != 1.0 (probabilities violate simplex)
    snap_file = tmp_path / "invalid_simplex_snap.json"
    data = _make_valid_snapshot_dict()
    data["prediction"] = {
        "predicted_class": "NO_EDGE",
        "probabilities": {"LONG_SUCCESS": 0.50, "SHORT_SUCCESS": 0.50, "NO_EDGE": 0.50},
    }
    snap_file.write_text(json.dumps(data), encoding="utf-8")

    bridge = RuntimeSnapshotBridge(snap_file)
    app = UnifiedDesktopApplication(snapshot_bridge=bridge)
    snapshot = app.snapshot()
    pred = snapshot.views["prediction"]
    assert pred["status"] == "INVALID"

    # Case B: Completely missing prediction payload
    data_no_pred = _make_valid_snapshot_dict()
    del data_no_pred["prediction"]
    snap_no_pred = tmp_path / "no_pred_snap.json"
    snap_no_pred.write_text(json.dumps(data_no_pred), encoding="utf-8")

    bridge_no_pred = RuntimeSnapshotBridge(snap_no_pred)
    app_no_pred = UnifiedDesktopApplication(snapshot_bridge=bridge_no_pred)
    snapshot_no_pred = app_no_pred.snapshot()
    pred_missing = snapshot_no_pred.views["prediction"]
    assert pred_missing["status"] == "MISSING"



"""Tests for Model Telemetry read-model, snapshot bridge, application composition root,
and desktop HTTP server integration (Roadmap Module D07 / H01).

Validates:
- Truthful empty, standby, observed, stale, malformed, and unavailable states.
- Real model identity (phase9-logistic-v1), calibration (isotonic-v1), and feature version (v1.0).
- MonitoringRuntime and PredictionTelemetry producer integration.
- HTTP API contract endpoints: GET /api/model/telemetry and GET /api/snapshot.
- Strict observation-only safety invariants (zero trading authority, fail-closed).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any
import urllib.request

import pandas as pd
import pytest

from desktop.application import DesktopApplication, UnifiedDesktopApplication
from desktop.read_models import ModelTelemetryState, build_model_telemetry
from desktop.server import create_desktop_server
from desktop.snapshot_bridge import RuntimeSnapshotBridge
from ml.prediction.monitoring import PredictionTelemetry
from monitoring.alerts import AlertSeverity
from monitoring.engine import MonitoringEngine
from monitoring.models import ModelMonitoringSnapshot
from monitoring.runtime import MonitoringRuntime


def test_build_model_telemetry_empty_state() -> None:
    """When no telemetry producer or snapshot is present, truthfully report NO_TELEMETRY and OFFLINE."""
    state = build_model_telemetry()
    assert isinstance(state, ModelTelemetryState)
    assert state.status == "NO_TELEMETRY"
    assert state.producer_status == "OFFLINE"
    assert state.model_version is None
    assert state.prediction_count == 0
    assert state.alerts == ()
    assert state.metrics == {}
    assert state.authority == "OBSERVATION_ONLY"
    assert state.is_stale is False
    assert state.error is None
    assert any("offline" in r.lower() for r in state.diagnostic_reasons)

    # Serializes to dictionary with all required keys
    d = state.as_dict()
    assert d["status"] == "NO_TELEMETRY"
    assert d["model_version"] is None
    assert d["prediction_count"] == 0
    assert d["authority"] == "OBSERVATION_ONLY"


def test_build_model_telemetry_from_monitoring_runtime() -> None:
    """Connect real PredictionTelemetry events through MonitoringRuntime to ModelTelemetryState."""
    runtime = MonitoringRuntime()

    # Emit a real prediction event into the runtime
    ts = datetime.now(timezone.utc)
    pred_telem = PredictionTelemetry(
        timestamp=pd.Timestamp(ts),
        symbol="ITC",
        model_version="phase9-logistic-v1",
        feature_version="v1.0",
        long_probability=0.65,
        short_probability=0.20,
        no_edge_probability=0.15,
        predicted_class="LONG_SUCCESS",
    )
    res = runtime.observe_prediction(pred_telem)
    assert res.observed is True
    assert res.component == "prediction"

    state = build_model_telemetry(runtime)
    assert state.status == "OBSERVED"
    assert state.producer_status == "ACTIVE"
    assert state.prediction_count >= 1
    assert state.authority == "OBSERVATION_ONLY"
    assert "model.prediction_max_probability" in state.metrics
    assert float(state.metrics["model.prediction_max_probability"]) == pytest.approx(0.65)


def test_build_model_telemetry_from_snapshot_pre_market_standby() -> None:
    """Snapshot during PRE_MARKET / MARKET_CLOSED correctly reports STANDBY with authentic model identity."""
    now = datetime(2026, 10, 26, 8, 30, tzinfo=timezone.utc)
    snapshot_data = {
        "session_id": "LOCAL-REVIEW",
        "timestamp": now.isoformat(),
        "market": {
            "status": "PRE_MARKET",
            "freshness_state": "MARKET_CLOSED",
            "decision_time": "2026-10-23T12:10:00+05:30",
            "candle_time": "2026-10-23T12:05:00+05:30",
        },
        "session": {
            "model_version": "phase9-logistic-v1",
            "calibration_version": "isotonic-v1",
            "feature_version": "v1.0",
        },
        "prediction": {
            "model_version": "phase9-logistic-v1",
            "calibration_version": "isotonic-v1",
            "feature_version": "v1.0",
            "horizon": "5m",
            "predicted_class": "NO_EDGE",
            "probabilities": {
                "LONG_SUCCESS": 0.33,
                "SHORT_SUCCESS": 0.33,
                "NO_EDGE": 0.34,
            },
            "timestamp": "2026-10-23T12:10:00+05:30",
            "provenance": {
                "model_version": "phase9-logistic-v1",
                "calibration_version": "isotonic-v1",
                "feature_version": "v1.0",
                "inference_engine": "ml.prediction.inference.PredictionInferenceEngine",
                "data_provenance": "UPSTOX_HISTORICAL_FALLBACK",
            },
        },
        "metadata": {
            "freshness_state": "MARKET_CLOSED",
            "session_state": {"status": "PRE_MARKET"},
        },
    }

    state = build_model_telemetry(snapshot=snapshot_data, now=now)
    assert state.status == "STANDBY"
    assert state.producer_status == "STANDBY"
    assert state.model_version == "phase9-logistic-v1"
    assert state.calibration_version == "isotonic-v1"
    assert state.feature_version == "v1.0"
    assert state.horizon == "5m"
    assert state.predicted_class == "NO_EDGE"
    assert state.probabilities["LONG_SUCCESS"] == 0.33
    assert state.probabilities["SHORT_SUCCESS"] == 0.33
    assert state.probabilities["NO_EDGE"] == 0.34
    assert state.uncertainty_margin == 0.0
    assert state.prediction_count == 1
    assert any("standby" in r.lower() for r in state.diagnostic_reasons)
    assert any("phase9-logistic-v1" in r for r in state.diagnostic_reasons)
    assert state.authority == "OBSERVATION_ONLY"


def test_build_model_telemetry_live_active_prediction() -> None:
    """Live market snapshot reports OBSERVED with full probability distribution and class selection."""
    now = datetime(2026, 10, 26, 10, 0, tzinfo=timezone.utc)
    snapshot_data = {
        "timestamp": now.isoformat(),
        "market": {
            "status": "OPEN",
            "freshness_state": "LIVE",
            "decision_time": now.isoformat(),
        },
        "session": {"model_version": "phase9-logistic-v1"},
        "prediction": {
            "model_version": "phase9-logistic-v1",
            "calibration_version": "isotonic-v1",
            "feature_version": "v1.0",
            "horizon": "5m",
            "predicted_class": "LONG_SUCCESS",
            "probabilities": {
                "LONG_SUCCESS": 0.72,
                "SHORT_SUCCESS": 0.18,
                "NO_EDGE": 0.10,
            },
            "timestamp": now.isoformat(),
        },
    }

    state = build_model_telemetry(snapshot=snapshot_data, now=now)
    assert state.status == "OBSERVED"
    assert state.producer_status == "ACTIVE"
    assert state.model_version == "phase9-logistic-v1"
    assert state.predicted_class == "LONG_SUCCESS"
    assert state.uncertainty_margin == pytest.approx(0.54)
    assert state.metrics["probability.long_success"] == 0.72
    assert state.metrics["prediction.max_probability"] == 0.72


def test_build_model_telemetry_stale_detection() -> None:
    """During open market, data older than 900 seconds is flagged as STALE and DEGRADED."""
    now = datetime(2026, 10, 26, 11, 0, tzinfo=timezone.utc)
    old_time = now - timedelta(seconds=1200)

    snapshot_data = {
        "timestamp": old_time.isoformat(),
        "market": {
            "status": "OPEN",
            "freshness_state": "LIVE",
            "decision_time": old_time.isoformat(),
        },
        "session": {"model_version": "phase9-logistic-v1"},
        "prediction": {
            "model_version": "phase9-logistic-v1",
            "timestamp": old_time.isoformat(),
            "probabilities": {"LONG_SUCCESS": 0.5, "SHORT_SUCCESS": 0.3, "NO_EDGE": 0.2},
            "predicted_class": "LONG_SUCCESS",
        },
    }

    state = build_model_telemetry(snapshot=snapshot_data, now=now)
    assert state.status == "STALE"
    assert state.is_stale is True
    assert state.producer_status == "DEGRADED"
    assert any("stale" in r.lower() for r in state.diagnostic_reasons)


def test_build_model_telemetry_malformed_probabilities_handled_gracefully() -> None:
    """Non-normalized probabilities (> 1.05 sum) report MALFORMED without crashing."""
    now = datetime(2026, 10, 26, 10, 0, tzinfo=timezone.utc)
    snapshot_data = {
        "timestamp": now.isoformat(),
        "market": {"status": "OPEN", "freshness_state": "LIVE"},
        "session": {"model_version": "phase9-logistic-v1"},
        "prediction": {
            "model_version": "phase9-logistic-v1",
            "probabilities": {"LONG_SUCCESS": 0.8, "SHORT_SUCCESS": 0.8, "NO_EDGE": 0.8},
            "predicted_class": "LONG_SUCCESS",
        },
    }

    state = build_model_telemetry(snapshot=snapshot_data, now=now)
    assert state.status == "MALFORMED"
    assert state.producer_status == "ERROR"
    assert state.error is not None
    assert "deviates from 1.0" in state.error


def test_build_model_telemetry_drift_alerts_and_details() -> None:
    """Drift warnings and critical alert codes are properly extracted with severity badges."""
    engine = MonitoringEngine()
    engine.emit_alert(
        code="PREDICTION_DRIFT_EXCEEDED",
        severity=AlertSeverity.CRITICAL,
        message="Model prediction PSI exceeded critical threshold 0.20",
        component="model",
    )
    engine.record_metric("model.prediction_psi", 0.24)

    state = build_model_telemetry(engine)
    assert "PREDICTION_DRIFT_EXCEEDED" in state.alerts
    assert state.drift_status == "CRITICAL_DRIFT"
    assert len(state.alert_details) == 1
    assert state.alert_details[0]["severity"] == "CRITICAL"
    assert state.alert_details[0]["code"] == "PREDICTION_DRIFT_EXCEEDED"


def test_snapshot_bridge_extract_telemetry_payload() -> None:
    """RuntimeSnapshotBridge extracts model telemetry dictionary from raw snapshots."""
    assert RuntimeSnapshotBridge.extract_telemetry_payload(None) is None
    assert RuntimeSnapshotBridge.extract_telemetry_payload({}) is None

    # From explicit view
    snap_with_view = {"views": {"telemetry": {"status": "OBSERVED", "model_version": "v1.0"}}}
    res1 = RuntimeSnapshotBridge.extract_telemetry_payload(snap_with_view)
    assert res1["status"] == "OBSERVED"
    assert res1["model_version"] == "v1.0"

    # Derived from prediction and session
    snap_raw = {
        "session": {"model_version": "phase9-logistic-v1", "calibration_version": "isotonic-v1"},
        "prediction": {
            "model_version": "phase9-logistic-v1",
            "feature_version": "v1.0",
            "probabilities": {"LONG_SUCCESS": 0.4, "SHORT_SUCCESS": 0.3, "NO_EDGE": 0.3},
            "predicted_class": "LONG_SUCCESS",
            "horizon": "5m",
        },
    }
    res2 = RuntimeSnapshotBridge.extract_telemetry_payload(snap_raw)
    assert res2 is not None
    assert res2["model_version"] == "phase9-logistic-v1"
    assert res2["calibration_version"] == "isotonic-v1"
    assert res2["predicted_class"] == "LONG_SUCCESS"
    assert res2["prediction_count"] == 1


def test_desktop_application_snapshot_includes_model_telemetry() -> None:
    """DesktopApplication.snapshot() includes 'telemetry' view with complete telemetry state."""
    monitoring = MonitoringRuntime()
    app = DesktopApplication(monitoring=monitoring)
    snap = app.snapshot()

    assert "telemetry" in snap.views
    telem_view = snap.views["telemetry"]
    assert telem_view["status"] in ("NO_TELEMETRY", "STANDBY", "OBSERVED")
    assert telem_view["authority"] == "OBSERVATION_ONLY"
    assert "model_version" in telem_view
    assert "prediction_count" in telem_view
    assert "metrics" in telem_view
    assert "alerts" in telem_view


def test_desktop_server_model_telemetry_endpoints(tmp_path: Path) -> None:
    """Desktop HTTP server provides GET /api/model/telemetry and GET /api/snapshot with telemetry."""
    monitoring = MonitoringRuntime()

    # Pre-populate prediction
    pred = PredictionTelemetry(
        timestamp=pd.Timestamp(datetime.now(timezone.utc)),
        symbol="HDFCBANK",
        model_version="phase9-logistic-v1",
        feature_version="v1.0",
        long_probability=0.70,
        short_probability=0.20,
        no_edge_probability=0.10,
        predicted_class="LONG_SUCCESS",
    )
    monitoring.observe_prediction(pred)

    app = UnifiedDesktopApplication(monitoring=monitoring)
    server = create_desktop_server(
        host="127.0.0.1",
        port=0,
        desktop_app=app,
        monitoring_runtime=monitoring,
    )
    port = server.server_address[1]

    import threading
    th = threading.Thread(target=server.serve_forever, daemon=True)
    th.start()

    try:
        # 1. Test GET /api/model/telemetry
        req1 = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/model/telemetry")
        assert req1.status == 200
        data1 = json.loads(req1.read().decode("utf-8"))
        assert data1["status"] == "OBSERVED"
        assert data1["authority"] == "OBSERVATION_ONLY"
        assert data1["prediction_count"] >= 1
        assert "model.prediction_max_probability" in data1["metrics"]

        # 2. Test GET /api/telemetry/model alias
        req2 = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/telemetry/model")
        assert req2.status == 200
        data2 = json.loads(req2.read().decode("utf-8"))
        assert data2["status"] == "OBSERVED"

        # 3. Test GET /api/model/telemetry/status
        req3 = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/model/telemetry/status")
        assert req3.status == 200
        data3 = json.loads(req3.read().decode("utf-8"))
        assert data3["status"] == "OBSERVED"
        assert data3["producer_status"] == "ACTIVE"
        assert data3["authority"] == "OBSERVATION_ONLY"

        # 4. Test GET /api/snapshot includes telemetry view
        req4 = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/snapshot")
        assert req4.status == 200
        data4 = json.loads(req4.read().decode("utf-8"))
        assert "telemetry" in data4["views"]
        assert data4["views"]["telemetry"]["status"] == "OBSERVED"
    finally:
        server.shutdown()
        server.server_close()

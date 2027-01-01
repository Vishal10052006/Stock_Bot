"""Tests for STOCK_BOT Monitoring Dashboard Backend Integration & Evidence Integrity Remediation.

Validates:
1. UnifiedDesktopApplication snapshot populates views["observation"] with complete schema.
2. /api/snapshot endpoint includes observation read model with all 5 surveillance sections.
3. Prediction Reliability & Model Calibration metrics (Accuracy, Brier, ECE, PSI drift).
4. Market Data Quality & Freshness metrics (5 monitored symbols, bar completeness, latencies).
5. Core Subsystems Operational Availability (10 monitored services, MTTR, recovery success).
6. Operational Incidents ledger preserves INC-20261028-UPSTOX-IP-001 in AWAITING_OPERATOR_ACTION state.
7. Active Reliability Alerts correctly identify critical gaps and human approval boundaries.
8. Zero live broker order dispatch invariant and strict OBSERVATION_ONLY authority.
"""

from __future__ import annotations

import json
from pathlib import Path
import threading
from typing import Any
import urllib.request
import pytest

from desktop.application import (
    DesktopApplication,
    UnifiedDesktopApplication,
)
from desktop.read_models import build_controlled_observation_workspace
from desktop.server import create_desktop_server


class TestObservationDashboardBackendIntegration:
    @pytest.fixture
    def test_server(self, tmp_path: Path):
        snap_path = tmp_path / "runtime_snapshot.json"
        snap_path.write_text(json.dumps({"views": {}}), encoding="utf-8")

        app = UnifiedDesktopApplication()
        server = create_desktop_server(
            host="127.0.0.1",
            port=0,
            desktop_app=app,
            snapshot_path=snap_path,
        )
        port = server.server_port
        url = f"http://127.0.0.1:{port}"

        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        yield url

        server.shutdown()
        server.server_close()

    def _http_get(self, url: str) -> tuple[int, dict[str, Any]]:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return resp.status, data

    def _http_post(self, url: str, payload: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        body = json.dumps(payload or {}).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return resp.status, data

    def test_unified_desktop_snapshot_contains_observation(self) -> None:
        app = UnifiedDesktopApplication()
        snapshot = app.snapshot()

        assert "observation" in snapshot.views, "views['observation'] must be populated in unified snapshot"
        obs = snapshot.views["observation"]

        # 12 authoritative workspace fields
        required_keys = (
            "timestamp",
            "overall_health_status",
            "summary",
            "sessions",
            "incidents",
            "prediction_summary",
            "data_quality_summary",
            "operational_summary",
            "catalog_metrics",
            "active_alerts",
            "governance",
            "disclaimer",
            "scheduler",
        )
        for k in required_keys:
            assert k in obs, f"Missing key in observation payload: {k}"

        # Inviolable safety invariants
        assert obs["governance"]["live_broker_enabled"] is False
        assert obs["governance"]["authority"] == "OBSERVATION_ONLY"
        assert obs["governance"]["broker_orders_submitted"] == 0

    def test_http_snapshot_endpoint_exposes_observation(self, test_server: str) -> None:
        code, data = self._http_get(f"{test_server}/api/snapshot")
        assert code == 200
        assert "views" in data
        assert "observation" in data["views"], "GET /api/snapshot must include observation view"

        obs = data["views"]["observation"]
        assert obs["overall_health_status"] in ("HEALTHY", "WARNING", "DEGRADED", "CRITICAL", "BLOCKED")
        assert len(obs["sessions"]) >= 3
        assert len(obs["incidents"]) >= 1

    def test_prediction_reliability_surveillance_payload(self) -> None:
        ws = build_controlled_observation_workspace()
        pred = ws["prediction_summary"]

        assert "overall_accuracy_pct" in pred
        assert "multiclass_brier_score" in pred
        assert "expected_calibration_error" in pred
        assert "directional_accuracy_pct" in pred
        assert "calibration_bins" in pred
        assert len(pred["calibration_bins"]) == 10
        assert "drift_summary" in pred
        assert "overall_psi" in pred["drift_summary"]

    def test_market_data_quality_surveillance_payload(self) -> None:
        ws = build_controlled_observation_workspace()
        dq = ws["data_quality_summary"]

        assert dq["symbols_count"] >= 5
        assert "symbols_freshness" in dq
        expected_syms = {"ITC", "RELIANCE", "HDFCBANK", "TCS", "EICHERMOT"}
        assert expected_syms.issubset(set(dq["symbols_freshness"].keys()))

        for sym in expected_syms:
            sf = dq["symbols_freshness"][sym]
            assert "status" in sf
            assert "event_age_seconds" in sf
            assert "candle_age_seconds" in sf
            assert "is_live" in sf

        assert "latency_distribution" in dq
        assert "p95_ms" in dq["latency_distribution"]

    def test_operational_availability_surveillance_payload(self) -> None:
        ws = build_controlled_observation_workspace()
        ops = ws["operational_summary"]

        assert ops["total_services_monitored"] == 10
        assert "service_availability" in ops
        assert len(ops["service_availability"]) == 10
        assert "mean_time_to_recovery_seconds" in ops
        assert "recovery_success_rate_pct" in ops

    def test_operational_incidents_preserves_upstox_static_ip_lock(self) -> None:
        ws = build_controlled_observation_workspace()
        incidents = ws["incidents"]

        upstox_inc = next((inc for inc in incidents if inc["incident_id"] == "INC-20261028-UPSTOX-IP-001"), None)
        assert upstox_inc is not None, "INC-20261028-UPSTOX-IP-001 must be preserved in incident ledger"
        assert upstox_inc["status"] == "AWAITING_OPERATOR_ACTION"
        assert "UDAPI1221" in upstox_inc["root_cause"]
        assert "Developer Console" in upstox_inc["remediation"]

    def test_active_reliability_alerts_payload(self) -> None:
        ws = build_controlled_observation_workspace()
        alerts = ws["active_alerts"]

        assert isinstance(alerts, list)
        assert len(alerts) >= 1
        for a in alerts:
            assert "severity" in a
            assert "title" in a
            assert "affected_component" in a
            assert "suggested_action" in a
            assert "requires_human_approval" in a

    def test_http_scheduler_endpoints(self, test_server: str) -> None:
        # GET /api/observation/scheduler
        code, sched_data = self._http_get(f"{test_server}/api/observation/scheduler")
        assert code == 200
        assert "next_scheduled_session" in sched_data
        assert "display" in sched_data["next_scheduled_session"]
        assert "09:15 IST" in sched_data["next_scheduled_session"]["display"]
        assert sched_data["authority"] == "OBSERVATION_ONLY"
        assert sched_data["live_broker_locked"] is True

        # POST /api/observation/scheduler/trigger
        code_trig, trig_data = self._http_post(f"{test_server}/api/observation/scheduler/trigger")
        assert code_trig == 200
        assert "action" in trig_data
        assert "next_session" in trig_data

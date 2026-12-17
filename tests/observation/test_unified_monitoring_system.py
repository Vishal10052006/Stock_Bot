"""Tests for Unified Reliability Monitoring System and Desktop Integration."""

from __future__ import annotations

import pytest

from desktop.read_models import (
    build_controlled_observation_workspace,
    build_unified_monitoring_workspace,
)
from trading.observation.alerting import AlertSeverity, MonitoringAlertManager
from trading.observation.metric_governance import MetricStatus
from trading.observation.unified_monitoring import UnifiedMonitoringSystem


class TestUnifiedMonitoringSystem:
    def test_unified_system_orchestration(self) -> None:
        """Unified system builds workspace across all 6 monitoring domains."""
        system = UnifiedMonitoringSystem()
        workspace = system.build_workspace()

        assert workspace.timestamp is not None
        assert workspace.overall_health_status in (
            MetricStatus.HEALTHY,
            MetricStatus.WARNING,
            MetricStatus.DEGRADED,
            MetricStatus.BLOCKED,
        )

        # 1. Observation
        assert "summary" in workspace.observation_summary or "total_attempted_sessions" in workspace.observation_summary
        # 2. Prediction
        assert workspace.prediction_summary["total_predictions_emitted"] >= 45
        assert workspace.prediction_summary["overall_accuracy_pct"] is not None
        assert workspace.prediction_summary["multiclass_brier_score"] is not None
        # 3. Data Quality
        assert workspace.data_quality_summary["composite_quality_score"] > 0
        assert workspace.data_quality_summary["symbols_count"] >= 5
        # 4. Operational
        assert workspace.operational_summary["total_services_monitored"] == 10
        # 5. Catalog Governance
        assert len(workspace.catalog_metrics) >= 15
        # 6. Safety Invariants
        assert workspace.governance_locks["live_broker_enabled"] is False
        assert workspace.governance_locks["review_authority"] == "OBSERVATION_ONLY"
        assert workspace.governance_locks["risk_sizing_frozen"] is True
        assert workspace.governance_locks["sealed_holdout_status"] == "SEALED_PRISTINE"
        assert workspace.governance_locks["broker_orders_submitted"] == 0

    def test_desktop_read_model_backward_compatibility(self) -> None:
        """build_controlled_observation_workspace() must preserve existing keys while providing unified data."""
        ws = build_controlled_observation_workspace()

        # Traditional keys
        assert "summary" in ws
        assert "sessions" in ws
        assert "incidents" in ws
        assert "governance" in ws
        assert "disclaimer" in ws

        # Enhanced keys
        assert "prediction_summary" in ws
        assert "data_quality_summary" in ws
        assert "operational_summary" in ws
        assert "catalog_metrics" in ws
        assert "active_alerts" in ws

    def test_full_unified_monitoring_read_model(self) -> None:
        """build_unified_monitoring_workspace() returns complete serialized dictionary."""
        u_ws = build_unified_monitoring_workspace()
        assert isinstance(u_ws, dict)
        assert "overall_health_status" in u_ws
        assert "catalog_metrics" in u_ws
        assert "prediction_summary" in u_ws

    def test_alert_synthesis_and_human_approval(self) -> None:
        """Alerts require explicit human approval for model/strategy actions."""
        mgr = MonitoringAlertManager()
        alerts = mgr.evaluate_system_conditions(
            feed_freshness_rate=60.0,
            missing_candles_count=5,
            p95_latency_ms=650.0,
            prediction_accuracy_pct=42.0,
            drift_detected=True,
            service_failures_count=1,
            active_incidents_count=1,
        )
        assert len(alerts) >= 5
        # Check human approval boundary on prediction alerts
        pred_alerts = [a for a in alerts if a.category == "PREDICTION"]
        for pa in pred_alerts:
            assert pa.requires_human_approval is True
            assert "LIVE_BROKER_LOCKED" in pa.safety_state


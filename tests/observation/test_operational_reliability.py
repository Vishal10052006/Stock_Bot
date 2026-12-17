"""Tests for Operational Reliability Monitoring Subsystem."""

from __future__ import annotations

import pytest

from trading.observation.contracts import IncidentStatus, OperationalIncident
from trading.observation.metric_governance import MetricStatus
from trading.observation.operational_metrics import (
    CRITICAL_SERVICES,
    OperationalReliabilityEngine,
    OperationalReliabilityReport,
)


class TestOperationalReliability:
    def test_critical_services_coverage(self) -> None:
        """All 10 required operational services must be monitored."""
        engine = OperationalReliabilityEngine()
        assert len(engine.services) == 10
        assert "market_feed" in engine.services
        assert "snapshot_publisher" in engine.services
        assert "prediction_engine" in engine.services
        assert "strategy_engine" in engine.services
        assert "risk_engine" in engine.services
        assert "portfolio_engine" in engine.services
        assert "paper_execution" in engine.services
        assert "monitoring_engine" in engine.services
        assert "persistence_store" in engine.services
        assert "desktop_api" in engine.services

    def test_service_failure_and_uptime(self) -> None:
        """Service failure correctly degrades uptime percentage."""
        engine = OperationalReliabilityEngine(default_scheduled_seconds=1000.0)
        # 100 seconds downtime on market_feed
        engine.record_service_failure("market_feed", downtime_seconds=100.0)

        report = engine.evaluate()
        feed_rec = report.service_availability["market_feed"]
        assert feed_rec.uptime_pct == pytest.approx(90.0, abs=0.1)
        assert feed_rec.failure_count == 1
        assert feed_rec.current_status == MetricStatus.FAILED

    def test_mttr_and_recovery_tracking(self) -> None:
        """Mean Time to Recovery (MTTR) calculation across recovery events."""
        engine = OperationalReliabilityEngine()
        # Event 1: 15s duration
        engine.record_recovery_event(
            "market_feed",
            "2026-10-28T10:00:00Z",
            "2026-10-28T10:00:15Z",
            success=True,
        )
        # Event 2: 25s duration
        engine.record_recovery_event(
            "snapshot_publisher",
            "2026-10-28T11:00:00Z",
            "2026-10-28T11:00:25Z",
            success=True,
        )

        report = engine.evaluate()
        assert report.total_recovery_events == 2
        assert report.mean_time_to_recovery_seconds == pytest.approx(20.0, abs=0.1)
        assert report.max_recovery_seconds == pytest.approx(25.0, abs=0.1)
        assert report.recovery_success_rate_pct == 100.0

    def test_incident_lifecycle_tracking(self) -> None:
        """Active and unresolved incidents are reported honestly in operational metrics."""
        engine = OperationalReliabilityEngine()
        incidents = [
            OperationalIncident(
                incident_id="INC-001",
                session_id="SESS-01",
                first_occurrence="2026-10-28T10:00:00Z",
                recovery_timestamp=None,
                affected_symbols=("ITC",),
                affected_components=("market_feed",),
                root_cause="UDAPI1221 IP allowlist",
                impact_on_qualification="BLOCKED",
                remediation="Operator allowlist",
                recurrence_verification="Pending",
                status=IncidentStatus.AWAITING_OPERATOR_ACTION,
            ),
            OperationalIncident(
                incident_id="INC-002",
                session_id="SESS-02",
                first_occurrence="2026-10-29T10:00:00Z",
                recovery_timestamp="2026-10-29T10:05:00Z",
                affected_symbols=(),
                affected_components=("desktop_api",),
                root_cause="Transient crash",
                impact_on_qualification="NONE",
                remediation="Auto-restart",
                recurrence_verification="Verified",
                status=IncidentStatus.CLOSED,
            ),
        ]
        report = engine.evaluate(active_incidents=incidents)
        assert report.active_incidents_count == 1
        assert report.unresolved_incidents_count == 1


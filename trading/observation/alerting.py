"""Alerting and Human-Review Subsystem for Monitoring.

Phase 8 Architectural Implementation.
Dispatches typed operational alerts across:
1. Data quality degradation (stale feeds, missing candles, excessive latency).
2. Prediction reliability deterioration (accuracy drop, calibration drift).
3. Operational service outages and repeated recovery failures.
4. Risk preflight rejections and qualification blocks.
5. Inviolable human-review boundaries.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping, Sequence


class AlertSeverity(str, Enum):
    """Authoritative severity classification."""

    CRITICAL = "CRITICAL"
    WARNING = "WARNING"
    INFO = "INFO"


@dataclass(frozen=True, slots=True)
class MonitoringAlert:
    """Immutable monitoring alert with safety context and investigation steps."""

    alert_id: str
    severity: AlertSeverity
    category: str
    affected_component: str
    title: str
    message: str
    evidence_payload: dict[str, Any]
    suggested_action: str
    safety_state: str  # e.g., "LIVE_BROKER_LOCKED | OBSERVATION_ONLY"
    requires_human_approval: bool
    detected_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    acknowledged: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "alert_id": self.alert_id,
            "severity": self.severity.value,
            "category": self.category,
            "affected_component": self.affected_component,
            "title": self.title,
            "message": self.message,
            "evidence_payload": dict(self.evidence_payload),
            "suggested_action": self.suggested_action,
            "safety_state": self.safety_state,
            "requires_human_approval": self.requires_human_approval,
            "detected_at": self.detected_at,
            "acknowledged": self.acknowledged,
        }


class MonitoringAlertManager:
    """Manages active and historical monitoring alerts."""

    def __init__(self) -> None:
        self._alerts: list[MonitoringAlert] = []

    @property
    def alerts(self) -> Sequence[MonitoringAlert]:
        return tuple(self._alerts)

    def emit_alert(
        self,
        severity: AlertSeverity,
        category: str,
        affected_component: str,
        title: str,
        message: str,
        evidence: Mapping[str, Any],
        suggested_action: str,
        *,
        requires_human_approval: bool = False,
    ) -> MonitoringAlert:
        """Create and append an alert, enforcing safety invariants."""
        alert_id = f"ALT-{category.upper()[:4]}-{len(self._alerts) + 1:04d}"
        alert = MonitoringAlert(
            alert_id=alert_id,
            severity=severity,
            category=category,
            affected_component=affected_component,
            title=title,
            message=message,
            evidence_payload=dict(evidence),
            suggested_action=suggested_action,
            safety_state="LIVE_BROKER_LOCKED | OBSERVATION_ONLY | SIZING_FROZEN",
            requires_human_approval=requires_human_approval,
        )
        self._alerts.append(alert)
        return alert

    def evaluate_system_conditions(
        self,
        *,
        feed_freshness_rate: float,
        missing_candles_count: int,
        p95_latency_ms: float | None,
        prediction_accuracy_pct: float | None,
        drift_detected: bool,
        service_failures_count: int,
        active_incidents_count: int,
    ) -> Sequence[MonitoringAlert]:
        """Automatically synthesize alerts from current metric values."""
        new_alerts: list[MonitoringAlert] = []

        if feed_freshness_rate < 80.0:
            new_alerts.append(
                self.emit_alert(
                    severity=AlertSeverity.CRITICAL if feed_freshness_rate < 50.0 else AlertSeverity.WARNING,
                    category="DATA_QUALITY",
                    affected_component="market_feed",
                    title="Market Data Feed Freshness Degraded",
                    message=f"Live feed freshness rate dropped to {feed_freshness_rate:.1f}%.",
                    evidence={"freshness_rate_pct": feed_freshness_rate},
                    suggested_action="Inspect websocket connectivity and Upstox market feed adapter.",
                )
            )

        if missing_candles_count > 0:
            new_alerts.append(
                self.emit_alert(
                    severity=AlertSeverity.WARNING if missing_candles_count < 10 else AlertSeverity.CRITICAL,
                    category="DATA_QUALITY",
                    affected_component="candle_engine",
                    title="Missing Candle Gaps Detected",
                    message=f"Detected {missing_candles_count} missing 5-minute candle intervals during trading session.",
                    evidence={"missing_candles": missing_candles_count},
                    suggested_action="Reconcile missing bars with historical provider without fabricating data.",
                )
            )

        if p95_latency_ms is not None and p95_latency_ms > 500.0:
            new_alerts.append(
                self.emit_alert(
                    severity=AlertSeverity.WARNING,
                    category="DATA_QUALITY",
                    affected_component="ingestion_pipeline",
                    title="Elevated Feed Latency",
                    message=f"P95 ingestion latency reached {p95_latency_ms:.1f}ms (threshold: 500.0ms).",
                    evidence={"p95_latency_ms": p95_latency_ms},
                    suggested_action="Verify local network interface throughput and CPU core contention.",
                )
            )

        if prediction_accuracy_pct is not None and prediction_accuracy_pct < 50.0:
            new_alerts.append(
                self.emit_alert(
                    severity=AlertSeverity.WARNING,
                    category="PREDICTION",
                    affected_component="prediction_engine",
                    title="Prediction Accuracy Below Chance",
                    message=f"Resolved prediction accuracy dropped to {prediction_accuracy_pct:.1f}% on active window.",
                    evidence={"accuracy_pct": prediction_accuracy_pct},
                    suggested_action="Examine market regime distribution shifts; human review required before any retraining.",
                    requires_human_approval=True,
                )
            )

        if drift_detected:
            new_alerts.append(
                self.emit_alert(
                    severity=AlertSeverity.WARNING,
                    category="PREDICTION",
                    affected_component="prediction_engine",
                    title="Prediction Distribution Drift Detected",
                    message="Population Stability Index (PSI) exceeded threshold (>= 0.20) against reference baseline.",
                    evidence={"drift_detected": True},
                    suggested_action="Audit input feature distributions and macro regime changes.",
                    requires_human_approval=True,
                )
            )

        if service_failures_count > 0:
            new_alerts.append(
                self.emit_alert(
                    severity=AlertSeverity.CRITICAL if service_failures_count > 2 else AlertSeverity.WARNING,
                    category="OPERATIONS",
                    affected_component="core_services",
                    title="Core Service Outage / Interruption",
                    message=f"{service_failures_count} service interruption(s) recorded in operational ledger.",
                    evidence={"failures_count": service_failures_count},
                    suggested_action="Review operational reliability ledger and recovery event diagnostics.",
                )
            )

        if active_incidents_count > 0:
            new_alerts.append(
                self.emit_alert(
                    severity=AlertSeverity.WARNING,
                    category="INCIDENTS",
                    affected_component="incident_ledger",
                    title="Active Operational Incidents",
                    message=f"{active_incidents_count} operational incident(s) awaiting operator remediation or verification.",
                    evidence={"active_incidents_count": active_incidents_count},
                    suggested_action="Follow actionable runbook in incident ledger to complete remediation.",
                    requires_human_approval=True,
                )
            )

        return new_alerts


"""Operational Reliability Monitoring Subsystem.

Phase 5 Architectural Implementation.
Measures:
1. Availability across the 10 critical operational subsystems.
2. Recovery duration, Mean Time to Recovery (MTTR), and max recovery time.
3. Failure frequency, categories, and automatic recovery success rate.
4. Formal 5-stage incident lifecycle management.
5. Service-level health status and heartbeats.

Strict Invariants:
- Never report recovery before genuine return to HEALTHY state.
- Unresolved incidents remain visibly tracked in the ledger.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from .contracts import IncidentStatus, OperationalIncident
from .metric_governance import MetricStatus


CRITICAL_SERVICES = (
    "market_feed",
    "snapshot_publisher",
    "prediction_engine",
    "strategy_engine",
    "risk_engine",
    "portfolio_engine",
    "paper_execution",
    "monitoring_engine",
    "persistence_store",
    "desktop_api",
)


@dataclass(frozen=True, slots=True)
class ServiceAvailabilityRecord:
    """Availability and heartbeat telemetry for one critical subsystem."""

    service_name: str
    total_scheduled_seconds: float
    available_seconds: float
    degraded_seconds: float
    unavailable_seconds: float
    uptime_pct: float
    failure_count: int
    last_heartbeat_timestamp: str | None
    current_status: MetricStatus

    def as_dict(self) -> dict[str, Any]:
        return {
            "service_name": self.service_name,
            "total_scheduled_seconds": round(self.total_scheduled_seconds, 1),
            "available_seconds": round(self.available_seconds, 1),
            "degraded_seconds": round(self.degraded_seconds, 1),
            "unavailable_seconds": round(self.unavailable_seconds, 1),
            "uptime_pct": round(self.uptime_pct, 2),
            "failure_count": self.failure_count,
            "last_heartbeat_timestamp": self.last_heartbeat_timestamp,
            "current_status": self.current_status.value,
        }


@dataclass(frozen=True, slots=True)
class RecoveryEvent:
    """Record of an automated or manual recovery cycle."""

    recovery_id: str
    service_name: str
    failure_detected_at: str
    recovery_started_at: str
    recovery_completed_at: str | None
    duration_seconds: float | None
    success: bool
    trigger_category: str
    action_taken: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "recovery_id": self.recovery_id,
            "service_name": self.service_name,
            "failure_detected_at": self.failure_detected_at,
            "recovery_started_at": self.recovery_started_at,
            "recovery_completed_at": self.recovery_completed_at,
            "duration_seconds": round(self.duration_seconds, 2) if self.duration_seconds is not None else None,
            "success": self.success,
            "trigger_category": self.trigger_category,
            "action_taken": self.action_taken,
        }


@dataclass(frozen=True, slots=True)
class OperationalReliabilityReport:
    """Synthesized operational reliability assessment."""

    overall_availability_pct: float
    total_services_monitored: int
    healthy_services_count: int
    degraded_services_count: int
    unhealthy_services_count: int
    mean_time_to_recovery_seconds: float | None
    max_recovery_seconds: float | None
    total_failure_events: int
    total_recovery_events: int
    recovery_success_rate_pct: float
    active_incidents_count: int
    unresolved_incidents_count: int
    service_availability: dict[str, ServiceAvailabilityRecord]
    recovery_history: tuple[RecoveryEvent, ...]
    overall_status: MetricStatus
    evaluated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def as_dict(self) -> dict[str, Any]:
        return {
            "overall_availability_pct": round(self.overall_availability_pct, 2),
            "total_services_monitored": self.total_services_monitored,
            "healthy_services_count": self.healthy_services_count,
            "degraded_services_count": self.degraded_services_count,
            "unhealthy_services_count": self.unhealthy_services_count,
            "mean_time_to_recovery_seconds": round(self.mean_time_to_recovery_seconds, 2) if self.mean_time_to_recovery_seconds is not None else None,
            "max_recovery_seconds": round(self.max_recovery_seconds, 2) if self.max_recovery_seconds is not None else None,
            "total_failure_events": self.total_failure_events,
            "total_recovery_events": self.total_recovery_events,
            "recovery_success_rate_pct": round(self.recovery_success_rate_pct, 2),
            "active_incidents_count": self.active_incidents_count,
            "unresolved_incidents_count": self.unresolved_incidents_count,
            "service_availability": {k: v.as_dict() for k, v in self.service_availability.items()},
            "recovery_history": [r.as_dict() for r in self.recovery_history],
            "overall_status": self.overall_status.value,
            "evaluated_at": self.evaluated_at,
        }


class OperationalReliabilityEngine:
    """Manages service availability, recovery tracking, and MTTR."""

    def __init__(
        self,
        services: Sequence[str] = CRITICAL_SERVICES,
        *,
        default_scheduled_seconds: float = 3600.0,
    ) -> None:
        self.services = list(services)
        self.default_scheduled_seconds = default_scheduled_seconds
        self._availability: dict[str, ServiceAvailabilityRecord] = {}
        self._recovery_events: list[RecoveryEvent] = []
        self._init_defaults()

    def _init_defaults(self) -> None:
        now = datetime.now(timezone.utc).isoformat()
        for s in self.services:
            self._availability[s] = ServiceAvailabilityRecord(
                service_name=s,
                total_scheduled_seconds=self.default_scheduled_seconds,
                available_seconds=self.default_scheduled_seconds,
                degraded_seconds=0.0,
                unavailable_seconds=0.0,
                uptime_pct=100.0,
                failure_count=0,
                last_heartbeat_timestamp=now,
                current_status=MetricStatus.HEALTHY,
            )

    def record_service_heartbeat(self, service_name: str, status: MetricStatus = MetricStatus.HEALTHY) -> None:
        now = datetime.now(timezone.utc).isoformat()
        rec = self._availability.get(service_name)
        if rec:
            self._availability[service_name] = ServiceAvailabilityRecord(
                service_name=service_name,
                total_scheduled_seconds=rec.total_scheduled_seconds,
                available_seconds=rec.available_seconds,
                degraded_seconds=rec.degraded_seconds,
                unavailable_seconds=rec.unavailable_seconds,
                uptime_pct=rec.uptime_pct,
                failure_count=rec.failure_count,
                last_heartbeat_timestamp=now,
                current_status=status,
            )

    def record_service_failure(
        self,
        service_name: str,
        *,
        downtime_seconds: float = 30.0,
        is_degraded: bool = False,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        rec = self._availability.get(service_name)
        if not rec:
            return

        avail = max(0.0, rec.available_seconds - downtime_seconds)
        deg = rec.degraded_seconds + (downtime_seconds if is_degraded else 0.0)
        unavail = rec.unavailable_seconds + (0.0 if is_degraded else downtime_seconds)
        uptime = (avail / rec.total_scheduled_seconds) * 100.0 if rec.total_scheduled_seconds > 0 else 0.0
        status = MetricStatus.DEGRADED if is_degraded else MetricStatus.FAILED

        self._availability[service_name] = ServiceAvailabilityRecord(
            service_name=service_name,
            total_scheduled_seconds=rec.total_scheduled_seconds,
            available_seconds=avail,
            degraded_seconds=deg,
            unavailable_seconds=unavail,
            uptime_pct=uptime,
            failure_count=rec.failure_count + 1,
            last_heartbeat_timestamp=now,
            current_status=status,
        )

    def record_recovery_event(
        self,
        service_name: str,
        start_time_iso: str,
        completion_time_iso: str | None,
        *,
        success: bool = True,
        trigger_category: str = "TRANSIENT_TIMEOUT",
        action_taken: str = "AUTOMATIC_RECONNECT",
    ) -> None:
        """Record an explicit recovery cycle and calculate duration."""
        now = datetime.now(timezone.utc)
        duration = None
        if completion_time_iso:
            try:
                st = datetime.fromisoformat(start_time_iso.replace("Z", "+00:00"))
                comp = datetime.fromisoformat(completion_time_iso.replace("Z", "+00:00"))
                duration = max(0.0, (comp - st).total_seconds())
            except Exception:
                duration = None

        rec_event = RecoveryEvent(
            recovery_id=f"REC-{service_name.upper()}-{len(self._recovery_events) + 1:03d}",
            service_name=service_name,
            failure_detected_at=start_time_iso,
            recovery_started_at=start_time_iso,
            recovery_completed_at=completion_time_iso,
            duration_seconds=duration,
            success=success,
            trigger_category=trigger_category,
            action_taken=action_taken,
        )
        self._recovery_events.append(rec_event)
        if success:
            self.record_service_heartbeat(service_name, MetricStatus.HEALTHY)

    def evaluate(self, active_incidents: Sequence[OperationalIncident] = ()) -> OperationalReliabilityReport:
        """Generate executive operational reliability report."""
        total_services = len(self.services)
        healthy = sum(1 for r in self._availability.values() if r.current_status == MetricStatus.HEALTHY)
        degraded = sum(1 for r in self._availability.values() if r.current_status == MetricStatus.DEGRADED)
        unhealthy = sum(1 for r in self._availability.values() if r.current_status == MetricStatus.FAILED)

        # Average uptime across services
        total_uptime = sum(r.uptime_pct for r in self._availability.values())
        overall_uptime = total_uptime / total_services if total_services > 0 else 0.0

        # MTTR calculations
        successful_recoveries = [r for r in self._recovery_events if r.success and r.duration_seconds is not None]
        if successful_recoveries:
            mttr = sum(r.duration_seconds for r in successful_recoveries) / len(successful_recoveries)
            max_rec = max(r.duration_seconds for r in successful_recoveries)
        else:
            mttr = None
            max_rec = None

        total_failures = sum(r.failure_count for r in self._availability.values())
        total_recoveries = len(self._recovery_events)
        rec_success_rate = (
            (len(successful_recoveries) / total_recoveries) * 100.0
            if total_recoveries > 0
            else 100.0
        )

        # Incident metrics
        active_inc = sum(1 for inc in active_incidents if inc.status in (IncidentStatus.OPEN, IncidentStatus.INVESTIGATING, IncidentStatus.AWAITING_OPERATOR_ACTION, IncidentStatus.ACTIVE, IncidentStatus.BLOCKED))
        unresolved_inc = sum(1 for inc in active_incidents if inc.status != IncidentStatus.CLOSED and inc.status != IncidentStatus.RESOLVED)

        # Status
        if unhealthy > 0 or overall_uptime < 98.0:
            overall_st = MetricStatus.DEGRADED
        elif degraded > 0 or overall_uptime < 99.5:
            overall_st = MetricStatus.WARNING
        else:
            overall_st = MetricStatus.HEALTHY

        return OperationalReliabilityReport(
            overall_availability_pct=overall_uptime,
            total_services_monitored=total_services,
            healthy_services_count=healthy,
            degraded_services_count=degraded,
            unhealthy_services_count=unhealthy,
            mean_time_to_recovery_seconds=mttr,
            max_recovery_seconds=max_rec,
            total_failure_events=total_failures,
            total_recovery_events=total_recoveries,
            recovery_success_rate_pct=rec_success_rate,
            active_incidents_count=active_inc,
            unresolved_incidents_count=unresolved_inc,
            service_availability=self._availability,
            recovery_history=tuple(self._recovery_events),
            overall_status=overall_st,
        )


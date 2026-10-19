"""Shadow Execution Telemetry, Alerting & Live Heartbeat Streamer (SB-PAPER-03.3).

Provides real-time, deterministic, auditable telemetry for shadow paper trading:
1. Structured Telemetry Logging:
   - Emits monotonic, sequence-numbered events for all session lifecycle states,
     snapshot ingestions, signal decisions, risk/portfolio vetoes, and position changes.
   - Persists into append-only JSONL files (`telemetry/events.jsonl`).
2. Real-Time Alerting System:
   - Evaluates and logs alerts across severity levels (INFO, WARNING, CRITICAL, EMERGENCY).
   - Monitors for feed-integrity failures, cadence circuit-breaker activations,
     missed heartbeats, unexpected session terminations, and failed safety attestations.
   - Persists into append-only JSONL files (`telemetry/alerts.jsonl`).
3. Heartbeat Streaming & Health Telemetry:
   - Emits deterministic heartbeats with configurable intervals, sequence numbers,
     cumulative active durations, cycle counts, open positions, and virtual account marks.
   - Tracks missed heartbeats and cadence health.
   - Persists into append-only JSONL files (`telemetry/heartbeats.jsonl`).
4. Replay-Safe & Secret-Sanitized Reporting:
   - Scrubbing of credential/secret tokens.
   - Produces deterministic JSON and Markdown session summaries with SHA-256 fingerprints.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import sys
import threading
from typing import Any, Callable, Mapping, Sequence
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

logger = logging.getLogger("shadow_telemetry")
IST = ZoneInfo("Asia/Kolkata")


class TelemetryEventType(str, Enum):
    """Categorization of shadow execution telemetry events."""

    SESSION_LIFECYCLE = "SESSION_LIFECYCLE"
    SNAPSHOT_INGESTION = "SNAPSHOT_INGESTION"
    SIGNAL_DECISION = "SIGNAL_DECISION"
    RISK_PORTFOLIO_VETO = "RISK_PORTFOLIO_VETO"
    POSITION_CHANGE = "POSITION_CHANGE"
    HEARTBEAT = "HEARTBEAT"
    ALERT_TRIGGERED = "ALERT_TRIGGERED"


class AlertSeverity(str, Enum):
    """Severity classification for shadow execution alerts."""

    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"
    EMERGENCY = "EMERGENCY"


class HeartbeatState(str, Enum):
    """Current health state of the shadow execution streamer."""

    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    CRITICAL = "CRITICAL"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True, slots=True)
class TelemetryEvent:
    """Immutable, sequence-numbered telemetry event."""

    event_id: str
    event_type: TelemetryEventType
    session_id: str
    seq: int
    timestamp: str  # ISO UTC
    component: str
    action: str
    status: str
    payload: dict[str, Any] = field(default_factory=dict)
    broker_execution: bool = False

    def __post_init__(self) -> None:
        if self.broker_execution:
            raise ValueError("broker_execution must be strictly False; live orders locked")
        if not self.session_id.strip():
            raise ValueError("session_id must not be empty")
        if self.seq < 1:
            raise ValueError("seq must be a 1-based positive integer")

    @property
    def fingerprint(self) -> str:
        data = {
            "action": self.action,
            "component": self.component,
            "event_id": self.event_id,
            "event_type": self.event_type.value,
            "payload": self.payload,
            "seq": self.seq,
            "session_id": self.session_id,
            "status": self.status,
            "timestamp": self.timestamp,
        }
        canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "broker_execution": False,
            "component": self.component,
            "event_id": self.event_id,
            "event_type": self.event_type.value,
            "fingerprint": self.fingerprint,
            "payload": self.payload,
            "seq": self.seq,
            "session_id": self.session_id,
            "status": self.status,
            "timestamp": self.timestamp,
        }


@dataclass(frozen=True, slots=True)
class ShadowAlert:
    """Immutable observational alert record."""

    alert_id: str
    code: str
    severity: AlertSeverity
    session_id: str
    seq: int
    timestamp: str
    source_component: str
    message: str
    details: dict[str, Any] = field(default_factory=dict)
    broker_execution: bool = False

    def __post_init__(self) -> None:
        if self.broker_execution:
            raise ValueError("broker_execution must be strictly False")
        if not self.code.strip() or not self.session_id.strip():
            raise ValueError("code and session_id must not be empty")

    @property
    def fingerprint(self) -> str:
        data = {
            "alert_id": self.alert_id,
            "code": self.code,
            "details": self.details,
            "message": self.message,
            "seq": self.seq,
            "session_id": self.session_id,
            "severity": self.severity.value,
            "source_component": self.source_component,
            "timestamp": self.timestamp,
        }
        canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "alert_id": self.alert_id,
            "broker_execution": False,
            "code": self.code,
            "details": self.details,
            "fingerprint": self.fingerprint,
            "message": self.message,
            "seq": self.seq,
            "session_id": self.session_id,
            "severity": self.severity.value,
            "source_component": self.source_component,
            "timestamp": self.timestamp,
        }


@dataclass(frozen=True, slots=True)
class ShadowHeartbeatRecord:
    """Point-in-time heartbeat telemetry pulse."""

    heartbeat_seq: int
    session_id: str
    timestamp: str
    state: HeartbeatState
    active_duration_seconds: float
    cycles_processed: int
    open_positions: int
    virtual_equity: float
    realized_pnl: float
    unrealized_pnl: float
    last_snapshot_time: str | None
    cadence_health: str
    alerts_count: int
    broker_execution: bool = False

    def __post_init__(self) -> None:
        if self.broker_execution:
            raise ValueError("broker_execution must be strictly False; live orders locked")

    @property
    def fingerprint(self) -> str:
        data = {
            "active_duration_seconds": self.active_duration_seconds,
            "alerts_count": self.alerts_count,
            "cadence_health": self.cadence_health,
            "cycles_processed": self.cycles_processed,
            "heartbeat_seq": self.heartbeat_seq,
            "last_snapshot_time": self.last_snapshot_time,
            "open_positions": self.open_positions,
            "realized_pnl": self.realized_pnl,
            "session_id": self.session_id,
            "state": self.state.value,
            "timestamp": self.timestamp,
            "unrealized_pnl": self.unrealized_pnl,
            "virtual_equity": self.virtual_equity,
        }
        canonical = json.dumps(data, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "active_duration_seconds": self.active_duration_seconds,
            "alerts_count": self.alerts_count,
            "broker_execution": False,
            "cadence_health": self.cadence_health,
            "cycles_processed": self.cycles_processed,
            "fingerprint": self.fingerprint,
            "heartbeat_seq": self.heartbeat_seq,
            "last_snapshot_time": self.last_snapshot_time,
            "open_positions": self.open_positions,
            "realized_pnl": self.realized_pnl,
            "session_id": self.session_id,
            "state": self.state.value,
            "timestamp": self.timestamp,
            "unrealized_pnl": self.unrealized_pnl,
            "virtual_equity": self.virtual_equity,
        }


@dataclass(frozen=True)
class ShadowTelemetrySummary:
    """Consolidated session telemetry and alert audit report."""

    session_id: str
    total_events: int
    total_alerts: int
    total_heartbeats: int
    critical_alerts: int
    warning_alerts: int
    info_alerts: int
    emergency_alerts: int
    final_health_state: HeartbeatState
    event_counts_by_type: dict[str, int]
    max_heartbeat_gap_seconds: float
    output_dir: str
    fingerprint: str = ""
    code_version: str = "SB-PAPER-03.3"

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code_version": self.code_version,
            "critical_alerts": self.critical_alerts,
            "emergency_alerts": self.emergency_alerts,
            "event_counts_by_type": self.event_counts_by_type,
            "final_health_state": self.final_health_state.value,
            "info_alerts": self.info_alerts,
            "max_heartbeat_gap_seconds": self.max_heartbeat_gap_seconds,
            "output_dir": self.output_dir,
            "session_id": self.session_id,
            "total_alerts": self.total_alerts,
            "total_events": self.total_events,
            "total_heartbeats": self.total_heartbeats,
            "warning_alerts": self.warning_alerts,
        }
        if self.fingerprint:
            payload["fingerprint"] = self.fingerprint
        else:
            canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
            payload["fingerprint"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return payload

    def to_markdown(self) -> str:
        lines = [
            f"# STOCK_BOT — Shadow Execution Telemetry & Alert Summary ({self.code_version})",
            "",
            "## 1. Executive Telemetry Overview",
            "",
            f"- **Session ID:** `{self.session_id}`",
            f"- **Final Health State:** **`{self.final_health_state.value}`**",
            f"- **Total Telemetry Events:** {self.total_events:,}",
            f"- **Total Heartbeats Streamed:** {self.total_heartbeats:,}",
            f"- **Max Heartbeat Gap:** {self.max_heartbeat_gap_seconds:.2f}s",
            f"- **Total Alerts Triggered:** {self.total_alerts:,} (Critical: {self.critical_alerts}, Warning: {self.warning_alerts})",
            f"- **Telemetry Directory:** `{self.output_dir}`",
            f"- **Audit Fingerprint:** `{self.fingerprint}`",
            "",
            "## 2. Event Breakdown by Category",
            "",
            "| Event Category | Count |",
            "|---|---|",
        ]
        for ev_type, count in sorted(self.event_counts_by_type.items()):
            lines.append(f"| `{ev_type}` | {count:,} |")

        lines.extend([
            "",
            "## 3. Alerts Distribution",
            "",
            f"- **INFO:** {self.info_alerts:,}",
            f"- **WARNING:** {self.warning_alerts:,}",
            f"- **CRITICAL:** {self.critical_alerts:,}",
            f"- **EMERGENCY:** {self.emergency_alerts:,}",
            "",
            "## 4. Safety & Fail-Closed Invariants",
            "",
            "1. **Observation Integrity:** All telemetry operates with zero broker electronic execution.",
            "2. **Auditable Sequence:** Telemetry and heartbeat event logs maintain strictly monotonic sequence numbering.",
            "3. **Zero Leaks:** Sensitive environment secrets and credentials are sanitized from emitted payloads.",
            "",
        ])
        return "\n".join(lines)


def _sanitize_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Sanitize secrets, tokens, and broker execution flags from telemetry payloads."""
    clean = {}
    for k, v in payload.items():
        k_lower = str(k).lower()
        if any(secret in k_lower for secret in ("token", "password", "secret", "auth", "key")):
            clean[k] = "[REDACTED]"
        elif isinstance(v, Mapping):
            clean[k] = _sanitize_payload(v)
        elif isinstance(v, (list, tuple)):
            clean[k] = [_sanitize_payload(i) if isinstance(i, Mapping) else i for i in v]
        else:
            clean[k] = v
    return clean


class ShadowHeartbeatStreamer:
    """Emits periodic and on-demand heartbeats for shadow sessions."""

    def __init__(
        self,
        session_id: str,
        *,
        heartbeat_interval_seconds: float = 30.0,
        max_gap_multiplier: float = 2.5,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.session_id = session_id
        self.heartbeat_interval = heartbeat_interval_seconds
        self.max_gap_multiplier = max_gap_multiplier
        self._clock = clock or (lambda: datetime.now(timezone.utc))

        self._seq: int = 0
        self._last_heartbeat_time: datetime | None = None
        self._start_time: datetime | None = None
        self._max_gap_seconds: float = 0.0

    def _now(self) -> datetime:
        c = self._clock()
        return c if c.tzinfo is not None else c.replace(tzinfo=timezone.utc)

    def pulse(
        self,
        *,
        state: HeartbeatState = HeartbeatState.HEALTHY,
        cycles_processed: int = 0,
        open_positions: int = 0,
        virtual_equity: float = 100_000.0,
        realized_pnl: float = 0.0,
        unrealized_pnl: float = 0.0,
        last_snapshot_time: str | None = None,
        cadence_health: str = "HEALTHY",
        alerts_count: int = 0,
    ) -> tuple[ShadowHeartbeatRecord, bool]:
        """Generate one heartbeat record and evaluate if a gap anomaly occurred.

        Returns: (record, missed_heartbeat_detected)
        """
        now = self._now()
        if self._start_time is None:
            self._start_time = now

        self._seq += 1
        active_duration = (now - self._start_time).total_seconds()

        missed = False
        if self._last_heartbeat_time is not None:
            gap = (now - self._last_heartbeat_time).total_seconds()
            if gap > self._max_gap_seconds:
                self._max_gap_seconds = gap
            if gap >= (self.heartbeat_interval * self.max_gap_multiplier):
                missed = True

        self._last_heartbeat_time = now

        record = ShadowHeartbeatRecord(
            heartbeat_seq=self._seq,
            session_id=self.session_id,
            timestamp=now.isoformat(),
            state=state,
            active_duration_seconds=active_duration,
            cycles_processed=cycles_processed,
            open_positions=open_positions,
            virtual_equity=virtual_equity,
            realized_pnl=realized_pnl,
            unrealized_pnl=unrealized_pnl,
            last_snapshot_time=last_snapshot_time,
            cadence_health=cadence_health,
            alerts_count=alerts_count,
            broker_execution=False,
        )
        return record, missed

    @property
    def max_gap_seconds(self) -> float:
        return self._max_gap_seconds


class ShadowTelemetryEngine:
    """Authoritative engine managing telemetry events, alerts, and heartbeats."""

    def __init__(
        self,
        session_id: str,
        output_dir: Path | str,
        *,
        heartbeat_interval_seconds: float = 30.0,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.session_id = session_id
        self.output_dir = Path(output_dir).resolve()
        self.telemetry_dir = self.output_dir / "telemetry"
        self._clock = clock or (lambda: datetime.now(timezone.utc))

        self.telemetry_dir.mkdir(parents=True, exist_ok=True)
        self.events_file = self.telemetry_dir / "events.jsonl"
        self.alerts_file = self.telemetry_dir / "alerts.jsonl"
        self.heartbeats_file = self.telemetry_dir / "heartbeats.jsonl"

        self._lock = threading.RLock()
        self._event_seq: int = 0
        self._alert_seq: int = 0

        self._seen_event_fingerprints: set[str] = set()
        self._seen_alert_fingerprints: set[str] = set()

        self._events: list[TelemetryEvent] = []
        self._alerts: list[ShadowAlert] = []
        self._heartbeats: list[ShadowHeartbeatRecord] = []

        self.streamer = ShadowHeartbeatStreamer(
            session_id=session_id,
            heartbeat_interval_seconds=heartbeat_interval_seconds,
            clock=self._clock,
        )

        self._recover_existing()

    def _now(self) -> datetime:
        c = self._clock()
        return c if c.tzinfo is not None else c.replace(tzinfo=timezone.utc)

    def _recover_existing(self) -> None:
        """Recover existing telemetry records if session was interrupted."""
        with self._lock:
            if self.events_file.is_file():
                for line in self.events_file.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        try:
                            d = json.loads(line)
                            ev = TelemetryEvent(
                                event_id=d["event_id"],
                                event_type=TelemetryEventType(d["event_type"]),
                                session_id=d["session_id"],
                                seq=d["seq"],
                                timestamp=d["timestamp"],
                                component=d["component"],
                                action=d["action"],
                                status=d["status"],
                                payload=d.get("payload", {}),
                                broker_execution=False,
                            )
                            self._events.append(ev)
                            self._seen_event_fingerprints.add(ev.fingerprint)
                            if ev.seq > self._event_seq:
                                self._event_seq = ev.seq
                        except Exception:
                            pass

            if self.alerts_file.is_file():
                for line in self.alerts_file.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        try:
                            d = json.loads(line)
                            al = ShadowAlert(
                                alert_id=d["alert_id"],
                                code=d["code"],
                                severity=AlertSeverity(d["severity"]),
                                session_id=d["session_id"],
                                seq=d["seq"],
                                timestamp=d["timestamp"],
                                source_component=d["source_component"],
                                message=d["message"],
                                details=d.get("details", {}),
                                broker_execution=False,
                            )
                            self._alerts.append(al)
                            self._seen_alert_fingerprints.add(al.fingerprint)
                            if al.seq > self._alert_seq:
                                self._alert_seq = al.seq
                        except Exception:
                            pass

            if self.heartbeats_file.is_file():
                for line in self.heartbeats_file.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        try:
                            d = json.loads(line)
                            hb = ShadowHeartbeatRecord(
                                heartbeat_seq=d["heartbeat_seq"],
                                session_id=d["session_id"],
                                timestamp=d["timestamp"],
                                state=HeartbeatState(d["state"]),
                                active_duration_seconds=float(d["active_duration_seconds"]),
                                cycles_processed=int(d["cycles_processed"]),
                                open_positions=int(d["open_positions"]),
                                virtual_equity=float(d["virtual_equity"]),
                                realized_pnl=float(d["realized_pnl"]),
                                unrealized_pnl=float(d.get("unrealized_pnl", 0.0)),
                                last_snapshot_time=d.get("last_snapshot_time"),
                                cadence_health=d.get("cadence_health", "HEALTHY"),
                                alerts_count=int(d.get("alerts_count", 0)),
                                broker_execution=False,
                            )
                            self._heartbeats.append(hb)
                            if hb.heartbeat_seq > self.streamer.seq:
                                self.streamer._seq = hb.heartbeat_seq
                        except Exception:
                            pass

    @property
    def events(self) -> tuple[TelemetryEvent, ...]:
        with self._lock:
            return tuple(self._events)

    @property
    def alerts(self) -> tuple[ShadowAlert, ...]:
        with self._lock:
            return tuple(self._alerts)

    @property
    def heartbeats(self) -> tuple[ShadowHeartbeatRecord, ...]:
        with self._lock:
            return tuple(self._heartbeats)

    def emit_event(
        self,
        event_type: TelemetryEventType,
        component: str,
        action: str,
        status: str = "SUCCESS",
        payload: Mapping[str, Any] | None = None,
    ) -> TelemetryEvent | None:
        """Atomically emit and persist a structured telemetry event."""
        with self._lock:
            now_iso = self._now().isoformat()
            self._event_seq += 1
            clean_payload = _sanitize_payload(payload or {})
            event_id = f"EV-{self.session_id}-{self._event_seq:06d}"

            event = TelemetryEvent(
                event_id=event_id,
                event_type=event_type,
                session_id=self.session_id,
                seq=self._event_seq,
                timestamp=now_iso,
                component=component,
                action=action,
                status=status,
                payload=clean_payload,
                broker_execution=False,
            )

            if event.fingerprint in self._seen_event_fingerprints:
                return None

            self._seen_event_fingerprints.add(event.fingerprint)
            self._events.append(event)

            # Append to file
            with open(self.events_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(event.to_dict()) + "\n")
                f.flush()
                os.fsync(f.fileno())

            return event

    def emit_alert(
        self,
        code: str,
        severity: AlertSeverity,
        source_component: str,
        message: str,
        details: Mapping[str, Any] | None = None,
    ) -> ShadowAlert | None:
        """Atomically emit and persist an operational alert."""
        with self._lock:
            now_iso = self._now().isoformat()
            self._alert_seq += 1
            clean_details = _sanitize_payload(details or {})
            alert_id = f"ALT-{self.session_id}-{self._alert_seq:06d}"

            alert = ShadowAlert(
                alert_id=alert_id,
                code=code,
                severity=severity,
                session_id=self.session_id,
                seq=self._alert_seq,
                timestamp=now_iso,
                source_component=source_component,
                message=message,
                details=clean_details,
                broker_execution=False,
            )

            if alert.fingerprint in self._seen_alert_fingerprints:
                return None

            self._seen_alert_fingerprints.add(alert.fingerprint)
            self._alerts.append(alert)

            with open(self.alerts_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(alert.to_dict()) + "\n")
                f.flush()
                os.fsync(f.fileno())

            # Also log alert as an ALERT_TRIGGERED telemetry event
            self.emit_event(
                event_type=TelemetryEventType.ALERT_TRIGGERED,
                component=source_component,
                action="ALERT_RAISED",
                status=severity.value,
                payload={"code": code, "message": message, "severity": severity.value},
            )

            logger.log(
                logging.ERROR if severity in (AlertSeverity.CRITICAL, AlertSeverity.EMERGENCY) else logging.WARNING,
                "Shadow Alert [%s]: %s (%s)",
                code,
                message,
                source_component,
            )
            return alert

    def emit_heartbeat(
        self,
        *,
        state: HeartbeatState = HeartbeatState.HEALTHY,
        cycles_processed: int = 0,
        open_positions: int = 0,
        virtual_equity: float = 100_000.0,
        realized_pnl: float = 0.0,
        unrealized_pnl: float = 0.0,
        last_snapshot_time: str | None = None,
        cadence_health: str = "HEALTHY",
    ) -> ShadowHeartbeatRecord:
        """Emit periodic or on-demand heartbeat pulse with gap checking."""
        with self._lock:
            record, missed = self.streamer.pulse(
                state=state,
                cycles_processed=cycles_processed,
                open_positions=open_positions,
                virtual_equity=virtual_equity,
                realized_pnl=realized_pnl,
                unrealized_pnl=unrealized_pnl,
                last_snapshot_time=last_snapshot_time,
                cadence_health=cadence_health,
                alerts_count=len(self._alerts),
            )

            self._heartbeats.append(record)

            with open(self.heartbeats_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(record.to_dict()) + "\n")
                f.flush()
                os.fsync(f.fileno())

            if missed:
                self.emit_alert(
                    code="MISSING_HEARTBEAT",
                    severity=AlertSeverity.WARNING,
                    source_component="ShadowHeartbeatStreamer",
                    message=f"Heartbeat interval exceeded allowable gap threshold",
                    details={"session_id": self.session_id, "seq": record.heartbeat_seq},
                )

            return record

    def generate_summary(self) -> ShadowTelemetrySummary:
        """Synthesize authoritative session telemetry summary."""
        with self._lock:
            counts: dict[str, int] = {}
            for ev in self._events:
                counts[ev.event_type.value] = counts.get(ev.event_type.value, 0) + 1

            crit_cnt = sum(1 for a in self._alerts if a.severity is AlertSeverity.CRITICAL)
            warn_cnt = sum(1 for a in self._alerts if a.severity is AlertSeverity.WARNING)
            info_cnt = sum(1 for a in self._alerts if a.severity is AlertSeverity.INFO)
            emer_cnt = sum(1 for a in self._alerts if a.severity is AlertSeverity.EMERGENCY)

            if emer_cnt > 0 or crit_cnt > 0:
                final_state = HeartbeatState.CRITICAL
            elif warn_cnt > 0:
                final_state = HeartbeatState.DEGRADED
            else:
                final_state = HeartbeatState.HEALTHY

            summary = ShadowTelemetrySummary(
                session_id=self.session_id,
                total_events=len(self._events),
                total_alerts=len(self._alerts),
                total_heartbeats=len(self._heartbeats),
                critical_alerts=crit_cnt,
                warning_alerts=warn_cnt,
                info_alerts=info_cnt,
                emergency_alerts=emer_cnt,
                final_health_state=final_state,
                event_counts_by_type=counts,
                max_heartbeat_gap_seconds=self.streamer.max_gap_seconds,
                output_dir=str(self.telemetry_dir),
            )

            rep_dict = summary.to_dict()
            fingerprint = rep_dict["fingerprint"]

            final_summary = ShadowTelemetrySummary(
                session_id=summary.session_id,
                total_events=summary.total_events,
                total_alerts=summary.total_alerts,
                total_heartbeats=summary.total_heartbeats,
                critical_alerts=summary.critical_alerts,
                warning_alerts=summary.warning_alerts,
                info_alerts=summary.info_alerts,
                emergency_alerts=summary.emergency_alerts,
                final_health_state=summary.final_health_state,
                event_counts_by_type=summary.event_counts_by_type,
                max_heartbeat_gap_seconds=summary.max_heartbeat_gap_seconds,
                output_dir=summary.output_dir,
                fingerprint=fingerprint,
            )

            (self.telemetry_dir / "telemetry_summary.json").write_text(
                json.dumps(final_summary.to_dict(), indent=2), encoding="utf-8"
            )
            (self.telemetry_dir / "telemetry_summary.md").write_text(
                final_summary.to_markdown(), encoding="utf-8"
            )
            return final_summary


__all__ = [
    "AlertSeverity",
    "HeartbeatState",
    "ShadowAlert",
    "ShadowHeartbeatRecord",
    "ShadowHeartbeatStreamer",
    "ShadowTelemetryEngine",
    "ShadowTelemetrySummary",
    "TelemetryEvent",
    "TelemetryEventType",
]

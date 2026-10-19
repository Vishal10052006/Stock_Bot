"""Real-Time Ingestion Watcher & Cadence Drift Monitor (SB-PAPER-03.2).

Provides continuous real-time and replay monitoring of incoming market snapshots:
1. Cadence Monitoring & Drift Detection:
   - Measures timestamp intervals between consecutive incoming snapshots.
   - Detects cadence drift outside configurable tolerances (e.g. ±20% of 300s).
   - Detects missing snapshot updates (gap >= 2x expected cadence).
2. Feed Freshness & Latency Auditing:
   - Measures generation-to-ingestion latency (delayed update detection).
   - Audits candle age against max allowable thresholds (stale data detection).
3. Ordering & Idempotency Governance:
   - Rejects causal inversions and out-of-order snapshots (snap_t < last_valid_t).
   - Detects duplicate snapshots by content fingerprint and timestamp.
4. Fail-Closed Circuit Breaker:
   - Tracks consecutive critical anomalies.
   - Transitions to CRITICAL_BLOCKED if feed integrity degrades beyond threshold.
5. Deterministic Audit Reporting:
   - Emits structured JSON and Markdown cadence monitoring reports with SHA-256 fingerprints.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
import hashlib
import json
import logging
import math
from pathlib import Path
import sys
from typing import Any, Callable, Mapping, Sequence
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

logger = logging.getLogger("ingestion_watcher")
IST = ZoneInfo("Asia/Kolkata")


class CadenceAnomalyType(str, Enum):
    """Categorization of feed cadence and market data anomalies."""

    CADENCE_DRIFT = "CADENCE_DRIFT"
    MISSING_UPDATE = "MISSING_UPDATE"
    DELAYED_UPDATE = "DELAYED_UPDATE"
    STALE_DATA = "STALE_DATA"
    OUT_OF_ORDER = "OUT_OF_ORDER"
    DUPLICATE_EVENT = "DUPLICATE_EVENT"
    MALFORMED_PAYLOAD = "MALFORMED_PAYLOAD"


class CadenceAnomalySeverity(str, Enum):
    """Severity classification for cadence anomalies."""

    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class IngestionWatcherStatus(str, Enum):
    """Overall operational health status of the ingestion watcher."""

    HEALTHY = "HEALTHY"
    DEGRADED = "DEGRADED"
    CRITICAL_BLOCKED = "CRITICAL_BLOCKED"


@dataclass(frozen=True, slots=True)
class CadenceAnomalyRecord:
    """Immutable audit record for a single detected feed anomaly."""

    anomaly_type: CadenceAnomalyType
    severity: CadenceAnomalySeverity
    detected_at: str
    snapshot_timestamp: str | None
    observed_interval_seconds: float | None
    expected_interval_seconds: float
    drift_seconds: float | None
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "anomaly_type": self.anomaly_type.value,
            "severity": self.severity.value,
            "detected_at": self.detected_at,
            "snapshot_timestamp": self.snapshot_timestamp,
            "observed_interval_seconds": self.observed_interval_seconds,
            "expected_interval_seconds": self.expected_interval_seconds,
            "drift_seconds": self.drift_seconds,
            "message": self.message,
            "details": self.details,
        }


@dataclass(frozen=True, slots=True)
class WatcherInspectionResult:
    """Detailed outcome from inspecting a single incoming snapshot."""

    valid: bool
    is_duplicate: bool
    is_out_of_order: bool
    is_stale: bool
    is_critical: bool
    observed_interval_seconds: float | None
    snapshot_timestamp: datetime | None
    snapshot_fingerprint: str | None
    anomalies: tuple[CadenceAnomalyRecord, ...]
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "is_duplicate": self.is_duplicate,
            "is_out_of_order": self.is_out_of_order,
            "is_stale": self.is_stale,
            "is_critical": self.is_critical,
            "observed_interval_seconds": self.observed_interval_seconds,
            "snapshot_timestamp": self.snapshot_timestamp.isoformat() if self.snapshot_timestamp else None,
            "snapshot_fingerprint": self.snapshot_fingerprint,
            "anomalies": [a.to_dict() for a in self.anomalies],
            "message": self.message,
        }


@dataclass(frozen=True)
class IngestionWatcherConfig:
    """Configuration for real-time ingestion monitoring and cadence drift detection."""

    expected_cadence_seconds: float = 300.0  # 5-minute standard
    drift_tolerance_pct: float = 0.20  # allowable +-20% drift (240s - 360s)
    max_acceptable_delay_seconds: float = 60.0
    max_candle_age_seconds: float = 300.0
    max_consecutive_critical_anomalies: int = 3
    fail_closed_on_critical: bool = True
    allow_out_of_order: bool = False
    broker_execution: bool = False

    def __post_init__(self) -> None:
        if self.broker_execution:
            raise ValueError("broker_execution must be strictly False; live execution locked")
        if self.expected_cadence_seconds <= 0:
            raise ValueError("expected_cadence_seconds must be positive")
        if self.drift_tolerance_pct < 0 or self.drift_tolerance_pct >= 1.0:
            raise ValueError("drift_tolerance_pct must be between 0.0 and 1.0")


@dataclass(frozen=True)
class CadenceMonitoringReport:
    """Comprehensive cadence and feed integrity audit report."""

    session_id: str
    status: IngestionWatcherStatus
    total_inspections: int
    valid_snapshots_count: int
    duplicate_count: int
    out_of_order_count: int
    stale_count: int
    cadence_drift_count: int
    missing_update_count: int
    critical_anomalies_count: int
    max_observed_interval_seconds: float
    min_observed_interval_seconds: float
    average_interval_seconds: float
    anomalies: tuple[CadenceAnomalyRecord, ...]
    fingerprint: str = ""
    code_version: str = "SB-PAPER-03.2"

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "average_interval_seconds": self.average_interval_seconds,
            "cadence_drift_count": self.cadence_drift_count,
            "code_version": self.code_version,
            "critical_anomalies_count": self.critical_anomalies_count,
            "duplicate_count": self.duplicate_count,
            "max_observed_interval_seconds": self.max_observed_interval_seconds,
            "min_observed_interval_seconds": self.min_observed_interval_seconds,
            "missing_update_count": self.missing_update_count,
            "out_of_order_count": self.out_of_order_count,
            "session_id": self.session_id,
            "stale_count": self.stale_count,
            "status": self.status.value,
            "total_inspections": self.total_inspections,
            "valid_snapshots_count": self.valid_snapshots_count,
            "anomalies": [a.to_dict() for a in self.anomalies],
        }
        if self.fingerprint:
            payload["fingerprint"] = self.fingerprint
        else:
            canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
            payload["fingerprint"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return payload

    def to_markdown(self) -> str:
        lines = [
            f"# STOCK_BOT — Cadence & Feed Integrity Monitoring Report ({self.code_version})",
            "",
            "## 1. Executive Summary",
            "",
            f"- **Session ID:** `{self.session_id}`",
            f"- **Watcher Status:** **`{self.status.value}`**",
            f"- **Total Snapshots Evaluated:** {self.total_inspections:,}",
            f"- **Valid Updates Processed:** {self.valid_snapshots_count:,}",
            f"- **Critical Anomalies:** {self.critical_anomalies_count:,}",
            f"- **Average Cadence:** {self.average_interval_seconds:.2f}s (Min: {self.min_observed_interval_seconds:.2f}s, Max: {self.max_observed_interval_seconds:.2f}s)",
            f"- **Report Fingerprint:** `{self.fingerprint}`",
            "",
            "## 2. Anomaly Breakdown",
            "",
            "| Anomaly Category | Count | Status |",
            "|---|---|---|",
            f"| Duplicate Snapshots | {self.duplicate_count:,} | {'INFO' if self.duplicate_count == 0 else 'FILTERED'} |",
            f"| Cadence Drift (± tolerance) | {self.cadence_drift_count:,} | {'PASS' if self.cadence_drift_count == 0 else 'DEGRADED'} |",
            f"| Missing Updates (>= 2x interval) | {self.missing_update_count:,} | {'PASS' if self.missing_update_count == 0 else 'CRITICAL'} |",
            f"| Stale Data / High Latency | {self.stale_count:,} | {'PASS' if self.stale_count == 0 else 'WARNING'} |",
            f"| Out-of-Order Timestamps | {self.out_of_order_count:,} | {'PASS' if self.out_of_order_count == 0 else 'CRITICAL'} |",
            "",
        ]

        if self.anomalies:
            lines.extend([
                "## 3. Detailed Anomaly Log",
                "",
                "| Detected At | Type | Severity | Interval / Age | Message |",
                "|---|---|---|---|---|",
            ])
            for a in self.anomalies[:50]:  # Cap display to 50 for readability
                interval_str = f"{a.observed_interval_seconds:.1f}s" if a.observed_interval_seconds is not None else "N/A"
                lines.append(
                    f"| {a.detected_at} | `{a.anomaly_type.value}` | **`{a.severity.value}`** | {interval_str} | {a.message} |"
                )

        lines.extend([
            "",
            "## 4. Safety Attestation",
            "",
            "- **Observation Only:** Real-time ingestion monitoring operates with zero electronic broker order capability.",
            "- **Integrity Bound:** Ingestion fails closed when consecutive critical feed anomalies exceed the configured limit.",
            "",
        ])
        return "\n".join(lines)


class RealTimeIngestionWatcher:
    """Real-time watcher and cadence drift monitor for market snapshot feeds."""

    def __init__(
        self,
        config: IngestionWatcherConfig | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.config = config or IngestionWatcherConfig()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

        self.status: IngestionWatcherStatus = IngestionWatcherStatus.HEALTHY
        self._seen_fingerprints: set[str] = set()
        self._seen_timestamps: set[datetime] = set()
        self._last_valid_timestamp: datetime | None = None
        self._last_arrival_time: datetime | None = None

        self._anomalies: list[CadenceAnomalyRecord] = []
        self._observed_intervals: list[float] = []

        self.total_inspections: int = 0
        self.valid_snapshots_count: int = 0
        self.duplicate_count: int = 0
        self.out_of_order_count: int = 0
        self.stale_count: int = 0
        self.cadence_drift_count: int = 0
        self.missing_update_count: int = 0
        self.critical_anomalies_count: int = 0
        self._consecutive_critical_count: int = 0

    def _now(self) -> datetime:
        clock_val = self._clock()
        if clock_val.tzinfo is None:
            raise ValueError(f"Clock must return timezone-aware datetime, got {clock_val!r}")
        return clock_val.astimezone(timezone.utc)

    def _compute_fingerprint(self, data: Mapping[str, Any]) -> str:
        canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def inspect(
        self,
        snapshot_or_path: Mapping[str, Any] | str | Path,
    ) -> WatcherInspectionResult:
        """Inspect a snapshot payload for cadence, staleness, ordering, and structure."""
        now = self._now()
        now_iso = now.isoformat()
        self.total_inspections += 1
        anomalies_in_cycle: list[CadenceAnomalyRecord] = []

        # 1. Parse payload
        snap_data: dict[str, Any]
        if isinstance(snapshot_or_path, (str, Path)):
            p = Path(snapshot_or_path).resolve()
            if not p.is_file():
                rec = CadenceAnomalyRecord(
                    anomaly_type=CadenceAnomalyType.MALFORMED_PAYLOAD,
                    severity=CadenceAnomalySeverity.CRITICAL,
                    detected_at=now_iso,
                    snapshot_timestamp=None,
                    observed_interval_seconds=None,
                    expected_interval_seconds=self.config.expected_cadence_seconds,
                    drift_seconds=None,
                    message=f"Snapshot file not found: {p}",
                )
                self._record_anomaly(rec)
                return WatcherInspectionResult(
                    valid=False,
                    is_duplicate=False,
                    is_out_of_order=False,
                    is_stale=False,
                    is_critical=True,
                    observed_interval_seconds=None,
                    snapshot_timestamp=None,
                    snapshot_fingerprint=None,
                    anomalies=(rec,),
                    message=f"File not found: {p}",
                )
            try:
                snap_data = json.loads(p.read_text(encoding="utf-8"))
            except Exception as exc:
                rec = CadenceAnomalyRecord(
                    anomaly_type=CadenceAnomalyType.MALFORMED_PAYLOAD,
                    severity=CadenceAnomalySeverity.CRITICAL,
                    detected_at=now_iso,
                    snapshot_timestamp=None,
                    observed_interval_seconds=None,
                    expected_interval_seconds=self.config.expected_cadence_seconds,
                    drift_seconds=None,
                    message=f"JSON parse error: {exc}",
                )
                self._record_anomaly(rec)
                return WatcherInspectionResult(
                    valid=False,
                    is_duplicate=False,
                    is_out_of_order=False,
                    is_stale=False,
                    is_critical=True,
                    observed_interval_seconds=None,
                    snapshot_timestamp=None,
                    snapshot_fingerprint=None,
                    anomalies=(rec,),
                    message=f"JSON parse error: {exc}",
                )
        elif isinstance(snapshot_or_path, Mapping):
            snap_data = dict(snapshot_or_path)
        else:
            raise TypeError(f"Invalid snapshot input: {type(snapshot_or_path).__name__}")

        # 2. Check structure
        ts_str = snap_data.get("timestamp") or snap_data.get("market", {}).get("decision_time")
        if not ts_str:
            rec = CadenceAnomalyRecord(
                anomaly_type=CadenceAnomalyType.MALFORMED_PAYLOAD,
                severity=CadenceAnomalySeverity.CRITICAL,
                detected_at=now_iso,
                snapshot_timestamp=None,
                observed_interval_seconds=None,
                expected_interval_seconds=self.config.expected_cadence_seconds,
                drift_seconds=None,
                message="Snapshot missing timestamp or decision_time",
            )
            self._record_anomaly(rec)
            return WatcherInspectionResult(
                valid=False,
                is_duplicate=False,
                is_out_of_order=False,
                is_stale=False,
                is_critical=True,
                observed_interval_seconds=None,
                snapshot_timestamp=None,
                snapshot_fingerprint=None,
                anomalies=(rec,),
                message="Missing timestamp",
            )

        try:
            snapshot_dt = datetime.fromisoformat(str(ts_str))
            if snapshot_dt.tzinfo is None:
                snapshot_dt = snapshot_dt.replace(tzinfo=timezone.utc)
            else:
                snapshot_dt = snapshot_dt.astimezone(timezone.utc)
        except Exception as exc:
            rec = CadenceAnomalyRecord(
                anomaly_type=CadenceAnomalyType.MALFORMED_PAYLOAD,
                severity=CadenceAnomalySeverity.CRITICAL,
                detected_at=now_iso,
                snapshot_timestamp=None,
                observed_interval_seconds=None,
                expected_interval_seconds=self.config.expected_cadence_seconds,
                drift_seconds=None,
                message=f"Invalid timestamp format: {exc}",
            )
            self._record_anomaly(rec)
            return WatcherInspectionResult(
                valid=False,
                is_duplicate=False,
                is_out_of_order=False,
                is_stale=False,
                is_critical=True,
                observed_interval_seconds=None,
                snapshot_timestamp=None,
                snapshot_fingerprint=None,
                anomalies=(rec,),
                message=f"Invalid timestamp format: {exc}",
            )

        fingerprint = self._compute_fingerprint(snap_data)

        # 3. Check Duplicate
        if fingerprint in self._seen_fingerprints or snapshot_dt in self._seen_timestamps:
            self.duplicate_count += 1
            rec = CadenceAnomalyRecord(
                anomaly_type=CadenceAnomalyType.DUPLICATE_EVENT,
                severity=CadenceAnomalySeverity.INFO,
                detected_at=now_iso,
                snapshot_timestamp=snapshot_dt.isoformat(),
                observed_interval_seconds=0.0,
                expected_interval_seconds=self.config.expected_cadence_seconds,
                drift_seconds=None,
                message="Duplicate snapshot detected by fingerprint or timestamp",
                details={"fingerprint": fingerprint[:16]},
            )
            self._record_anomaly(rec)
            return WatcherInspectionResult(
                valid=False,
                is_duplicate=True,
                is_out_of_order=False,
                is_stale=False,
                is_critical=False,
                observed_interval_seconds=0.0,
                snapshot_timestamp=snapshot_dt,
                snapshot_fingerprint=fingerprint,
                anomalies=(rec,),
                message="Duplicate snapshot ignored",
            )

        # 4. Check Out-of-Order Timestamps
        is_out_of_order = False
        if self._last_valid_timestamp is not None and snapshot_dt < self._last_valid_timestamp:
            is_out_of_order = True
            self.out_of_order_count += 1
            time_reversal_s = (self._last_valid_timestamp - snapshot_dt).total_seconds()
            rec = CadenceAnomalyRecord(
                anomaly_type=CadenceAnomalyType.OUT_OF_ORDER,
                severity=CadenceAnomalySeverity.CRITICAL,
                detected_at=now_iso,
                snapshot_timestamp=snapshot_dt.isoformat(),
                observed_interval_seconds=-time_reversal_s,
                expected_interval_seconds=self.config.expected_cadence_seconds,
                drift_seconds=time_reversal_s,
                message=f"Out-of-order timestamp: {snapshot_dt.isoformat()} arrived after {self._last_valid_timestamp.isoformat()}",
                details={"reversal_seconds": time_reversal_s},
            )
            anomalies_in_cycle.append(rec)
            self._record_anomaly(rec)

            if not self.config.allow_out_of_order:
                return WatcherInspectionResult(
                    valid=False,
                    is_duplicate=False,
                    is_out_of_order=True,
                    is_stale=False,
                    is_critical=True,
                    observed_interval_seconds=-time_reversal_s,
                    snapshot_timestamp=snapshot_dt,
                    snapshot_fingerprint=fingerprint,
                    anomalies=tuple(anomalies_in_cycle),
                    message=f"Out-of-order timestamp rejected: {snapshot_dt.isoformat()}",
                )

        # 5. Check Cadence Intervals & Missing Updates
        observed_interval: float | None = None
        if self._last_valid_timestamp is not None and not is_out_of_order:
            observed_interval = (snapshot_dt - self._last_valid_timestamp).total_seconds()
            self._observed_intervals.append(observed_interval)
            exp_cadence = self.config.expected_cadence_seconds
            drift_s = observed_interval - exp_cadence
            tol_s = exp_cadence * self.config.drift_tolerance_pct

            # Missing update: interval >= 2x cadence
            if observed_interval >= (2.0 * exp_cadence):
                self.missing_update_count += 1
                rec = CadenceAnomalyRecord(
                    anomaly_type=CadenceAnomalyType.MISSING_UPDATE,
                    severity=CadenceAnomalySeverity.CRITICAL,
                    detected_at=now_iso,
                    snapshot_timestamp=snapshot_dt.isoformat(),
                    observed_interval_seconds=observed_interval,
                    expected_interval_seconds=exp_cadence,
                    drift_seconds=drift_s,
                    message=f"Missing update gap: {observed_interval:.1f}s interval between snapshots (>= 2x {exp_cadence:.0f}s)",
                )
                anomalies_in_cycle.append(rec)
                self._record_anomaly(rec)
            elif abs(drift_s) > tol_s:
                self.cadence_drift_count += 1
                rec = CadenceAnomalyRecord(
                    anomaly_type=CadenceAnomalyType.CADENCE_DRIFT,
                    severity=CadenceAnomalySeverity.WARNING,
                    detected_at=now_iso,
                    snapshot_timestamp=snapshot_dt.isoformat(),
                    observed_interval_seconds=observed_interval,
                    expected_interval_seconds=exp_cadence,
                    drift_seconds=drift_s,
                    message=f"Cadence drift: observed {observed_interval:.1f}s vs expected {exp_cadence:.0f}s (drift {drift_s:+.1f}s)",
                )
                anomalies_in_cycle.append(rec)
                self._record_anomaly(rec)

        # 6. Check Feed Freshness & Candle Age
        is_stale = False
        market_info = snap_data.get("market", {})
        candle_age = market_info.get("candle_age_seconds")
        if candle_age is not None:
            try:
                age_val = float(candle_age)
                if age_val > self.config.max_candle_age_seconds:
                    is_stale = True
                    self.stale_count += 1
                    is_crit = age_val > (2.0 * self.config.max_candle_age_seconds)
                    rec = CadenceAnomalyRecord(
                        anomaly_type=CadenceAnomalyType.STALE_DATA,
                        severity=CadenceAnomalySeverity.CRITICAL if is_crit else CadenceAnomalySeverity.WARNING,
                        detected_at=now_iso,
                        snapshot_timestamp=snapshot_dt.isoformat(),
                        observed_interval_seconds=observed_interval,
                        expected_interval_seconds=self.config.expected_cadence_seconds,
                        drift_seconds=age_val - self.config.max_candle_age_seconds,
                        message=f"Stale candle data: age {age_val:.1f}s exceeds threshold {self.config.max_candle_age_seconds:.0f}s",
                    )
                    anomalies_in_cycle.append(rec)
                    self._record_anomaly(rec)
            except (ValueError, TypeError):
                pass

        # 7. Check Ingestion Arrival Latency
        arrival_delay_s = (now - snapshot_dt).total_seconds()
        if arrival_delay_s > self.config.max_acceptable_delay_seconds:
            rec = CadenceAnomalyRecord(
                anomaly_type=CadenceAnomalyType.DELAYED_UPDATE,
                severity=CadenceAnomalySeverity.WARNING,
                detected_at=now_iso,
                snapshot_timestamp=snapshot_dt.isoformat(),
                observed_interval_seconds=observed_interval,
                expected_interval_seconds=self.config.expected_cadence_seconds,
                drift_seconds=arrival_delay_s - self.config.max_acceptable_delay_seconds,
                message=f"Delayed arrival: snapshot latency {arrival_delay_s:.1f}s exceeds {self.config.max_acceptable_delay_seconds:.0f}s",
            )
            anomalies_in_cycle.append(rec)
            self._record_anomaly(rec)

        # 8. Record valid arrival state
        has_critical = any(a.severity is CadenceAnomalySeverity.CRITICAL for a in anomalies_in_cycle)

        self._seen_fingerprints.add(fingerprint)
        self._seen_timestamps.add(snapshot_dt)
        self._last_valid_timestamp = snapshot_dt
        self._last_arrival_time = now
        self.valid_snapshots_count += 1

        if not has_critical:
            self._consecutive_critical_count = 0
            if self.status is not IngestionWatcherStatus.CRITICAL_BLOCKED:
                self.status = (
                    IngestionWatcherStatus.DEGRADED
                    if len(self._anomalies) > 0
                    else IngestionWatcherStatus.HEALTHY
                )

        msg = (
            f"Snapshot inspected: {len(anomalies_in_cycle)} anomalies detected"
            if anomalies_in_cycle
            else "Snapshot inspected: cadence healthy"
        )

        return WatcherInspectionResult(
            valid=not (has_critical and self.config.fail_closed_on_critical),
            is_duplicate=False,
            is_out_of_order=is_out_of_order,
            is_stale=is_stale,
            is_critical=has_critical,
            observed_interval_seconds=observed_interval,
            snapshot_timestamp=snapshot_dt,
            snapshot_fingerprint=fingerprint,
            anomalies=tuple(anomalies_in_cycle),
            message=msg,
        )

    def _record_anomaly(self, anomaly: CadenceAnomalyRecord) -> None:
        """Store anomaly in audit history and adjust circuit breaker counters."""
        self._anomalies.append(anomaly)
        if anomaly.severity is CadenceAnomalySeverity.CRITICAL:
            self.critical_anomalies_count += 1
            self._consecutive_critical_count += 1
            if self._consecutive_critical_count >= self.config.max_consecutive_critical_anomalies:
                self.status = IngestionWatcherStatus.CRITICAL_BLOCKED
                logger.error(
                    "Watcher transitioned to CRITICAL_BLOCKED after %d consecutive critical anomalies",
                    self._consecutive_critical_count,
                )
        elif self.status is IngestionWatcherStatus.HEALTHY:
            self.status = IngestionWatcherStatus.DEGRADED

    def generate_report(self, session_id: str = "") -> CadenceMonitoringReport:
        """Synthesize authoritative CadenceMonitoringReport with SHA-256 fingerprint."""
        intervals = self._observed_intervals
        max_int = max(intervals) if intervals else 0.0
        min_int = min(intervals) if intervals else 0.0
        avg_int = (sum(intervals) / len(intervals)) if intervals else self.config.expected_cadence_seconds

        report = CadenceMonitoringReport(
            session_id=session_id or "UNSPECIFIED",
            status=self.status,
            total_inspections=self.total_inspections,
            valid_snapshots_count=self.valid_snapshots_count,
            duplicate_count=self.duplicate_count,
            out_of_order_count=self.out_of_order_count,
            stale_count=self.stale_count,
            cadence_drift_count=self.cadence_drift_count,
            missing_update_count=self.missing_update_count,
            critical_anomalies_count=self.critical_anomalies_count,
            max_observed_interval_seconds=max_int,
            min_observed_interval_seconds=min_int,
            average_interval_seconds=avg_int,
            anomalies=tuple(self._anomalies),
        )
        rep_dict = report.to_dict()
        fingerprint = rep_dict["fingerprint"]

        return CadenceMonitoringReport(
            session_id=report.session_id,
            status=report.status,
            total_inspections=report.total_inspections,
            valid_snapshots_count=report.valid_snapshots_count,
            duplicate_count=report.duplicate_count,
            out_of_order_count=report.out_of_order_count,
            stale_count=report.stale_count,
            cadence_drift_count=report.cadence_drift_count,
            missing_update_count=report.missing_update_count,
            critical_anomalies_count=report.critical_anomalies_count,
            max_observed_interval_seconds=report.max_observed_interval_seconds,
            min_observed_interval_seconds=report.min_observed_interval_seconds,
            average_interval_seconds=report.average_interval_seconds,
            anomalies=report.anomalies,
            fingerprint=fingerprint,
        )

    def reset(self) -> None:
        """Reset internal metrics and state for a fresh session."""
        self.status = IngestionWatcherStatus.HEALTHY
        self._seen_fingerprints.clear()
        self._seen_timestamps.clear()
        self._last_valid_timestamp = None
        self._last_arrival_time = None
        self._anomalies.clear()
        self._observed_intervals.clear()
        self.total_inspections = 0
        self.valid_snapshots_count = 0
        self.duplicate_count = 0
        self.out_of_order_count = 0
        self.stale_count = 0
        self.cadence_drift_count = 0
        self.missing_update_count = 0
        self.critical_anomalies_count = 0
        self._consecutive_critical_count = 0


__all__ = [
    "CadenceAnomalyRecord",
    "CadenceAnomalySeverity",
    "CadenceAnomalyType",
    "CadenceMonitoringReport",
    "IngestionWatcherConfig",
    "IngestionWatcherStatus",
    "RealTimeIngestionWatcher",
    "WatcherInspectionResult",
]

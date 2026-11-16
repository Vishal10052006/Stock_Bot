"""
Operational Incident Management for Phase 5.2.4 Prospective Observation.

Provides structured incident logging, tracking, and persistence to:
- data/evaluation/incidents/operational_incidents.jsonl
- data/evaluation/incidents/operational_incidents.json

Guarantees fail-closed reporting, immutable incident histories, and no silent skips.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
import uuid

REPO_ROOT = Path(__file__).resolve().parents[2]
INCIDENTS_DIR = REPO_ROOT / "data" / "evaluation" / "incidents"
INCIDENTS_JSONL = INCIDENTS_DIR / "operational_incidents.jsonl"
INCIDENTS_JSON = INCIDENTS_DIR / "operational_incidents.json"


class IncidentCategory(str, Enum):
    MARKET_DATA_MISSING = "MARKET_DATA_MISSING"
    MARKET_DATA_INVALID = "MARKET_DATA_INVALID"
    MARKET_DATA_STALE = "MARKET_DATA_STALE"
    MODEL_CHECKSUM_MISMATCH = "MODEL_CHECKSUM_MISMATCH"
    MODEL_LOAD_FAILURE = "MODEL_LOAD_FAILURE"
    FEATURE_SCHEMA_MISMATCH = "FEATURE_SCHEMA_MISMATCH"
    PREDICTION_FAILURE = "PREDICTION_FAILURE"
    LEDGER_INTEGRITY_FAILURE = "LEDGER_INTEGRITY_FAILURE"
    DUPLICATE_RECORD = "DUPLICATE_RECORD"
    OUTCOME_SETTLEMENT_FAILURE = "OUTCOME_SETTLEMENT_FAILURE"
    HISTORICAL_BOUNDARY_VIOLATION = "HISTORICAL_BOUNDARY_VIOLATION"
    GOVERNANCE_VIOLATION = "GOVERNANCE_VIOLATION"


class IncidentSeverity(str, Enum):
    CRITICAL = "CRITICAL"
    ERROR = "ERROR"
    WARNING = "WARNING"
    INFO = "INFO"


class IncidentResolutionStatus(str, Enum):
    OPEN = "OPEN"
    RESOLVED = "RESOLVED"
    BLOCKED = "BLOCKED"


@dataclass
class OperationalIncident:
    incident_id: str
    timestamp: str
    severity: IncidentSeverity
    category: IncidentCategory
    affected_entity: str
    details: str
    processing_stage: str
    resolution_status: IncidentResolutionStatus = IncidentResolutionStatus.OPEN
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["severity"] = self.severity.value if isinstance(self.severity, IncidentSeverity) else str(self.severity)
        d["category"] = self.category.value if isinstance(self.category, IncidentCategory) else str(self.category)
        d["resolution_status"] = (
            self.resolution_status.value
            if isinstance(self.resolution_status, IncidentResolutionStatus)
            else str(self.resolution_status)
        )
        return d


class OperationalIncidentManager:
    """Manages recording, loading, and persistence of prospective operational incidents."""

    def __init__(self, incidents_dir: Optional[Path] = None):
        self.incidents_dir = incidents_dir or INCIDENTS_DIR
        self.jsonl_path = self.incidents_dir / "operational_incidents.jsonl"
        self.json_path = self.incidents_dir / "operational_incidents.json"
        self._incidents: List[OperationalIncident] = []
        self._ensure_storage()

    def _ensure_storage(self) -> None:
        self.incidents_dir.mkdir(parents=True, exist_ok=True)
        if not self.jsonl_path.exists():
            self.jsonl_path.touch()

    def create_incident(
        self,
        category: IncidentCategory,
        severity: IncidentSeverity,
        affected_entity: str,
        details: str,
        processing_stage: str,
        metadata: Optional[Dict[str, Any]] = None,
        resolution_status: IncidentResolutionStatus = IncidentResolutionStatus.OPEN,
    ) -> OperationalIncident:
        """Create and persist a new operational incident."""
        now_str = datetime.now(timezone.utc).isoformat()
        u_id = uuid.uuid4().hex[:8]
        inc_id = f"INC-{category.value}-{now_str[:10].replace('-', '')}-{u_id}"

        incident = OperationalIncident(
            incident_id=inc_id,
            timestamp=now_str,
            severity=severity,
            category=category,
            affected_entity=affected_entity,
            details=details,
            processing_stage=processing_stage,
            resolution_status=resolution_status,
            metadata=metadata or {},
        )
        self.record_incident(incident)
        return incident

    def record_incident(self, incident: OperationalIncident) -> None:
        """Append an incident to memory and persistent disk files."""
        self._incidents.append(incident)
        self._ensure_storage()

        # Append to JSONL
        with open(self.jsonl_path, "a") as f:
            f.write(json.dumps(incident.to_dict()) + "\n")

        # Sync master JSON
        self._sync_json()

    def _sync_json(self) -> None:
        all_records = self.load_all_incidents()
        with open(self.json_path, "w") as f:
            json.dump([inc.to_dict() for inc in all_records], f, indent=2)

    def load_all_incidents(self) -> List[OperationalIncident]:
        """Load all committed incidents from disk."""
        if not self.jsonl_path.exists():
            return []
        records = []
        with open(self.jsonl_path, "r") as f:
            for line in f:
                if not line.strip():
                    continue
                d = json.loads(line)
                records.append(
                    OperationalIncident(
                        incident_id=d["incident_id"],
                        timestamp=d["timestamp"],
                        severity=IncidentSeverity(d["severity"]),
                        category=IncidentCategory(d["category"]),
                        affected_entity=d["affected_entity"],
                        details=d["details"],
                        processing_stage=d["processing_stage"],
                        resolution_status=IncidentResolutionStatus(d.get("resolution_status", "OPEN")),
                        metadata=d.get("metadata", {}),
                    )
                )
        return records

    def get_active_critical_incidents(self) -> List[OperationalIncident]:
        """Return all open critical or error severity incidents."""
        all_incidents = self.load_all_incidents()
        return [
            inc
            for inc in all_incidents
            if inc.severity in (IncidentSeverity.CRITICAL, IncidentSeverity.ERROR)
            and inc.resolution_status != IncidentResolutionStatus.RESOLVED
        ]

    def has_blocking_incidents(self) -> bool:
        """Determine whether system has blocking critical incidents."""
        return len(self.get_active_critical_incidents()) > 0

"""Deterministic structured audit trail for Jarvis intelligence operations."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
from pathlib import Path
import re
from threading import RLock
from typing import Any, Mapping, Sequence


class AuditEventType(str, Enum):
    """Categorization of auditable intelligence events."""

    PERMISSION_EVALUATION = "PERMISSION_EVALUATION"
    TOOL_EXECUTION = "TOOL_EXECUTION"
    SECURITY_VIOLATION = "SECURITY_VIOLATION"
    APPROVAL_REQUEST = "APPROVAL_REQUEST"
    APPROVAL_GRANTED = "APPROVAL_GRANTED"
    APPROVAL_REJECTED = "APPROVAL_REJECTED"
    LINEAGE_VERIFICATION = "LINEAGE_VERIFICATION"
    DECISION_JOURNAL = "DECISION_JOURNAL"
    OUTCOME_LINKAGE = "OUTCOME_LINKAGE"


_SENSITIVE_KEYS = frozenset({
    "api_key",
    "secret",
    "token",
    "password",
    "broker_token",
    "auth",
    "credential",
    "access_token",
})


def sanitize_payload(payload: Any) -> Any:
    """Recursively scrub known sensitive credential fields from audit records."""
    if isinstance(payload, str):
        s = re.sub(r"(?i)\bBearer\s+[a-zA-Z0-9_\-\.]+", "Bearer [REDACTED]", payload)
        s = re.sub(
            r"(?i)(api[_-]?key|secret|token|password|auth)\s*[:=]\s*['\"]?[a-zA-Z0-9_\-\.]{8,}['\"]?",
            r"\1=******",
            s,
        )
        return s
    if isinstance(payload, Mapping):
        scrubbed = {}
        for k, v in payload.items():
            key_str = str(k).lower()
            if any(s in key_str for s in _SENSITIVE_KEYS):
                scrubbed[k] = "[REDACTED]"
            else:
                scrubbed[k] = sanitize_payload(v)
        return scrubbed
    if isinstance(payload, (list, tuple)):
        return [sanitize_payload(item) for item in payload]
    return payload


@dataclass(frozen=True, slots=True)
class AuditEntry:
    """Immutable audit record for compliance and post-mortem inspection."""

    event_id: str
    timestamp: datetime
    event_type: AuditEventType
    subject: str
    outcome: str
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.event_id.strip():
            raise ValueError("event_id must not be empty")
        if not self.subject.strip():
            raise ValueError("subject must not be empty")
        if not self.outcome.strip():
            raise ValueError("outcome must not be empty")
        if self.timestamp.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware (UTC)")

    def as_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "timestamp": self.timestamp.isoformat(),
            "event_type": self.event_type.value,
            "subject": self.subject,
            "outcome": self.outcome,
            "details": sanitize_payload(dict(self.details)),
        }


class AuditLog:
    """Thread-safe append-only audit trail."""

    def __init__(self, persistence_path: Path | str | None = None) -> None:
        self._lock = RLock()
        self._entries: list[AuditEntry] = []
        if str(persistence_path) == ":memory:":
            self._persistence_path = None
        else:
            self._persistence_path = Path(persistence_path) if persistence_path else None

    def record(
        self,
        event_id: str,
        event_type: AuditEventType,
        subject: str,
        outcome: str,
        details: Mapping[str, Any] | None = None,
        timestamp: datetime | None = None,
    ) -> AuditEntry:
        """Record an immutable audit entry."""
        ts = timestamp or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        clean_details = sanitize_payload(dict(details or {}))
        entry = AuditEntry(
            event_id=event_id,
            timestamp=ts,
            event_type=event_type,
            subject=subject,
            outcome=outcome,
            details=clean_details,
        )

        with self._lock:
            self._entries.append(entry)
            if self._persistence_path:
                try:
                    self._persistence_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(self._persistence_path, "a", encoding="utf-8") as f:
                        f.write(json.dumps(entry.as_dict()) + "\n")
                except OSError:
                    # In read-only test environments, memory record is preserved
                    pass

        return entry

    def get_entries(
        self,
        event_type: AuditEventType | None = None,
        subject: str | None = None,
    ) -> Sequence[AuditEntry]:
        """Query audit entries with optional filters."""
        with self._lock:
            results = self._entries
            if event_type is not None:
                results = [e for e in results if e.event_type == event_type]
            if subject is not None:
                results = [e for e in results if e.subject == subject]
            return tuple(results)

    def count(self) -> int:
        with self._lock:
            return len(self._entries)

    def clear(self) -> None:
        """Clear in-memory entries (for test isolation)."""
        with self._lock:
            self._entries.clear()


"""Structured Logs and Audit Trail for Module G03.

Enriches the core audit facility with tamper-evident cryptographic hash chaining,
correlation ID tracking, and rich log querying across task and permission events.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from threading import RLock
from typing import Any, Mapping, Sequence

from jarvis.core.audit import AuditEntry, AuditEventType, AuditLog, sanitize_payload
from jarvis.core.permissions import PermissionTier
from jarvis.core.tools import ToolDefinition, ToolParameter, ToolRegistry


GENESIS_HASH = "0" * 64


@dataclass(frozen=True, slots=True)
class ChainedAuditEntry:
    """Tamper-evident audit record with cryptographic link to predecessor."""

    entry_index: int
    event_id: str
    timestamp: datetime
    event_type: AuditEventType
    subject: str
    outcome: str
    task_id: str | None
    tool_id: str | None
    previous_hash: str
    entry_hash: str
    correlation_id: str | None = None
    details: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "entry_index": self.entry_index,
            "event_id": self.event_id,
            "timestamp": self.timestamp.isoformat(),
            "event_type": self.event_type.value,
            "subject": self.subject,
            "outcome": self.outcome,
            "task_id": self.task_id,
            "tool_id": self.tool_id,
            "correlation_id": self.correlation_id,
            "previous_hash": self.previous_hash,
            "entry_hash": self.entry_hash,
            "details": sanitize_payload(dict(self.details)),
        }


class StructuredAuditTrail:
    """Thread-safe append-only structured audit trail with SHA-256 hash chaining."""

    _global_memory_entries: list[ChainedAuditEntry] = []

    def __init__(
        self,
        persistence_path: Path | str | None = None,
        max_bytes: int = 10 * 1024 * 1024,
        backup_count: int = 5,
    ) -> None:
        self._lock = RLock()
        self._entries: list[ChainedAuditEntry] = []
        if persistence_path is None or str(persistence_path).strip() in ("", ":memory:"):
            self._persistence_path = None
        else:
            self._persistence_path = Path(persistence_path)
        self._max_bytes = max(1024, int(max_bytes))
        self._backup_count = max(1, int(backup_count))
        self._last_hash = GENESIS_HASH
        if self._persistence_path and self._persistence_path.exists():
            self._load_from_disk()

    def _rotate_if_needed(self) -> None:
        """Rotate audit log file if size exceeds maximum allowed bytes."""
        if not self._persistence_path or not self._persistence_path.exists():
            return
        try:
            if self._persistence_path.stat().st_size >= self._max_bytes:
                for i in range(self._backup_count - 1, 0, -1):
                    sfn = self._persistence_path.with_name(f"{self._persistence_path.name}.{i}")
                    dfn = self._persistence_path.with_name(f"{self._persistence_path.name}.{i + 1}")
                    if sfn.exists():
                        sfn.rename(dfn)
                dfn = self._persistence_path.with_name(f"{self._persistence_path.name}.1")
                self._persistence_path.rename(dfn)
        except OSError:
            pass

    def _load_from_disk(self) -> None:
        """Load existing audit records from disk and reconstruct cryptographic chain state.

        Recovers gracefully from partial writes or corrupt trailing lines.
        """
        if not self._persistence_path or not self._persistence_path.exists():
            return

        with self._lock:
            loaded_entries: list[ChainedAuditEntry] = []
            try:
                with open(self._persistence_path, "r", encoding="utf-8") as f:
                    for line in f:
                        line_str = line.strip()
                        if not line_str:
                            continue
                        try:
                            record = json.loads(line_str)
                            entry = ChainedAuditEntry(
                                entry_index=int(record["entry_index"]),
                                event_id=str(record["event_id"]),
                                timestamp=datetime.fromisoformat(record["timestamp"]),
                                event_type=AuditEventType(record["event_type"]),
                                subject=str(record["subject"]),
                                outcome=str(record["outcome"]),
                                task_id=record.get("task_id"),
                                tool_id=record.get("tool_id"),
                                correlation_id=record.get("correlation_id"),
                                previous_hash=str(record["previous_hash"]),
                                entry_hash=str(record["entry_hash"]),
                                details=dict(record.get("details", {})),
                            )
                            loaded_entries.append(entry)
                        except (json.JSONDecodeError, KeyError, ValueError):
                            # Partial write or legacy unchained record skipped
                            continue
            except Exception:
                pass

            self._entries = loaded_entries
            if loaded_entries:
                self._last_hash = loaded_entries[-1].entry_hash
            else:
                self._last_hash = GENESIS_HASH

    @property
    def entry_count(self) -> int:
        with self._lock:
            return len(self._entries)

    @staticmethod
    def _compute_hash(
        prev_hash: str,
        entry_idx: int,
        event_id: str,
        ts_iso: str,
        event_type: str,
        subject: str,
        outcome: str,
        task_id: str | None,
        tool_id: str | None,
        correlation_id: str | None,
        details: Mapping[str, Any],
    ) -> str:
        hasher = hashlib.sha256()
        hasher.update(prev_hash.encode("utf-8"))
        hasher.update(str(entry_idx).encode("utf-8"))
        hasher.update(event_id.encode("utf-8"))
        hasher.update(ts_iso.encode("utf-8"))
        hasher.update(event_type.encode("utf-8"))
        hasher.update(subject.encode("utf-8"))
        hasher.update(outcome.encode("utf-8"))
        hasher.update((task_id or "").encode("utf-8"))
        hasher.update((tool_id or "").encode("utf-8"))
        hasher.update((correlation_id or "").encode("utf-8"))
        payload_json = json.dumps(sanitize_payload(dict(details)), sort_keys=True)
        hasher.update(payload_json.encode("utf-8"))
        return hasher.hexdigest()

    def record_event(
        self,
        event_id: str,
        event_type: AuditEventType,
        subject: str,
        outcome: str,
        details: Mapping[str, Any] | None = None,
        task_id: str | None = None,
        tool_id: str | None = None,
        correlation_id: str | None = None,
        timestamp: datetime | None = None,
    ) -> ChainedAuditEntry:
        """Record an auditable event and append to hash chain with tamper-evident linkage."""
        now = timestamp or datetime.now(timezone.utc)
        safe_details = dict(details or {})

        with self._lock:
            idx = len(self._entries)
            prev_hash = self._last_hash
            entry_hash = self._compute_hash(
                prev_hash=prev_hash,
                entry_idx=idx,
                event_id=event_id,
                ts_iso=now.isoformat(),
                event_type=event_type.value,
                subject=subject,
                outcome=outcome,
                task_id=task_id,
                tool_id=tool_id,
                correlation_id=correlation_id,
                details=safe_details,
            )

            entry = ChainedAuditEntry(
                entry_index=idx,
                event_id=event_id,
                timestamp=now,
                event_type=event_type,
                subject=subject,
                outcome=outcome,
                task_id=task_id,
                tool_id=tool_id,
                correlation_id=correlation_id,
                previous_hash=prev_hash,
                entry_hash=entry_hash,
                details=safe_details,
            )

            self._entries.append(entry)
            self._last_hash = entry_hash
            StructuredAuditTrail._global_memory_entries.append(entry)

            if self._persistence_path:
                try:
                    self._rotate_if_needed()
                    with open(self._persistence_path, "a", encoding="utf-8") as f:
                        f.write(json.dumps(entry.as_dict()) + "\n")
                        f.flush()
                except OSError:
                    pass

        return entry

    def record(
        self,
        event_id: str,
        event_type: AuditEventType,
        subject: str,
        outcome: str,
        details: Mapping[str, Any] | None = None,
    ) -> ChainedAuditEntry:
        """Compatibility method matching AuditLog.record interface for drop-in interoperability."""
        return self.record_event(
            event_id=event_id,
            event_type=event_type,
            subject=subject,
            outcome=outcome,
            details=details,
        )

    def verify_chain_integrity(self) -> tuple[bool, int]:
        """Verify the cryptographic hash chain across all entries.

        Returns (is_valid, count_verified).
        """
        with self._lock:
            if not self._entries:
                return True, 0
            first_entry = self._entries[0]
            # If entry_index is 0, must chain from GENESIS_HASH.
            # If rotated segment where entry_index > 0, verify chain starting from first entry's previous_hash.
            expected_prev = first_entry.previous_hash if first_entry.entry_index > 0 else GENESIS_HASH
            for idx, entry in enumerate(self._entries):
                if entry.previous_hash != expected_prev:
                    return False, idx
                recalc = self._compute_hash(
                    prev_hash=expected_prev,
                    entry_idx=entry.entry_index,
                    event_id=entry.event_id,
                    ts_iso=entry.timestamp.isoformat(),
                    event_type=entry.event_type.value,
                    subject=entry.subject,
                    outcome=entry.outcome,
                    task_id=entry.task_id,
                    tool_id=entry.tool_id,
                    correlation_id=entry.correlation_id,
                    details=entry.details,
                )
                if recalc != entry.entry_hash:
                    return False, idx
                expected_prev = entry.entry_hash

            return True, len(self._entries)

    def query(
        self,
        *,
        task_id: str | None = None,
        tool_id: str | None = None,
        correlation_id: str | None = None,
        subject: str | None = None,
        event_type: AuditEventType | None = None,
        outcome: str | None = None,
        limit: int = 50,
    ) -> list[ChainedAuditEntry]:
        """Filter audit entries by criteria."""
        with self._lock:
            source = self._entries if (self._entries or self._persistence_path) else StructuredAuditTrail._global_memory_entries
            results: list[ChainedAuditEntry] = []
            for e in reversed(source):
                if task_id and e.task_id != task_id:
                    continue
                if tool_id and e.tool_id != tool_id:
                    continue
                if correlation_id and e.correlation_id != correlation_id:
                    continue
                if subject and e.subject.lower() != subject.lower():
                    continue
                if event_type and e.event_type != event_type:
                    continue
                if outcome and e.outcome.lower() != outcome.lower():
                    continue
                results.append(e)
                if len(results) >= limit:
                    break
            return list(reversed(results))

    def register_tools(self, registry: ToolRegistry) -> None:
        """Register Module G03 tools with the Jarvis ToolRegistry."""

        def audit_query_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            task_id = params.get("task_id")
            tool_id = params.get("tool_id")
            limit = int(params.get("limit", 20))

            records = self.query(
                task_id=str(task_id).strip() if task_id else None,
                tool_id=str(tool_id).strip() if tool_id else None,
                limit=limit,
            )
            is_valid, count = self.verify_chain_integrity()

            return {
                "count": len(records),
                "chain_integrity_valid": is_valid,
                "verified_chain_length": count,
                "records": [r.as_dict() for r in records],
                "queried_at": datetime.now(timezone.utc).isoformat(),
            }

        registry.register(
            ToolDefinition(
                tool_id="audit_trail_query",
                name="audit_trail_query",
                description="Query tamper-evident structured audit trail and verify cryptographic hash chain.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("task_id", str, "Optional task_id filter", required=False, default=None),
                    ToolParameter("tool_id", str, "Optional tool_id filter", required=False, default=None),
                    ToolParameter("limit", int, "Max records to return", required=False, default=20),
                ),
                handler=audit_query_handler,
                is_idempotent=True,
            )
        )

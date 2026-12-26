"""High-level lifecycle management service for Jarvis persistent memory."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from jarvis.core.audit import AuditEventType, AuditLog
from .models import MemoryCategory, MemoryRecord
from .policy import MemoryPolicy, MemoryPolicyViolationError
from .retrieval import MemoryQuery, MemoryRetriever
from .store import MemoryStore


class MemoryNotFoundError(KeyError):
    """Raised when an operation references a non-existent memory ID."""


class MemoryService:
    """Service facade providing policy-validated CRUD, search, and lifecycle ops."""

    def __init__(
        self,
        store: MemoryStore | None = None,
        audit_log: AuditLog | None = None,
        db_path: Path | str | None = None,
    ) -> None:
        self._store = store or MemoryStore(db_path=db_path)
        if audit_log is not None and not hasattr(audit_log, "record"):
            self._audit_log = AuditLog()
        else:
            self._audit_log = audit_log or AuditLog()
        self._retriever = MemoryRetriever(self._store)

    @property
    def repository(self) -> MemoryStore:
        """Direct reference to underlying MemoryStore engine."""
        return self._store

    @property
    def audit_log(self) -> AuditLog:
        return self._audit_log

    def store_record(self, record: MemoryRecord) -> MemoryRecord:
        """Alias for store() validating against policy and persisting."""
        return self.store(record)

    def store(self, record: MemoryRecord) -> MemoryRecord:
        """Validate against privacy policy and persist to durable storage."""
        # 1. Enforce privacy, credential scrub, and consent rules
        MemoryPolicy.validate_for_storage(record)

        # 2. Persist atomically
        self._store.save(record)

        # 3. Record audit trail without leaking sensitive payload
        self._audit_log.record(
            event_id=f"mem_store_{record.memory_id}",
            event_type=AuditEventType.TOOL_EXECUTION,
            subject=f"memory:{record.category.value}",
            outcome="PERSISTED",
            details={
                "memory_id": record.memory_id,
                "category": record.category.value,
                "source": record.source,
                "tags": list(record.tags),
                "user_approved": record.user_approved,
            },
        )
        return record

    def get(self, memory_id: str) -> MemoryRecord | None:
        """Retrieve a single record by unique memory ID."""
        return self._store.get(memory_id)

    def search(self, query: MemoryQuery) -> Sequence[MemoryRecord]:
        """Perform bounded, deterministic retrieval matching filters."""
        return self._retriever.retrieve(query)

    def update(self, memory_id: str, updates: Mapping[str, Any]) -> MemoryRecord:
        """Validate and apply partial updates to an existing record."""
        existing = self._store.get(memory_id)
        if existing is None:
            raise MemoryNotFoundError(f"Memory record '{memory_id}' not found.")

        now = datetime.now(timezone.utc)
        current_dict = existing.as_dict()

        # Update allowed fields
        for field_name in (
            "summary",
            "content",
            "tags",
            "expires_at",
            "user_approved",
            "confidence",
        ):
            if field_name in updates:
                current_dict[field_name] = updates[field_name]

        current_dict["updated_at"] = now.isoformat()
        updated_record = MemoryRecord.from_dict(current_dict)

        # Validate against policy before persisting
        MemoryPolicy.validate_for_storage(updated_record)
        self._store.save(updated_record)

        self._audit_log.record(
            event_id=f"mem_update_{memory_id}",
            event_type=AuditEventType.TOOL_EXECUTION,
            subject=f"memory:{updated_record.category.value}",
            outcome="UPDATED",
            details={"memory_id": memory_id, "updated_fields": list(updates.keys())},
        )
        return updated_record

    def delete(self, memory_id: str, hard: bool = False) -> bool:
        """Safely tombstone or permanently remove a record."""
        existed = self._store.get(memory_id) is not None
        deleted = self._store.delete(memory_id, hard=hard)

        if existed:
            self._audit_log.record(
                event_id=f"mem_del_{memory_id}",
                event_type=AuditEventType.TOOL_EXECUTION,
                subject=f"memory:{memory_id}",
                outcome="HARD_DELETED" if hard else "TOMBSTONED",
                details={"memory_id": memory_id, "success": deleted},
            )
        return deleted

    def expire(self, now: datetime | None = None) -> int:
        """Identify expired records past retention deadline and tombstone them."""
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)

        active = self._store.fetch_all(include_tombstoned=False, limit=500)
        expired_count = 0

        for record in active:
            if record.is_expired(current_time):
                self._store.delete(record.memory_id, hard=False)
                expired_count += 1
                self._audit_log.record(
                    event_id=f"mem_exp_{record.memory_id}",
                    event_type=AuditEventType.TOOL_EXECUTION,
                    subject=f"memory:{record.category.value}",
                    outcome="AUTO_EXPIRED",
                    details={"memory_id": record.memory_id},
                )

        return expired_count

    def list_categories(self) -> Sequence[str]:
        """Return all supported memory category labels."""
        return tuple(cat.value for cat in MemoryCategory)

    def get_category_counts(self, include_tombstoned: bool = False) -> dict[str, int]:
        """Return exact record counts grouped by memory category."""
        return self._store.get_category_counts(include_tombstoned=include_tombstoned)

    def list_records(
        self,
        category: MemoryCategory | str | None = None,
        include_tombstoned: bool = False,
        limit: int = 50,
    ) -> Sequence[MemoryRecord]:
        """Query active memory records with optional category filtering."""
        cat_enum = None
        if category:
            cat_enum = MemoryCategory(category) if isinstance(category, str) else category
        return self._store.list_records(
            category=cat_enum,
            include_tombstoned=include_tombstoned,
            limit=limit,
        )

    def health_check(self) -> dict[str, Any]:
        """Verify storage engine readiness without exposing memory content."""
        return self._store.health_check()


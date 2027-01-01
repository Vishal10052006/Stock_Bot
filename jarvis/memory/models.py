"""Immutable typed memory models and metadata specifications for Jarvis."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
from typing import Any, Mapping


class MemoryCategory(str, Enum):
    """Explicit functional categories for structured Jarvis memory."""

    USER_PREFERENCE = "USER_PREFERENCE"
    PROJECT_CONTEXT = "PROJECT_CONTEXT"
    TASK_HISTORY = "TASK_HISTORY"
    SESSION_CONTEXT = "SESSION_CONTEXT"
    KNOWLEDGE_REFERENCE = "KNOWLEDGE_REFERENCE"


@dataclass(frozen=True, slots=True)
class MemoryRecord:
    """Immutable persistent memory record with provenance and lifecycle tracking."""

    memory_id: str
    category: MemoryCategory
    summary: str
    content: Mapping[str, Any]
    created_at: datetime
    updated_at: datetime
    source: str
    provenance: Mapping[str, Any] = field(default_factory=dict)
    tags: tuple[str, ...] = ()
    expires_at: datetime | None = None
    user_approved: bool = False
    is_tombstoned: bool = False
    confidence: float = 1.0
    schema_version: str = "1.0"

    def __post_init__(self) -> None:
        if not self.memory_id.strip():
            raise ValueError("memory_id must not be empty")
        if not self.summary.strip():
            raise ValueError("summary must not be empty")
        if not self.source.strip():
            raise ValueError("source must not be empty")
        if self.created_at.tzinfo is None:
            raise ValueError("created_at must be timezone-aware (UTC)")
        if self.updated_at.tzinfo is None:
            raise ValueError("updated_at must be timezone-aware (UTC)")
        if self.expires_at is not None and self.expires_at.tzinfo is None:
            raise ValueError("expires_at must be timezone-aware (UTC)")
        if not (0.0 <= self.confidence <= 1.0):
            raise ValueError("confidence must be between 0.0 and 1.0")

    def is_expired(self, now: datetime | None = None) -> bool:
        """Check if memory has passed its expiration deadline."""
        if self.expires_at is None:
            return False
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)
        return current_time >= self.expires_at

    def as_dict(self) -> dict[str, Any]:
        """Serialize memory record to JSON-compatible dictionary."""
        return {
            "memory_id": self.memory_id,
            "category": self.category.value,
            "summary": self.summary,
            "content": dict(self.content),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "source": self.source,
            "provenance": dict(self.provenance),
            "tags": list(self.tags),
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "user_approved": self.user_approved,
            "is_tombstoned": self.is_tombstoned,
            "confidence": self.confidence,
            "schema_version": self.schema_version,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> MemoryRecord:
        """Construct MemoryRecord from serialized dictionary representation."""
        created_str = data["created_at"]
        updated_str = data["updated_at"]
        expires_str = data.get("expires_at")

        created_dt = datetime.fromisoformat(created_str)
        if created_dt.tzinfo is None:
            created_dt = created_dt.replace(tzinfo=timezone.utc)

        updated_dt = datetime.fromisoformat(updated_str)
        if updated_dt.tzinfo is None:
            updated_dt = updated_dt.replace(tzinfo=timezone.utc)

        expires_dt = None
        if expires_str:
            expires_dt = datetime.fromisoformat(expires_str)
            if expires_dt.tzinfo is None:
                expires_dt = expires_dt.replace(tzinfo=timezone.utc)

        return cls(
            memory_id=str(data["memory_id"]),
            category=MemoryCategory(data["category"]),
            summary=str(data["summary"]),
            content=dict(data.get("content", {})),
            created_at=created_dt,
            updated_at=updated_dt,
            source=str(data.get("source", "unknown")),
            provenance=dict(data.get("provenance", {})),
            tags=tuple(str(t) for t in data.get("tags", ())),
            expires_at=expires_dt,
            user_approved=bool(data.get("user_approved", False)),
            is_tombstoned=bool(data.get("is_tombstoned", False)),
            confidence=float(data.get("confidence", 1.0)),
            schema_version=str(data.get("schema_version", "1.0")),
        )


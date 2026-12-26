"""Deterministic, bounded retrieval engine for Jarvis persistent memory."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from typing import Sequence

from .models import MemoryCategory, MemoryRecord
from .store import MemoryStore


@dataclass(frozen=True, slots=True)
class MemoryQuery:
    """Bounded, filtered query specification for memory searches."""

    categories: tuple[MemoryCategory, ...] | None = None
    tags: tuple[str, ...] | None = None
    source: str | None = None
    keyword: str | None = None
    since: datetime | None = None
    until: datetime | None = None
    include_expired: bool = False
    include_tombstoned: bool = False
    limit: int = 50

    def __post_init__(self) -> None:
        if self.limit <= 0:
            raise ValueError("limit must be positive")
        if self.limit > 100:
            raise ValueError("limit cannot exceed 100 (bounded retrieval)")
        if self.since is not None and self.since.tzinfo is None:
            raise ValueError("since must be timezone-aware (UTC)")
        if self.until is not None and self.until.tzinfo is None:
            raise ValueError("until must be timezone-aware (UTC)")


class MemoryRetriever:
    """Executes filtered, bounded queries against the persistent MemoryStore."""

    def __init__(self, store: MemoryStore) -> None:
        self._store = store

    def retrieve(
        self,
        query: MemoryQuery,
        now: datetime | None = None,
    ) -> Sequence[MemoryRecord]:
        """Execute deterministic bounded retrieval enforcing expiration and tombstone exclusions."""
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)

        # 1. Fetch candidates from store
        candidates = self._store.fetch_all(
            category=query.categories[0] if (query.categories and len(query.categories) == 1) else None,
            include_tombstoned=query.include_tombstoned,
            limit=query.limit * 3,  # buffer for client-side filtering
        )

        matched: list[MemoryRecord] = []
        for record in candidates:
            # Exclude tombstoned unless explicitly requested
            if not query.include_tombstoned and record.is_tombstoned:
                continue

            # Exclude expired unless explicitly requested
            if not query.include_expired and record.is_expired(current_time):
                continue

            # Category filter
            if query.categories and record.category not in query.categories:
                continue

            # Source filter
            if query.source and record.source != query.source:
                continue

            # Time boundaries
            if query.since and record.updated_at < query.since:
                continue
            if query.until and record.updated_at > query.until:
                continue

            # Tag filter (record must contain all query tags)
            if query.tags and not all(t in record.tags for t in query.tags):
                continue

            # Keyword filter (case-insensitive substring in summary or JSON content)
            if query.keyword:
                kw = query.keyword.lower().strip()
                summary_match = kw in record.summary.lower()
                content_str = json.dumps(record.content).lower()
                content_match = kw in content_str
                if not (summary_match or content_match):
                    continue

            matched.append(record)
            if len(matched) >= query.limit:
                break

        # Deterministic sort: updated_at descending, then memory_id ascending
        return tuple(
            sorted(
                matched,
                key=lambda r: (r.updated_at, r.memory_id),
                reverse=True,
            )
        )


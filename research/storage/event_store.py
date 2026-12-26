"""Append-only persistent JSONL event storage with point-in-time querying.

Stores canonical ResearchEvent records with full provenance, attributes, and causality guarantees.
"""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Sequence

from research.contracts.models import EventType, ResearchEvent


def _require_aware(dt: datetime, name: str) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return dt.astimezone(timezone.utc)


class JsonlEventStore:
    """Persistent storage for ResearchEvents supporting point-in-time causal queries."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = Lock()
        self._cached_rows: tuple[ResearchEvent, ...] | None = None
        self._last_mtime: float = 0.0
        self._last_size: int = -1

    def append(self, event: ResearchEvent) -> None:
        self.append_batch((event,))

    def append_batch(self, events: Sequence[ResearchEvent]) -> int:
        """Atomically append a sequence of ResearchEvents."""
        if not events:
            return 0

        self.path.parent.mkdir(parents=True, exist_ok=True)
        lines = []
        for event in events:
            payload = asdict(event)
            payload["event_type"] = event.event_type.value
            payload["event_time"] = event.event_time.isoformat()
            payload["available_at"] = event.available_at.isoformat()
            # attributes is already a dict
            lines.append(json.dumps(payload, sort_keys=True) + "\n")

        with self._lock:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.writelines(lines)
            self._cached_rows = None

        return len(events)

    def append_unique_batch(self, events: Sequence[ResearchEvent]) -> int:
        """Append only events whose event_id is not already in the store."""
        if not events:
            return 0

        existing_ids = {e.event_id for e in self.read()}
        novel = [e for e in events if e.event_id not in existing_ids]
        return self.append_batch(novel)

    def read(self) -> tuple[ResearchEvent, ...]:
        """Read all events from disk, recovering gracefully from missing files."""
        if not self.path.exists():
            return ()

        try:
            stat = self.path.stat()
        except OSError:
            return ()

        with self._lock:
            if (
                self._cached_rows is not None
                and stat.st_mtime == self._last_mtime
                and stat.st_size == self._last_size
            ):
                return self._cached_rows

            rows: list[ResearchEvent] = []
            with self.path.open("r", encoding="utf-8") as handle:
                for line_number, line in enumerate(handle, start=1):
                    if not line.strip():
                        continue
                    try:
                        payload = json.loads(line)
                        payload["event_type"] = EventType(payload["event_type"])
                        payload["event_time"] = datetime.fromisoformat(payload["event_time"])
                        payload["available_at"] = datetime.fromisoformat(payload["available_at"])
                        rows.append(ResearchEvent(**payload))
                    except (TypeError, ValueError, KeyError, json.JSONDecodeError) as exc:
                        raise ValueError(f"invalid event JSONL at line {line_number}") from exc

            self._cached_rows = tuple(rows)
            self._last_mtime = stat.st_mtime
            self._last_size = stat.st_size
            return self._cached_rows

    def deduplicated(self) -> tuple[ResearchEvent, ...]:
        """Deduplicate records by event_id, retaining the latest record."""
        seen: dict[str, ResearchEvent] = {}
        for ev in self.read():
            seen[ev.event_id] = ev
        return tuple(seen.values())

    def query(
        self,
        *,
        symbol: str | None = None,
        as_of: datetime | None = None,
        category: str | None = None,
    ) -> tuple[ResearchEvent, ...]:
        """Point-in-time causal query.
        
        Strictly enforces that available_at <= as_of (if as_of is specified).
        Never returns events that were not yet available at the decision timestamp.
        """
        events = self.deduplicated()

        if as_of is not None:
            as_of_utc = _require_aware(as_of, "as_of")
            events = tuple(e for e in events if _require_aware(e.available_at, "available_at") <= as_of_utc)

        if symbol is not None:
            normalized_sym = symbol.strip().upper()
            events = tuple(e for e in events if e.symbol and e.symbol.strip().upper() == normalized_sym)

        if category is not None:
            cat_norm = category.strip().upper()
            events = tuple(
                e for e in events
                if str(e.attributes.get("category", e.event_type.value)).upper() == cat_norm
            )

        return tuple(sorted(events, key=lambda e: (e.available_at, e.event_id)))


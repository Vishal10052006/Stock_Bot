"""Persistent JSON Lines storage for DecisionEvidenceLineage records.

Supports append-only writes, idempotent deduplication by decision_id,
conflict detection, and point-in-time causal historical queries.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Mapping, Sequence
import pandas as pd

from research.lineage.contracts import (
    DecisionEvidenceLineage,
    LineageFingerprintMismatchError,
    _require_aware,
)


class LineageStore:
    """Thread-safe, append-only persistent storage for DecisionEvidenceLineage records."""

    _PATH_CACHE: dict[str, dict[str, Any]] = {}
    _GLOBAL_LOCK: RLock = RLock()

    def __init__(
        self,
        path: str | Path = ".stock_bot_runtime/lineage/decision_lineage.jsonl",
    ) -> None:
        self.path = Path(path).resolve()
        self._lock = RLock()

    def _get_cache(self) -> dict[str, Any]:
        key = str(self.path)
        with self._GLOBAL_LOCK:
            if key not in self._PATH_CACHE:
                self._PATH_CACHE[key] = {
                    "records": [],
                    "dedup_map": {},
                    "known_ids": set(),
                    "last_offset": 0,
                    "last_size": 0,
                    "last_mtime": 0.0,
                }
            return self._PATH_CACHE[key]

    def _sync_cache(self) -> None:
        cache = self._get_cache()
        if not self.path.exists():
            cache["records"] = []
            cache["dedup_map"] = {}
            cache["known_ids"] = set()
            cache["last_offset"] = 0
            cache["last_size"] = 0
            cache["last_mtime"] = 0.0
            return

        stat = self.path.stat()
        ino = getattr(stat, "st_ino", None)
        if (
            stat.st_size == cache["last_size"]
            and stat.st_mtime == cache["last_mtime"]
            and ino == cache.get("last_ino")
        ):
            return

        if stat.st_size < cache["last_size"] or (
            cache.get("last_ino") is not None and ino != cache.get("last_ino")
        ):
            cache["records"] = []
            cache["dedup_map"] = {}
            cache["known_ids"] = set()
            cache["last_offset"] = 0

        with self.path.open("r", encoding="utf-8") as handle:
            if cache["last_offset"] > 0:
                handle.seek(cache["last_offset"])
            for line in handle:
                line_str = line.strip()
                if not line_str:
                    continue
                try:
                    payload = json.loads(line_str)
                    record = DecisionEvidenceLineage.from_dict(payload)
                    cache["records"].append(record)
                    cache["dedup_map"][record.decision_id] = record
                    cache["known_ids"].add(record.decision_id)
                except Exception:
                    continue
            cache["last_offset"] = handle.tell()
        cache["last_size"] = stat.st_size
        cache["last_mtime"] = stat.st_mtime
        cache["last_ino"] = ino

    def append(self, lineage: DecisionEvidenceLineage) -> bool:
        """Append a lineage record, with strict idempotency and conflict checks.

        Returns True if a new record was written, False if already present (idempotent).
        Raises LineageFingerprintMismatchError if a record with the same decision_id exists
        with a different composite_lineage_hash.
        """
        if not isinstance(lineage, DecisionEvidenceLineage):
            raise TypeError("lineage must be a DecisionEvidenceLineage")

        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            existing = cache["dedup_map"].get(lineage.decision_id)
            if existing is not None:
                if existing.composite_lineage_hash == lineage.composite_lineage_hash:
                    return False  # Idempotent duplicate
                raise LineageFingerprintMismatchError(
                    f"Lineage conflict for decision_id '{lineage.decision_id}': "
                    f"existing hash '{existing.composite_lineage_hash}', "
                    f"novel hash '{lineage.composite_lineage_hash}'"
                )

            self.path.parent.mkdir(parents=True, exist_ok=True)
            line = json.dumps(lineage.to_dict(), sort_keys=True) + "\n"
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line)
            self._sync_cache()
            return True

    def get(self, decision_id: str) -> DecisionEvidenceLineage | None:
        """Retrieve lineage record by decision_id."""
        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            return cache["dedup_map"].get(decision_id)

    def query(
        self,
        *,
        symbol: str | None = None,
        as_of: datetime | pd.Timestamp | None = None,
        candidate_id: str | None = None,
        decision_id: str | None = None,
    ) -> tuple[DecisionEvidenceLineage, ...]:
        """Point-in-time causal query.

        Never returns lineage records whose decision_timestamp is after as_of.
        """
        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            records = list(cache["dedup_map"].values())

        if as_of is not None:
            as_of_utc = _require_aware(as_of, "as_of")
            records = [r for r in records if r.decision_timestamp <= as_of_utc]

        if symbol is not None:
            norm_sym = symbol.strip().upper()
            records = [r for r in records if r.symbol == norm_sym]

        if candidate_id is not None:
            norm_cid = candidate_id.strip()
            records = [r for r in records if r.candidate_id == norm_cid]

        if decision_id is not None:
            norm_did = decision_id.strip()
            records = [r for r in records if r.decision_id == norm_did]

        return tuple(sorted(records, key=lambda r: (r.decision_timestamp, r.decision_id)))

    def count(self) -> int:
        """Total number of unique lineage records."""
        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            return len(cache["dedup_map"])

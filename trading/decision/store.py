"""Persistent JSONL storage for CanonicalDecisionRecords in Module M4.

Supports append-only writes, idempotent deduplication by decision_id,
and point-in-time causal historical queries.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Sequence, Any
import pandas as pd

from trading.decision.contracts import CanonicalDecisionRecord


def _require_aware(dt: datetime | pd.Timestamp, name: str) -> datetime:
    if isinstance(dt, pd.Timestamp):
        if dt.tzinfo is None:
            raise ValueError(f"{name} must be timezone-aware")
        return dt.to_pydatetime().astimezone(timezone.utc)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return dt.astimezone(timezone.utc)


class JsonlDecisionStore:
    """Thread-safe, append-only persistent storage for CanonicalDecisionRecords."""

    _PATH_CACHE: dict[str, dict[str, Any]] = {}
    _GLOBAL_LOCK: Lock = Lock()

    def __init__(self, path: str | Path = ".stock_bot_runtime/decisions/canonical_decisions.jsonl") -> None:
        self.path = Path(path).resolve()
        self._lock = Lock()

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

        if stat.st_size < cache["last_size"] or (cache.get("last_ino") is not None and ino != cache.get("last_ino")):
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
                    record = CanonicalDecisionRecord.from_dict(payload)
                    cache["records"].append(record)
                    cache["dedup_map"][record.decision_id] = record
                    cache["known_ids"].add(record.decision_id)
                except Exception:
                    continue
            cache["last_offset"] = handle.tell()
        cache["last_size"] = stat.st_size
        cache["last_mtime"] = stat.st_mtime
        cache["last_ino"] = ino

    def append(self, record: CanonicalDecisionRecord) -> None:
        self.append_batch((record,))

    def append_unique(self, record: CanonicalDecisionRecord) -> bool:
        """Append record if novel, returning True if appended, False if duplicate."""
        return self.append_unique_batch((record,)) == 1

    def append_batch(self, records: Sequence[CanonicalDecisionRecord]) -> int:
        """Atomically append records to storage."""
        if not records:
            return 0

        self.path.parent.mkdir(parents=True, exist_ok=True)
        lines = []
        for r in records:
            payload = r.to_dict()
            lines.append(json.dumps(payload, sort_keys=True) + "\n")

        with self._lock:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.writelines(lines)
            self._sync_cache()

        return len(records)

    def append_unique_batch(self, records: Sequence[CanonicalDecisionRecord]) -> int:
        """Append only records whose decision_id is not already present."""
        if not records:
            return 0

        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            existing_ids = cache["known_ids"]
            novel = [r for r in records if r.decision_id not in existing_ids]
            if not novel:
                return 0

            self.path.parent.mkdir(parents=True, exist_ok=True)
            lines = []
            for r in novel:
                payload = r.to_dict()
                lines.append(json.dumps(payload, sort_keys=True) + "\n")

            with self.path.open("a", encoding="utf-8") as handle:
                handle.writelines(lines)
            self._sync_cache()
            return len(novel)

    def read(self) -> tuple[CanonicalDecisionRecord, ...]:
        """Read all decision records from disk, skipping malformed lines gracefully."""
        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            return tuple(cache["records"])

    def deduplicated(self) -> tuple[CanonicalDecisionRecord, ...]:
        """Deduplicate records by decision_id, retaining the latest record."""
        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            return tuple(cache["dedup_map"].values())

    def count(self) -> int:
        """Return total number of records currently written to store."""
        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            return len(cache["records"])

    def get(self, decision_id: str) -> CanonicalDecisionRecord | None:
        """Retrieve a specific decision record by its decision_id."""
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
    ) -> tuple[CanonicalDecisionRecord, ...]:
        """Point-in-time causal query.
        
        Guarantees that decision_available_at <= as_of (if as_of is specified).
        Never returns decisions that became available after the query cutoff.
        """
        records = self.deduplicated()

        if as_of is not None:
            as_of_utc = _require_aware(as_of, "as_of")
            records = tuple(
                r for r in records
                if _require_aware(r.decision_available_at, "decision_available_at") <= as_of_utc
            )

        if symbol is not None:
            norm_sym = symbol.strip().upper()
            records = tuple(r for r in records if r.symbol == norm_sym)

        if candidate_id is not None:
            norm_cid = candidate_id.strip()
            records = tuple(r for r in records if r.candidate_id == norm_cid)

        if decision_id is not None:
            norm_did = decision_id.strip()
            records = tuple(r for r in records if r.decision_id == norm_did)

        return tuple(sorted(records, key=lambda r: (r.decision_available_at, r.decision_id)))

    def get_latest(
        self,
        symbol: str,
        as_of: datetime | pd.Timestamp | None = None,
    ) -> CanonicalDecisionRecord | None:
        """Return latest causal decision record for symbol, or None if no match."""
        results = self.query(symbol=symbol, as_of=as_of)
        return results[-1] if results else None

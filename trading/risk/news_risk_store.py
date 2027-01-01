"""Persistent JSONL storage and causal querying for NewsRiskAssessments."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Sequence, Any

from trading.risk.news_risk_contracts import NewsRiskAssessment


def _require_aware(dt: datetime, name: str) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return dt.astimezone(timezone.utc)


class JsonlNewsRiskStore:
    """Persistent storage for NewsRiskAssessments supporting point-in-time causal queries."""

    _PATH_CACHE: dict[str, dict[str, Any]] = {}
    _GLOBAL_LOCK: Lock = Lock()

    def __init__(self, path: str | Path) -> None:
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
            line_number = len(cache["records"])
            for line in handle:
                line_number += 1
                line_str = line.strip()
                if not line_str:
                    continue
                try:
                    payload = json.loads(line_str)
                    record = NewsRiskAssessment.from_dict(payload)
                    cache["records"].append(record)
                    cache["dedup_map"][record.assessment_id] = record
                    cache["known_ids"].add(record.assessment_id)
                except (TypeError, ValueError, KeyError, json.JSONDecodeError) as exc:
                    raise ValueError(f"invalid news risk JSONL at line {line_number}") from exc
            cache["last_offset"] = handle.tell()
        cache["last_size"] = stat.st_size
        cache["last_mtime"] = stat.st_mtime
        cache["last_ino"] = ino

    def append(self, assessment: NewsRiskAssessment) -> None:
        self.append_batch((assessment,))

    def append_unique(self, assessment: NewsRiskAssessment) -> bool:
        """Append assessment if novel, returning True if added, False if duplicate."""
        return self.append_unique_batch((assessment,)) == 1

    def append_batch(self, assessments: Sequence[NewsRiskAssessment]) -> int:
        """Atomically append assessments to storage."""
        if not assessments:
            return 0

        self.path.parent.mkdir(parents=True, exist_ok=True)
        lines = []
        for a in assessments:
            payload = a.to_dict()
            lines.append(json.dumps(payload, sort_keys=True) + "\n")

        with self._lock:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.writelines(lines)
            self._sync_cache()

        return len(assessments)

    def append_unique_batch(self, assessments: Sequence[NewsRiskAssessment]) -> int:
        """Append only assessments whose assessment_id is not already present."""
        if not assessments:
            return 0

        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            existing_ids = cache["known_ids"]
            novel = [a for a in assessments if a.assessment_id not in existing_ids]
            if not novel:
                return 0

            self.path.parent.mkdir(parents=True, exist_ok=True)
            lines = []
            for a in novel:
                payload = a.to_dict()
                lines.append(json.dumps(payload, sort_keys=True) + "\n")

            with self.path.open("a", encoding="utf-8") as handle:
                handle.writelines(lines)
            self._sync_cache()
            return len(novel)

    def read(self) -> tuple[NewsRiskAssessment, ...]:
        """Read all assessments from disk, recovering gracefully if file does not exist."""
        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            return tuple(cache["records"])

    def deduplicated(self) -> tuple[NewsRiskAssessment, ...]:
        """Deduplicate records by assessment_id, retaining the latest record."""
        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            return tuple(cache["dedup_map"].values())

    def query(
        self,
        *,
        symbol: str | None = None,
        as_of: datetime | None = None,
    ) -> tuple[NewsRiskAssessment, ...]:
        """Point-in-time causal query.
        
        Guarantees that assessment_available_at <= as_of (if as_of is specified).
        Never returns assessments that became available after the decision cutoff.
        """
        assessments = self.deduplicated()

        if as_of is not None:
            as_of_utc = _require_aware(as_of, "as_of")
            assessments = tuple(
                a for a in assessments
                if _require_aware(a.assessment_available_at, "assessment_available_at") <= as_of_utc
            )

        if symbol is not None:
            norm_sym = symbol.strip().upper()
            assessments = tuple(a for a in assessments if a.symbol == norm_sym)

        return tuple(sorted(assessments, key=lambda a: (a.assessment_available_at, a.assessment_id)))

    def get_latest(
        self,
        symbol: str,
        as_of: datetime | None = None,
    ) -> NewsRiskAssessment | None:
        """Return latest causal assessment for symbol, or None if no record matches."""
        results = self.query(symbol=symbol, as_of=as_of)
        return results[-1] if results else None


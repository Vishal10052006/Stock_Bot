"""Persistent JSONL storage and causal querying for NewsRiskAssessments."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Sequence

from trading.risk.news_risk_contracts import NewsRiskAssessment


def _require_aware(dt: datetime, name: str) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return dt.astimezone(timezone.utc)


class JsonlNewsRiskStore:
    """Persistent storage for NewsRiskAssessments supporting point-in-time causal queries."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = Lock()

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

        return len(assessments)

    def append_unique_batch(self, assessments: Sequence[NewsRiskAssessment]) -> int:
        """Append only assessments whose assessment_id is not already present."""
        if not assessments:
            return 0

        existing_ids = {a.assessment_id for a in self.read()}
        novel = [a for a in assessments if a.assessment_id not in existing_ids]
        return self.append_batch(novel)

    def read(self) -> tuple[NewsRiskAssessment, ...]:
        """Read all assessments from disk, recovering gracefully if file does not exist."""
        if not self.path.exists():
            return ()

        rows: list[NewsRiskAssessment] = []
        with self._lock:
            with self.path.open("r", encoding="utf-8") as handle:
                for line_number, line in enumerate(handle, start=1):
                    if not line.strip():
                        continue
                    try:
                        payload = json.loads(line)
                        rows.append(NewsRiskAssessment.from_dict(payload))
                    except (TypeError, ValueError, KeyError, json.JSONDecodeError) as exc:
                        raise ValueError(f"invalid news risk JSONL at line {line_number}") from exc

        return tuple(rows)

    def deduplicated(self) -> tuple[NewsRiskAssessment, ...]:
        """Deduplicate records by assessment_id, retaining the latest record."""
        seen: dict[str, NewsRiskAssessment] = {}
        for a in self.read():
            seen[a.assessment_id] = a
        return tuple(seen.values())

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


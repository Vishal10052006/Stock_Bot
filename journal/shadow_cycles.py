"""Append-only shadow evidence journal for STOCK_BOT.

This module provides an immutable, append-only record of every evaluation cycle
conducted during live or shadow validation sessions. It maintains complete
operational auditability across the regular NSE trading day.

Safety Invariant:
Archival evidence health is kept separate from market-data freshness and
hard trading gates. Logging failures never authorize trading or bypass any gate.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import Enum
import json
import math
import os
from pathlib import Path
import threading
from typing import Any, Mapping
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

V1_CANONICAL_11_GATES = (
    "tradable",
    "data_fresh",
    "causal",
    "research_valid",
    "analysis_valid",
    "prediction_valid",
    "strategy_approved",
    "risk_approved",
    "portfolio_approved",
    "entry_sl_target_valid",
    "rr_valid",
)


class ShadowErrorClassification(str, Enum):
    """Categorization of cycle errors and operational phase markers."""

    POST_MARKET_INACTIVE = "POST_MARKET_INACTIVE"
    FEED_ERROR = "FEED_ERROR"
    EVIDENCE_WRITE_ERROR = "EVIDENCE_WRITE_ERROR"
    STRATEGY_WAIT = "STRATEGY_WAIT"
    DATA_STALE = "DATA_STALE"
    UNKNOWN_ERROR = "UNKNOWN_ERROR"


def _sanitize_for_json(value: Any) -> Any:
    """Recursively clean values to ensure valid, deterministic JSON."""
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        return {
            str(k): _sanitize_for_json(v)
            for k, v in sorted(value.items(), key=lambda x: str(x[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_sanitize_for_json(v) for v in value]
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return round(value, 6)
    if hasattr(value, "item"):
        return _sanitize_for_json(value.item())
    return str(value)


@dataclass(frozen=True)
class ShadowCycleRecord:
    """Immutable record of an individual shadow evaluation cycle."""

    record_type: str
    schema_version: str
    cycle_id: str
    cycle_index: int
    session_id: str
    timestamp_utc: str
    timestamp_ist: str
    session_classification: str
    market_status: str
    is_live_market: bool
    configured_cadence_seconds: float
    configured_universe: tuple[str, ...]
    universe_coverage: dict[str, Any]
    data_freshness: dict[str, Any]
    canonical_gates: dict[str, bool]
    final_signal: dict[str, Any]
    selected_candidate: str | None
    failure_reasons: tuple[str, ...]
    error_classification: str | None
    exception_info: str | None
    provenance: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return _sanitize_for_json(asdict(self))

    def to_json_line(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ShadowCycleRecord:
        if not isinstance(data, dict):
            raise TypeError("ShadowCycleRecord data must be a dict")
        if data.get("record_type") != "shadow_cycle":
            raise ValueError(f"invalid record_type: {data.get('record_type')!r}")

        return cls(
            record_type="shadow_cycle",
            schema_version=str(data.get("schema_version", "v1.0")),
            cycle_id=str(data["cycle_id"]),
            cycle_index=int(data["cycle_index"]),
            session_id=str(data["session_id"]),
            timestamp_utc=str(data["timestamp_utc"]),
            timestamp_ist=str(data["timestamp_ist"]),
            session_classification=str(data.get("session_classification", "UNKNOWN")),
            market_status=str(data.get("market_status", "UNKNOWN")),
            is_live_market=bool(data.get("is_live_market", False)),
            configured_cadence_seconds=float(data.get("configured_cadence_seconds", 5.0)),
            configured_universe=tuple(str(s) for s in data.get("configured_universe", ())),
            universe_coverage=dict(data.get("universe_coverage", {})),
            data_freshness=dict(data.get("data_freshness", {})),
            canonical_gates=dict(data.get("canonical_gates", {})),
            final_signal=dict(data.get("final_signal", {})),
            selected_candidate=data.get("selected_candidate"),
            failure_reasons=tuple(str(r) for r in data.get("failure_reasons", ())),
            error_classification=(
                str(data["error_classification"])
                if data.get("error_classification") is not None
                else None
            ),
            exception_info=(
                str(data["exception_info"])
                if data.get("exception_info") is not None
                else None
            ),
            provenance=dict(data.get("provenance", {})),
        )


class ShadowCycleStore:
    """Thread-safe append-only store for shadow evaluation cycles."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._append_lock = threading.RLock()
        self._seen_cycle_ids: set[str] = set()
        self._last_cycle_index: int = 0
        self._last_timestamp_utc: datetime | None = None
        self._initialized: bool = False

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        if not self.path.exists():
            self._initialized = True
            return

        with self.path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line_str = line.strip()
                if not line_str:
                    continue
                try:
                    data = json.loads(line_str)
                    if isinstance(data, dict):
                        cid = data.get("cycle_id")
                        if cid:
                            self._seen_cycle_ids.add(str(cid))
                        cidx = data.get("cycle_index")
                        if isinstance(cidx, int) and cidx > self._last_cycle_index:
                            self._last_cycle_index = cidx
                        ts = data.get("timestamp_utc")
                        if ts:
                            try:
                                dt = datetime.fromisoformat(str(ts))
                                self._last_timestamp_utc = dt
                            except Exception:
                                pass
                except Exception:
                    # Trailing or intermediate corrupted lines will be reported by read_records
                    pass
        self._initialized = True

    def get_next_cycle_index(self) -> int:
        with self._append_lock:
            self._ensure_initialized()
            return self._last_cycle_index + 1

    def append(self, record: ShadowCycleRecord) -> None:
        """Append a cycle record atomically.
        
        Enforces:
        - Duplicate cycle ID rejection.
        - Chronological monotonicity verification.
        - Atomic write and flush.
        """
        if not isinstance(record, ShadowCycleRecord):
            raise TypeError("record must be an instance of ShadowCycleRecord")

        with self._append_lock:
            self._ensure_initialized()

            if record.cycle_id in self._seen_cycle_ids:
                raise ValueError(f"duplicate cycle ID: {record.cycle_id}")

            try:
                record_dt = datetime.fromisoformat(record.timestamp_utc)
            except Exception as exc:
                raise ValueError(f"invalid timestamp_utc: {record.timestamp_utc}") from exc

            if self._last_timestamp_utc is not None:
                if record_dt < self._last_timestamp_utc:
                    raise ValueError(
                        f"chronological ordering violation: record timestamp {record.timestamp_utc} "
                        f"precedes previous cycle {self._last_timestamp_utc.isoformat()}"
                    )

            self.path.parent.mkdir(parents=True, exist_ok=True)
            line = record.to_json_line()

            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
                handle.flush()
                try:
                    os.fsync(handle.fileno())
                except (AttributeError, OSError):
                    pass

            self._seen_cycle_ids.add(record.cycle_id)
            self._last_cycle_index = record.cycle_index
            self._last_timestamp_utc = record_dt

    def read_records(self) -> tuple[list[ShadowCycleRecord], list[tuple[int, str, str]]]:
        """Read and parse all records from cycles.jsonl.
        
        Returns:
            (valid_records, malformed_lines)
            where malformed_lines is a list of (line_number, raw_line, error_description)
        """
        self._ensure_initialized()
        if not self.path.exists():
            return ([], [])

        valid_records: list[ShadowCycleRecord] = []
        malformed_lines: list[tuple[int, str, str]] = []

        with self.path.open("r", encoding="utf-8", errors="replace") as handle:
            for line_number, raw_line in enumerate(handle, start=1):
                clean_line = raw_line.strip()
                if not clean_line:
                    continue
                try:
                    data = json.loads(clean_line)
                    record = ShadowCycleRecord.from_dict(data)
                    valid_records.append(record)
                except Exception as exc:
                    malformed_lines.append((line_number, clean_line, str(exc)))

        return (valid_records, malformed_lines)


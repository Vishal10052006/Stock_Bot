"""Durable append-only JSONL journal and replay validator for STOCK_BOT V1.

Provides crash-safe, write-ahead persistence primitives for paper-trading sessions:
- Versioned JSONL event schema with monotonic sequence numbers.
- Strict payload validation for all paper lifecycle event types.
- Atomic append with threading.RLock, flush(), and os.fsync().
- Replay validation with fail-closed integrity checks and safe trailing-write repair.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
import os
from pathlib import Path
import threading
from typing import Any, Mapping, Sequence


CURRENT_SCHEMA_VERSION = 1


class JournalEventType(str, Enum):
    """Authoritative event vocabulary for paper trading journal."""

    SESSION_INIT = "SESSION_INIT"
    SETUP_ADMITTED = "SETUP_ADMITTED"
    SETUP_EXPIRED = "SETUP_EXPIRED"
    SETUP_INVALIDATED = "SETUP_INVALIDATED"
    POSITION_OPENED = "POSITION_OPENED"
    CANDLE_INGESTED = "CANDLE_INGESTED"
    CANDLE_EVALUATED = "CANDLE_EVALUATED"
    POSITION_CLOSED = "POSITION_CLOSED"
    SESSION_FINALIZE = "SESSION_FINALIZE"


class JournalError(Exception):
    """Base exception for journal errors."""


class CorruptJournalRecordError(JournalError):
    """Raised when a journal record is malformed, unparseable, or fails schema validation."""


class DuplicateEventIdError(JournalError):
    """Raised when an event ID is repeated in the journal."""


class NonMonotonicSequenceError(JournalError):
    """Raised when an event sequence number is out of order or contains gaps."""


class IncompatibleSessionError(JournalError):
    """Raised when a journal's session ID or schema version is incompatible."""


class JournalIOError(JournalError):
    """Raised when a journal file operation or fsync fails."""


def _is_finite_number(val: Any) -> bool:
    if isinstance(val, (int, float)):
        return math.isfinite(float(val))
    return False


def _parse_iso_timestamp(ts: Any, field_name: str) -> datetime:
    if isinstance(ts, datetime):
        dt = ts
    elif isinstance(ts, str):
        try:
            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except Exception as exc:
            raise CorruptJournalRecordError(
                f"Field '{field_name}' has invalid ISO-8601 timestamp string: {ts!r}"
            ) from exc
    else:
        raise CorruptJournalRecordError(
            f"Field '{field_name}' must be datetime or ISO string, got {type(ts).__name__}"
        )

    if dt.tzinfo is None:
        raise CorruptJournalRecordError(
            f"Field '{field_name}' must be timezone-aware datetime"
        )
    return dt.astimezone(timezone.utc)


REQUIRED_SESSION_CONFIG_KEYS: tuple[str, ...] = (
    "initial_equity",
    "fee_bps",
    "slippage_bps",
    "session_cutoff_time",
    "market_timezone",
)


def validate_event_payload(event_type: JournalEventType, payload: Mapping[str, Any]) -> dict[str, Any]:
    """Validate payload fields and types strictly per event type. Returns clean dictionary."""
    if not isinstance(payload, Mapping):
        raise CorruptJournalRecordError(f"Payload must be a mapping, got {type(payload).__name__}")

    data = dict(payload)

    if event_type is JournalEventType.SESSION_INIT:
        for f in REQUIRED_SESSION_CONFIG_KEYS:
            if f not in data:
                raise CorruptJournalRecordError(f"SESSION_INIT payload missing required field '{f}'")
        for num_f in ("initial_equity", "fee_bps", "slippage_bps"):
            if not _is_finite_number(data[num_f]):
                raise CorruptJournalRecordError(f"SESSION_INIT '{num_f}' must be a finite number")
        if data["initial_equity"] <= 0:
            raise CorruptJournalRecordError("initial_equity must be positive")
        if data["fee_bps"] < 0 or data["slippage_bps"] < 0:
            raise CorruptJournalRecordError("fees and slippage must be non-negative")
        if not str(data["session_cutoff_time"]).strip():
            raise CorruptJournalRecordError("session_cutoff_time must not be empty")
        if not str(data["market_timezone"]).strip():
            raise CorruptJournalRecordError("market_timezone must not be empty")

    elif event_type is JournalEventType.SETUP_ADMITTED:
        req = (
            "setup_id",
            "symbol",
            "direction",
            "entry_price",
            "stop_loss",
            "target",
            "risk_reward",
            "valid_until",
            "status",
        )
        for f in req:
            if f not in data:
                raise CorruptJournalRecordError(f"SETUP_ADMITTED payload missing required field '{f}'")
        if not str(data["setup_id"]).strip():
            raise CorruptJournalRecordError("setup_id must not be empty")
        if not str(data["symbol"]).strip():
            raise CorruptJournalRecordError("symbol must not be empty")
        dir_val = str(data["direction"]).strip().upper()
        if dir_val not in ("BUY", "SHORT", "SELL"):
            raise CorruptJournalRecordError(f"Invalid setup direction '{dir_val}'")
        for num_f in ("entry_price", "stop_loss", "target", "risk_reward"):
            if not _is_finite_number(data[num_f]) or data[num_f] <= 0:
                raise CorruptJournalRecordError(f"SETUP_ADMITTED '{num_f}' must be positive and finite")
        # Ensure valid_until timestamp parses
        vu_dt = _parse_iso_timestamp(data["valid_until"], "valid_until")
        data["valid_until"] = vu_dt.isoformat()
        if "snapshot_timestamp" in data and data["snapshot_timestamp"] is not None:
            st_dt = _parse_iso_timestamp(data["snapshot_timestamp"], "snapshot_timestamp")
            data["snapshot_timestamp"] = st_dt.isoformat()

    elif event_type is JournalEventType.SETUP_EXPIRED:
        for f in ("setup_id", "symbol", "reason"):
            if f not in data or not str(data[f]).strip():
                raise CorruptJournalRecordError(f"SETUP_EXPIRED payload missing required non-empty field '{f}'")
        if "expired_at" in data and data["expired_at"] is not None:
            exp_dt = _parse_iso_timestamp(data["expired_at"], "expired_at")
            data["expired_at"] = exp_dt.isoformat()

    elif event_type is JournalEventType.SETUP_INVALIDATED:
        for f in ("setup_id", "symbol", "reason"):
            if f not in data or not str(data[f]).strip():
                raise CorruptJournalRecordError(f"SETUP_INVALIDATED payload missing required non-empty field '{f}'")
        if "invalidated_at" in data and data["invalidated_at"] is not None:
            inv_dt = _parse_iso_timestamp(data["invalidated_at"], "invalidated_at")
            data["invalidated_at"] = inv_dt.isoformat()

    elif event_type is JournalEventType.POSITION_OPENED:
        req = (
            "trade_id",
            "setup_id",
            "symbol",
            "direction",
            "entry_time",
            "fill_price",
            "requested_price",
            "quantity",
            "stop_price",
            "target_price",
        )
        for f in req:
            if f not in data:
                raise CorruptJournalRecordError(f"POSITION_OPENED payload missing required field '{f}'")
        if not str(data["trade_id"]).strip():
            raise CorruptJournalRecordError("trade_id must not be empty")
        if not str(data["setup_id"]).strip():
            raise CorruptJournalRecordError("setup_id must not be empty")
        if not str(data["symbol"]).strip():
            raise CorruptJournalRecordError("symbol must not be empty")
        dir_val = str(data["direction"]).strip().upper()
        if dir_val not in ("BUY", "SHORT", "SELL", "LONG"):
            raise CorruptJournalRecordError(f"Invalid position direction '{dir_val}'")
        for num_f in ("fill_price", "requested_price", "quantity", "stop_price", "target_price"):
            if not _is_finite_number(data[num_f]) or data[num_f] <= 0:
                raise CorruptJournalRecordError(f"POSITION_OPENED '{num_f}' must be positive and finite")
        for cost_f in ("entry_fees", "entry_slippage_cost"):
            if cost_f in data and (not _is_finite_number(data[cost_f]) or data[cost_f] < 0):
                raise CorruptJournalRecordError(f"POSITION_OPENED '{cost_f}' must be non-negative and finite")
        et_dt = _parse_iso_timestamp(data["entry_time"], "entry_time")
        data["entry_time"] = et_dt.isoformat()

    elif event_type is JournalEventType.CANDLE_INGESTED:
        req = ("symbol", "timestamp", "open", "high", "low", "close", "volume")
        for f in req:
            if f not in data:
                raise CorruptJournalRecordError(f"CANDLE_INGESTED payload missing required field '{f}'")
        if not str(data["symbol"]).strip():
            raise CorruptJournalRecordError("symbol must not be empty")
        ts_dt = _parse_iso_timestamp(data["timestamp"], "timestamp")
        data["timestamp"] = ts_dt.isoformat()
        for p in ("open", "high", "low", "close"):
            if not _is_finite_number(data[p]) or data[p] <= 0:
                raise CorruptJournalRecordError(f"CANDLE_INGESTED '{p}' price must be positive and finite")
        if not _is_finite_number(data["volume"]) or data["volume"] < 0:
            raise CorruptJournalRecordError("CANDLE_INGESTED volume must be non-negative and finite")
        if "is_bootstrap" in data and not isinstance(data["is_bootstrap"], bool):
            raise CorruptJournalRecordError("CANDLE_INGESTED 'is_bootstrap' must be boolean")
        o, h, l, c = float(data["open"]), float(data["high"]), float(data["low"]), float(data["close"])
        if h < max(o, c) or l > min(o, c) or h < l:
            raise CorruptJournalRecordError(
                f"CANDLE_INGESTED invalid OHLC geometry: O={o}, H={h}, L={l}, C={c}"
            )

    elif event_type is JournalEventType.CANDLE_EVALUATED:
        req = ("symbol", "candle_timestamp")
        for f in req:
            if f not in data:
                raise CorruptJournalRecordError(f"CANDLE_EVALUATED payload missing required field '{f}'")
        if not str(data["symbol"]).strip():
            raise CorruptJournalRecordError("symbol must not be empty")
        ts_dt = _parse_iso_timestamp(data["candle_timestamp"], "candle_timestamp")
        data["candle_timestamp"] = ts_dt.isoformat()
        if "setups_evaluated" in data and (
            not isinstance(data["setups_evaluated"], int) or data["setups_evaluated"] < 0
        ):
            raise CorruptJournalRecordError("setups_evaluated must be a non-negative integer")

    elif event_type is JournalEventType.POSITION_CLOSED:
        req = (
            "trade_id",
            "symbol",
            "direction",
            "entry_time",
            "exit_time",
            "entry_price",
            "exit_price",
            "quantity",
            "gross_pnl",
            "fees",
            "slippage_cost",
            "net_pnl",
            "holding_minutes",
            "exit_reason",
        )
        for f in req:
            if f not in data:
                raise CorruptJournalRecordError(f"POSITION_CLOSED payload missing required field '{f}'")
        if not str(data["trade_id"]).strip():
            raise CorruptJournalRecordError("trade_id must not be empty")
        if not str(data["symbol"]).strip():
            raise CorruptJournalRecordError("symbol must not be empty")
        dir_val = str(data["direction"]).strip().upper()
        if dir_val not in ("BUY", "SHORT", "SELL", "LONG"):
            raise CorruptJournalRecordError(f"Invalid position direction '{dir_val}'")
        for num_f in ("entry_price", "exit_price", "quantity", "holding_minutes"):
            if not _is_finite_number(data[num_f]) or data[num_f] <= 0:
                raise CorruptJournalRecordError(f"POSITION_CLOSED '{num_f}' must be positive and finite")
        for pnl_f in ("gross_pnl", "net_pnl"):
            if not _is_finite_number(data[pnl_f]):
                raise CorruptJournalRecordError(f"POSITION_CLOSED '{pnl_f}' must be finite")
        for cost_f in ("fees", "slippage_cost"):
            if not _is_finite_number(data[cost_f]) or data[cost_f] < 0:
                raise CorruptJournalRecordError(f"POSITION_CLOSED '{cost_f}' must be non-negative and finite")
        if "mae" in data and not _is_finite_number(data["mae"]):
            raise CorruptJournalRecordError("POSITION_CLOSED 'mae' must be finite")
        if "mfe" in data and not _is_finite_number(data["mfe"]):
            raise CorruptJournalRecordError("POSITION_CLOSED 'mfe' must be finite")
        if not str(data["exit_reason"]).strip():
            raise CorruptJournalRecordError("exit_reason must not be empty")
        et_dt = _parse_iso_timestamp(data["entry_time"], "entry_time")
        xt_dt = _parse_iso_timestamp(data["exit_time"], "exit_time")
        data["entry_time"] = et_dt.isoformat()
        data["exit_time"] = xt_dt.isoformat()

    elif event_type is JournalEventType.SESSION_FINALIZE:
        req = ("final_equity", "realized_pnl", "unrealized_pnl", "gross_exposure", "open_positions", "completed_trades")
        for f in req:
            if f not in data:
                raise CorruptJournalRecordError(f"SESSION_FINALIZE payload missing required field '{f}'")
        for num_f in ("final_equity", "realized_pnl", "unrealized_pnl"):
            if not _is_finite_number(data[num_f]):
                raise CorruptJournalRecordError(f"SESSION_FINALIZE '{num_f}' must be finite")
        for cnt_f in ("gross_exposure", "open_positions", "completed_trades"):
            if not _is_finite_number(data[cnt_f]) or data[cnt_f] < 0:
                raise CorruptJournalRecordError(f"SESSION_FINALIZE '{cnt_f}' must be non-negative and finite")
        if "finalized_at" in data and data["finalized_at"] is not None:
            fin_dt = _parse_iso_timestamp(data["finalized_at"], "finalized_at")
            data["finalized_at"] = fin_dt.isoformat()

    return data


@dataclass(frozen=True, slots=True)
class JournalEvent:
    """Immutable, validated paper journal record."""

    schema_version: int
    session_id: str
    seq: int
    event_id: str
    event_type: JournalEventType
    timestamp: datetime
    payload: dict[str, Any]

    def __post_init__(self) -> None:
        if self.schema_version != CURRENT_SCHEMA_VERSION:
            raise CorruptJournalRecordError(
                f"Unsupported schema version {self.schema_version}; expected {CURRENT_SCHEMA_VERSION}"
            )
        if not self.session_id.strip():
            raise CorruptJournalRecordError("session_id must not be empty")
        if self.seq <= 0:
            raise NonMonotonicSequenceError(f"Sequence number must be positive integer, got {self.seq}")
        if not self.event_id.strip():
            raise CorruptJournalRecordError("event_id must not be empty")
        if not isinstance(self.event_type, JournalEventType):
            raise CorruptJournalRecordError(f"Invalid event_type: {self.event_type}")
        if self.timestamp.tzinfo is None:
            raise CorruptJournalRecordError("event timestamp must be timezone-aware")

    def as_dict(self) -> dict[str, Any]:
        """Convert event to canonical JSON-serializable dictionary."""
        return {
            "schema_version": self.schema_version,
            "session_id": self.session_id,
            "seq": self.seq,
            "event_id": self.event_id,
            "event_type": self.event_type.value,
            "timestamp": self.timestamp.astimezone(timezone.utc).isoformat(),
            "payload": dict(self.payload),
        }

    def to_json_line(self) -> str:
        """Deterministic single-line JSON string without trailing newline."""
        return json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":"))


class PaperJournalWriter:
    """Thread-safe, append-only journal writer enforcing atomic flush & fsync."""

    def __init__(
        self,
        path: str | Path,
        *,
        session_id: str,
        auto_create_parent: bool = True,
    ) -> None:
        self.path = Path(path).resolve()
        self.session_id = session_id.strip()
        if not self.session_id:
            raise ValueError("session_id must not be empty")

        self._lock = threading.RLock()
        self._last_seq = 0
        self._last_timestamp: datetime | None = None
        self._seen_event_ids: set[str] = set()
        self._is_finalized = False
        self._is_poisoned = False

        if auto_create_parent:
            self.path.parent.mkdir(parents=True, exist_ok=True)

        # If file exists, scan to establish last_seq and seen_event_ids
        if self.path.exists() and self.path.stat().st_size > 0:
            events = PaperJournalReader.read_events(self.path, expected_session_id=self.session_id)
            if events:
                self._last_seq = events[-1].seq
                self._last_timestamp = events[-1].timestamp
                self._seen_event_ids = {e.event_id for e in events}
                if any(e.event_type is JournalEventType.SESSION_FINALIZE for e in events):
                    self._is_finalized = True

    @property
    def last_seq(self) -> int:
        with self._lock:
            return self._last_seq

    @property
    def is_finalized(self) -> bool:
        with self._lock:
            return self._is_finalized

    @property
    def is_poisoned(self) -> bool:
        with self._lock:
            return self._is_poisoned

    def append(
        self,
        event_type: JournalEventType | str,
        payload: Mapping[str, Any],
        *,
        timestamp: datetime | None = None,
        event_id: str | None = None,
    ) -> JournalEvent:
        """Atomically append an event with flush() and os.fsync().

        Durability guarantee: Disk write and fsync succeed BEFORE memory sequence advances.
        """
        with self._lock:
            if self._is_poisoned:
                raise JournalIOError(
                    f"Session '{self.session_id}' writer is in a poisoned state following prior I/O failure; cannot append new events"
                )
            if self._is_finalized:
                raise IncompatibleSessionError(
                    f"Session '{self.session_id}' is finalized; no further operational events may be appended"
                )

        try:
            resolved_type = JournalEventType(event_type)
        except ValueError as exc:
            raise CorruptJournalRecordError(f"Invalid event_type: {event_type}") from exc

        clean_payload = validate_event_payload(resolved_type, payload)

        ts = timestamp or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            raise CorruptJournalRecordError("timestamp must be timezone-aware")
        utc_ts = ts.astimezone(timezone.utc)

        with self._lock:
            if self._is_poisoned:
                raise JournalIOError(
                    f"Session '{self.session_id}' writer is in a poisoned state following prior I/O failure; cannot append new events"
                )
            if self._is_finalized:
                raise IncompatibleSessionError(
                    f"Session '{self.session_id}' is finalized; no further operational events may be appended"
                )

            if self._last_timestamp is not None and utc_ts < self._last_timestamp:
                utc_ts = self._last_timestamp

            next_seq = self._last_seq + 1

            if event_id is None:
                # Deterministic event_id derivation
                raw_token = f"{self.session_id}:{next_seq}:{resolved_type.value}:{utc_ts.isoformat()}"
                digest = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()[:10].upper()
                resolved_id = f"EVT-{self.session_id}-{next_seq:06d}-{digest}"
            else:
                resolved_id = str(event_id).strip()
                if not resolved_id:
                    raise CorruptJournalRecordError("Explicit event_id must not be empty")

            if resolved_id in self._seen_event_ids:
                raise DuplicateEventIdError(
                    f"Duplicate event_id '{resolved_id}' for session '{self.session_id}'"
                )

            event = JournalEvent(
                schema_version=CURRENT_SCHEMA_VERSION,
                session_id=self.session_id,
                seq=next_seq,
                event_id=resolved_id,
                event_type=resolved_type,
                timestamp=utc_ts,
                payload=clean_payload,
            )

            serialized_line = event.to_json_line() + "\n"

            try:
                with open(self.path, "a", encoding="utf-8") as handle:
                    handle.write(serialized_line)
                    handle.flush()
                    os.fsync(handle.fileno())
            except Exception as exc:
                self._is_poisoned = True
                raise JournalIOError(
                    f"Failed to append and fsync event seq={next_seq} to {self.path}: {exc}"
                ) from exc

            # Memory update happens only after successful disk sync
            self._last_seq = next_seq
            self._last_timestamp = utc_ts
            self._seen_event_ids.add(resolved_id)
            if resolved_type is JournalEventType.SESSION_FINALIZE:
                self._is_finalized = True
            return event


class PaperJournalReader:
    """Deterministic replay validator for paper-trading journal files."""

    @classmethod
    def read_events(
        cls,
        path: str | Path,
        *,
        expected_session_id: str | None = None,
        repair_trailing_incomplete: bool = False,
    ) -> tuple[JournalEvent, ...]:
        """Read and strictly validate all journal records.

        Guarantees:
        - Fails closed on any corruption in the middle of the file.
        - Verifies monotonic sequence numbers without gaps.
        - Rejects duplicate event IDs.
        - Validates event payload schemas.
        - Trailing incomplete line repair: Truncates incomplete trailing writes only if
          repair_trailing_incomplete is True and the corruption is strictly an incomplete EOF write.
        """
        journal_path = Path(path).resolve()
        if not journal_path.exists():
            return ()

        with open(journal_path, "rb") as handle:
            raw_bytes = handle.read()

        if not raw_bytes:
            return ()

        # Check for trailing incomplete write
        has_trailing_newline = raw_bytes.endswith(b"\n")
        raw_lines = raw_bytes.splitlines(keepends=True)
        if not raw_lines:
            return ()

        total_lines = len(raw_lines)
        events: list[JournalEvent] = []
        seen_event_ids: set[str] = set()
        expected_seq = 1
        is_finalized = False

        for idx, line_bytes in enumerate(raw_lines, start=1):
            is_final_line = idx == total_lines
            line_str = line_bytes.decode("utf-8", errors="replace")

            if not line_str.strip():
                # Blank lines inside JSONL are corrupt
                if is_final_line:
                    continue
                raise CorruptJournalRecordError(
                    f"Blank line encountered at line {idx} in {journal_path}"
                )

            is_incomplete_trailing = is_final_line and not has_trailing_newline

            try:
                data = json.loads(line_str)
            except json.JSONDecodeError as exc:
                if is_final_line and (is_incomplete_trailing or repair_trailing_incomplete):
                    if repair_trailing_incomplete:
                        # Safely repair by truncating back to the end of line (idx - 1)
                        trunc_len = sum(len(raw_lines[i]) for i in range(idx - 1))
                        with open(journal_path, "r+b") as repair_handle:
                            repair_handle.truncate(trunc_len)
                            repair_handle.flush()
                            os.fsync(repair_handle.fileno())
                        break
                    raise CorruptJournalRecordError(
                        f"Incomplete trailing record at EOF (line {idx}) in {journal_path}"
                    ) from exc

                # Corruption in middle of file fails closed
                raise CorruptJournalRecordError(
                    f"Corrupt JSON record at line {idx} in {journal_path}: {exc}"
                ) from exc

            # Record is valid JSON. Validate schema fields
            if not isinstance(data, dict):
                raise CorruptJournalRecordError(
                    f"Record at line {idx} is not a JSON object in {journal_path}"
                )

            for req in ("schema_version", "session_id", "seq", "event_id", "event_type", "timestamp", "payload"):
                if req not in data:
                    raise CorruptJournalRecordError(
                        f"Record at line {idx} missing required header field '{req}'"
                    )

            schema_ver = data["schema_version"]
            if schema_ver != CURRENT_SCHEMA_VERSION:
                raise IncompatibleSessionError(
                    f"Incompatible schema version {schema_ver} at line {idx}; expected {CURRENT_SCHEMA_VERSION}"
                )

            session_id = str(data["session_id"]).strip()
            if not session_id:
                raise CorruptJournalRecordError(f"Empty session_id at line {idx}")

            if expected_session_id is not None and session_id != expected_session_id:
                raise IncompatibleSessionError(
                    f"Mismatched session_id '{session_id}' at line {idx}; expected '{expected_session_id}'"
                )

            seq = data["seq"]
            if not isinstance(seq, int) or seq != expected_seq:
                raise NonMonotonicSequenceError(
                    f"Non-monotonic sequence at line {idx}: got seq={seq}, expected seq={expected_seq}"
                )

            event_id = str(data["event_id"]).strip()
            if not event_id:
                raise CorruptJournalRecordError(f"Empty event_id at line {idx}")

            if event_id in seen_event_ids:
                raise DuplicateEventIdError(
                    f"Duplicate event_id '{event_id}' encountered at line {idx}"
                )

            try:
                ev_type = JournalEventType(data["event_type"])
            except ValueError as exc:
                raise CorruptJournalRecordError(
                    f"Unknown event_type '{data['event_type']}' at line {idx}"
                ) from exc

            # Enforce SESSION_FINALIZE as terminal
            if is_finalized:
                raise IncompatibleSessionError(
                    f"Encountered event '{ev_type.value}' at line {idx} after SESSION_FINALIZE; SESSION_FINALIZE must be terminal"
                )
            if ev_type is JournalEventType.SESSION_FINALIZE:
                is_finalized = True

            # First event must be SESSION_INIT
            if seq == 1 and ev_type is not JournalEventType.SESSION_INIT:
                raise IncompatibleSessionError(
                    f"First journal event (seq=1) must be SESSION_INIT, got {ev_type.value}"
                )

            ts = _parse_iso_timestamp(data["timestamp"], "timestamp")
            clean_payload = validate_event_payload(ev_type, data["payload"])

            event = JournalEvent(
                schema_version=schema_ver,
                session_id=session_id,
                seq=seq,
                event_id=event_id,
                event_type=ev_type,
                timestamp=ts,
                payload=clean_payload,
            )

            events.append(event)
            seen_event_ids.add(event_id)
            expected_seq += 1

        return tuple(events)


__all__ = [
    "CURRENT_SCHEMA_VERSION",
    "CorruptJournalRecordError",
    "DuplicateEventIdError",
    "IncompatibleSessionError",
    "JournalError",
    "JournalEvent",
    "JournalEventType",
    "JournalIOError",
    "NonMonotonicSequenceError",
    "PaperJournalReader",
    "PaperJournalWriter",
    "REQUIRED_SESSION_CONFIG_KEYS",
    "validate_event_payload",
]

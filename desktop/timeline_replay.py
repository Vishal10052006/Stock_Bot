"""Historical Session Replay & Decision Timeline Hydration engine for Module A01/E01/Phase 05.

Provides:
- HistoricalTimelineReader: High-performance, incremental, bounded streaming reader for
  historical session cycle journals (cycles.jsonl) and manual review journals (manual_review_journal.jsonl).
- SessionReplayController: State machine for deterministic bar-by-bar and event-by-event
  historical session scrubbing without invoking broker actions or mutating production state.

Safety Invariants:
- OBSERVATION_ONLY authority across all endpoints and states.
- Replay state has live_mutation=False strictly enforced.
- Zero live broker order execution authority.
- Bounded memory footprint with stat-based cache invalidation and incremental file append tracking.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading
from typing import Any, Mapping, Sequence

from .read_models import DecisionTimelineEvent, DecisionTimelineState, ReplayState

DEFAULT_SESSIONS_DIR = Path(".stock_bot_runtime/sessions")
DEFAULT_SESSION_ID = "LOCAL-REVIEW"


@dataclass
class _SessionCacheEntry:
    """Internal cache entry tracking file offset and parsed timeline events."""

    cycles_path: Path | None
    cycles_mtime_ns: int = 0
    cycles_file_size: int = 0
    cycles_byte_offset: int = 0
    journal_path: Path | None = None
    journal_mtime_ns: int = 0
    journal_file_size: int = 0
    journal_byte_offset: int = 0
    orders_path: Path | None = None
    orders_mtime_ns: int = 0
    orders_file_size: int = 0
    events: list[DecisionTimelineEvent] = field(default_factory=list)
    seen_event_ids: set[str] = field(default_factory=set)
    malformed_count: int = 0
    total_lines_read: int = 0


class HistoricalTimelineReader:
    """Thread-safe, incremental reader for historical cycle and review decision streams."""

    def __init__(
        self,
        sessions_dir: Path | str | None = None,
        default_session_id: str = DEFAULT_SESSION_ID,
        max_cached_events_per_session: int = 5000,
    ) -> None:
        self._sessions_dir = Path(sessions_dir) if sessions_dir is not None else DEFAULT_SESSIONS_DIR
        self._default_session_id = default_session_id
        self._max_cached_events = max(100, max_cached_events_per_session)
        self._lock = threading.RLock()
        self._cache: dict[str, _SessionCacheEntry] = {}

    @property
    def sessions_dir(self) -> Path:
        return self._sessions_dir

    @property
    def default_session_id(self) -> str:
        return self._default_session_id

    def list_available_sessions(self) -> list[dict[str, Any]]:
        """Discover available historical session directories containing replayable logs."""
        with self._lock:
            if not self._sessions_dir.exists():
                return []

            sessions: list[dict[str, Any]] = []
            try:
                for entry in sorted(self._sessions_dir.iterdir()):
                    if not entry.is_dir():
                        continue
                    cycles_file = entry / "cycles.jsonl"
                    journal_file = entry / "manual_review_journal.jsonl"
                    if not journal_file.is_file():
                        journal_file = entry / "manual_review.jsonl"
                    orders_file = entry / "orders.json"
                    if not orders_file.is_file():
                        orders_file = entry / "orders.jsonl"

                    has_cycles = cycles_file.is_file()
                    has_journal = journal_file.is_file()
                    has_orders = orders_file.is_file()

                    if has_cycles or has_journal or has_orders:
                        cycles_size = cycles_file.stat().st_size if has_cycles else 0
                        journal_size = journal_file.stat().st_size if has_journal else 0
                        orders_size = orders_file.stat().st_size if has_orders else 0
                        mtime = max(
                            cycles_file.stat().st_mtime if has_cycles else 0,
                            journal_file.stat().st_mtime if has_journal else 0,
                            orders_file.stat().st_mtime if has_orders else 0,
                        )
                        sessions.append({
                            "session_id": entry.name,
                            "has_cycles": has_cycles,
                            "has_reviews": has_journal,
                            "has_orders": has_orders,
                            "cycles_size_bytes": cycles_size,
                            "reviews_size_bytes": journal_size,
                            "orders_size_bytes": orders_size,
                            "last_modified": datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat() if mtime else None,
                        })
            except OSError:
                return []

            return sessions

    def resolve_session_cycles_path(self, session_id: str | None = None) -> Path:
        sid = session_id or self._default_session_id
        return self._sessions_dir / sid / "cycles.jsonl"

    def resolve_session_journal_path(self, session_id: str | None = None) -> Path:
        sid = session_id or self._default_session_id
        primary = self._sessions_dir / sid / "manual_review_journal.jsonl"
        if primary.is_file():
            return primary
        fallback = self._sessions_dir / sid / "manual_review.jsonl"
        if fallback.is_file():
            return fallback
        return primary

    def resolve_session_orders_path(self, session_id: str | None = None) -> Path:
        sid = session_id or self._default_session_id
        primary = self._sessions_dir / sid / "orders.json"
        if primary.is_file():
            return primary
        fallback = self._sessions_dir / sid / "orders.jsonl"
        if fallback.is_file():
            return fallback
        return primary

    def get_session_summary(self, session_id: str | None = None) -> dict[str, Any]:
        """Return authoritative aggregated summary metrics for a session."""
        sid = session_id or self._default_session_id
        with self._lock:
            all_events, meta = self.load_session_events(sid)
            if not all_events:
                return {
                    "session_id": sid,
                    "total_events": 0,
                    "symbols": [],
                    "event_types": [],
                    "sources": [],
                    "first_timestamp": None,
                    "last_timestamp": None,
                    "status": "EMPTY",
                }

            symbols = sorted({e.symbol for e in all_events if e.symbol})
            event_types = sorted({e.event_type for e in all_events if e.event_type})
            sources = sorted({e.source for e in all_events if e.source})

            return {
                "session_id": sid,
                "total_events": len(all_events),
                "symbols": symbols,
                "event_types": event_types,
                "sources": sources,
                "first_timestamp": all_events[0].timestamp,
                "last_timestamp": all_events[-1].timestamp,
                "status": "READY",
            }

    def get_events(
        self,
        session_id: str | None = None,
        offset: int = 0,
        limit: int = 100,
        symbol: str | None = None,
        event_type: str | None = None,
        source: str | None = None,
        severity: str | None = None,
        from_time: str | None = None,
        to_time: str | None = None,
        query: str | None = None,
        order: str = "asc",
    ) -> tuple[tuple[DecisionTimelineEvent, ...], int, str]:
        """Retrieve paginated timeline events matching optional filters.

        Returns:
            (events_slice, total_matching_count, status)
        """
        sid = session_id or self._default_session_id
        with self._lock:
            all_events, _ = self.load_session_events(sid)
            if not all_events:
                return (), 0, "EMPTY"

            filtered = list(all_events)
            if symbol and symbol.strip().upper() != "ALL":
                sym_upper = symbol.strip().upper()
                filtered = [e for e in filtered if e.symbol and e.symbol.upper() == sym_upper]
            if event_type and event_type.strip().upper() != "ALL":
                et_upper = event_type.strip().upper()
                filtered = [e for e in filtered if e.event_type.upper() == et_upper]
            if source and source.strip().upper() != "ALL":
                src_clean = source.strip().lower()
                filtered = [e for e in filtered if e.source and e.source.lower() == src_clean]
            if severity and severity.strip().upper() != "ALL":
                sev_upper = severity.strip().upper()
                if sev_upper in ("REJECTED", "ERROR", "BAD"):
                    filtered = [e for e in filtered if e.event_type == "GATE_REJECTION" or "REJECT" in (e.state or "").upper()]
                elif sev_upper in ("CONFIRMED", "SUCCESS", "OK"):
                    filtered = [e for e in filtered if e.event_type in ("SIGNAL_CONFIRMED", "MANUAL_REVIEW") or (e.state or "").upper() == "CONFIRMED"]
                elif sev_upper in ("CANDIDATE", "WARN", "WARNING"):
                    filtered = [e for e in filtered if e.event_type == "SIGNAL_CANDIDATE" or "CANDIDATE" in (e.state or "").upper()]
                elif sev_upper in ("INFO", "SHADOW", "CYCLE"):
                    filtered = [e for e in filtered if e.event_type == "SHADOW_CYCLE"]
            if from_time and from_time.strip():
                ft = from_time.strip()
                filtered = [e for e in filtered if e.timestamp[:len(ft)] >= ft or e.timestamp >= ft]
            if to_time and to_time.strip():
                tt = to_time.strip()
                filtered = [e for e in filtered if e.timestamp[:len(tt)] <= tt or e.timestamp <= tt]
            if query and query.strip():
                q = query.strip().lower()
                filtered = [
                    e for e in filtered
                    if (e.symbol and q in e.symbol.lower())
                    or (e.event_id and q in e.event_id.lower())
                    or (e.reason and q in e.reason.lower())
                    or (e.event_type and q in e.event_type.lower())
                ]

            if order and order.lower() == "desc":
                filtered.reverse()

            total_count = len(filtered)
            safe_offset = max(0, offset)
            safe_limit = max(1, min(limit, 500))
            page = tuple(filtered[safe_offset : safe_offset + safe_limit])
            status = "READY" if page else ("READY" if total_count > 0 else "EMPTY")
            return page, total_count, status

    def get_recent_events(
        self,
        session_id: str | None = None,
        limit: int = 100,
    ) -> tuple[DecisionTimelineEvent, ...]:
        """Return the most recent timeline events in chronological order for UI snapshots."""
        sid = session_id or self._default_session_id
        with self._lock:
            all_events, _ = self.load_session_events(sid)
            if not all_events:
                return ()
            safe_limit = max(1, min(limit, self._max_cached_events))
            # Slice the latest events, maintaining chronological ordering
            if len(all_events) > safe_limit:
                return all_events[-safe_limit:]
            return all_events

    def load_session_events(
        self,
        session_id: str | None = None,
        force_reload: bool = False,
    ) -> tuple[tuple[DecisionTimelineEvent, ...], dict[str, Any]]:
        """Load, incrementally update, and cache chronological decision events for a session."""
        sid = session_id or self._default_session_id
        cycles_path = self.resolve_session_cycles_path(sid)
        journal_path = self.resolve_session_journal_path(sid)
        orders_path = self.resolve_session_orders_path(sid)

        with self._lock:
            cache = self._cache.get(sid)

            cycles_stat = cycles_path.stat() if cycles_path.exists() else None
            journal_stat = journal_path.stat() if journal_path.exists() else None
            orders_stat = orders_path.stat() if orders_path.exists() else None

            if cycles_stat is None and journal_stat is None and orders_stat is None:
                # Session has no data files
                return (), {"status": "EMPTY", "session_id": sid, "cycles_found": False, "reviews_found": False, "orders_found": False}

            # Check if cache is clean and up to date
            if cache is not None and not force_reload:
                cycles_unchanged = (
                    cycles_stat is None
                    or (cycles_stat.st_mtime_ns == cache.cycles_mtime_ns and cycles_stat.st_size == cache.cycles_file_size)
                )
                journal_unchanged = (
                    journal_stat is None
                    or (journal_stat.st_mtime_ns == cache.journal_mtime_ns and journal_stat.st_size == cache.journal_file_size)
                )
                orders_unchanged = (
                    orders_stat is None
                    or (orders_stat.st_mtime_ns == cache.orders_mtime_ns and orders_stat.st_size == cache.orders_file_size)
                )

                if cycles_unchanged and journal_unchanged and orders_unchanged:
                    return tuple(cache.events), {
                        "status": "READY",
                        "session_id": sid,
                        "event_count": len(cache.events),
                        "cached": True,
                        "malformed_count": cache.malformed_count,
                    }

            # File truncated or replaced -> reset cache
            if cache is None or force_reload or (
                cycles_stat and cycles_stat.st_size < cache.cycles_file_size
            ) or (
                journal_stat and journal_stat.st_size < cache.journal_file_size
            ) or (
                orders_stat and orders_stat.st_size < cache.orders_file_size
            ):
                cache = _SessionCacheEntry(cycles_path=cycles_path, journal_path=journal_path, orders_path=orders_path)
                self._cache[sid] = cache

            # Read cycles.jsonl (incremental or full)
            if cycles_stat is not None:
                self._read_cycles_file(cache, cycles_path, cycles_stat)

            # Read manual_review_journal.jsonl (incremental or full)
            if journal_stat is not None:
                self._read_journal_file(cache, journal_path, journal_stat)

            # Read orders.json (full/incremental)
            if orders_stat is not None:
                self._read_orders_file(cache, orders_path, orders_stat)

            # Deterministic chronological sort with tie-breaking
            # 1. Primary: timestamp ascending
            # 2. Secondary: sequence index ascending
            cache.events.sort(key=lambda e: (e.timestamp, e.sequence))

            # Renumber sequence monotonically
            renumbered = [
                DecisionTimelineEvent(
                    event_id=e.event_id,
                    event_type=e.event_type,
                    timestamp=e.timestamp,
                    symbol=e.symbol,
                    state=e.state,
                    source=e.source,
                    reason=e.reason,
                    details=e.details,
                    sequence=idx,
                )
                for idx, e in enumerate(cache.events)
            ]
            cache.events = renumbered

            meta = {
                "status": "READY" if cache.events else "EMPTY",
                "session_id": sid,
                "event_count": len(cache.events),
                "cached": False,
                "malformed_count": cache.malformed_count,
                "cycles_size_bytes": cycles_stat.st_size if cycles_stat else 0,
                "journal_size_bytes": journal_stat.st_size if journal_stat else 0,
                "orders_size_bytes": orders_stat.st_size if orders_stat else 0,
            }
            return tuple(cache.events), meta

    def _read_cycles_file(
        self,
        cache: _SessionCacheEntry,
        path: Path,
        stat: os.stat_result,
    ) -> None:
        """Incrementally parse complete JSON-lines from cycles.jsonl."""
        start_offset = cache.cycles_byte_offset
        if start_offset > stat.st_size:
            # File was truncated
            start_offset = 0
            cache.cycles_byte_offset = 0
            cache.events = [e for e in cache.events if e.source != "shadow_cycle"]
            cache.seen_event_ids = {e.event_id for e in cache.events}

        try:
            with path.open("rb") as handle:
                handle.seek(start_offset)
                chunk = handle.read()
                if not chunk:
                    cache.cycles_mtime_ns = stat.st_mtime_ns
                    cache.cycles_file_size = stat.st_size
                    return

                # Ensure we only process complete lines ending with newline
                last_newline = chunk.rfind(b"\n")
                if last_newline == -1:
                    # Incomplete trailing line, wait for next append
                    return

                valid_bytes = chunk[: last_newline + 1]
                cache.cycles_byte_offset = start_offset + len(valid_bytes)

                text = valid_bytes.decode("utf-8", errors="replace")
                lines = text.splitlines()

                base_seq = len(cache.events)
                for i, line in enumerate(lines):
                    line_str = line.strip()
                    if not line_str:
                        continue
                    cache.total_lines_read += 1
                    try:
                        record = json.loads(line_str)
                        if not isinstance(record, dict):
                            cache.malformed_count += 1
                            continue

                        event = self._cycle_to_timeline_event(record, sequence=base_seq + i)
                        if event is not None:
                            if event.event_id in cache.seen_event_ids:
                                continue
                            cache.seen_event_ids.add(event.event_id)
                            cache.events.append(event)
                        else:
                            cache.malformed_count += 1
                    except Exception:
                        cache.malformed_count += 1

                cache.cycles_mtime_ns = stat.st_mtime_ns
                cache.cycles_file_size = stat.st_size
        except OSError:
            pass

    def _read_journal_file(
        self,
        cache: _SessionCacheEntry,
        path: Path,
        stat: os.stat_result,
    ) -> None:
        """Incrementally parse manual review records from manual_review_journal.jsonl."""
        start_offset = cache.journal_byte_offset
        if start_offset > stat.st_size:
            start_offset = 0
            cache.journal_byte_offset = 0
            cache.events = [e for e in cache.events if e.source != "manual_review"]
            cache.seen_event_ids = {e.event_id for e in cache.events}

        try:
            with path.open("rb") as handle:
                handle.seek(start_offset)
                chunk = handle.read()
                if not chunk:
                    cache.journal_mtime_ns = stat.st_mtime_ns
                    cache.journal_file_size = stat.st_size
                    return

                last_newline = chunk.rfind(b"\n")
                if last_newline == -1:
                    return

                valid_bytes = chunk[: last_newline + 1]
                cache.journal_byte_offset = start_offset + len(valid_bytes)

                text = valid_bytes.decode("utf-8", errors="replace")
                lines = text.splitlines()

                base_seq = len(cache.events)
                for i, line in enumerate(lines):
                    line_str = line.strip()
                    if not line_str:
                        continue
                    cache.total_lines_read += 1
                    try:
                        record = json.loads(line_str)
                        if not isinstance(record, dict):
                            cache.malformed_count += 1
                            continue

                        event = self._journal_to_timeline_event(record, sequence=base_seq + i)
                        if event is not None:
                            if event.event_id in cache.seen_event_ids:
                                continue
                            cache.seen_event_ids.add(event.event_id)
                            cache.events.append(event)
                        else:
                            cache.malformed_count += 1
                    except Exception:
                        cache.malformed_count += 1

                cache.journal_mtime_ns = stat.st_mtime_ns
                cache.journal_file_size = stat.st_size
        except OSError:
            pass

    @staticmethod
    def _cycle_to_timeline_event(record: dict[str, Any], sequence: int) -> DecisionTimelineEvent | None:
        """Map authoritative ShadowCycleRecord schema to DecisionTimelineEvent."""
        timestamp = record.get("timestamp_utc") or record.get("timestamp_ist") or record.get("timestamp") or record.get("observed_at")
        if not timestamp:
            return None

        cycle_id = str(record.get("cycle_id") or f"CYC-{sequence}")
        final_signal = record.get("final_signal") if isinstance(record.get("final_signal"), dict) else {}
        gates = record.get("canonical_gates") or record.get("gates_evaluated")
        gates = gates if isinstance(gates, dict) else {}
        failure_reasons = tuple(record.get("failure_reasons") or record.get("gate_failures") or ())
        all_gates_passed = bool(gates and all(gates.values()))

        symbol = final_signal.get("symbol") or record.get("symbol") or record.get("selected_candidate")
        setup_status = str(final_signal.get("setup_status") or ("CONFIRMED" if record.get("passed") else ""))
        signal_action = str(final_signal.get("signal") or record.get("raw_signal") or (record.get("final_signal") if isinstance(record.get("final_signal"), str) else ""))

        # Event type classification
        if setup_status == "CONFIRMED" or (all_gates_passed and signal_action in ("BUY", "SELL")) or (record.get("passed") is True and signal_action in ("BUY", "SELL")):
            event_type = "SIGNAL_CONFIRMED"
            state = "CONFIRMED"
            entry_info = f" (entry: {final_signal.get('entry')}, R:R {final_signal.get('risk_reward')})" if final_signal.get("entry") else ""
            reason = f"{signal_action} confirmed on {symbol}{entry_info}"
        elif failure_reasons:
            event_type = "GATE_REJECTION"
            state = "REJECTED"
            reason = "; ".join(failure_reasons)
        elif signal_action in ("BUY", "SELL"):
            event_type = "SIGNAL_CANDIDATE"
            state = setup_status or "CANDIDATE"
            reason = f"{signal_action} candidate on {symbol}"
        else:
            event_type = "SHADOW_CYCLE"
            state = str(record.get("market_status", "LIVE_MARKET_OPEN"))
            reasons_list = record.get("reasons") or ()
            reason = "; ".join(reasons_list) if reasons_list else str(record.get("error_classification") or "Evaluation cycle complete")

        details: dict[str, Any] = {
            "cycle_id": cycle_id,
            "cycle_index": record.get("cycle_index"),
            "session_id": record.get("session_id"),
            "market_status": record.get("market_status"),
            "is_live_market": record.get("is_live_market", True),
            "final_signal": final_signal,
            "gates_passed_count": sum(1 for v in gates.values() if v),
            "total_gates_count": len(gates),
            "canonical_gates": gates,
            "failure_reasons": failure_reasons,
            "data_freshness": record.get("data_freshness") if isinstance(record.get("data_freshness"), dict) else {},
            "error_classification": record.get("error_classification"),
            "universe_coverage": record.get("universe_coverage") if isinstance(record.get("universe_coverage"), dict) else {},
            "provenance": record.get("provenance", {}),
        }

        return DecisionTimelineEvent(
            event_id=cycle_id,
            event_type=event_type,
            timestamp=str(timestamp),
            symbol=str(symbol) if symbol else None,
            state=state,
            source="shadow_cycle",
            reason=reason,
            details=details,
            sequence=sequence,
        )

    @staticmethod
    def _journal_to_timeline_event(record: dict[str, Any], sequence: int) -> DecisionTimelineEvent | None:
        """Map manual review / outcome records to DecisionTimelineEvent."""
        rec_type = record.get("record_type", "")
        if rec_type in ("manual_review", "review") or "review_id" in record:
            review_id = str(record.get("review_id", f"REV-{sequence}"))
            ts = str(record.get("reviewed_at") or record.get("signal_timestamp") or "")
            if not ts:
                return None
            action = str(record.get("action", "REVIEWED"))
            symbol = record.get("symbol")
            signal = record.get("signal")
            note = str(record.get("review_note") or "")
            reason = note if note else f"Human operator {action}ed {signal} on {symbol}"

            return DecisionTimelineEvent(
                event_id=review_id,
                event_type="MANUAL_REVIEW",
                timestamp=ts,
                symbol=str(symbol) if symbol else None,
                state=action,
                source="manual_review",
                reason=reason,
                details={
                    "signal_id": record.get("signal_id"),
                    "confidence": record.get("confidence"),
                    "risk_reward": record.get("risk_reward"),
                    "entry": record.get("entry"),
                    "stop_loss": record.get("stop_loss"),
                    "target": record.get("target"),
                    "supporting_factors": record.get("supporting_factors", []),
                },
                sequence=sequence,
            )

        if rec_type == "manual_outcome":
            outcome_id = str(record.get("outcome_id", f"OUT-{sequence}"))
            ts = str(record.get("recorded_at") or "")
            if not ts:
                return None
            status = str(record.get("status", "CLOSED"))
            result = str(record.get("result", "UNKNOWN"))
            symbol = record.get("symbol")

            return DecisionTimelineEvent(
                event_id=outcome_id,
                event_type="MANUAL_OUTCOME",
                timestamp=ts,
                symbol=str(symbol) if symbol else None,
                state=result,
                source="manual_review",
                reason=f"Operator recorded outcome: {result} ({status})",
                details={
                    "review_id": record.get("review_id"),
                    "exit_price": record.get("exit_price"),
                    "realized_pnl": record.get("realized_pnl"),
                    "status": status,
                    "result": result,
                },
                sequence=sequence,
            )

        return None

    def _read_orders_file(
        self,
        cache: _SessionCacheEntry,
        path: Path,
        stat: os.stat_result,
    ) -> None:
        """Parse simulated orders from orders.json or orders.jsonl into timeline events."""
        try:
            with path.open("r", encoding="utf-8") as handle:
                content = handle.read().strip()
                if not content:
                    cache.orders_mtime_ns = stat.st_mtime_ns
                    cache.orders_file_size = stat.st_size
                    return
                records: list[dict[str, Any]] = []
                if content.startswith("["):
                    parsed = json.loads(content)
                    if isinstance(parsed, list):
                        records = [r for r in parsed if isinstance(r, dict)]
                else:
                    for line in content.splitlines():
                        line_str = line.strip()
                        if line_str:
                            try:
                                r = json.loads(line_str)
                                if isinstance(r, dict):
                                    records.append(r)
                            except Exception:
                                cache.malformed_count += 1

                base_seq = len(cache.events)
                for i, r in enumerate(records):
                    ev = self._order_to_timeline_event(r, sequence=base_seq + i)
                    if ev is not None:
                        if ev.event_id in cache.seen_event_ids:
                            continue
                        cache.seen_event_ids.add(ev.event_id)
                        cache.events.append(ev)
                    else:
                        cache.malformed_count += 1
            cache.orders_mtime_ns = stat.st_mtime_ns
            cache.orders_file_size = stat.st_size
        except OSError:
            pass

    @staticmethod
    def _order_to_timeline_event(record: dict[str, Any], sequence: int = 0) -> DecisionTimelineEvent | None:
        """Map simulated paper order record to DecisionTimelineEvent."""
        timestamp = record.get("executed_at") or record.get("submitted_at") or record.get("timestamp")
        if not timestamp:
            return None
        order_id = str(record.get("order_id") or record.get("client_order_id") or f"ORD-{sequence}")
        status = str(record.get("status", "FILLED")).upper()
        symbol = record.get("symbol")
        side = str(record.get("side", "")).upper()
        qty = record.get("quantity")
        price = record.get("filled_price") or record.get("requested_price")
        msg = str(record.get("message") or f"Paper order {status}: {side} {qty} {symbol} @ ₹{price}")

        return DecisionTimelineEvent(
            event_id=order_id,
            event_type=f"ORDER_{status}",
            timestamp=str(timestamp),
            symbol=str(symbol) if symbol else None,
            state=status,
            source="paper_order",
            reason=msg,
            details=dict(record),
            sequence=sequence,
        )


class SessionReplayController:
    """Deterministic, observation-only state machine for historical session playback."""

    def __init__(
        self,
        timeline_reader: HistoricalTimelineReader | None = None,
        session_id: str | None = None,
        default_session_id: str = DEFAULT_SESSION_ID,
        max_replay_events: int = 1000,
    ) -> None:
        self._reader = timeline_reader or HistoricalTimelineReader()
        self._default_session_id = session_id or default_session_id
        self._max_replay_events = max(10, max_replay_events)
        self._lock = threading.RLock()

        self._session_id: str = self._default_session_id
        self._events: tuple[DecisionTimelineEvent, ...] = ()
        self._cursor: int = 0
        self._status: str = "PAUSED"
        self._init_session(self._default_session_id)

    def _init_session(self, session_id: str) -> None:
        """Internal helper to load session events and reset cursor."""
        events, _ = self._reader.load_session_events(session_id)
        bounded = events[: self._max_replay_events] if len(events) > self._max_replay_events else events
        self._session_id = session_id
        self._events = bounded
        self._cursor = 0
        self._status = "EMPTY" if not self._events else "PAUSED"

    @property
    def reader(self) -> HistoricalTimelineReader:
        return self._reader

    @property
    def session_id(self) -> str:
        with self._lock:
            return self._session_id

    @property
    def total_events(self) -> int:
        with self._lock:
            return len(self._events)

    @property
    def cursor(self) -> int:
        with self._lock:
            return self._cursor

    @property
    def status(self) -> str:
        with self._lock:
            return self._status

    def list_sessions(self) -> list[dict[str, Any]]:
        return self._reader.list_available_sessions()

    def select_session(self, session_id: str) -> ReplayState:
        """Select a historical session, loading its timeline events and resetting playback."""
        with self._lock:
            self._init_session(session_id)
            return self.get_state()

    def step(self, count: int = 1) -> ReplayState:
        """Advance replay cursor by count steps (bounded at total events)."""
        with self._lock:
            if not self._events:
                self._status = "EMPTY"
                return self.get_state()
            next_cursor = min(self._cursor + max(1, count), len(self._events))
            self._cursor = next_cursor
            self._status = "COMPLETE" if next_cursor == len(self._events) else "PAUSED"
            return self.get_state()

    def step_back(self, count: int = 1) -> ReplayState:
        """Move replay cursor backwards by count steps."""
        with self._lock:
            if not self._events:
                self._status = "EMPTY"
                return self.get_state()
            self._cursor = max(0, self._cursor - max(1, count))
            self._status = "PAUSED"
            return self.get_state()

    def seek(self, target_cursor: int) -> ReplayState:
        """Set replay cursor to an explicit index bounded between 0 and total events."""
        with self._lock:
            if not self._events:
                self._status = "EMPTY"
                return self.get_state()
            self._cursor = max(0, min(target_cursor, len(self._events)))
            self._status = "COMPLETE" if (self._cursor == len(self._events) and len(self._events) > 0) else "PAUSED"
            return self.get_state()

    def pause(self) -> ReplayState:
        """Pause playback."""
        with self._lock:
            if not self._events:
                self._status = "EMPTY"
            else:
                self._status = "PAUSED"
            return self.get_state()

    def resume(self) -> ReplayState:
        """Resume playback."""
        with self._lock:
            if not self._events:
                self._status = "EMPTY"
            elif self._cursor >= len(self._events):
                self._status = "COMPLETE"
            else:
                self._status = "PLAYING"
            return self.get_state()

    def get_state(self) -> ReplayState:
        """Return the current immutable ReplayState dataclass."""
        with self._lock:
            return ReplayState(
                session_id=self._session_id,
                events=self._events,
                cursor=self._cursor,
                status=self._status,
                live_mutation=False,
                authority="OBSERVATION_ONLY",
                disclaimer="HISTORICAL REPLAY — NO LIVE EXECUTION",
                replay_mode="CHRONOLOGICAL_EVENT_TIMELINE",
            )

    def get_current_event(self) -> DecisionTimelineEvent | None:
        """Return the event at the current replay position."""
        with self._lock:
            if self._cursor == 0 or not self._events:
                return None
            return self._events[min(self._cursor - 1, len(self._events) - 1)]

    def to_dict(self, include_events: bool = False) -> dict[str, Any]:
        """Serialize current replay status for API response."""
        with self._lock:
            cur = self.get_current_event()
            data: dict[str, Any] = {
                "session_id": self._session_id,
                "cursor": self._cursor,
                "total_events": len(self._events),
                "status": self._status,
                "current_event": cur.as_dict() if cur is not None else None,
                "live_mutation": False,
                "authority": "OBSERVATION_ONLY",
                "disclaimer": "HISTORICAL REPLAY — NO LIVE EXECUTION",
                "replay_mode": "CHRONOLOGICAL_EVENT_TIMELINE",
                "supported_capabilities": [
                    "STEP_FORWARD",
                    "STEP_BACKWARD",
                    "SEEK",
                    "PAUSE",
                    "RESUME",
                    "SESSION_SELECTION",
                ],
                "explicit_limitations": [
                    "EVENT_TIMELINE_ONLY",
                    "NO_LIVE_BROKER_EXECUTION",
                    "NO_ORDER_PLACEMENT",
                    "NO_PRODUCTION_STATE_MUTATION",
                    "NO_SYNTHETIC_MARKET_TICKS",
                ],
            }
            if include_events:
                data["events"] = [e.as_dict() for e in self._events]
            return data


__all__ = [
    "DEFAULT_SESSIONS_DIR",
    "DEFAULT_SESSION_ID",
    "HistoricalTimelineReader",
    "SessionReplayController",
]

"""Bounded-queue raw frame writer and atomic zstd Parquet storage for D1.

Guarantees:
- Never modifies or overwrites existing immutable raw ``part-*.parquet`` files
  (continues ``part_seq`` and ``seq`` on restart).
- Handles leftover ``*.tmp`` files from prior crashes by quarantining them and
  recording a ``leftover_tmp_handled`` session event (never silently ignored).
- Uses zstd Parquet compression and temp-file + ``os.replace`` atomic commits.
- Tracks per-connection byte counts, drop counts, session events, and optional
  post-commit per-symbol first/last tick timestamps for ``session_health.json``.

Does not guarantee:
- Lossless recovery if the bounded queue overflows; callers must size
  ``queue_maxsize`` for peak bursts and treat any ``drops > 0`` as a gate fail.

Queue Size Justification (``DEFAULT_QUEUE_MAXSIZE = 16_384``):
- A Nifty 50 / Nifty 100 universe (52–102 full-mode instruments) at peak NSE
  open/close bursts (~10 frames/sec/instrument = ~1,000 frames/sec; or an
  extreme 10x synthetic burst of ~5,000 frames/sec) produces ~1,000–5,000
  messages/sec. A bounded queue of 16,384 entries absorbs >3 seconds at 5,000
  fps or >16 seconds at 1,000 fps while bounding memory under ~20 MB.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import queue
import re
import tempfile
import threading
import time
from typing import Any, Callable, Mapping

import pyarrow as pa
import pyarrow.parquet as pq

from market_data.recorder.proto import MarketDataFeedV3_pb2

logger = logging.getLogger(__name__)

DEFAULT_QUEUE_MAXSIZE = 16_384
DEFAULT_FLUSH_BATCH_ROWS = 500
DEFAULT_FLUSH_INTERVAL_SECONDS = 2.0

RAW_FRAMES_SCHEMA = pa.schema(
    [
        pa.field("conn_id", pa.int32(), nullable=False),
        pa.field("seq", pa.int64(), nullable=False),
        pa.field("recv_ts_wall_ns", pa.int64(), nullable=False),
        pa.field("recv_ts_mono_ns", pa.int64(), nullable=False),
        pa.field("frame_bytes", pa.binary(), nullable=False),
    ]
)

SESSION_EVENTS_SCHEMA = pa.schema(
    [
        pa.field("event_ts_wall_ns", pa.int64(), nullable=False),
        pa.field("event_ts_mono_ns", pa.int64(), nullable=False),
        pa.field("conn_id", pa.int32(), nullable=False),
        pa.field("event_type", pa.string(), nullable=False),
        pa.field("seq_at_event", pa.int64(), nullable=False),
        pa.field("close_code", pa.int32(), nullable=True),
        pa.field("detail", pa.string(), nullable=False),
    ]
)

_PART_RE = re.compile(r"^part-(\d+)\.parquet$")


@dataclass(frozen=True, slots=True)
class RawFrameEnvelope:
    """Stamped raw binary WebSocket frame pushed by the hot callback."""

    conn_id: int
    recv_ts_wall_ns: int
    recv_ts_mono_ns: int
    frame_bytes: bytes


@dataclass(frozen=True, slots=True)
class SessionEventRecord:
    """Structured lifecycle event used for snapshot-phase & reliability auditing."""

    event_ts_wall_ns: int
    event_ts_mono_ns: int
    conn_id: int
    event_type: str
    seq_at_event: int
    close_code: int | None
    detail: str


def atomic_write_json(path: Path, payload: Mapping[str, Any]) -> Path:
    """Write JSON atomically via temp file + fsync + ``os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        dir=str(path.parent),
        text=True,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return path


def _atomic_write_parquet(table: pa.Table, target_path: Path) -> int:
    """Write a PyArrow Table with zstd compression via temp file + atomic rename."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.name}.tmp")
    try:
        pq.write_table(table, tmp_path, compression="zstd")
        os.replace(tmp_path, target_path)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise
    return target_path.stat().st_size


class RawFrameWriter:
    """Bounded-queue consumer writing immutable zstd Parquet partitions."""

    def __init__(
        self,
        *,
        raw_root: Path | str,
        session_date: str,
        instrument_key_to_symbol: Mapping[str, str] | None = None,
        queue_maxsize: int = DEFAULT_QUEUE_MAXSIZE,
        flush_batch_rows: int = DEFAULT_FLUSH_BATCH_ROWS,
        flush_interval_seconds: float = DEFAULT_FLUSH_INTERVAL_SECONDS,
        on_before_batch_write: Callable[[], None] | None = None,
    ) -> None:
        if queue_maxsize <= 0:
            raise ValueError("queue_maxsize must be > 0")
        if flush_batch_rows <= 0:
            raise ValueError("flush_batch_rows must be > 0")
        if flush_interval_seconds <= 0:
            raise ValueError("flush_interval_seconds must be > 0")

        self.raw_root = Path(raw_root)
        self.session_date = str(session_date)
        self.date_dir = self.raw_root / f"date={self.session_date}"
        self.key_to_symbol = dict(instrument_key_to_symbol or {})

        self.queue: queue.Queue[RawFrameEnvelope | None] = queue.Queue(
            maxsize=int(queue_maxsize)
        )
        self.queue_maxsize = int(queue_maxsize)
        self.flush_batch_rows = int(flush_batch_rows)
        self.flush_interval_seconds = float(flush_interval_seconds)
        self._on_before_batch_write = on_before_batch_write

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._conn_next_part: dict[int, int] = {}
        self._conn_next_seq: dict[int, int] = {}
        self._conn_frames_written: dict[int, int] = defaultdict(int)
        self._conn_bytes_written: dict[int, int] = defaultdict(int)
        self._conn_raw_payload_bytes: dict[int, int] = defaultdict(int)
        self._conn_drops: dict[int, int] = defaultdict(int)
        self._total_drops = 0
        self._disconnects = 0
        self._reconnects = 0
        self._suspend_events = 0
        self._leftover_tmp_quarantined = 0

        self._events: list[SessionEventRecord] = []
        self._symbol_tick_bounds: dict[str, dict[str, int]] = {}

    def _scan_existing_state(self) -> list[dict[str, Any]]:
        """Discover existing part sequences and quarantine leftover crash ``.tmp`` files."""
        quarantined: list[dict[str, Any]] = []
        if not self.date_dir.exists():
            return quarantined

        for conn_dir in sorted(self.date_dir.glob("conn=*")):
            if not conn_dir.is_dir():
                continue
            try:
                conn_id = int(conn_dir.name.split("=", 1)[1])
            except (IndexError, ValueError):
                continue

            max_part = 0
            last_part_path: Path | None = None
            for child in sorted(conn_dir.iterdir()):
                if child.name.endswith(".tmp"):
                    q_dir = self.date_dir / "quarantine" / conn_dir.name
                    q_dir.mkdir(parents=True, exist_ok=True)
                    q_name = f"{child.name}.quarantine.{time.time_ns()}"
                    q_path = q_dir / q_name
                    size_bytes = child.stat().st_size
                    os.replace(child, q_path)
                    self._leftover_tmp_quarantined += 1
                    info = {
                        "conn_id": conn_id,
                        "original_tmp": str(child),
                        "quarantined_path": str(q_path),
                        "size_bytes": size_bytes,
                    }
                    quarantined.append(info)
                    self.record_event(
                        conn_id=conn_id,
                        event_type="leftover_tmp_handled",
                        seq_at_event=self._conn_next_seq.get(conn_id, 0),
                        detail=json.dumps(info, sort_keys=True),
                    )
                    logger.warning("Quarantined leftover crash temp file: %s -> %s", child, q_path)
                    continue

                match = _PART_RE.match(child.name)
                if match:
                    p_num = int(match.group(1))
                    if p_num > max_part:
                        max_part = p_num
                        last_part_path = child

            self._conn_next_part[conn_id] = max_part + 1
            if last_part_path is not None:
                try:
                    tbl = pq.read_table(last_part_path, columns=["seq"])
                    if tbl.num_rows > 0:
                        max_seq = max(tbl.column("seq").to_pylist())
                        self._conn_next_seq[conn_id] = int(max_seq) + 1
                except Exception as exc:
                    logger.warning("Could not inspect %s for seq resume: %s", last_part_path, exc)

        return quarantined

    def start(self) -> None:
        """Quarantine any crash leftovers and start the background writer thread."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self.date_dir.mkdir(parents=True, exist_ok=True)
            self._scan_existing_state()
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="raw-frame-parquet-writer",
                daemon=True,
            )
            self._thread.start()

    def stop(self, *, timeout: float = 15.0) -> None:
        """Flush remaining queued frames and join the writer thread."""
        self._stop_event.set()
        # Use blocking put with short timeout so sentinel reaches queue after drain
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                self.queue.put(None, timeout=0.1)
                break
            except queue.Full:
                continue
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
        self.flush_session_events()

    def enqueue_frame(
        self,
        *,
        conn_id: int,
        recv_ts_wall_ns: int,
        recv_ts_mono_ns: int,
        frame_bytes: bytes,
    ) -> bool:
        """Non-blocking bounded enqueue called by WebSocket receive path."""
        env = RawFrameEnvelope(
            conn_id=int(conn_id),
            recv_ts_wall_ns=int(recv_ts_wall_ns),
            recv_ts_mono_ns=int(recv_ts_mono_ns),
            frame_bytes=bytes(frame_bytes),
        )
        try:
            self.queue.put_nowait(env)
            return True
        except queue.Full:
            with self._lock:
                self._total_drops += 1
                self._conn_drops[int(conn_id)] += 1
                drops = self._total_drops
                seq_hint = self._conn_next_seq.get(int(conn_id), 0)
            logger.critical(
                "RAW_QUEUE_FULL: dropped frame on conn=%d (total_drops=%d, queue_maxsize=%d)",
                conn_id,
                drops,
                self.queue_maxsize,
            )
            self.record_event(
                conn_id=int(conn_id),
                event_type="drops",
                seq_at_event=seq_hint,
                detail=f"queue_full total_drops={drops}",
            )
            return False

    def current_seq(self, conn_id: int) -> int:
        with self._lock:
            return self._conn_next_seq.get(int(conn_id), 0)

    def record_event(
        self,
        *,
        conn_id: int,
        event_type: str,
        seq_at_event: int | None = None,
        close_code: int | None = None,
        detail: str = "",
        wall_ns: int | None = None,
        mono_ns: int | None = None,
    ) -> None:
        """Record a lifecycle/snapshot/disconnect/suspend event."""
        with self._lock:
            seq_val = (
                int(seq_at_event)
                if seq_at_event is not None
                else self._conn_next_seq.get(int(conn_id), 0)
            )
            rec = SessionEventRecord(
                event_ts_wall_ns=int(wall_ns if wall_ns is not None else time.time_ns()),
                event_ts_mono_ns=int(mono_ns if mono_ns is not None else time.monotonic_ns()),
                conn_id=int(conn_id),
                event_type=str(event_type),
                seq_at_event=seq_val,
                close_code=int(close_code) if close_code is not None else None,
                detail=str(detail),
            )
            self._events.append(rec)
            if event_type == "disconnect":
                self._disconnects += 1
            elif event_type == "resubscribe":
                self._reconnects += 1
            elif event_type == "suspend_detected":
                self._suspend_events += 1

    def _run_loop(self) -> None:
        buffer: list[RawFrameEnvelope] = []
        last_flush = time.monotonic()

        while not self._stop_event.is_set() or not self.queue.empty():
            elapsed = time.monotonic() - last_flush
            wait_s = max(0.05, self.flush_interval_seconds - elapsed)
            try:
                item = self.queue.get(timeout=wait_s)
                if item is None:
                    break
                buffer.append(item)
            except queue.Empty:
                pass

            # Drain any immediately buffered items up to batch limit
            while len(buffer) < self.flush_batch_rows:
                try:
                    extra = self.queue.get_nowait()
                except queue.Empty:
                    break
                if extra is None:
                    self._stop_event.set()
                    break
                buffer.append(extra)

            now_mono = time.monotonic()
            if buffer and (
                len(buffer) >= self.flush_batch_rows
                or (now_mono - last_flush) >= self.flush_interval_seconds
                or self._stop_event.is_set()
            ):
                self._flush_batch(buffer)
                buffer.clear()
                last_flush = now_mono

        # Drain remainder after stop signal
        while True:
            try:
                tail = self.queue.get_nowait()
            except queue.Empty:
                break
            if tail is not None:
                buffer.append(tail)

        if buffer:
            self._flush_batch(buffer)
            buffer.clear()

    def _flush_batch(self, batch: list[RawFrameEnvelope]) -> None:
        if not batch:
            return
        if self._on_before_batch_write is not None:
            self._on_before_batch_write()

        by_conn: dict[int, list[RawFrameEnvelope]] = defaultdict(list)
        for item in batch:
            by_conn[item.conn_id].append(item)

        for conn_id, items in sorted(by_conn.items()):
            with self._lock:
                part_num = self._conn_next_part.get(conn_id, 1)
                seq_start = self._conn_next_seq.get(conn_id, 0)
                self._conn_next_part[conn_id] = part_num + 1
                self._conn_next_seq[conn_id] = seq_start + len(items)

            rows = []
            raw_bytes_sum = 0
            for offset, env in enumerate(items):
                rows.append(
                    {
                        "conn_id": conn_id,
                        "seq": seq_start + offset,
                        "recv_ts_wall_ns": env.recv_ts_wall_ns,
                        "recv_ts_mono_ns": env.recv_ts_mono_ns,
                        "frame_bytes": env.frame_bytes,
                    }
                )
                raw_bytes_sum += len(env.frame_bytes)

            table = pa.Table.from_pylist(rows, schema=RAW_FRAMES_SCHEMA)
            target = (
                self.date_dir
                / f"conn={conn_id}"
                / f"part-{part_num:06d}.parquet"
            )
            disk_bytes = _atomic_write_parquet(table, target)

            with self._lock:
                self._conn_frames_written[conn_id] += len(items)
                self._conn_bytes_written[conn_id] += disk_bytes
                self._conn_raw_payload_bytes[conn_id] += raw_bytes_sum

            # Post-commit lightweight symbol first/last tick tracking for health summary
            self._update_symbol_health_after_commit(items)

        self.flush_session_events()

    def _update_symbol_health_after_commit(self, items: list[RawFrameEnvelope]) -> None:
        FeedResponse = MarketDataFeedV3_pb2.FeedResponse
        for env in items:
            try:
                msg = FeedResponse.FromString(env.frame_bytes)
            except Exception:
                continue
            if not msg.feeds:
                continue
            for ikey, feed in msg.feeds.items():
                ltt_ms = 0
                which = feed.WhichOneof("FeedUnion")
                if which == "ltpc":
                    ltt_ms = int(feed.ltpc.ltt)
                elif which == "fullFeed":
                    ff_which = feed.fullFeed.WhichOneof("FullFeedUnion")
                    if ff_which == "marketFF" and feed.fullFeed.marketFF.HasField("ltpc"):
                        ltt_ms = int(feed.fullFeed.marketFF.ltpc.ltt)
                    elif ff_which == "indexFF" and feed.fullFeed.indexFF.HasField("ltpc"):
                        ltt_ms = int(feed.fullFeed.indexFF.ltpc.ltt)
                elif which == "firstLevelWithGreeks" and feed.firstLevelWithGreeks.HasField("ltpc"):
                    ltt_ms = int(feed.firstLevelWithGreeks.ltpc.ltt)

                sym = self.key_to_symbol.get(ikey, ikey)
                with self._lock:
                    bounds = self._symbol_tick_bounds.get(sym)
                    if bounds is None:
                        self._symbol_tick_bounds[sym] = {
                            "instrument_key": ikey,
                            "first_recv_wall_ns": env.recv_ts_wall_ns,
                            "last_recv_wall_ns": env.recv_ts_wall_ns,
                            "first_ltt_ms": ltt_ms,
                            "last_ltt_ms": ltt_ms,
                            "frames": 1,
                        }
                    else:
                        bounds["last_recv_wall_ns"] = env.recv_ts_wall_ns
                        if ltt_ms > 0:
                            if bounds["first_ltt_ms"] <= 0:
                                bounds["first_ltt_ms"] = ltt_ms
                            bounds["last_ltt_ms"] = ltt_ms
                        bounds["frames"] += 1

    def flush_session_events(self) -> Path | None:
        """Persist ``session_events.parquet`` atomically."""
        with self._lock:
            events_copy = list(self._events)
        if not events_copy:
            return None
        rows = [
            {
                "event_ts_wall_ns": ev.event_ts_wall_ns,
                "event_ts_mono_ns": ev.event_ts_mono_ns,
                "conn_id": ev.conn_id,
                "event_type": ev.event_type,
                "seq_at_event": ev.seq_at_event,
                "close_code": ev.close_code,
                "detail": ev.detail,
            }
            for ev in events_copy
        ]
        table = pa.Table.from_pylist(rows, schema=SESSION_EVENTS_SCHEMA)
        target = self.date_dir / "session_events.parquet"
        _atomic_write_parquet(table, target)
        return target

    def health_snapshot(self, *, universe: str = "nifty50") -> dict[str, Any]:
        """Return an immutable snapshot of writer health metrics."""
        with self._lock:
            frames_total = sum(self._conn_frames_written.values())
            bytes_per_conn = {str(k): int(v) for k, v in sorted(self._conn_bytes_written.items())}
            raw_bytes_per_conn = {str(k): int(v) for k, v in sorted(self._conn_raw_payload_bytes.items())}
            drops_per_conn = {str(k): int(v) for k, v in sorted(self._conn_drops.items())}
            return {
                "date": self.session_date,
                "universe": universe,
                "frames": int(frames_total),
                "frames_per_conn": {str(k): int(v) for k, v in sorted(self._conn_frames_written.items())},
                "bytes": int(sum(self._conn_bytes_written.values())),
                "bytes_per_conn": bytes_per_conn,
                "raw_payload_bytes": int(sum(self._conn_raw_payload_bytes.values())),
                "raw_payload_bytes_per_conn": raw_bytes_per_conn,
                "disk_usage_bytes": int(sum(self._conn_bytes_written.values())),
                "drops": int(self._total_drops),
                "drops_per_conn": drops_per_conn,
                "disconnects": int(self._disconnects),
                "reconnects": int(self._reconnects),
                "suspend_events": int(self._suspend_events),
                "leftover_tmp_quarantined": int(self._leftover_tmp_quarantined),
                "queue_maxsize": self.queue_maxsize,
                "per_symbol_first_last_tick": {
                    sym: dict(meta) for sym, meta in sorted(self._symbol_tick_bounds.items())
                },
            }

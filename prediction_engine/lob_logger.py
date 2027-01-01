"""Asynchronous Parquet LOB Logger for Upstox V3 ticks and 5-depth/30-depth snapshots.

Writes daily compressed Parquet files to ``data/lob_logs/YYYY-MM-DD/<symbol>.parquet``
without blocking WebSocket ingestion. Supports ``asyncio`` + ``uvloop`` on Ubuntu.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, time as dt_time
import errno
import fcntl
import json
import logging
import os
from pathlib import Path
import queue
import threading
import time as time_mod
from typing import Any, Callable, Iterable, Mapping, Sequence
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.parquet as pq

from trading.market_structure.microstructure_engine import (
    DepthLevel,
    NormalizedTick,
    extract_upstox_v3_ticks,
)
from trading.observation.universe import resolve_canonical_lob_symbol

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)
DEFAULT_LOB_LOG_DIR = Path("data/lob_logs")
DEFAULT_LOB_INCIDENT_LOG = Path(".stock_bot_runtime/lob_depth_incidents.jsonl")
DEFAULT_LOB_WRITER_LOCK = Path(".stock_bot_runtime/lob_parquet_writer.lock")
MARKET_OPEN_IST = dt_time(9, 15)
MARKET_CLOSE_IST = dt_time(15, 30)


def _is_equity_symbol(symbol: str) -> bool:
    sym = symbol.strip().upper()
    if not sym:
        return False
    if sym.startswith("NSE_INDEX|") or "NIFTY" in sym or "VIX" in sym or "SENSEX" in sym:
        return False
    return True


def validate_lob_feed_mode(mode: str, *, scalping_active: bool = True) -> str:
    """Startup check: require full/full_d30 depth mode when scalping/LOB logging is active."""
    clean = (mode or "").strip().lower()
    if scalping_active and clean not in {"full", "full_d30"}:
        raise ValueError(
            f"UPSTOX_FEED_MODE='{clean}' does not provide LOB depth; "
            "must be 'full' or 'full_d30' when scalping or LOB logging is active."
        )
    return clean


class LOBDepthHealthMonitor:
    """Tracks per-symbol LOB depth availability during 09:15–15:30 IST.

    If ``depth_count == 0`` for >15 consecutive seconds on an equity symbol
    during regular market hours, logs a structured incident and blocks scalping
    entries with reason ``MISSING_LOB_DEPTH``.
    """

    def __init__(
        self,
        *,
        max_zero_depth_seconds: float = 15.0,
        incident_log_path: Path | str = DEFAULT_LOB_INCIDENT_LOG,
        on_incident: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.max_zero_depth_ms = int(max(1.0, float(max_zero_depth_seconds)) * 1000.0)
        self.incident_log_path = Path(incident_log_path)
        self._on_incident = on_incident
        self._lock = threading.RLock()
        self._zero_since_ms: dict[str, int] = {}
        self._blocked_symbols: dict[str, dict[str, Any]] = {}
        self._incident_emitted: set[str] = set()

    def record_tick(self, tick: NormalizedTick) -> tuple[bool, str | None]:
        """Record a tick and return ``(healthy, block_reason)``."""
        sym = tick.symbol.strip().upper()
        if not _is_equity_symbol(sym):
            return True, None

        depth_count = max(len(tick.bids), len(tick.asks))
        ts_ms = int(tick.timestamp_ms)
        dt_ist = datetime.fromtimestamp(ts_ms / 1000.0, tz=IST)
        in_market_hours = MARKET_OPEN_IST <= dt_ist.time() <= MARKET_CLOSE_IST

        incident_to_emit: dict[str, Any] | None = None
        with self._lock:
            if depth_count > 0:
                self._zero_since_ms.pop(sym, None)
                self._blocked_symbols.pop(sym, None)
                self._incident_emitted.discard(sym)
                return True, None

            if not in_market_hours:
                return True, None

            first_zero = self._zero_since_ms.get(sym)
            if first_zero is None:
                self._zero_since_ms[sym] = ts_ms
                return True, None

            elapsed_ms = ts_ms - first_zero
            if elapsed_ms > self.max_zero_depth_ms:
                incident = {
                    "event": "LOB_DEPTH_MISSING",
                    "reason": "MISSING_LOB_DEPTH",
                    "symbol": sym,
                    "timestamp_ms": ts_ms,
                    "timestamp_ist": dt_ist.isoformat(),
                    "zero_depth_since_ms": first_zero,
                    "elapsed_seconds": round(elapsed_ms / 1000.0, 2),
                }
                self._blocked_symbols[sym] = incident
                if sym not in self._incident_emitted:
                    self._incident_emitted.add(sym)
                    incident_to_emit = incident
                if incident_to_emit is None:
                    return False, "MISSING_LOB_DEPTH"
            else:
                return True, None

        if incident_to_emit is not None:
            self._emit_incident(incident_to_emit)
            return False, "MISSING_LOB_DEPTH"
        return True, None

    def is_blocked(self, symbol: str) -> tuple[bool, str | None]:
        sym = symbol.strip().upper()
        with self._lock:
            if sym in self._blocked_symbols:
                return True, "MISSING_LOB_DEPTH"
            return False, None

    def get_blocked_symbols(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            return dict(self._blocked_symbols)

    def _emit_incident(self, incident: dict[str, Any]) -> None:
        if self._on_incident is not None:
            try:
                self._on_incident(incident)
            except Exception:
                pass
        try:
            self.incident_log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.incident_log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(incident, sort_keys=True) + "\n")
        except Exception:
            pass


def install_uvloop_if_available() -> bool:
    """Install uvloop as the default asyncio event loop policy on Ubuntu Linux."""
    try:
        import uvloop

        uvloop.install()
        return True
    except Exception:
        return False


def _safe_symbol_filename(symbol: str) -> str:
    clean = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in symbol.strip().upper())
    return clean or "UNKNOWN"


def _tick_to_row(tick: NormalizedTick, *, max_levels: int = 5) -> dict[str, Any]:
    row: dict[str, Any] = {
        "timestamp_ms": int(tick.timestamp_ms),
        "symbol": str(tick.symbol).strip().upper(),
        "ltp": float(tick.ltp),
        "ltq": float(tick.ltq),
        "vtt": float(tick.vtt) if tick.vtt is not None else None,
        "vwap_hint": float(tick.vwap_hint) if tick.vwap_hint is not None else None,
        "depth_count": max(len(tick.bids), len(tick.asks)),
    }
    for idx in range(max_levels):
        lvl = idx + 1
        bid: DepthLevel | None = tick.bids[idx] if idx < len(tick.bids) else None
        ask: DepthLevel | None = tick.asks[idx] if idx < len(tick.asks) else None
        row[f"bid_p_{lvl}"] = float(bid.price) if bid else 0.0
        row[f"bid_q_{lvl}"] = float(bid.qty) if bid else 0.0
        row[f"bid_o_{lvl}"] = int(bid.orders) if bid else 0
        row[f"ask_p_{lvl}"] = float(ask.price) if ask else 0.0
        row[f"ask_q_{lvl}"] = float(ask.qty) if ask else 0.0
        row[f"ask_o_{lvl}"] = int(ask.orders) if ask else 0

    if len(tick.bids) > max_levels or len(tick.asks) > max_levels:
        row["extra_depth_json"] = json.dumps(
            {
                "bids": [[b.price, b.qty, b.orders] for b in tick.bids[max_levels:]],
                "asks": [[a.price, a.qty, a.orders] for a in tick.asks[max_levels:]],
            },
            separators=(",", ":"),
        )
    else:
        row["extra_depth_json"] = None
    return row


def _build_schema(max_levels: int = 5) -> pa.Schema:
    fields: list[pa.Field] = [
        pa.field("timestamp_ms", pa.int64()),
        pa.field("symbol", pa.string()),
        pa.field("ltp", pa.float64()),
        pa.field("ltq", pa.float64()),
        pa.field("vtt", pa.float64()),
        pa.field("vwap_hint", pa.float64()),
        pa.field("depth_count", pa.int32()),
    ]
    for lvl in range(1, max_levels + 1):
        fields.extend([
            pa.field(f"bid_p_{lvl}", pa.float64()),
            pa.field(f"bid_q_{lvl}", pa.float64()),
            pa.field(f"bid_o_{lvl}", pa.int32()),
            pa.field(f"ask_p_{lvl}", pa.float64()),
            pa.field(f"ask_q_{lvl}", pa.float64()),
            pa.field(f"ask_o_{lvl}", pa.int32()),
        ])
    fields.append(pa.field("extra_depth_json", pa.string()))
    return pa.schema(fields)


class ParquetLOBLogger:
    """Non-blocking background Parquet logger for Upstox V3 LOB snapshots."""

    def __init__(
        self,
        base_dir: Path | str = DEFAULT_LOB_LOG_DIR,
        *,
        flush_interval_sec: float = 2.0,
        flush_batch_size: int = 256,
        max_levels: int = 5,
        compression: str = "zstd",
        max_queue_size: int = 50_000,
        health_monitor: LOBDepthHealthMonitor | None = None,
        lock_path: Path | str | None = None,
        write_enabled: bool | None = None,
    ) -> None:
        self.base_dir = Path(base_dir)
        self.flush_interval_sec = max(0.1, float(flush_interval_sec))
        self.flush_batch_size = max(1, int(flush_batch_size))
        self.max_levels = max(1, int(max_levels))
        self.compression = compression
        self._schema = _build_schema(self.max_levels)
        self.health_monitor = health_monitor or get_global_lob_health_monitor()

        self._queue: queue.Queue[NormalizedTick | None] = queue.Queue(maxsize=max_queue_size)
        self._stop_event = threading.Event()
        self._worker_thread: threading.Thread | None = None
        self._lock = threading.RLock()
        self._write_lock = threading.Lock()
        self.dropped_ticks: int = 0
        self.enqueued_ticks: int = 0
        self.written_ticks: int = 0
        self.quarantined_files: int = 0

        if lock_path is not None:
            self._lock_path = Path(lock_path)
        elif self.base_dir == DEFAULT_LOB_LOG_DIR:
            self._lock_path = DEFAULT_LOB_WRITER_LOCK
        else:
            self._lock_path = self.base_dir / ".lob_parquet_writer.lock"

        self._lock_fh: Any = None
        self._lock_owner_pid: str | None = None
        self._write_enabled: bool = self._init_writer_ownership(write_enabled)

    def _init_writer_ownership(self, write_enabled: bool | None) -> bool:
        env_raw = os.environ.get("STOCK_BOT_LOB_PARQUET_WRITE", "").strip().lower()
        if write_enabled is False or env_raw in {"0", "false", "no", "off"}:
            logger.info("LOB Parquet writes disabled via STOCK_BOT_LOB_PARQUET_WRITE=false; running in read-only mode")
            return False

        try:
            self._lock_path.parent.mkdir(parents=True, exist_ok=True)
            fh = open(self._lock_path, "a+", encoding="utf-8")
        except OSError as exc:
            logger.error("Failed to open LOB Parquet writer lock %s (%s); disabling writes", self._lock_path, exc)
            return False

        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                owner_pid = "unknown"
                try:
                    fh.seek(0)
                    raw_pid = fh.read().strip()
                    if raw_pid:
                        owner_pid = raw_pid.splitlines()[0].strip()
                except OSError:
                    pass
                finally:
                    try:
                        fh.close()
                    except OSError:
                        pass
                self._lock_owner_pid = owner_pid
                logger.warning(
                    "LOB Parquet writer lock held by PID %s; disabling duplicate writes in this process",
                    owner_pid,
                )
                return False
            try:
                fh.close()
            except OSError:
                pass
            logger.error("Unexpected error locking %s (%s); disabling writes", self._lock_path, exc)
            return False

        try:
            fh.seek(0)
            fh.truncate()
            fh.write(f"{os.getpid()}\n")
            fh.flush()
        except OSError:
            pass
        self._lock_fh = fh
        self._lock_owner_pid = str(os.getpid())
        return True

    @property
    def is_write_enabled(self) -> bool:
        return self._write_enabled

    def _release_writer_lock(self) -> None:
        fh = self._lock_fh
        self._lock_fh = None
        if fh is not None:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                fh.close()
            except OSError:
                pass

    def start(self) -> None:
        with self._lock:
            if not self._write_enabled:
                return
            if self._worker_thread is not None and self._worker_thread.is_alive():
                return
            self._stop_event.clear()
            self._worker_thread = threading.Thread(
                target=self._worker_loop,
                name="parquet-lob-logger",
                daemon=True,
            )
            self._worker_thread.start()

    def stop(self, *, timeout: float = 5.0) -> None:
        self._stop_event.set()
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        if self._worker_thread is not None and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=timeout)
        self._release_writer_lock()

    @staticmethod
    def _canonicalize_tick(
        tick: NormalizedTick,
        *,
        symbol_map: Mapping[str, str] | None = None,
    ) -> NormalizedTick:
        canonical_sym = resolve_canonical_lob_symbol(tick.symbol, extra_key_map=symbol_map)
        if canonical_sym == tick.symbol:
            return tick
        return NormalizedTick(
            symbol=canonical_sym,
            timestamp_ms=tick.timestamp_ms,
            ltp=tick.ltp,
            ltq=tick.ltq,
            vtt=tick.vtt,
            bids=tick.bids,
            asks=tick.asks,
            vwap_hint=tick.vwap_hint,
        )

    def enqueue_tick(
        self,
        tick: NormalizedTick,
        *,
        symbol_map: Mapping[str, str] | None = None,
    ) -> bool:
        """Non-blocking enqueue of a single NormalizedTick with canonical symbol resolution."""
        canonical_tick = self._canonicalize_tick(tick, symbol_map=symbol_map)
        self.health_monitor.record_tick(canonical_tick)
        if not self._write_enabled:
            return False
        if self._worker_thread is None or not self._worker_thread.is_alive():
            self.start()
        try:
            self._queue.put_nowait(canonical_tick)
            self.enqueued_ticks += 1
            return True
        except queue.Full:
            self.dropped_ticks += 1
            return False

    def enqueue_ticks(
        self,
        ticks: Iterable[NormalizedTick],
        *,
        symbol_map: Mapping[str, str] | None = None,
    ) -> int:
        count = 0
        for tick in ticks:
            if self.enqueue_tick(tick, symbol_map=symbol_map):
                count += 1
        return count

    def enqueue_upstox_feed(
        self,
        feed_response: Any,
        *,
        symbol_map: Mapping[str, str] | None = None,
    ) -> int:
        """Extract and enqueue Upstox V3 FeedResponse ticks without blocking."""
        ticks = extract_upstox_v3_ticks(feed_response)
        return self.enqueue_ticks(ticks, symbol_map=symbol_map)

    async def enqueue_upstox_feed_async(self, feed_response: Any) -> int:
        """Async wrapper for asyncio/uvloop WebSocket consumers."""
        return self.enqueue_upstox_feed(feed_response)

    def flush(self) -> int:
        """Drain currently queued ticks synchronously and write to Parquet."""
        if not self._write_enabled:
            return 0
        batch: list[NormalizedTick] = []
        while True:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            if item is not None:
                batch.append(item)
        if not batch:
            return 0
        return self._write_batch(batch)

    def _worker_loop(self) -> None:
        buffer: list[NormalizedTick] = []
        last_flush_ts = time_mod.monotonic()
        while not self._stop_event.is_set() or not self._queue.empty():
            timeout = max(0.05, self.flush_interval_sec - (time_mod.monotonic() - last_flush_ts))
            try:
                item = self._queue.get(timeout=timeout)
                if item is None:
                    break
                buffer.append(item)
            except queue.Empty:
                pass

            now = time_mod.monotonic()
            if buffer and (len(buffer) >= self.flush_batch_size or (now - last_flush_ts) >= self.flush_interval_sec):
                try:
                    self._write_batch(buffer)
                except Exception as exc:
                    logger.error("Unexpected error in parquet-lob-logger batch flush: %s", exc, exc_info=True)
                buffer.clear()
                last_flush_ts = now

        if buffer:
            try:
                self._write_batch(buffer)
            except Exception as exc:
                logger.error("Unexpected error in parquet-lob-logger final flush: %s", exc, exc_info=True)
            buffer.clear()

    def _target_path(self, symbol: str, timestamp_ms: int) -> Path:
        dt = datetime.fromtimestamp(timestamp_ms / 1000.0, tz=IST)
        date_dir = self.base_dir / dt.strftime("%Y-%m-%d")
        date_dir.mkdir(parents=True, exist_ok=True)
        canonical_sym = resolve_canonical_lob_symbol(symbol)
        return date_dir / f"{_safe_symbol_filename(canonical_sym)}.parquet"

    def _quarantine_corrupt_file(self, path: Path, exc: BaseException) -> None:
        corrupt_dir = path.parent / "_corrupt"
        corrupt_dir.mkdir(parents=True, exist_ok=True)
        epoch = int(time_mod.time())
        quarantine_path = corrupt_dir / f"{path.stem}.corrupt.{epoch}.parquet"
        counter = 1
        while quarantine_path.exists():
            quarantine_path = corrupt_dir / f"{path.stem}.corrupt.{epoch}.{counter}.parquet"
            counter += 1
        try:
            os.replace(path, quarantine_path)
            self.quarantined_files += 1
            logger.error(
                "Quarantined corrupt LOB Parquet file %s -> %s after read failure: %s",
                path,
                quarantine_path,
                exc,
            )
        except OSError as move_exc:
            logger.error(
                "Failed to quarantine corrupt LOB Parquet file %s (%s); removing corrupt file: %s",
                path,
                exc,
                move_exc,
            )
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    def _write_batch(self, ticks: Sequence[NormalizedTick]) -> int:
        if not self._write_enabled:
            return 0

        grouped: dict[Path, list[dict[str, Any]]] = defaultdict(list)
        for tick in ticks:
            path = self._target_path(tick.symbol, tick.timestamp_ms)
            grouped[path].append(_tick_to_row(tick, max_levels=self.max_levels))

        written = 0
        with self._write_lock:
            for path, rows in grouped.items():
                tmp_path = Path(f"{path}.tmp.{os.getpid()}.{threading.get_ident()}")
                try:
                    table = pa.Table.from_pylist(rows, schema=self._schema)
                    if path.exists():
                        try:
                            existing = pq.read_table(path)
                            table = pa.concat_tables([existing, table])
                        except (OSError, Exception) as read_exc:
                            self._quarantine_corrupt_file(path, read_exc)

                    pq.write_table(table, tmp_path, compression=self.compression)
                    os.replace(tmp_path, path)
                    written += len(rows)
                except (OSError, Exception) as write_exc:
                    logger.error("Failed to write LOB Parquet batch for %s: %s", path, write_exc, exc_info=True)
                    try:
                        tmp_path.unlink(missing_ok=True)
                    except OSError:
                        pass

            self.written_ticks += written
        return written


_GLOBAL_LOB_LOGGER: ParquetLOBLogger | None = None
_GLOBAL_LOB_HEALTH_MONITOR: LOBDepthHealthMonitor | None = None
_GLOBAL_LOB_LOCK = threading.RLock()


def _get_global_lob_health_monitor_unlocked() -> LOBDepthHealthMonitor:
    """Internal helper assuming caller already holds ``_GLOBAL_LOB_LOCK``."""
    global _GLOBAL_LOB_HEALTH_MONITOR
    if _GLOBAL_LOB_HEALTH_MONITOR is None:
        _GLOBAL_LOB_HEALTH_MONITOR = LOBDepthHealthMonitor()
    return _GLOBAL_LOB_HEALTH_MONITOR


def get_global_lob_health_monitor() -> LOBDepthHealthMonitor:
    """Return process-wide singleton LOBDepthHealthMonitor."""
    with _GLOBAL_LOB_LOCK:
        return _get_global_lob_health_monitor_unlocked()


def get_global_lob_logger() -> ParquetLOBLogger:
    """Return process-wide singleton ParquetLOBLogger (re-entrant lock safe)."""
    global _GLOBAL_LOB_LOGGER
    with _GLOBAL_LOB_LOCK:
        health_monitor = _get_global_lob_health_monitor_unlocked()
        if _GLOBAL_LOB_LOGGER is None:
            _GLOBAL_LOB_LOGGER = ParquetLOBLogger(health_monitor=health_monitor)
        return _GLOBAL_LOB_LOGGER

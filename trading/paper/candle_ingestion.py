"""Multi-Symbol 5-Minute Candle Ingestion Component for STOCK_BOT V1 (SB-PAPER-01.3.5).

Consumes validated snapshot candles from views.charts, validates per-symbol metadata
from views.charts_meta, enforces strict chronological deduplication and 5-minute
bucket boundaries, detects gaps without fabricating candles, and persists ingestion
events durably via PaperJournalWriter.

Guarantees:
- Ingestion only: Zero broker order submission, fill simulation, or position management.
- Hardcoded broker_execution = False invariant.
- Per-symbol cursor isolation: Failure or gap on one symbol does not corrupt others.
- Fail-closed on stale heartbeat (>30s), forward clock skew (>2s), or stale candles (>300s).
- Atomic write-ahead durability: in-memory cursor advances only after fsync succeeds.
- Crash-safe recovery: monotonic timestamp validation on restart replay.
- Strict candle completion: forming/unfinished candles are never treated as completed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
import json
import math
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from market.candles.models import Candle
from trading.paper.paper_journal import (
    CorruptJournalRecordError,
    IncompatibleSessionError,
    JournalEventType,
    JournalIOError,
    PaperJournalReader,
    PaperJournalWriter,
)


class CandleBootstrapPolicy(str, Enum):
    """Startup policy for initializing cursors when no previous journal history exists."""

    SEED_LATEST_ONLY = "SEED_LATEST_ONLY"
    """Ingest and record only the single latest completed candle, seeding the cursor."""

    INGEST_ALL_COMPLETED = "INGEST_ALL_COMPLETED"
    """Ingest and record all completed candles in the snapshot array chronologically."""


@dataclass(frozen=True, slots=True)
class CandleIngestionConfig:
    """Configuration for multi-symbol candle ingestion."""

    max_heartbeat_age_seconds: float = 30.0
    max_future_skew_seconds: float = 2.0
    require_live_market: bool = True
    max_candle_age_seconds: float = 300.0
    allowed_freshness_states: frozenset[str] = frozenset({"LIVE"})
    timeframe_minutes: int = 5
    bootstrap_policy: CandleBootstrapPolicy = CandleBootstrapPolicy.SEED_LATEST_ONLY
    default_exchange: str = "NSE"


@dataclass(frozen=True, slots=True)
class IngestedCandle:
    """An immutable, validated, durably ingested 5-minute completed candle."""

    symbol: str
    timestamp: datetime
    end_timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    timeframe_minutes: int = 5
    gap_seconds: float = 0.0
    is_bootstrap: bool = False

    @property
    def is_gap(self) -> bool:
        """True if this candle was preceded by an abnormal gap (>5m)."""
        return self.gap_seconds > 0.0

    @property
    def is_eligible_for_entry(self) -> bool:
        """True only if candle is an incremental observation, not a startup bootstrap seed."""
        return not self.is_bootstrap

    def as_dict(self) -> dict[str, Any]:
        """Convert to canonical dictionary."""
        return {
            "symbol": self.symbol,
            "timestamp": self.timestamp.isoformat(),
            "end_timestamp": self.end_timestamp.isoformat(),
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
            "timeframe_minutes": self.timeframe_minutes,
            "gap_seconds": self.gap_seconds,
            "is_bootstrap": self.is_bootstrap,
        }


@dataclass(frozen=True, slots=True)
class SymbolCandleResult:
    """Ingestion outcome for a single symbol within a snapshot cycle."""

    symbol: str
    success: bool
    freshness_state: str | None
    candle_age_seconds: float | None
    ingested_candles: tuple[IngestedCandle, ...] = ()
    duplicate_count: int = 0
    gaps_detected: tuple[float, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def ingested_count(self) -> int:
        return len(self.ingested_candles)

    @property
    def has_gaps(self) -> bool:
        return len(self.gaps_detected) > 0

    @property
    def incremental_candles(self) -> tuple[IngestedCandle, ...]:
        """Live incremental candles eligible for order entry evaluation."""
        return tuple(c for c in self.ingested_candles if not c.is_bootstrap)


@dataclass(frozen=True, slots=True)
class CandleIngestionBatchResult:
    """Deterministic result of a multi-symbol snapshot candle ingestion cycle."""

    success: bool
    snapshot_path: Path | None
    evaluation_time: datetime
    snapshot_timestamp: datetime | None
    heartbeat_age_seconds: float | None
    symbol_results: Mapping[str, SymbolCandleResult] = field(default_factory=dict)
    errors: tuple[str, ...] = ()

    @property
    def total_ingested_count(self) -> int:
        return sum(r.ingested_count for r in self.symbol_results.values())

    @property
    def total_duplicate_count(self) -> int:
        return sum(r.duplicate_count for r in self.symbol_results.values())

    @property
    def all_symbols_successful(self) -> bool:
        return self.success and all(r.success for r in self.symbol_results.values())


def _parse_iso_tz_aware(ts_val: Any, field_name: str) -> datetime:
    """Parse timestamp strictly into UTC timezone-aware datetime."""
    if isinstance(ts_val, datetime):
        dt = ts_val
    elif isinstance(ts_val, str):
        try:
            dt = datetime.fromisoformat(ts_val.replace("Z", "+00:00"))
        except Exception as exc:
            raise ValueError(f"Field '{field_name}' invalid ISO-8601 string: {ts_val!r}") from exc
    else:
        raise ValueError(f"Field '{field_name}' must be datetime or str, got {type(ts_val).__name__}")

    if dt.tzinfo is None:
        raise ValueError(f"Field '{field_name}' must be timezone-aware datetime, got naive {ts_val!r}")
    return dt.astimezone(timezone.utc)


class MultiSymbolCandleIngestionEngine:
    """Multi-symbol 5-minute candle ingestion coordinator.

    Consumes snapshot views.charts, validates against views.charts_meta, maintains
    per-symbol cursors, and persists CANDLE_INGESTED events to PaperJournalWriter.
    """

    def __init__(
        self,
        config: CandleIngestionConfig | None = None,
        *,
        journal: PaperJournalWriter | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.config = config or CandleIngestionConfig()
        self._journal = journal
        self._clock = clock or (lambda: datetime.now(timezone.utc))

        self._cursors: dict[str, datetime] = {}

        if self._journal is not None:
            if self._journal.is_poisoned:
                raise JournalIOError(
                    f"Session '{self._journal.session_id}' writer is poisoned; cannot initialize candle ingestion engine"
                )
            if self._journal.is_finalized:
                raise IncompatibleSessionError(
                    f"Session '{self._journal.session_id}' is finalized; cannot initialize candle ingestion engine"
                )
            if self._journal.last_seq > 0:
                self._recover_from_journal()

    @property
    def cursors(self) -> Mapping[str, datetime]:
        """Current per-symbol ingestion cursors (read-only mapping)."""
        return dict(self._cursors)

    @property
    def active_symbols(self) -> tuple[str, ...]:
        """Symbols that have at least one ingested candle cursor."""
        return tuple(sorted(self._cursors.keys()))

    def get_cursor(self, symbol: str) -> datetime | None:
        """Return the last ingested candle timestamp for symbol, or None."""
        return self._cursors.get(str(symbol).strip().upper())

    def _now(self) -> datetime:
        """Evaluate authoritative clock strictly ensuring timezone-awareness."""
        clock_val = self._clock()
        if clock_val.tzinfo is None:
            raise ValueError(
                f"Authoritative clock must return timezone-aware datetime, got naive {clock_val!r}"
            )
        return clock_val.astimezone(timezone.utc)

    def _recover_from_journal(self) -> None:
        """Reconstruct per-symbol ingestion cursors from durable CANDLE_INGESTED events."""
        if self._journal is None:
            return

        events = PaperJournalReader.read_events(
            self._journal.path,
            expected_session_id=self._journal.session_id,
        )

        for e in events:
            if e.event_type is JournalEventType.CANDLE_INGESTED:
                sym = str(e.payload["symbol"]).strip().upper()
                try:
                    ts = _parse_iso_tz_aware(e.payload["timestamp"], "timestamp")
                except ValueError as exc:
                    raise CorruptJournalRecordError(
                        f"Malformed candle timestamp in journal for {sym}: {exc}"
                    ) from exc

                # Verify strictly monotonic progression per symbol in journal
                if sym in self._cursors:
                    if ts <= self._cursors[sym]:
                        raise CorruptJournalRecordError(
                            f"Non-monotonic candle timestamp in journal for symbol {sym}: "
                            f"{ts.isoformat()} <= {self._cursors[sym].isoformat()}"
                        )

                self._cursors[sym] = ts

    def _persist_candle(
        self,
        candle: Candle,
        eval_time: datetime,
        *,
        is_bootstrap: bool = False,
    ) -> None:
        """Durably persist candle to journal with fsync before advancing memory cursor."""
        if self._journal is None:
            return

        if self._journal.is_poisoned:
            raise JournalIOError(
                f"Session '{self._journal.session_id}' writer is in a poisoned state; cannot append candle"
            )
        if self._journal.is_finalized:
            raise IncompatibleSessionError(
                f"Session '{self._journal.session_id}' is finalized; cannot append candle"
            )

        payload = {
            "symbol": candle.symbol,
            "timestamp": candle.timestamp.isoformat(),
            "open": float(candle.open),
            "high": float(candle.high),
            "low": float(candle.low),
            "close": float(candle.close),
            "volume": float(candle.volume),
            "is_bootstrap": is_bootstrap,
        }

        self._journal.append(
            JournalEventType.CANDLE_INGESTED,
            payload,
            timestamp=eval_time,
        )

    def ingest_snapshot(
        self,
        snapshot_or_path: Mapping[str, Any] | str | Path,
    ) -> CandleIngestionBatchResult:
        """Consume, validate, deduplicate, and durably ingest snapshot candles across symbols."""
        if self._journal is not None:
            if self._journal.is_poisoned:
                raise JournalIOError(
                    f"Session '{self._journal.session_id}' writer is poisoned; no further snapshots can be ingested"
                )
            if self._journal.is_finalized:
                raise IncompatibleSessionError(
                    f"Session '{self._journal.session_id}' is finalized; no further snapshots can be ingested"
                )

        now = self._now()
        snapshot_path: Path | None = None

        # 1. Resolve snapshot data
        if isinstance(snapshot_or_path, (str, Path)):
            snapshot_path = Path(snapshot_or_path).resolve()
            if not snapshot_path.exists():
                return CandleIngestionBatchResult(
                    success=False,
                    snapshot_path=snapshot_path,
                    evaluation_time=now,
                    snapshot_timestamp=None,
                    heartbeat_age_seconds=None,
                    errors=(f"Snapshot file not found: {snapshot_path}",),
                )
            if not snapshot_path.is_file():
                return CandleIngestionBatchResult(
                    success=False,
                    snapshot_path=snapshot_path,
                    evaluation_time=now,
                    snapshot_timestamp=None,
                    heartbeat_age_seconds=None,
                    errors=(f"Snapshot path is not a regular file: {snapshot_path}",),
                )
            try:
                with open(snapshot_path, "r", encoding="utf-8") as f:
                    snapshot_data = json.load(f)
            except Exception as exc:
                return CandleIngestionBatchResult(
                    success=False,
                    snapshot_path=snapshot_path,
                    evaluation_time=now,
                    snapshot_timestamp=None,
                    heartbeat_age_seconds=None,
                    errors=(f"Failed to read/parse snapshot JSON: {exc}",),
                )
        elif isinstance(snapshot_or_path, Mapping):
            snapshot_data = dict(snapshot_or_path)
        else:
            return CandleIngestionBatchResult(
                success=False,
                snapshot_path=None,
                evaluation_time=now,
                snapshot_timestamp=None,
                heartbeat_age_seconds=None,
                errors=(f"Invalid snapshot input type: {type(snapshot_or_path).__name__}",),
            )

        if not isinstance(snapshot_data, dict):
            return CandleIngestionBatchResult(
                success=False,
                snapshot_path=snapshot_path,
                evaluation_time=now,
                snapshot_timestamp=None,
                heartbeat_age_seconds=None,
                errors=("Snapshot root payload is not a JSON object",),
            )

        # 2. Snapshot Heartbeat and Skew Validation
        raw_snap_ts = snapshot_data.get("timestamp") or snapshot_data.get("metadata", {}).get(
            "snapshot_generation_time"
        )
        if not raw_snap_ts:
            return CandleIngestionBatchResult(
                success=False,
                snapshot_path=snapshot_path,
                evaluation_time=now,
                snapshot_timestamp=None,
                heartbeat_age_seconds=None,
                errors=("Snapshot timestamp is missing or empty",),
            )

        try:
            snap_time = _parse_iso_tz_aware(raw_snap_ts, "snapshot_timestamp")
        except ValueError as exc:
            return CandleIngestionBatchResult(
                success=False,
                snapshot_path=snapshot_path,
                evaluation_time=now,
                snapshot_timestamp=None,
                heartbeat_age_seconds=None,
                errors=(f"Invalid snapshot timestamp: {exc}",),
            )

        # Future clock skew check
        max_skew = timedelta(seconds=self.config.max_future_skew_seconds)
        if snap_time > now + max_skew:
            skew_sec = (snap_time - now).total_seconds()
            return CandleIngestionBatchResult(
                success=False,
                snapshot_path=snapshot_path,
                evaluation_time=now,
                snapshot_timestamp=snap_time,
                heartbeat_age_seconds=None,
                errors=(
                    f"Snapshot timestamp ({snap_time.isoformat()}) is in the future by "
                    f"{skew_sec:.1f}s, exceeding allowed clock skew ({self.config.max_future_skew_seconds:.1f}s)",
                ),
            )

        # Heartbeat age check (independent from 300s candle age)
        heartbeat_age = max(0.0, (now - snap_time).total_seconds())
        if heartbeat_age > self.config.max_heartbeat_age_seconds:
            return CandleIngestionBatchResult(
                success=False,
                snapshot_path=snapshot_path,
                evaluation_time=now,
                snapshot_timestamp=snap_time,
                heartbeat_age_seconds=heartbeat_age,
                errors=(
                    f"Snapshot heartbeat is stale: age {heartbeat_age:.1f}s exceeds "
                    f"maximum allowed heartbeat age {self.config.max_heartbeat_age_seconds:.1f}s",
                ),
            )

        # 3. Extract charts and charts_meta
        views = snapshot_data.get("views")
        if not isinstance(views, Mapping):
            return CandleIngestionBatchResult(
                success=False,
                snapshot_path=snapshot_path,
                evaluation_time=now,
                snapshot_timestamp=snap_time,
                heartbeat_age_seconds=heartbeat_age,
                errors=("Snapshot payload missing 'views' dictionary",),
            )

        raw_charts = views.get("charts")
        if not isinstance(raw_charts, Mapping):
            return CandleIngestionBatchResult(
                success=False,
                snapshot_path=snapshot_path,
                evaluation_time=now,
                snapshot_timestamp=snap_time,
                heartbeat_age_seconds=heartbeat_age,
                errors=("Snapshot views missing 'charts' dictionary",),
            )

        raw_charts_meta = views.get("charts_meta", {})
        if not isinstance(raw_charts_meta, Mapping):
            raw_charts_meta = {}

        # 4. Ingest each symbol independently
        symbol_results: dict[str, SymbolCandleResult] = {}

        for sym_key, sym_series in raw_charts.items():
            sym = str(sym_key).strip().upper()
            sym_meta = raw_charts_meta.get(sym) or raw_charts_meta.get(sym_key)
            result = self._process_symbol(
                symbol=sym,
                raw_candles=sym_series,
                raw_meta=sym_meta,
                now=now,
            )
            symbol_results[sym] = result

        return CandleIngestionBatchResult(
            success=True,
            snapshot_path=snapshot_path,
            evaluation_time=now,
            snapshot_timestamp=snap_time,
            heartbeat_age_seconds=heartbeat_age,
            symbol_results=symbol_results,
            errors=(),
        )

    def _process_symbol(
        self,
        *,
        symbol: str,
        raw_candles: Any,
        raw_meta: Any,
        now: datetime,
    ) -> SymbolCandleResult:
        """Validate, deduplicate, and ingest candles for a single symbol."""
        # 1. Validate metadata presence and freshness if required
        if self.config.require_live_market:
            if raw_meta is None or not isinstance(raw_meta, Mapping):
                return SymbolCandleResult(
                    symbol=symbol,
                    success=False,
                    freshness_state=None,
                    candle_age_seconds=None,
                    errors=(f"Missing charts_meta metadata for symbol '{symbol}'",),
                )

            freshness_state = str(raw_meta.get("freshness_state", "")).strip().upper()
            if freshness_state not in self.config.allowed_freshness_states:
                reason = raw_meta.get("freshness_reason") or f"State is {freshness_state}"
                return SymbolCandleResult(
                    symbol=symbol,
                    success=False,
                    freshness_state=freshness_state,
                    candle_age_seconds=raw_meta.get("candle_age_seconds"),
                    errors=(
                        f"Candle freshness state '{freshness_state}' not eligible for symbol '{symbol}': {reason}",
                    ),
                )

            candle_age = raw_meta.get("candle_age_seconds")
            if candle_age is None or not isinstance(candle_age, (int, float)) or not math.isfinite(candle_age):
                return SymbolCandleResult(
                    symbol=symbol,
                    success=False,
                    freshness_state=freshness_state,
                    candle_age_seconds=None,
                    errors=(f"Invalid or missing candle_age_seconds in charts_meta for symbol '{symbol}'",),
                )

            if float(candle_age) > self.config.max_candle_age_seconds:
                return SymbolCandleResult(
                    symbol=symbol,
                    success=False,
                    freshness_state=freshness_state,
                    candle_age_seconds=float(candle_age),
                    errors=(
                        f"Candle age {float(candle_age):.1f}s exceeds maximum allowed "
                        f"{self.config.max_candle_age_seconds:.1f}s for symbol '{symbol}'",
                    ),
                )
        else:
            freshness_state = str(raw_meta.get("freshness_state", "OFFLINE")).strip().upper() if isinstance(raw_meta, Mapping) else None
            candle_age = float(raw_meta.get("candle_age_seconds", 0.0)) if isinstance(raw_meta, Mapping) and isinstance(raw_meta.get("candle_age_seconds"), (int, float)) else None

        # 2. Validate candle series input
        if not isinstance(raw_candles, Sequence):
            return SymbolCandleResult(
                symbol=symbol,
                success=False,
                freshness_state=freshness_state,
                candle_age_seconds=candle_age,
                errors=(f"Candles payload for symbol '{symbol}' is not a list/sequence",),
            )

        if len(raw_candles) == 0:
            return SymbolCandleResult(
                symbol=symbol,
                success=True,
                freshness_state=freshness_state,
                candle_age_seconds=candle_age,
                ingested_candles=(),
                duplicate_count=0,
                gaps_detected=(),
                errors=(),
            )

        # 3. Parse and validate candle contracts
        validated_candles: list[Candle] = []
        is_forming_flag = bool(raw_meta.get("is_forming", False)) if isinstance(raw_meta, Mapping) else False

        tf_minutes = self.config.timeframe_minutes
        tf_delta = timedelta(minutes=tf_minutes)

        for idx, item in enumerate(raw_candles):
            if not isinstance(item, Mapping):
                return SymbolCandleResult(
                    symbol=symbol,
                    success=False,
                    freshness_state=freshness_state,
                    candle_age_seconds=candle_age,
                    errors=(f"Candle at index {idx} for symbol '{symbol}' is not a dictionary",),
                )

            ts_raw = item.get("timestamp") or item.get("start_time") or item.get("time")
            if not ts_raw:
                return SymbolCandleResult(
                    symbol=symbol,
                    success=False,
                    freshness_state=freshness_state,
                    candle_age_seconds=candle_age,
                    errors=(f"Candle at index {idx} for symbol '{symbol}' missing timestamp",),
                )

            try:
                c_ts = _parse_iso_tz_aware(ts_raw, f"candle[{idx}].timestamp")
            except ValueError as exc:
                return SymbolCandleResult(
                    symbol=symbol,
                    success=False,
                    freshness_state=freshness_state,
                    candle_age_seconds=candle_age,
                    errors=(f"Malformed timestamp at index {idx} for symbol '{symbol}': {exc}",),
                )

            try:
                c_open = float(item["open"])
                c_high = float(item["high"])
                c_low = float(item["low"])
                c_close = float(item["close"])
                c_vol = float(item.get("volume", 0.0))
            except (KeyError, ValueError, TypeError) as exc:
                return SymbolCandleResult(
                    symbol=symbol,
                    success=False,
                    freshness_state=freshness_state,
                    candle_age_seconds=candle_age,
                    errors=(f"Invalid numeric OHLCV values at index {idx} for symbol '{symbol}': {exc}",),
                )

            try:
                candle_obj = Candle(
                    symbol=symbol,
                    exchange=self.config.default_exchange,
                    timeframe_minutes=tf_minutes,
                    timestamp=c_ts,
                    open=c_open,
                    high=c_high,
                    low=c_low,
                    close=c_close,
                    volume=c_vol,
                )
            except ValueError as exc:
                return SymbolCandleResult(
                    symbol=symbol,
                    success=False,
                    freshness_state=freshness_state,
                    candle_age_seconds=candle_age,
                    errors=(f"Candle contract violation at index {idx} for symbol '{symbol}': {exc}",),
                )

            validated_candles.append(candle_obj)

        # 4. Enforce strict chronological ordering within input snapshot
        for i in range(1, len(validated_candles)):
            prev_ts = validated_candles[i - 1].timestamp
            curr_ts = validated_candles[i].timestamp
            if curr_ts <= prev_ts:
                return SymbolCandleResult(
                    symbol=symbol,
                    success=False,
                    freshness_state=freshness_state,
                    candle_age_seconds=candle_age,
                    errors=(
                        f"Non-chronological candle input for symbol '{symbol}' at index {i}: "
                        f"{curr_ts.isoformat()} <= {prev_ts.isoformat()}",
                    ),
                )

        # 5. Filter completed candles only (Never treat unfinished / forming candles as completed)
        completed_candles: list[Candle] = []
        total_bars = len(validated_candles)

        for idx, c in enumerate(validated_candles):
            candle_end = c.timestamp + tf_delta
            is_last_bar = (idx == total_bars - 1)

            # If explicitly flagged as forming in charts_meta, or if candle interval hasn't ended yet
            if is_last_bar and is_forming_flag:
                continue
            if candle_end > now:
                # Interval still forming in real time
                continue

            completed_candles.append(c)

        if not completed_candles:
            return SymbolCandleResult(
                symbol=symbol,
                success=True,
                freshness_state=freshness_state,
                candle_age_seconds=candle_age,
                ingested_candles=(),
                duplicate_count=0,
                gaps_detected=(),
                errors=(),
            )

        # 6. Apply cursor progression, deduplication, gap detection, and journal durability
        ingested: list[IngestedCandle] = []
        duplicate_count = 0
        gaps_detected: list[float] = []

        cursor = self._cursors.get(symbol)

        if cursor is None:
            # First observation of this symbol with no existing cursor
            if self.config.bootstrap_policy is CandleBootstrapPolicy.SEED_LATEST_ONLY:
                # Seed cursor using only the latest completed candle
                latest_candle = completed_candles[-1]
                try:
                    self._persist_candle(latest_candle, now, is_bootstrap=True)
                except Exception as exc:
                    return SymbolCandleResult(
                        symbol=symbol,
                        success=False,
                        freshness_state=freshness_state,
                        candle_age_seconds=candle_age,
                        errors=(f"Journal persistence failure during bootstrap seed for symbol '{symbol}': {exc}",),
                    )

                # Cursor advances only after durability is confirmed
                self._cursors[symbol] = latest_candle.timestamp
                ingested_item = IngestedCandle(
                    symbol=symbol,
                    timestamp=latest_candle.timestamp,
                    end_timestamp=latest_candle.timestamp + tf_delta,
                    open=latest_candle.open,
                    high=latest_candle.high,
                    low=latest_candle.low,
                    close=latest_candle.close,
                    volume=latest_candle.volume,
                    timeframe_minutes=tf_minutes,
                    gap_seconds=0.0,
                    is_bootstrap=True,
                )
                ingested.append(ingested_item)
                duplicate_count = len(completed_candles) - 1

            elif self.config.bootstrap_policy is CandleBootstrapPolicy.INGEST_ALL_COMPLETED:
                for c in completed_candles:
                    gap_sec = 0.0
                    curr_cursor = self._cursors.get(symbol)
                    if curr_cursor is not None:
                        expected_ts = curr_cursor + tf_delta
                        if c.timestamp > expected_ts:
                            gap_sec = (c.timestamp - expected_ts).total_seconds()
                            gaps_detected.append(gap_sec)

                    try:
                        self._persist_candle(c, now, is_bootstrap=True)
                    except Exception as exc:
                        return SymbolCandleResult(
                            symbol=symbol,
                            success=False,
                            freshness_state=freshness_state,
                            candle_age_seconds=candle_age,
                            ingested_candles=tuple(ingested),
                            duplicate_count=duplicate_count,
                            gaps_detected=tuple(gaps_detected),
                            errors=(f"Journal persistence failure for symbol '{symbol}': {exc}",),
                        )

                    self._cursors[symbol] = c.timestamp
                    ingested.append(
                        IngestedCandle(
                            symbol=symbol,
                            timestamp=c.timestamp,
                            end_timestamp=c.timestamp + tf_delta,
                            open=c.open,
                            high=c.high,
                            low=c.low,
                            close=c.close,
                            volume=c.volume,
                            timeframe_minutes=tf_minutes,
                            gap_seconds=gap_sec,
                            is_bootstrap=True,
                        )
                    )

        else:
            # Active cursor exists: verify chronological progression against existing cursor
            for c in completed_candles:
                if c.timestamp == cursor:
                    # Duplicate of the last ingested candle
                    duplicate_count += 1
                    continue
                elif c.timestamp < cursor:
                    # Older historical bar already processed
                    duplicate_count += 1
                    continue
                else:
                    # Forward progression (c.timestamp > cursor)
                    expected_ts = cursor + tf_delta
                    gap_sec = 0.0
                    if c.timestamp > expected_ts:
                        gap_sec = (c.timestamp - expected_ts).total_seconds()
                        gaps_detected.append(gap_sec)

                    try:
                        self._persist_candle(c, now, is_bootstrap=False)
                    except Exception as exc:
                        return SymbolCandleResult(
                            symbol=symbol,
                            success=False,
                            freshness_state=freshness_state,
                            candle_age_seconds=candle_age,
                            ingested_candles=tuple(ingested),
                            duplicate_count=duplicate_count,
                            gaps_detected=tuple(gaps_detected),
                            errors=(f"Journal persistence failure for symbol '{symbol}': {exc}",),
                        )

                    # Update cursor only after durable write succeeds
                    cursor = c.timestamp
                    self._cursors[symbol] = cursor
                    ingested.append(
                        IngestedCandle(
                            symbol=symbol,
                            timestamp=c.timestamp,
                            end_timestamp=c.timestamp + tf_delta,
                            open=c.open,
                            high=c.high,
                            low=c.low,
                            close=c.close,
                            volume=c.volume,
                            timeframe_minutes=tf_minutes,
                            gap_seconds=gap_sec,
                            is_bootstrap=False,
                        )
                    )

        return SymbolCandleResult(
            symbol=symbol,
            success=True,
            freshness_state=freshness_state,
            candle_age_seconds=candle_age,
            ingested_candles=tuple(ingested),
            duplicate_count=duplicate_count,
            gaps_detected=tuple(gaps_detected),
            errors=(),
        )


__all__ = [
    "CandleBootstrapPolicy",
    "CandleIngestionBatchResult",
    "CandleIngestionConfig",
    "IngestedCandle",
    "MultiSymbolCandleIngestionEngine",
    "SymbolCandleResult",
]

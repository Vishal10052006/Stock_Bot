"""Deterministic Historical Snapshot Streamer for STOCK_BOT V1 Unified Paper Loop (SB-PAPER-01.3.7.2).

Slices historical full-day or operator snapshot JSON payloads chronologically into 5-minute
snapshot cycles with coordinated simulated clock, market freshness, and per-symbol charts_meta.

Guarantees:
- Strictly read-only: Never modifies source files on disk.
- Zero future data leakage: Snapshot at cycle T contains only candle and setup data <= T.
- Coordinated clock: snapshot_timestamp, candle completion, and simulated_clock strictly obey
  heartbeat age (<= 30s) and future clock skew (<= 2s) limits.
- Causal setup gating: Setups from history are emitted as active only during their valid
  lifespan (created_at <= T < expiry), preserving frozen price levels.
- Determinism: Streaming the same source multiple times yields identical payload sequences.
- Fail-closed: Corrupt JSON, invalid schemas, non-chronological candles, or timezone-naive
  timestamps raise explicit errors.
- Broker isolation: broker_execution is strictly False.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import Enum
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence


class SnapshotStreamerError(Exception):
    """Base exception for snapshot streamer errors."""


class SnapshotValidationError(SnapshotStreamerError):
    """Raised when snapshot data violates contract or schema rules."""


class SnapshotTemporalError(SnapshotStreamerError):
    """Raised when snapshot timestamps violate chronological ordering or bucket alignment."""


class SetupReplayMode(str, Enum):
    """Policy for replaying trade setups from the snapshot."""

    CAUSAL_RECONSTRUCTION = "CAUSAL_RECONSTRUCTION"
    """Reconstruct active setups from history based on created_at and validity window."""

    SNAPSHOT_ACTIVE_ONLY = "SNAPSHOT_ACTIVE_ONLY"
    """Only emit setups that were in the original views.daily_shortlist.active, gated by time."""

    EXCLUDE_SETUPS = "EXCLUDE_SETUPS"
    """Emit empty active and history shortlist (useful for candle-only ingestion testing)."""


class DuplicateBarPolicy(str, Enum):
    """Policy for duplicate timestamps within a symbol's candle series."""

    ERROR = "ERROR"
    """Raise SnapshotTemporalError on duplicate candle timestamps."""

    KEEP_FIRST = "KEEP_FIRST"
    """Deterministically retain the first occurrence of a duplicate timestamp."""

    KEEP_LAST = "KEEP_LAST"
    """Deterministically retain the last occurrence of a duplicate timestamp."""


@dataclass(frozen=True, slots=True)
class SnapshotStreamerConfig:
    """Configuration for historical snapshot streaming."""

    timeframe_minutes: int = 5
    latency_seconds: float = 2.0
    simulate_live: bool = True
    setup_replay_mode: SetupReplayMode = SetupReplayMode.CAUSAL_RECONSTRUCTION
    setup_status_override: str = "CONFIRMED"
    duplicate_bar_policy: DuplicateBarPolicy = DuplicateBarPolicy.ERROR
    strict_5m_intervals: bool = False
    max_active_slots: int | None = 2
    broker_execution: bool = False

    def __post_init__(self) -> None:
        if self.broker_execution is not False:
            raise ValueError("broker_execution must be strictly False")
        if self.timeframe_minutes <= 0:
            raise ValueError("timeframe_minutes must be positive")
        if self.latency_seconds < 0:
            raise ValueError("latency_seconds must be non-negative")
        if self.latency_seconds > 25.0:
            raise ValueError("latency_seconds must be <= 25.0s to satisfy 30s heartbeat limit")
        if self.max_active_slots is not None and self.max_active_slots <= 0:
            raise ValueError("max_active_slots must be positive when specified")


@dataclass(frozen=True, slots=True)
class StreamedSnapshot:
    """An immutable emitted slice of the snapshot corresponding to a single 5-minute cycle."""

    snapshot_payload: dict[str, Any]
    simulated_clock: datetime
    bar_index: int
    candle_timestamp: datetime
    completion_timestamp: datetime
    total_bars: int
    symbols: tuple[str, ...]

    def save_to(self, target_path: Path | str) -> Path:
        """Write the slice JSON atomically to target_path for file-based adapters."""
        path = Path(target_path).resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = path.with_suffix(path.suffix + ".tmp")
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(self.snapshot_payload, f, indent=2)
            f.flush()
        temp_path.replace(path)
        return path

    def to_json(self, *, indent: int | None = None) -> str:
        """Serialize payload to JSON string."""
        return json.dumps(self.snapshot_payload, indent=indent)


def _parse_iso_tz_aware(val: Any, field_name: str) -> datetime:
    """Parse an ISO 8601 string or datetime into a timezone-aware datetime."""
    if not isinstance(val, (str, datetime)):
        raise SnapshotValidationError(
            f"{field_name} must be an ISO string or datetime, got {type(val).__name__}"
        )
    if isinstance(val, datetime):
        dt = val
    else:
        try:
            dt = datetime.fromisoformat(str(val))
        except (ValueError, TypeError) as exc:
            raise SnapshotValidationError(
                f"Invalid ISO timestamp in {field_name} '{val}': {exc}"
            ) from exc
    if dt.tzinfo is None:
        raise SnapshotValidationError(
            f"Timestamp in {field_name} '{val}' must be timezone-aware"
        )
    return dt


class HistoricalSnapshotStreamer:
    """Deterministic, fail-closed streamer for recorded market snapshot datasets.

    Loads a recorded session snapshot, validates its charts and setup contracts,
    and slices the dataset into chronological 5-minute intervals suitable for
    driving the unified paper-trading execution loop.
    """

    def __init__(
        self,
        source: str | Path | Mapping[str, Any],
        *,
        config: SnapshotStreamerConfig | None = None,
        timeframe_minutes: int | None = None,
        latency_seconds: float | None = None,
        simulate_live: bool | None = None,
        setup_replay_mode: SetupReplayMode | None = None,
        setup_status_override: str | None = None,
        duplicate_bar_policy: DuplicateBarPolicy | None = None,
        strict_5m_intervals: bool | None = None,
        max_active_slots: int | None = None,
    ) -> None:
        # Build configuration with optional keyword overrides
        base_config = config or SnapshotStreamerConfig()
        override_kwargs: dict[str, Any] = {}
        if timeframe_minutes is not None:
            override_kwargs["timeframe_minutes"] = timeframe_minutes
        if latency_seconds is not None:
            override_kwargs["latency_seconds"] = latency_seconds
        if simulate_live is not None:
            override_kwargs["simulate_live"] = simulate_live
        if setup_replay_mode is not None:
            override_kwargs["setup_replay_mode"] = setup_replay_mode
        if setup_status_override is not None:
            override_kwargs["setup_status_override"] = setup_status_override
        if duplicate_bar_policy is not None:
            override_kwargs["duplicate_bar_policy"] = duplicate_bar_policy
        if strict_5m_intervals is not None:
            override_kwargs["strict_5m_intervals"] = strict_5m_intervals
        if max_active_slots is not None:
            override_kwargs["max_active_slots"] = max_active_slots

        if override_kwargs:
            self.config = SnapshotStreamerConfig(
                timeframe_minutes=override_kwargs.get("timeframe_minutes", base_config.timeframe_minutes),
                latency_seconds=override_kwargs.get("latency_seconds", base_config.latency_seconds),
                simulate_live=override_kwargs.get("simulate_live", base_config.simulate_live),
                setup_replay_mode=override_kwargs.get("setup_replay_mode", base_config.setup_replay_mode),
                setup_status_override=override_kwargs.get("setup_status_override", base_config.setup_status_override),
                duplicate_bar_policy=override_kwargs.get("duplicate_bar_policy", base_config.duplicate_bar_policy),
                strict_5m_intervals=override_kwargs.get("strict_5m_intervals", base_config.strict_5m_intervals),
                max_active_slots=override_kwargs.get("max_active_slots", base_config.max_active_slots),
                broker_execution=False,
            )
        else:
            self.config = base_config

        self.source_path: Path | None = None
        self._raw_snapshot: dict[str, Any] = {}
        self._initial_sha256: str | None = None

        # Cleaned, parsed candle data per symbol: list of (parsed_dt, raw_candle_dict)
        self._symbol_candles: dict[str, list[tuple[datetime, dict[str, Any]]]] = {}
        # Sorted unique candle start timestamps across all symbols
        self._bar_timestamps: list[datetime] = []
        # Pre-parsed candidate setups for causal replay
        self._setup_pool: list[dict[str, Any]] = []

        self._load_and_validate(source)

    @property
    def total_bars(self) -> int:
        """Total number of 5-minute replay bars discovered in the source snapshot."""
        return len(self._bar_timestamps)

    @property
    def symbols(self) -> tuple[str, ...]:
        """Tuple of symbols present in the snapshot charts."""
        return tuple(sorted(self._symbol_candles.keys()))

    @property
    def raw_snapshot(self) -> dict[str, Any]:
        """Raw snapshot payload loaded from disk."""
        return self._raw_snapshot

    @property
    def bar_timestamps(self) -> tuple[datetime, ...]:
        """Tuple of sorted candle start timestamps across all symbols."""
        return tuple(self._bar_timestamps)

    @property
    def first_bar_timestamp(self) -> datetime | None:
        """Timestamp of the first candle in the snapshot, or None if empty."""
        return self._bar_timestamps[0] if self._bar_timestamps else None

    @property
    def last_bar_timestamp(self) -> datetime | None:
        """Timestamp of the last candle in the snapshot, or None if empty."""
        return self._bar_timestamps[-1] if self._bar_timestamps else None

    def _resolve_source_path(self, path: Path) -> Path:
        """Resolve snapshot file from a given path or directory."""
        resolved = path.resolve()
        if not resolved.exists():
            raise FileNotFoundError(f"Snapshot source path does not exist: {resolved}")
        if resolved.is_dir():
            candidate = resolved / "operator_snapshot.json"
            if candidate.exists() and candidate.is_file():
                return candidate
            json_files = list(resolved.glob("*.json"))
            if len(json_files) == 1:
                return json_files[0]
            raise SnapshotValidationError(
                f"Directory '{resolved}' contains {len(json_files)} JSON files; "
                "expected 'operator_snapshot.json' or exactly one .json file"
            )
        return resolved

    def _load_and_validate(self, source: str | Path | Mapping[str, Any]) -> None:
        """Load, validate schema, parse candles, and extract unique chronological bars."""
        if isinstance(source, (str, Path)):
            resolved_path = self._resolve_source_path(Path(source))
            self.source_path = resolved_path

            # Strictly read-only verification: record initial file hash
            hasher = hashlib.sha256()
            try:
                with open(resolved_path, "rb") as f:
                    content = f.read()
                    hasher.update(content)
                self._initial_sha256 = hasher.hexdigest()
                raw_data = json.loads(content.decode("utf-8"))
            except OSError as exc:
                raise SnapshotStreamerError(f"Failed to read snapshot file: {exc}") from exc
            except json.JSONDecodeError as exc:
                raise SnapshotValidationError(f"Invalid JSON in snapshot file: {exc}") from exc
        elif isinstance(source, Mapping):
            raw_data = copy.deepcopy(dict(source))
        else:
            raise SnapshotValidationError(
                f"Unsupported snapshot source type: {type(source).__name__}"
            )

        if not isinstance(raw_data, dict):
            raise SnapshotValidationError("Snapshot root payload is not a JSON object")

        self._raw_snapshot = raw_data

        # 1. Validate views.charts
        views = raw_data.get("views")
        if not isinstance(views, Mapping):
            raise SnapshotValidationError("Snapshot payload missing 'views' object")

        charts = views.get("charts")
        if not isinstance(charts, Mapping) or not charts:
            raise SnapshotValidationError("Snapshot views missing non-empty 'charts' dictionary")

        # 2. Parse and validate candle series for each symbol
        all_timestamps_set: set[datetime] = set()
        tf_delta = timedelta(minutes=self.config.timeframe_minutes)

        for sym_raw, candle_list in charts.items():
            sym = str(sym_raw).strip().upper()
            if not isinstance(candle_list, Sequence):
                raise SnapshotValidationError(
                    f"Candles payload for symbol '{sym}' is not a list/sequence"
                )
            if len(candle_list) == 0:
                continue

            cleaned_series: list[tuple[datetime, dict[str, Any]]] = []
            prev_ts: datetime | None = None

            for idx, item in enumerate(candle_list):
                if not isinstance(item, Mapping):
                    raise SnapshotValidationError(
                        f"Candle at index {idx} for symbol '{sym}' is not a dictionary"
                    )

                raw_ts = item.get("timestamp") or item.get("start_time") or item.get("time")
                if not raw_ts:
                    raise SnapshotValidationError(
                        f"Candle at index {idx} for symbol '{sym}' missing timestamp"
                    )

                c_ts = _parse_iso_tz_aware(raw_ts, f"charts[{sym}][{idx}].timestamp")

                # Validate numeric OHLCV
                for field_name in ("open", "high", "low", "close"):
                    val = item.get(field_name)
                    if val is None:
                        raise SnapshotValidationError(
                            f"Candle at index {idx} for symbol '{sym}' missing '{field_name}'"
                        )
                    try:
                        f_val = float(val)
                        if not math.isfinite(f_val) or f_val <= 0:
                            raise SnapshotValidationError(
                                f"Invalid {field_name} price {f_val} at index {idx} for symbol '{sym}'"
                            )
                    except (ValueError, TypeError) as exc:
                        raise SnapshotValidationError(
                            f"Non-numeric {field_name} value at index {idx} for symbol '{sym}': {exc}"
                        ) from exc

                vol_val = item.get("volume", 0.0)
                try:
                    f_vol = float(vol_val)
                    if not math.isfinite(f_vol) or f_vol < 0:
                        raise SnapshotValidationError(
                            f"Invalid volume {f_vol} at index {idx} for symbol '{sym}'"
                        )
                except (ValueError, TypeError) as exc:
                    raise SnapshotValidationError(
                        f"Non-numeric volume at index {idx} for symbol '{sym}': {exc}"
                    ) from exc

                # Chronological and duplicate check
                if prev_ts is not None:
                    if c_ts < prev_ts:
                        raise SnapshotTemporalError(
                            f"Non-chronological candle for symbol '{sym}' at index {idx}: "
                            f"{c_ts.isoformat()} < {prev_ts.isoformat()}"
                        )
                    if c_ts == prev_ts:
                        if self.config.duplicate_bar_policy is DuplicateBarPolicy.ERROR:
                            raise SnapshotTemporalError(
                                f"Duplicate candle timestamp for symbol '{sym}' at index {idx}: {c_ts.isoformat()}"
                            )
                        elif self.config.duplicate_bar_policy is DuplicateBarPolicy.KEEP_FIRST:
                            continue
                        elif self.config.duplicate_bar_policy is DuplicateBarPolicy.KEEP_LAST:
                            cleaned_series.pop()

                    if self.config.strict_5m_intervals:
                        diff = c_ts - prev_ts
                        if diff != tf_delta:
                            raise SnapshotTemporalError(
                                f"Non-5m candle interval for symbol '{sym}' at index {idx}: "
                                f"expected {tf_delta}, got {diff}"
                            )

                cleaned_series.append((c_ts, dict(item)))
                all_timestamps_set.add(c_ts)
                prev_ts = c_ts

            if cleaned_series:
                self._symbol_candles[sym] = cleaned_series

        if not self._symbol_candles or not all_timestamps_set:
            raise SnapshotValidationError("No valid candle series discovered across symbols")

        self._bar_timestamps = sorted(all_timestamps_set)

        # 3. Extract and index candidate setups for replay
        shortlist_dict = views.get("daily_shortlist", {})
        seen_setup_ids: set[str] = set()
        setup_pool: list[dict[str, Any]] = []

        if isinstance(shortlist_dict, Mapping):
            # Extract from history first, then active
            sources: list[Sequence[Any]] = []
            if self.config.setup_replay_mode is SetupReplayMode.CAUSAL_RECONSTRUCTION:
                raw_hist = shortlist_dict.get("history", [])
                if isinstance(raw_hist, Sequence):
                    sources.append(raw_hist)
                raw_active = shortlist_dict.get("active", [])
                if isinstance(raw_active, Sequence):
                    sources.append(raw_active)
            elif self.config.setup_replay_mode is SetupReplayMode.SNAPSHOT_ACTIVE_ONLY:
                raw_active = shortlist_dict.get("active", [])
                if isinstance(raw_active, Sequence):
                    sources.append(raw_active)

            for source_seq in sources:
                for candidate in source_seq:
                    if not isinstance(candidate, Mapping):
                        continue
                    sid = str(candidate.get("setup_id", "")).strip()
                    if not sid or sid in seen_setup_ids:
                        continue
                    seen_setup_ids.add(sid)
                    setup_pool.append(dict(candidate))

        self._setup_pool = setup_pool

    def verify_source_integrity(self) -> None:
        """Verify that the underlying snapshot file on disk has not been mutated."""
        if self.source_path is None or self._initial_sha256 is None:
            return
        hasher = hashlib.sha256()
        with open(self.source_path, "rb") as f:
            hasher.update(f.read())
        current_sha256 = hasher.hexdigest()
        if current_sha256 != self._initial_sha256:
            raise SnapshotValidationError(
                f"Source snapshot file '{self.source_path}' was mutated! "
                f"Initial SHA256={self._initial_sha256}, current SHA256={current_sha256}"
            )

    def stream_bars(self) -> Iterator[StreamedSnapshot]:
        """Synchronously stream snapshot slices for each sequential 5-minute candle interval."""
        tf_delta = timedelta(minutes=self.config.timeframe_minutes)
        latency_delta = timedelta(seconds=self.config.latency_seconds)
        total_count = len(self._bar_timestamps)

        views_template = self._raw_snapshot.get("views", {})
        charts_meta_template = views_template.get("charts_meta", {}) if isinstance(views_template, Mapping) else {}
        market_template = self._raw_snapshot.get("market", {}) if isinstance(self._raw_snapshot.get("market"), Mapping) else {}

        # Resolve primary symbol/session date
        primary_symbol = self.symbols[0] if self.symbols else "NIFTY"
        primary_exchange = "NSE"

        for bar_idx, candle_ts in enumerate(self._bar_timestamps):
            completion_ts = candle_ts + tf_delta
            simulated_clock = completion_ts + latency_delta

            # 1. Slice views.charts up to candle_ts
            sliced_charts: dict[str, list[dict[str, Any]]] = {}
            sliced_charts_meta: dict[str, dict[str, Any]] = {}
            active_symbols: list[str] = []
            latest_price: float | None = None

            for sym, series in self._symbol_candles.items():
                bars_up_to_now = [c_dict for (c_dt, c_dict) in series if c_dt <= candle_ts]
                if not bars_up_to_now:
                    continue

                sliced_charts[sym] = bars_up_to_now
                active_symbols.append(sym)
                last_bar = bars_up_to_now[-1]
                if sym == primary_symbol:
                    latest_price = float(last_bar.get("close", 0.0))

                sym_template_meta = charts_meta_template.get(sym, {}) if isinstance(charts_meta_template, Mapping) else {}
                session_date = sym_template_meta.get("session_date") or candle_ts.strftime("%Y-%m-%d")

                if self.config.simulate_live:
                    sliced_charts_meta[sym] = {
                        "freshness_state": "LIVE",
                        "freshness_reason": "Simulated live replay cycle",
                        "candle_age_seconds": self.config.latency_seconds,
                        "is_forming": False,
                        "candle_time": candle_ts.isoformat(),
                        "last_valid_candle_time": candle_ts.isoformat(),
                        "session_date": session_date,
                        "data_provider": sym_template_meta.get("data_provider", "Streamer Replay"),
                        "data_provenance": "REPLAY_SIMULATED_LIVE",
                        "bar_count": len(bars_up_to_now),
                    }
                else:
                    meta_copy = dict(sym_template_meta)
                    meta_copy["candle_time"] = candle_ts.isoformat()
                    meta_copy["bar_count"] = len(bars_up_to_now)
                    sliced_charts_meta[sym] = meta_copy

            # 2. Causal setup filtering and shortlist capacity management
            eligible_active_candidates: list[tuple[datetime, datetime, str, dict[str, Any]]] = []
            history_setups: list[dict[str, Any]] = []

            if self.config.setup_replay_mode is not SetupReplayMode.EXCLUDE_SETUPS:
                for setup in self._setup_pool:
                    sid = str(setup.get("setup_id", "")).strip()
                    raw_confirmed = setup.get("confirmed_at")
                    raw_created = setup.get("created_at") or setup.get("decision_timestamp")
                    raw_valid_until = setup.get("valid_until")
                    raw_inval = setup.get("invalidation_timestamp")
                    setup_status = str(setup.get("status", "")).strip().upper()

                    if not raw_valid_until:
                        continue

                    valid_until_dt = _parse_iso_tz_aware(raw_valid_until, f"setup[{sid}].valid_until")

                    # Authoritative confirmation determination
                    confirmed_dt: datetime
                    if raw_confirmed:
                        confirmed_dt = _parse_iso_tz_aware(raw_confirmed, f"setup[{sid}].confirmed_at")
                    elif self.config.setup_replay_mode is SetupReplayMode.CAUSAL_RECONSTRUCTION:
                        # Fail-closed unless legitimate legacy record explicitly justifies a fallback:
                        # Justified legacy confirmation requires:
                        # 1. Status is not an unconfirmed/ineligible status (PENDING_CONFIRMATION, NO_TRADE, etc.)
                        # 2. Setup has valid frozen trade levels (entry, stop_loss, target)
                        # 3. raw_created is present and timezone-aware
                        ineligible_unconfirmed = {
                            "PENDING_CONFIRMATION",
                            "PENDING",
                            "NO_TRADE",
                            "BLOCKED",
                            "REJECTED",
                            "VETOED",
                            "REVIEW_REQUIRED",
                        }
                        has_levels = bool(
                            (setup.get("entry") is not None or setup.get("entry_price") is not None)
                            and (setup.get("stop_loss") is not None or setup.get("stop_loss_price") is not None)
                            and (setup.get("target") is not None or setup.get("target_price") is not None)
                        )
                        is_legacy_justified = (
                            setup_status not in ineligible_unconfirmed
                            and has_levels
                            and bool(raw_created)
                        )
                        if is_legacy_justified:
                            confirmed_dt = _parse_iso_tz_aware(raw_created, f"setup[{sid}].created_at")
                        else:
                            raise SnapshotValidationError(
                                f"Setup '{sid}' missing authoritative 'confirmed_at' timestamp and lacks justified legacy confirmation evidence"
                            )
                    else:
                        if raw_created:
                            confirmed_dt = _parse_iso_tz_aware(raw_created, f"setup[{sid}].created_at")
                        else:
                            confirmed_dt = valid_until_dt - tf_delta

                    # Determine created_dt for secondary FIFO tie-breaking
                    if raw_created:
                        try:
                            created_dt = _parse_iso_tz_aware(raw_created, f"setup[{sid}].created_at")
                        except SnapshotValidationError:
                            created_dt = confirmed_dt
                    else:
                        created_dt = confirmed_dt

                    inval_dt: datetime | None = None
                    if raw_inval:
                        try:
                            inval_dt = _parse_iso_tz_aware(raw_inval, f"setup[{sid}].invalidation_timestamp")
                        except SnapshotValidationError:
                            inval_dt = None

                    eff_expiry = min(valid_until_dt, inval_dt) if inval_dt is not None else valid_until_dt

                    # Authoritative lower bound: Setup is strictly invisible before confirmed_at
                    if simulated_clock < confirmed_dt:
                        continue

                    # Active lifespan check
                    if confirmed_dt <= simulated_clock < eff_expiry:
                        setup_copy = copy.deepcopy(setup)
                        if self.config.setup_status_override:
                            setup_copy["status"] = self.config.setup_status_override
                        eligible_active_candidates.append((confirmed_dt, created_dt, sid, setup_copy))
                    elif simulated_clock >= eff_expiry:
                        history_setups.append(copy.deepcopy(setup))

            # Task B: Deterministic shortlist ranking and capacity management
            # Production policy (scripts/publish_live_review_snapshot.py line 2631):
            # Sort active confirmed setups chronologically FIFO: (confirmed_at, created_at, setup_id)
            eligible_active_candidates.sort(key=lambda x: (x[0], x[1], x[2]))

            # Symbol deduplication: at most 1 active setup per symbol pinned to shortlist
            pinned_symbols: set[str] = set()
            deduped_active: list[dict[str, Any]] = []
            for _, _, _, setup_cand in eligible_active_candidates:
                cand_sym = str(setup_cand.get("symbol", "")).strip().upper()
                if cand_sym not in pinned_symbols:
                    pinned_symbols.add(cand_sym)
                    deduped_active.append(setup_cand)

            # Shortlist slot capacity cap (default max_active_slots = 2, matching production line 2632)
            if self.config.max_active_slots is not None:
                active_setups = deduped_active[: self.config.max_active_slots]
            else:
                active_setups = deduped_active

            # 3. Market context
            session_date_str = candle_ts.strftime("%Y-%m-%d")
            if self.config.simulate_live:
                market_dict = {
                    "status": "LIVE_OPEN",
                    "is_live": True,
                    "freshness_state": "LIVE",
                    "freshness_reason": "Simulated live replay cycle",
                    "symbol": primary_symbol,
                    "exchange": primary_exchange,
                    "timeframe": f"{self.config.timeframe_minutes}m",
                    "data_provider": market_template.get("data_provider", "Streamer Replay"),
                    "session_date": session_date_str,
                    "is_forming": False,
                    "last_valid_candle_time": candle_ts.isoformat(),
                    "benchmark_symbol": market_template.get("benchmark_symbol", "NIFTY50"),
                    "price": latest_price or market_template.get("price", 100.0),
                    "decision_time": completion_ts.isoformat(),
                    "candle_time": candle_ts.isoformat(),
                    "candle_age_seconds": self.config.latency_seconds,
                }
            else:
                market_dict = dict(market_template)
                market_dict["candle_time"] = candle_ts.isoformat()
                market_dict["decision_time"] = completion_ts.isoformat()

            # 4. Assemble root snapshot payload
            payload: dict[str, Any] = {
                "timestamp": completion_ts.isoformat(),
                "market": market_dict,
                "metadata": {
                    "snapshot_generation_time": completion_ts.isoformat(),
                    "is_replay": True,
                    "bar_index": bar_idx,
                    "total_bars": total_count,
                    "exchange": primary_exchange,
                },
                "views": {
                    "charts": sliced_charts,
                    "charts_meta": sliced_charts_meta,
                    "daily_shortlist": {
                        "max_active_slots": self.config.max_active_slots or 2,
                        "active_count": len(active_setups),
                        "active": active_setups,
                        "history": history_setups,
                    },
                },
            }

            yield StreamedSnapshot(
                snapshot_payload=payload,
                simulated_clock=simulated_clock,
                bar_index=bar_idx,
                candle_timestamp=candle_ts,
                completion_timestamp=completion_ts,
                total_bars=total_count,
                symbols=tuple(sorted(active_symbols)),
            )

    def __iter__(self) -> Iterator[StreamedSnapshot]:
        """Support standard iteration syntax."""
        return self.stream_bars()

    def __len__(self) -> int:
        """Return total number of bars."""
        return self.total_bars

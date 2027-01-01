"""Universe loading, ISIN-first Upstox instrument mapping, and connection sharding.

Guarantees:
- Defaults to ``nifty50`` using the verified local PIT ledger (clamped with
  explicit provenance when ``as_of_date`` exceeds ``target_horizon.end``), plus
  ``NSE_INDEX|India VIX`` and ``NSE_INDEX|Nifty 50``.
- Supports ``nifty100`` via the vendored ``marketcalls/india-index-pit-universe``
  snapshot.
- Resolves equity symbols ISIN-first against Upstox's NSE instrument master
  (so ticker renames like ``TATAMOTORS->TMPV`` and ``ZOMATO->ETERNAL`` resolve
  cleanly), enforces ``full_d30`` prohibition, and shards keys across at most
  2 connections (500 keys/connection by default).

Does not guarantee:
- Live network download of Upstox's instrument master when offline; uses the
  cached ``data/reference/upstox/NSE.json.gz`` unless refreshed explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
import gzip
import json
import logging
import os
from pathlib import Path
import tempfile
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

import pandas as pd

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")

DEFAULT_NIFTY50_LEDGER_PATH = Path(
    "data/reference/nse/index_reconstitution/nifty50_point_in_time_ledger_v4.json"
)
DEFAULT_MARKETCALLS_DIR = Path(
    "data/reference/nse/india_index_pit_universe"
)
DEFAULT_UPSTOX_MASTER_PATH = Path("data/reference/upstox/NSE.json.gz")

INDIA_VIX_SYMBOL = "INDIA VIX"
INDIA_VIX_KEY = "NSE_INDEX|India VIX"
NIFTY50_INDEX_SYMBOL = "NIFTY 50"
NIFTY50_INDEX_KEY = "NSE_INDEX|Nifty 50"

ALLOWED_FEED_MODES = frozenset({"full", "ltpc", "option_greeks"})
MAX_STANDARD_PLAN_CONNECTIONS = 2
MAX_STANDARD_PLAN_FULL_KEYS = 2000
DEFAULT_KEYS_PER_CONNECTION = 500


@dataclass(frozen=True, slots=True)
class InstrumentMappingEntry:
    """Resolved symbol -> Upstox instrument key mapping."""

    symbol: str
    trading_symbol: str
    isin: str | None
    instrument_key: str
    group: str  # "equities" | "indices"
    mode: str
    resolved_by: str  # "isin" | "symbol" | "canonical_index"


@dataclass(frozen=True, slots=True)
class ConnectionPlan:
    """One WebSocket connection's instrument key shard grouped by feed mode."""

    conn_id: int
    mode_to_keys: dict[str, tuple[str, ...]]

    @property
    def total_keys(self) -> int:
        return sum(len(keys) for keys in self.mode_to_keys.values())


@dataclass(frozen=True, slots=True)
class RecorderUniversePlan:
    """Complete resolved universe, provenance, and connection sharding plan."""

    universe: str
    requested_date: str
    effective_date: str
    horizon_clamped: bool
    source: str
    entries: tuple[InstrumentMappingEntry, ...]
    missing_symbols: tuple[str, ...]
    connections: tuple[ConnectionPlan, ...]
    warnings: tuple[str, ...] = field(default_factory=tuple)

    def instrument_key_to_symbol(self) -> dict[str, str]:
        return {e.instrument_key: e.trading_symbol for e in self.entries}

    def to_manifest_dict(self) -> dict[str, Any]:
        return {
            "universe": self.universe,
            "requested_date": self.requested_date,
            "effective_date": self.effective_date,
            "horizon_clamped": self.horizon_clamped,
            "source": self.source,
            "resolved_count": len(self.entries),
            "missing_symbols": list(self.missing_symbols),
            "warnings": list(self.warnings),
            "connections": [
                {
                    "conn_id": c.conn_id,
                    "total_keys": c.total_keys,
                    "mode_to_keys": {m: list(ks) for m, ks in c.mode_to_keys.items()},
                }
                for c in self.connections
            ],
            "mappings": [
                {
                    "symbol": e.symbol,
                    "trading_symbol": e.trading_symbol,
                    "isin": e.isin,
                    "instrument_key": e.instrument_key,
                    "group": e.group,
                    "mode": e.mode,
                    "resolved_by": e.resolved_by,
                }
                for e in self.entries
            ],
        }


def validate_feed_mode(mode: str) -> str:
    """Validate feed mode and strictly prohibit ``full_d30``."""
    clean = str(mode or "").strip().lower()
    if clean == "full_d30":
        raise ValueError("full_d30 mode is forbidden in Phase 1; use 'full' (5-level depth)")
    if clean not in ALLOWED_FEED_MODES:
        raise ValueError(f"Unsupported feed mode {mode!r}; allowed: {sorted(ALLOWED_FEED_MODES)}")
    return clean


def load_upstox_instrument_master(
    master_path: Path | str = DEFAULT_UPSTOX_MASTER_PATH,
) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]], dict[str, dict[str, str]]]:
    """Load Upstox NSE instrument master into ISIN, trading_symbol, and index maps."""
    path = Path(master_path)
    if not path.exists():
        raise FileNotFoundError(f"Upstox instrument master not found: {path}")

    with gzip.open(path, "rt", encoding="utf-8") as handle:
        payload = json.load(handle)

    if not isinstance(payload, list):
        raise ValueError("Upstox instrument master must contain a JSON array")

    eq_by_isin: dict[str, dict[str, str]] = {}
    eq_by_symbol: dict[str, dict[str, str]] = {}
    indices_by_key: dict[str, dict[str, str]] = {}

    for item in payload:
        if not isinstance(item, dict):
            continue
        seg = str(item.get("segment", "")).strip()
        itype = str(item.get("instrument_type", "")).strip()
        ikey = str(item.get("instrument_key", "")).strip()
        tsym = str(item.get("trading_symbol", "")).strip().upper()
        isin = str(item.get("isin", "")).strip().upper()

        if not ikey:
            continue

        if seg == "NSE_EQ" and itype == "EQ":
            rec = {"instrument_key": ikey, "trading_symbol": tsym, "isin": isin}
            if isin:
                eq_by_isin[isin] = rec
            if tsym:
                eq_by_symbol[tsym] = rec
        elif seg == "NSE_INDEX":
            indices_by_key[ikey] = {
                "instrument_key": ikey,
                "trading_symbol": tsym or ikey,
                "isin": "",
            }

    return eq_by_isin, eq_by_symbol, indices_by_key


def _load_nifty50_from_ledger(
    as_of: date,
    ledger_path: Path,
) -> tuple[list[tuple[str, str | None]], date, bool, str | None]:
    if not ledger_path.exists():
        raise FileNotFoundError(f"Missing Nifty 50 PIT ledger: {ledger_path}")

    data = json.loads(ledger_path.read_text(encoding="utf-8"))
    horizon = data.get("target_horizon") or {}
    horizon_end_raw = horizon.get("end")
    effective_date = as_of
    clamped = False
    warning: str | None = None

    if horizon_end_raw:
        horizon_end = date.fromisoformat(str(horizon_end_raw))
        if as_of > horizon_end:
            effective_date = horizon_end
            clamped = True
            warning = (
                f"Nifty 50 ledger target_horizon ends at {horizon_end.isoformat()}; "
                f"clamped requested date {as_of.isoformat()} -> {horizon_end.isoformat()}"
            )
            logger.warning(warning)

    eff_str = effective_date.isoformat()
    selected: dict[str, str | None] = {}
    for interval in data.get("intervals", []):
        ef_from = str(interval.get("effective_from", ""))
        ef_to = interval.get("effective_to")
        if ef_from <= eff_str and (ef_to is None or eff_str < str(ef_to)):
            sym = str(interval["symbol"]).strip().upper()
            isin = str(interval.get("isin") or "").strip().upper() or None
            selected[sym] = isin

    return [(sym, selected[sym]) for sym in sorted(selected)], effective_date, clamped, warning


def _load_nifty100_from_marketcalls(
    as_of: date,
    marketcalls_dir: Path,
) -> tuple[list[tuple[str, str | None]], date, bool, str | None]:
    intervals_path = marketcalls_dir / "broad" / "intervals" / "NIFTY100.csv"
    snapshots_path = marketcalls_dir / "broad" / "snapshots" / "NIFTY100.csv"
    if not intervals_path.exists() or not snapshots_path.exists():
        raise FileNotFoundError(
            f"Missing vendored marketcalls NIFTY100 files under {marketcalls_dir}"
        )

    snaps = pd.read_csv(snapshots_path, dtype=str)
    latest_date = date.fromisoformat(str(snaps["date"].max())[:10])
    earliest_date = date.fromisoformat("2015-01-01")
    if as_of < earliest_date:
        raise ValueError(f"NIFTY100 history starts {earliest_date.isoformat()}")

    effective_date = as_of
    clamped = False
    warning: str | None = None
    if as_of > latest_date:
        effective_date = latest_date
        clamped = True
        warning = (
            f"marketcalls NIFTY100 snapshot ends at {latest_date.isoformat()}; "
            f"clamped requested date {as_of.isoformat()} -> {latest_date.isoformat()}"
        )
        logger.warning(warning)

    # Map current_symbol -> most recent known ISIN from snapshots
    isin_by_cur: dict[str, str] = {}
    for _, row in snaps.dropna(subset=["current_symbol", "isin"]).iterrows():
        cur = str(row["current_symbol"]).strip().upper()
        isin = str(row["isin"]).strip().upper()
        if cur and isin and isin != "NAN":
            isin_by_cur[cur] = isin

    intervals = pd.read_csv(intervals_path, dtype=str)
    eff_ts = effective_date.isoformat()
    start_s = intervals["start"].astype(str).str[:10]
    end_s = intervals["end"].fillna("").astype(str).str[:10]
    active = intervals[(start_s <= eff_ts) & ((end_s == "") | (end_s > eff_ts))]

    out: list[tuple[str, str | None]] = []
    seen: set[str] = set()
    for _, row in active.iterrows():
        cur = str(row["current_symbol"]).strip().upper()
        if not cur or cur in seen:
            continue
        seen.add(cur)
        out.append((cur, isin_by_cur.get(cur)))
    out.sort(key=lambda item: item[0])
    return out, effective_date, clamped, warning


def _shard_connections(
    entries: Sequence[InstrumentMappingEntry],
    *,
    max_connections: int,
    max_keys_per_connection: int,
    max_total_full_keys: int,
) -> tuple[ConnectionPlan, ...]:
    if max_connections <= 0 or max_connections > MAX_STANDARD_PLAN_CONNECTIONS:
        raise ValueError(
            f"max_connections must be in 1..{MAX_STANDARD_PLAN_CONNECTIONS}, got {max_connections}"
        )
    if max_keys_per_connection <= 0:
        raise ValueError("max_keys_per_connection must be > 0")

    full_count = sum(1 for e in entries if e.mode == "full")
    if full_count > max_total_full_keys:
        raise ValueError(
            f"full-mode keys ({full_count}) exceed Upstox limit ({max_total_full_keys})"
        )

    capacity = max_connections * max_keys_per_connection
    if len(entries) > capacity:
        raise ValueError(
            f"Total instrument keys ({len(entries)}) exceed shard capacity "
            f"({max_connections} * {max_keys_per_connection} = {capacity})"
        )

    shards: list[dict[str, list[str]]] = []
    for i in range(0, len(entries), max_keys_per_connection):
        chunk = entries[i : i + max_keys_per_connection]
        grouped: dict[str, list[str]] = {}
        for entry in chunk:
            grouped.setdefault(entry.mode, []).append(entry.instrument_key)
        shards.append(grouped)

    return tuple(
        ConnectionPlan(
            conn_id=idx,
            mode_to_keys={m: tuple(ks) for m, ks in grouped.items()},
        )
        for idx, grouped in enumerate(shards)
    )


def resolve_recorder_universe(
    *,
    universe: str = "nifty50",
    as_of_date: date | None = None,
    group_modes: Mapping[str, str] | None = None,
    max_connections: int = MAX_STANDARD_PLAN_CONNECTIONS,
    max_keys_per_connection: int = DEFAULT_KEYS_PER_CONNECTION,
    max_total_full_keys: int = MAX_STANDARD_PLAN_FULL_KEYS,
    ledger_path: Path | str = DEFAULT_NIFTY50_LEDGER_PATH,
    marketcalls_dir: Path | str = DEFAULT_MARKETCALLS_DIR,
    upstox_master_path: Path | str = DEFAULT_UPSTOX_MASTER_PATH,
    require_complete: bool = True,
) -> RecorderUniversePlan:
    """Resolve universe constituents, Upstox instrument keys, and connection shards."""
    target = as_of_date or datetime.now(IST).date()
    univ_key = str(universe).strip().lower()
    modes = dict(group_modes or {})
    eq_mode = validate_feed_mode(modes.get("equities", "full"))
    idx_mode = validate_feed_mode(modes.get("indices", "full"))

    warnings: list[str] = []
    if univ_key == "nifty50":
        constituents, effective_date, clamped, warn = _load_nifty50_from_ledger(
            target, Path(ledger_path)
        )
        source = f"pit_ledger:{Path(ledger_path).name}"
    elif univ_key == "nifty100":
        constituents, effective_date, clamped, warn = _load_nifty100_from_marketcalls(
            target, Path(marketcalls_dir)
        )
        source = f"marketcalls_pit:{Path(marketcalls_dir).name}"
    else:
        raise ValueError(f"Unsupported universe {universe!r}; expected 'nifty50' or 'nifty100'")

    if warn:
        warnings.append(warn)

    eq_by_isin, eq_by_symbol, indices_by_key = load_upstox_instrument_master(upstox_master_path)

    resolved: list[InstrumentMappingEntry] = []
    missing: list[str] = []
    seen_keys: set[str] = set()

    for sym, isin in constituents:
        rec: dict[str, str] | None = None
        resolved_by = ""
        if isin and isin in eq_by_isin:
            rec = eq_by_isin[isin]
            resolved_by = "isin"
        elif sym in eq_by_symbol:
            rec = eq_by_symbol[sym]
            resolved_by = "symbol"

        if rec is None:
            missing.append(sym)
            continue

        ikey = rec["instrument_key"]
        if ikey in seen_keys:
            continue
        seen_keys.add(ikey)
        resolved.append(
            InstrumentMappingEntry(
                symbol=sym,
                trading_symbol=rec["trading_symbol"] or sym,
                isin=rec["isin"] or isin,
                instrument_key=ikey,
                group="equities",
                mode=eq_mode,
                resolved_by=resolved_by,
            )
        )

    for ctx_sym, ctx_key in ((INDIA_VIX_SYMBOL, INDIA_VIX_KEY), (NIFTY50_INDEX_SYMBOL, NIFTY50_INDEX_KEY)):
        if ctx_key not in indices_by_key:
            warnings.append(f"Context key {ctx_key} not found in NSE.json.gz; using canonical key")
        if ctx_key not in seen_keys:
            seen_keys.add(ctx_key)
            resolved.append(
                InstrumentMappingEntry(
                    symbol=ctx_sym,
                    trading_symbol=ctx_sym,
                    isin=None,
                    instrument_key=ctx_key,
                    group="indices",
                    mode=idx_mode,
                    resolved_by="canonical_index",
                )
            )

    if missing and require_complete:
        raise ValueError(f"Unresolved instrument keys for universe={univ_key}: {missing}")

    connections = _shard_connections(
        resolved,
        max_connections=max_connections,
        max_keys_per_connection=max_keys_per_connection,
        max_total_full_keys=max_total_full_keys,
    )

    return RecorderUniversePlan(
        universe=univ_key,
        requested_date=target.isoformat(),
        effective_date=effective_date.isoformat(),
        horizon_clamped=clamped,
        source=source,
        entries=tuple(resolved),
        missing_symbols=tuple(missing),
        connections=connections,
        warnings=tuple(warnings),
    )


def save_symbol_key_map(plan: RecorderUniversePlan, output_path: Path) -> Path:
    """Atomically write the daily symbol -> instrument key mapping JSON."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(plan.to_manifest_dict(), indent=2, sort_keys=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{output_path.name}.",
        dir=str(output_path.parent),
        text=True,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, output_path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return output_path

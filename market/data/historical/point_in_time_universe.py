"""Point-in-time historical universe construction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
import gzip
import importlib.util
import json
from pathlib import Path
import sys
from typing import Any

from market.data.historical.adapters.nse_bhavcopy import (
    NSEBhavcopyAdapter,
)
from market.data.historical.adapters.nse_security_master import (
    NSESecurityMasterAdapter,
)
from market.data.historical.calendar import MarketSessionCalendar
from market.data.historical.nse_calendar import NSETradingCalendar
from market.data.historical.liquidity import (
    DailyLiquidity,
    LiquidityMeasurement,
    LiquidityPolicy,
    is_liquid,
    rolling_liquidity,
)
from market.data.historical.universe import (
    UniversePolicy,
    UniverseSnapshot,
    build_universe_snapshot,
)


@dataclass(frozen=True, slots=True)
class UniverseIdentityRecord:
    """Historical NSE identity and current Upstox bridge."""

    symbol: str
    isin: str
    fin_instrm_id: str
    upstox_instrument_key: str | None


@dataclass(frozen=True, slots=True)
class UniverseExclusion:
    """Explicit exclusion reason."""

    symbol: str
    reason: str


@dataclass(frozen=True, slots=True)
class PointInTimeUniverseResult:
    """Complete deterministic point-in-time universe result."""

    as_of: date
    snapshot: UniverseSnapshot
    identities: tuple[UniverseIdentityRecord, ...]
    exclusions: tuple[UniverseExclusion, ...]


def _load_upstox_identity_map(
    path: Path,
) -> dict[str, str]:
    """Load current Upstox NSE_EQ identity bridge keyed by ISIN."""
    if not path.exists():
        raise FileNotFoundError(
            f"Upstox instrument master not found: {path}"
        )

    with gzip.open(path, "rt", encoding="utf-8") as handle:
        payload = json.load(handle)

    if not isinstance(payload, list):
        raise ValueError(
            "Upstox instrument master must contain a JSON list"
        )

    mapping: dict[str, str] = {}

    for item in payload:
        if not isinstance(item, dict):
            continue

        if (
            item.get("segment") != "NSE_EQ"
            or item.get("instrument_type") != "EQ"
        ):
            continue

        isin = str(item.get("isin", "")).strip().upper()
        instrument_key = str(
            item.get("instrument_key", "")
        ).strip()

        if not isin or not instrument_key:
            continue

        previous = mapping.get(isin)

        if previous is not None and previous != instrument_key:
            raise ValueError(
                "ambiguous current Upstox ISIN mapping: "
                f"{isin}"
            )

        mapping[isin] = instrument_key

    return mapping


def _completed_session_dates_before(
    *,
    as_of: date,
    lookback_sessions: int,
    calendar: MarketSessionCalendar,
) -> tuple[date, ...]:
    """Return the latest completed exchange sessions strictly before as_of."""
    if lookback_sessions <= 0:
        raise ValueError(
            "lookback_sessions must be greater than zero"
        )

    session_dates: list[date] = []
    current = as_of - timedelta(days=1)

    # NSE weekends/holidays are sparse, so this is deliberately bounded.
    # The bound prevents an accidental infinite loop if a calendar is
    # misconfigured while still allowing extended holiday periods.
    max_calendar_days = max(370, lookback_sessions * 20)

    for _ in range(max_calendar_days):
        if len(session_dates) >= lookback_sessions:
            break

        if calendar.get_session(current) is not None:
            session_dates.append(current)

        current -= timedelta(days=1)
    else:
        raise ValueError(
            "unable to find enough completed trading sessions before "
            f"{as_of}: requested={lookback_sessions}"
        )

    # Return chronological order because rolling_liquidity() expects
    # session observations in chronological order.
    return tuple(reversed(session_dates))


def _liquidity_measurements_by_fin_instrm_id(
    *,
    candidates,
    as_of: date,
    liquidity_policy: LiquidityPolicy,
    bhavcopy: NSEBhavcopyAdapter,
    calendar: MarketSessionCalendar | None = None,
) -> dict[str, LiquidityMeasurement]:
    """Build liquidity measurements using completed NSE sessions only."""
    calendar = calendar or NSETradingCalendar()

    session_dates = _completed_session_dates_before(
        as_of=as_of,
        lookback_sessions=liquidity_policy.lookback_sessions,
        calendar=calendar,
    )

    rows = bhavcopy.get_rows_for_dates(session_dates)

    by_id: dict[str, list[DailyLiquidity]] = {}

    candidate_ids = {
        record.fin_instrm_id
        for record in candidates
    }

    for row in rows:
        if row.fin_instrm_id not in candidate_ids:
            continue

        by_id.setdefault(
            row.fin_instrm_id,
            [],
        ).append(
            DailyLiquidity(
                session_date=row.session_date,
                observation_count=1,
                traded_value=row.traded_value,
                source="nse_bhavcopy",
            )
        )

    measurements: dict[str, LiquidityMeasurement] = {}

    for record in candidates:
        sessions = tuple(
            sorted(
                by_id.get(record.fin_instrm_id, []),
                key=lambda item: item.session_date,
            )
        )

        measurements[record.symbol] = rolling_liquidity(
            sessions,
            as_of=as_of,
            lookback_sessions=liquidity_policy.lookback_sessions,
        )

    return measurements


def build_point_in_time_universe(
    *,
    as_of: date,
    liquidity_policy: LiquidityPolicy,
    universe_policy: UniversePolicy,
    upstox_master_path: str | Path = (
        "data/reference/upstox/NSE.json.gz"
    ),
    security_master_adapter: NSESecurityMasterAdapter | None = None,
    bhavcopy_adapter: NSEBhavcopyAdapter | None = None,
    source: str = (
        "nse_security_master+nse_bhavcopy"
    ),
) -> PointInTimeUniverseResult:
    """Construct one historical universe snapshot.

    Historical membership is established from the dated NSE Security
    Master and the configured liquidity policy.

    Current Upstox mapping is used only after selection as a download
    identity bridge. Missing current Upstox identity is never interpreted
    as historical inactivity.
    """
    if not isinstance(as_of, date):
        raise TypeError("as_of must be a date")

    security_master_adapter = (
        security_master_adapter
        or NSESecurityMasterAdapter(timeout_seconds=20)
    )

    bhavcopy_adapter = (
        bhavcopy_adapter
        or NSEBhavcopyAdapter(timeout=20)
    )

    upstox_by_isin = _load_upstox_identity_map(
        Path(upstox_master_path)
    )

    security_snapshot = (
        security_master_adapter.get_snapshot(as_of)
    )

    candidates = tuple(
        sorted(
            (
                record
                for record in security_snapshot.records
                if record.exchange.strip().upper() == "NSE"
                and record.series.strip().upper() == "EQ"
            ),
            key=lambda record: (
                record.symbol,
                record.fin_instrm_id,
            ),
        )
    )

    measurements = (
        _liquidity_measurements_by_fin_instrm_id(
            candidates=candidates,
            as_of=as_of,
            liquidity_policy=liquidity_policy,
            bhavcopy=bhavcopy_adapter,
        )
    )

    selected_candidates = tuple(
        record.symbol
        for record in candidates
        if is_liquid(
            measurements[record.symbol],
            liquidity_policy,
        )
    )

    snapshot = build_universe_snapshot(
        candidates=tuple(sorted(set(selected_candidates))),
        exchange="NSE",
        as_of=as_of,
        policy=universe_policy,
        liquidity_measurements=measurements,
        liquidity_policy=liquidity_policy,
        source=source,
    )

    identities: list[UniverseIdentityRecord] = []
    exclusions: list[UniverseExclusion] = []

    selected_symbols = set(snapshot.symbols)

    for record in candidates:
        symbol = record.symbol.strip().upper()

        if symbol not in selected_symbols:
            continue

        isin = record.isin.strip().upper()
        instrument_key = upstox_by_isin.get(isin)

        if instrument_key is None:
            exclusions.append(
                UniverseExclusion(
                    symbol=symbol,
                    reason="NO_CURRENT_UPSTOX_IDENTITY_BRIDGE",
                )
            )
            continue

        identities.append(
            UniverseIdentityRecord(
                symbol=symbol,
                isin=isin,
                fin_instrm_id=record.fin_instrm_id,
                upstox_instrument_key=instrument_key,
            )
        )

    return PointInTimeUniverseResult(
        as_of=as_of,
        snapshot=snapshot,
        identities=tuple(
            sorted(
                identities,
                key=lambda item: item.symbol,
            )
        ),
        exclusions=tuple(
            sorted(
                exclusions,
                key=lambda item: (
                    item.symbol,
                    item.reason,
                ),
            )
        ),
    )


_REPO_ROOT = Path(__file__).resolve().parents[3]
_VENDORED_PIT_ROOT = (
    _REPO_ROOT / "data" / "reference" / "nse" / "india_index_pit_universe"
)
_DEFAULT_UPSTOX_MASTER_PATH = (
    _REPO_ROOT / "data" / "reference" / "upstox" / "NSE.json.gz"
)
_PIT_MODULE_CACHE: Any = None


def _load_vendored_pit_module() -> Any:
    """Safely load vendored ``pit_universe.py`` without importing network updaters."""
    global _PIT_MODULE_CACHE
    if _PIT_MODULE_CACHE is not None:
        return _PIT_MODULE_CACHE

    pit_path = _VENDORED_PIT_ROOT / "pit_universe.py"
    if not pit_path.is_file():
        raise FileNotFoundError(
            f"Vendored PIT dataset module not found: {pit_path}"
        )

    root_str = str(_VENDORED_PIT_ROOT)
    inserted = False
    if root_str not in sys.path:
        sys.path.insert(0, root_str)
        inserted = True
    try:
        spec = importlib.util.spec_from_file_location(
            "_vendored_india_index_pit_universe",
            pit_path,
        )
        if spec is None or spec.loader is None:
            raise ImportError(f"Could not create module spec for {pit_path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        if inserted and sys.path and sys.path[0] == root_str:
            sys.path.pop(0)

    _PIT_MODULE_CACHE = module
    return module


def vendored_indices(group: str | None = None) -> list[str]:
    """Return index keys covered by the vendored PIT dataset."""
    pit = _load_vendored_pit_module()
    return list(pit.indices(group=group))


def universe_coverage(index_name: str) -> tuple[date, date]:
    """Return (start_date, end_date) coverage of ``index_name`` in the vendored PIT dataset."""
    pit = _load_vendored_pit_module()
    return pit.coverage(index_name)


def resolve_symbol_rename(
    symbol: str,
    as_of_date: date | str | None = None,
    *,
    to_current: bool = True,
) -> str:
    """Resolve an NSE equity ticker across renames using vendored ``symbol_renames.csv``.

    When ``to_current=True`` (default), follows forward renames (e.g.
    ``TATAMOTORS -> TMPV``, ``ZOMATO -> ETERNAL``). When ``to_current=False``,
    returns the historical ticker traded on ``as_of_date`` via ``pit_universe.symbol_on``.
    """
    pit = _load_vendored_pit_module()
    sym = str(symbol).strip().upper()
    if not to_current:
        if as_of_date is None:
            raise ValueError("as_of_date is required when to_current=False")
        d_str = as_of_date.isoformat() if isinstance(as_of_date, date) else str(as_of_date)
        return str(pit.symbol_on(sym, d_str)).strip().upper()

    ren_df = pit._renames()
    bound = None
    if as_of_date is not None:
        d_str = as_of_date.isoformat() if isinstance(as_of_date, date) else str(as_of_date)
        bound = date.fromisoformat(d_str[:10])

    current = sym
    for _ in range(20):
        matches = ren_df[ren_df["old_symbol"].astype(str).str.upper() == current]
        if bound is not None and not matches.empty:
            matches = matches[matches["effective_date"].dt.date <= bound]
        if matches.empty:
            return current
        row = matches.sort_values("effective_date").iloc[0]
        next_sym = str(row["new_symbol"]).strip().upper()
        if not next_sym or next_sym == current:
            return current
        current = next_sym
    return current


def resolve_symbol_isin(
    symbol: str,
    as_of_date: date | str | None = None,
) -> str | None:
    """Resolve canonical NSE ISIN for ``symbol`` (pre- or post-rename) from ``symbol_map.csv``."""
    import pandas as pd

    sym_map_path = _VENDORED_PIT_ROOT / "symbol_map.csv"
    if not sym_map_path.is_file():
        return None
    df = pd.read_csv(sym_map_path)
    cur = resolve_symbol_rename(symbol, as_of_date=as_of_date, to_current=True)
    raw = str(symbol).strip().upper()

    cand = df[
        (df["current_or_last_symbol"].astype(str).str.upper() == cur)
        | (df["symbol"].astype(str).str.upper() == raw)
        | (df["symbol"].astype(str).str.upper() == cur)
    ]
    cand = cand[cand["isin"].notna() & (cand["isin"].astype(str).str.strip() != "")]
    if cand.empty:
        return None
    # Prefer row matching latest trading spell or current ticker
    exact = cand[cand["symbol"].astype(str).str.upper() == cur]
    chosen = exact.iloc[-1] if not exact.empty else cand.iloc[-1]
    return str(chosen["isin"]).strip().upper()


def universe_as_of(
    index_name: str,
    as_of_date: date | str,
    *,
    symbols: str = "current",
) -> list[str]:
    """Wrap vendored ``pit_universe.members`` as ``universe_as_of(index_name, date)``.

    Args:
        index_name: Index key or alias (e.g. ``"Nifty 100"``, ``"NIFTY100"``, ``"NIFTY50"``).
        as_of_date: Target point-in-time date (``date`` or ``YYYY-MM-DD``).
        symbols: ``"current"`` (default, maps historical tickers through
            ``symbol_renames.csv`` to current NSE symbols like ``TMPV`` and ``ETERNAL``)
            or ``"asof"`` (tickers as traded on ``as_of_date``).
    """
    pit = _load_vendored_pit_module()
    d_str = as_of_date.isoformat() if isinstance(as_of_date, date) else str(as_of_date).strip()[:10]
    return [str(s).strip().upper() for s in pit.members(index_name, d_str, symbols=symbols)]


def universe_members_with_metadata(
    index_name: str,
    as_of_date: date | str,
    *,
    upstox_master_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Return PIT members along with ``asof_symbol``, ``current_symbol``, ``isin``, and Upstox key."""
    import pandas as pd

    pit = _load_vendored_pit_module()
    key = pit._key(index_name)
    d_str = as_of_date.isoformat() if isinstance(as_of_date, date) else str(as_of_date).strip()[:10]
    current_members = universe_as_of(key, d_str, symbols="current")

    hist = pit.history(key, kind="monthly")
    isin_by_cur: dict[str, str] = {}
    if not hist.empty and "isin" in hist.columns and "current_symbol" in hist.columns:
        valid = hist[hist["isin"].notna() & (hist["isin"].astype(str).str.strip() != "")]
        valid = valid.sort_values("date")
        for row in valid.itertuples(index=False):
            cs = str(row.current_symbol).strip().upper()
            isin_val = str(row.isin).strip().upper()
            if cs and isin_val and isin_val != "NAN":
                isin_by_cur[cs] = isin_val

    master_p = upstox_master_path or _DEFAULT_UPSTOX_MASTER_PATH
    upstox_by_isin = _load_upstox_identity_map(master_p) if master_p.is_file() else {}

    out: list[dict[str, Any]] = []
    for cur_sym in current_members:
        asof_sym = str(pit.symbol_on(cur_sym, d_str)).strip().upper()
        isin = isin_by_cur.get(cur_sym) or resolve_symbol_isin(cur_sym, as_of_date=d_str)
        upstox_key = upstox_by_isin.get(isin) if isin else None
        out.append(
            {
                "index_key": key,
                "as_of_date": d_str,
                "current_symbol": cur_sym,
                "asof_symbol": asof_sym,
                "isin": isin,
                "upstox_instrument_key": upstox_key,
            }
        )
    return out


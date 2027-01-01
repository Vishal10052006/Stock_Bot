"""Deterministic IST 1-min and 5-min candle builder over the B1 decoded tick schema.

Same code path serves both live tick streaming and offline historical replay.

Guarantees:
- Bucket timestamps align strictly to ``Asia/Kolkata`` regular NSE session bounds
  ``[09:15, 15:30)`` for 1-min and 5-min bars via ``market.candles.aggregator.CandleAggregator``.
- Bucket timestamp priority: ``ltt_ms`` (exchange last-trade time) when valid (> 0),
  with documented fallback to ``current_ts_ms`` (Upstox feed message time).
- Volume semantics:
  - Uses positive deltas of ``vtt`` (volume traded today) between consecutive ticks.
  - A tick is treated as a trade print ONLY when ``vtt`` increases (plus the
    session-open print when ``vtt == ltq > 0`` in the opening ``09:15`` minute).
  - Deduplicates ticks per ``(symbol, ist_date, eff_ts_ms, ltp, vtt)``.
  - On ``vtt`` decrease (rollover/counter reset), resets baseline without
    emitting negative volume and marks ``volume_unknown = True``.
  - On late-start / mid-session attach (initial ``vtt > ltq`` or after ``09:15``),
    initializes baseline without absorbing cumulative ``vtt`` and marks
    ``volume_unknown = True`` (and prepends missing pre-start bars as
    ``volume_unknown = True`` when ``fill_pre_start_bars=True``).
  - Computes ``ltq_volume`` side-by-side from qualifying trade prints for
    ``CANDLE_DIFF_REPORT.md`` reconciliation.

Does not guarantee:
- Fill of pre-session (``< 09:15``) or post-session (``>= 15:30``) auction prints.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
import hashlib
import math
from typing import Any, Iterable, Mapping, Sequence
from zoneinfo import ZoneInfo

import pandas as pd

from market.candles.aggregator import Candle, CandleAggregator
from market.data.events.market_event import MarketEvent, MarketEventType

IST = ZoneInfo("Asia/Kolkata")
_SESSION_START = time(9, 15)
_SESSION_END = time(15, 30)


@dataclass(slots=True)
class _BucketMeta:
    ltq_volume: float = 0.0
    volume_unknown: bool = False
    trade_count: int = 0
    tick_count: int = 0
    ts_source_fallback_count: int = 0
    max_trade_ts_ns: int = 0


@dataclass(slots=True)
class _SymbolSessionState:
    prev_vtt: float | None = None
    seen_keys: set[tuple[int, float, int]] = field(default_factory=set)
    first_bucket_by_tf: dict[int, datetime] = field(default_factory=dict)


def _floor_ist_bucket(ts: datetime, timeframe_minutes: int) -> datetime | None:
    local = ts.astimezone(IST)
    t = local.time()
    if t < _SESSION_START or t >= _SESSION_END:
        return None
    open_mins = _SESSION_START.hour * 60 + _SESSION_START.minute
    cur_mins = local.hour * 60 + local.minute
    offset = ((cur_mins - open_mins) // timeframe_minutes) * timeframe_minutes
    start_mins = open_mins + offset
    return datetime(
        local.year,
        local.month,
        local.day,
        start_mins // 60,
        start_mins % 60,
        tzinfo=IST,
    )


def _is_missing_num(val: Any) -> bool:
    if val is None:
        return True
    try:
        return not math.isfinite(float(val))
    except (TypeError, ValueError):
        return True


def _resolve_effective_ts_ms(tick: Mapping[str, Any]) -> tuple[int, bool] | None:
    """Return (timestamp_ms, used_fallback_current_ts) honoring ltt_ms -> current_ts_ms."""
    ltt = tick.get("ltt_ms")
    if not _is_missing_num(ltt) and int(ltt) > 0:
        return int(ltt), False
    cur = tick.get("current_ts_ms")
    if not _is_missing_num(cur) and int(cur) > 0:
        return int(cur), True
    return None


class TickCandleBridge:
    """Stateful streaming/replay bridge feeding validated trade prints into CandleAggregator."""

    def __init__(
        self,
        *,
        timeframes: Sequence[int] = (1, 5),
        exchange: str = "NSE",
        fill_pre_start_bars: bool = False,
    ) -> None:
        self.timeframes = tuple(sorted({int(tf) for tf in timeframes}))
        if not self.timeframes or any(tf <= 0 for tf in self.timeframes):
            raise ValueError(f"timeframes must be positive integers, got {timeframes!r}")
        self.exchange = exchange
        self.fill_pre_start_bars = bool(fill_pre_start_bars)
        self._aggregators: dict[int, CandleAggregator] = {
            tf: CandleAggregator(timeframe_minutes=tf) for tf in self.timeframes
        }
        self._states: dict[tuple[str, date], _SymbolSessionState] = {}
        self._bucket_meta: dict[tuple[int, str, datetime], _BucketMeta] = {}
        self._completed: dict[int, list[dict[str, Any]]] = {tf: [] for tf in self.timeframes}
        self._last_event_ts: dict[str, datetime] = {}

    def _emit_candle_row(self, tf: int, candle: Candle) -> dict[str, Any]:
        meta = self._bucket_meta.pop(
            (tf, candle.symbol, candle.timestamp),
            _BucketMeta(),
        )
        vtt_vol = float(candle.volume)
        ltq_vol = float(meta.ltq_volume)
        return {
            "symbol": candle.symbol,
            "exchange": candle.exchange,
            "timeframe_minutes": tf,
            "timestamp": candle.timestamp,
            "open": float(candle.open),
            "high": float(candle.high),
            "low": float(candle.low),
            "close": float(candle.close),
            "volume": vtt_vol,
            "vtt_volume": vtt_vol,
            "ltq_volume": ltq_vol,
            "volume_diff": vtt_vol - ltq_vol,
            "volume_unknown": bool(meta.volume_unknown),
            "trade_count": int(meta.trade_count),
            "tick_count": int(meta.tick_count),
            "ts_source_fallback_count": int(meta.ts_source_fallback_count),
        }

    def process_tick(self, tick: Mapping[str, Any]) -> dict[int, list[dict[str, Any]]]:
        """Process a single tick mapping matching B1's TICKS_SCHEMA."""
        emitted: dict[int, list[dict[str, Any]]] = {tf: [] for tf in self.timeframes}

        resolved = _resolve_effective_ts_ms(tick)
        if resolved is None:
            return emitted
        eff_ts_ms, used_fallback = resolved

        ltp_raw = tick.get("ltp")
        if _is_missing_num(ltp_raw) or float(ltp_raw) <= 0:
            return emitted
        ltp = float(ltp_raw)

        vtt_raw = tick.get("vtt")
        if _is_missing_num(vtt_raw) or float(vtt_raw) < 0:
            return emitted
        vtt = int(round(float(vtt_raw)))

        ltq_raw = tick.get("ltq")
        ltq = 0.0 if _is_missing_num(ltq_raw) else max(0.0, float(ltq_raw))

        symbol = str(tick.get("symbol", "")).strip().upper()
        if not symbol:
            return emitted

        eff_dt_ist = datetime.fromtimestamp(eff_ts_ms / 1000.0, tz=IST)
        # Filter cleanly against 1-minute NSE session [09:15, 15:30)
        b1 = _floor_ist_bucket(eff_dt_ist, 1)
        if b1 is None:
            return emitted

        sess_date = eff_dt_ist.date()
        state = self._states.setdefault((symbol, sess_date), _SymbolSessionState())

        # Dedupe strictly on (ltt_ms/eff_ts_ms, ltp, vtt) per symbol-session
        dedupe_key = (eff_ts_ms, round(ltp, 6), vtt)
        if dedupe_key in state.seen_keys:
            return emitted
        state.seen_keys.add(dedupe_key)

        for tf in self.timeframes:
            b_tf = _floor_ist_bucket(eff_dt_ist, tf)
            if b_tf is not None:
                if tf not in state.first_bucket_by_tf:
                    state.first_bucket_by_tf[tf] = b_tf
                bmeta = self._bucket_meta.setdefault((tf, symbol, b_tf), _BucketMeta())
                bmeta.tick_count += 1
                if used_fallback:
                    bmeta.ts_source_fallback_count += 1

        # Guard chronological monotonicity required by CandleAggregator in live mode
        last_dt = self._last_event_ts.get(symbol)
        if last_dt is not None and eff_dt_ist < last_dt:
            # Out-of-order exchange timestamp cannot move CandleAggregator backwards safely
            return emitted

        is_trade_print = False
        delta_vtt = 0.0
        ltq_add = 0.0
        mark_unknown = False

        if state.prev_vtt is None:
            # Very first observed tick of symbol-session
            state.prev_vtt = float(vtt)
            in_opening_min = (b1.hour == 9 and b1.minute == 15)
            if in_opening_min and vtt > 0 and abs(float(vtt) - ltq) <= 1e-6:
                # Genuine opening print where cumulative vtt equals opening ltq
                is_trade_print = True
                delta_vtt = float(vtt)
                ltq_add = float(ltq)
                mark_unknown = False
            else:
                # Late start / cumulative snapshot baseline: NEVER absorb cumulative vtt
                is_trade_print = True  # Open price bar with 0 absorbed cumulative volume
                delta_vtt = 0.0
                ltq_add = 0.0
                mark_unknown = True
        elif float(vtt) < state.prev_vtt:
            # Counter reset / rollover: restart baseline, never negative volume
            state.prev_vtt = float(vtt)
            is_trade_print = True
            delta_vtt = 0.0
            ltq_add = 0.0
            mark_unknown = True
        elif float(vtt) > state.prev_vtt:
            delta_vtt = float(vtt) - state.prev_vtt
            state.prev_vtt = float(vtt)
            is_trade_print = True
            ltq_add = ltq
            mark_unknown = False
        else:
            # vtt unchanged -> depth/quote update without trade print
            return emitted

        if not is_trade_print:
            return emitted

        recv_ns_raw = tick.get("recv_ts_wall_ns")
        recv_dt_ist = (
            datetime.fromtimestamp(int(recv_ns_raw) / 1_000_000_000.0, tz=IST)
            if not _is_missing_num(recv_ns_raw) and int(recv_ns_raw) > 0
            else eff_dt_ist
        )
        seq_raw = tick.get("seq")
        seq_val = int(seq_raw) if not _is_missing_num(seq_raw) else None

        self._last_event_ts[symbol] = eff_dt_ist
        ev = MarketEvent(
            event_id=f"{symbol}:{eff_ts_ms}:{vtt}",
            symbol=symbol,
            exchange=self.exchange,
            event_type=MarketEventType.TRADE,
            price=ltp,
            volume=delta_vtt,
            exchange_timestamp=eff_dt_ist,
            received_timestamp=recv_dt_ist,
            sequence_number=seq_val,
        )

        for tf in self.timeframes:
            b_tf = _floor_ist_bucket(eff_dt_ist, tf)
            if b_tf is None:
                continue
            bmeta = self._bucket_meta.setdefault((tf, symbol, b_tf), _BucketMeta())
            if delta_vtt > 0:
                bmeta.trade_count += 1
            bmeta.ltq_volume += ltq_add
            if mark_unknown:
                bmeta.volume_unknown = True

            completed = self._aggregators[tf].update(ev)
            if completed is not None:
                row = self._emit_candle_row(tf, completed)
                self._completed[tf].append(row)
                emitted[tf].append(row)

        return emitted

    def flush(self) -> dict[int, list[dict[str, Any]]]:
        """Flush any in-progress candles across all symbols and timeframes."""
        flushed: dict[int, list[dict[str, Any]]] = {tf: [] for tf in self.timeframes}
        for tf in self.timeframes:
            candles = self._aggregators[tf].flush()
            for candle in candles:
                row = self._emit_candle_row(tf, candle)
                self._completed[tf].append(row)
                flushed[tf].append(row)
        return flushed

    def to_dataframes(self) -> dict[int, pd.DataFrame]:
        """Return normalized per-timeframe candle DataFrames ordered by symbol & timestamp."""
        cols = [
            "symbol",
            "exchange",
            "timeframe_minutes",
            "timestamp",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "vtt_volume",
            "ltq_volume",
            "volume_diff",
            "volume_unknown",
            "trade_count",
            "tick_count",
            "ts_source_fallback_count",
        ]
        out: dict[int, pd.DataFrame] = {}
        for tf in self.timeframes:
            rows = list(self._completed[tf])
            if self.fill_pre_start_bars and self._states:
                for (sym, sdate), state in self._states.items():
                    first_b = state.first_bucket_by_tf.get(tf)
                    if first_b is None:
                        continue
                    cur = datetime(sdate.year, sdate.month, sdate.day, 9, 15, tzinfo=IST)
                    while cur < first_b:
                        rows.append(
                            {
                                "symbol": sym,
                                "exchange": self.exchange,
                                "timeframe_minutes": tf,
                                "timestamp": cur,
                                "open": float("nan"),
                                "high": float("nan"),
                                "low": float("nan"),
                                "close": float("nan"),
                                "volume": 0.0,
                                "vtt_volume": 0.0,
                                "ltq_volume": 0.0,
                                "volume_diff": 0.0,
                                "volume_unknown": True,
                                "trade_count": 0,
                                "tick_count": 0,
                                "ts_source_fallback_count": 0,
                            }
                        )
                        cur += timedelta(minutes=tf)

            if not rows:
                out[tf] = pd.DataFrame(columns=cols)
            else:
                df = pd.DataFrame(rows, columns=cols)
                df = df.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)
                out[tf] = df
        return out


def build_candles_from_ticks(
    ticks_df: pd.DataFrame,
    *,
    timeframes: Sequence[int] = (1, 5),
    exchange: str = "NSE",
    fill_pre_start_bars: bool = False,
) -> dict[int, pd.DataFrame]:
    """Deterministically build 1-min and 5-min IST candles from a B1 decoded ticks table."""
    bridge = TickCandleBridge(
        timeframes=timeframes,
        exchange=exchange,
        fill_pre_start_bars=fill_pre_start_bars,
    )
    if ticks_df.empty:
        return bridge.to_dataframes()

    working = ticks_df.copy()
    # Deterministic chronological ordering honoring (event_ts/ltt_ms, seq_no/seq)
    if "event_ts" in working.columns:
        eff_ms = pd.to_numeric(working["event_ts"], errors="coerce")
    elif "ltt_ms" in working.columns:
        ltt_num = pd.to_numeric(working["ltt_ms"], errors="coerce")
        cur_num = (
            pd.to_numeric(working["current_ts_ms"], errors="coerce")
            if "current_ts_ms" in working.columns
            else pd.Series(float("nan"), index=working.index)
        )
        eff_ms = ltt_num.where(ltt_num.notna() & (ltt_num > 0), cur_num)
    elif "timestamp_ms" in working.columns:
        eff_ms = pd.to_numeric(working["timestamp_ms"], errors="coerce")
    else:
        eff_ms = pd.Series(0.0, index=working.index)

    working["_eff_ms"] = eff_ms.fillna(0)
    if "seq_no" in working.columns:
        working["_seq_order"] = pd.to_numeric(working["seq_no"], errors="coerce").fillna(0)
    elif "seq" in working.columns:
        working["_seq_order"] = pd.to_numeric(working["seq"], errors="coerce").fillna(0)
    else:
        working["_seq_order"] = 0

    sort_cols = ["symbol", "_eff_ms", "_seq_order"]
    for extra in ("recv_ts_wall_ns", "conn_id"):
        if extra in working.columns:
            sort_cols.append(extra)
    working = working.sort_values(sort_cols, kind="stable")

    for rec in working.to_dict(orient="records"):
        bridge.process_tick(rec)
    bridge.flush()
    return bridge.to_dataframes()


def candles_sha256(candles_df: pd.DataFrame) -> str:
    """Compute a canonical deterministic SHA-256 over a candle DataFrame (replay G3 parity)."""
    if candles_df.empty:
        return hashlib.sha256(b"EMPTY").hexdigest()
    ordered = candles_df.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)
    csv_bytes = ordered.to_csv(index=False, float_format="%.10g").encode("utf-8")
    return hashlib.sha256(csv_bytes).hexdigest()

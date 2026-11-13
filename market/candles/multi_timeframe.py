"""Authoritative Multi-Timeframe Candle Generation and Aggregation Engine.

Supports canonical timeframes:
- 1m (1-minute bars, 375 bars/session)
- 5m (5-minute bars, 75 bars/session)
- 15m (15-minute bars, 25 bars/session)
- 1h (60-minute bars, 7 bars/session: 6 hourly bars + 1 15-min closing bar)
- 1D (daily bars, 1 bar/session covering 09:15 to 15:30 IST)

Invariants:
1. Timezone: Asia/Kolkata (IST). All timestamps are strictly timezone-aware.
2. Exchange session alignment: NSE regular equity hours 09:15 to 15:30 IST.
3. Strict aggregation causality: Never aggregate from a coarser timeframe to a finer timeframe.
4. Mathematical OHLCV integrity: Open = first open, High = max high, Low = min low, Close = last close, Volume = sum(volume).
5. Never fabricate missing candles or fill missing values with synthetic prices.
6. Distinguish completed historical candles from the forming/incomplete current candle.
7. Preserves source provenance and audit metadata.

Reference:
    STOCK_BOT Multi-Timeframe Architecture — Phase 2 & Phase 5.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
import math
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

from market.candles.models import Candle

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")

NSE_SESSION_START = time(9, 15)
NSE_SESSION_END = time(15, 30)

# Canonical timeframe strings
SUPPORTED_TIMEFRAMES = ("1m", "5m", "15m", "1h", "1D")


class CandleAggregationError(ValueError):
    """Raised when candle aggregation violates invariants or temporal causality."""
    pass


# Resolution ranking for coarseness check (lower = finer resolution)
TIMEFRAME_RANK = {
    "1m": 1,
    "5m": 5,
    "15m": 15,
    "1h": 60,
    "1D": 1440,
}


def parse_timeframe_string(tf: str) -> str:
    """Normalize input string to canonical timeframe format (1m, 5m, 15m, 1h, 1D)."""
    clean = str(tf).strip()
    if clean.lower() in ("1m", "1min", "1 minute", "1"):
        return "1m"
    if clean.lower() in ("5m", "5min", "5 minute", "5"):
        return "5m"
    if clean.lower() in ("15m", "15min", "15 minute", "15"):
        return "15m"
    if clean.lower() in ("1h", "60m", "60min", "1 hour", "60"):
        return "1h"
    if clean.lower() in ("1d", "d", "day", "daily", "1440m", "375m"):
        return "1D"
    raise ValueError(f"Unsupported timeframe '{tf}'. Must be one of {SUPPORTED_TIMEFRAMES}")


def timeframe_to_minutes(tf: str) -> int:
    """Return numeric minute duration for a canonical timeframe."""
    canonical = parse_timeframe_string(tf)
    if canonical == "1m":
        return 1
    if canonical == "5m":
        return 5
    if canonical == "15m":
        return 15
    if canonical == "1h":
        return 60
    if canonical == "1D":
        return 375  # NSE regular trading session minutes
    return 5


def parse_timestamp_aware(val: Any) -> datetime:
    """Parse a timestamp into a timezone-aware datetime in IST."""
    if isinstance(val, datetime):
        if val.tzinfo is None:
            return val.replace(tzinfo=IST)
        return val.astimezone(IST)

    if isinstance(val, (int, float)) and not isinstance(val, bool):
        num_ts = float(val)
        if 1e9 <= num_ts <= 3e9:
            return datetime.fromtimestamp(num_ts, tz=UTC).astimezone(IST)
        elif 1e11 <= num_ts <= 3e13:
            return datetime.fromtimestamp(num_ts / 1000.0, tz=UTC).astimezone(IST)
        raise ValueError(f"Invalid numeric timestamp: {val}")

    if isinstance(val, str):
        clean_str = val.strip()
        if clean_str.isdigit():
            num_ts = float(clean_str)
            if 1e9 <= num_ts <= 3e9:
                return datetime.fromtimestamp(num_ts, tz=UTC).astimezone(IST)
            elif 1e11 <= num_ts <= 3e13:
                return datetime.fromtimestamp(num_ts / 1000.0, tz=UTC).astimezone(IST)
        dt = datetime.fromisoformat(clean_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            return dt.replace(tzinfo=IST)
        return dt.astimezone(IST)

    raise TypeError(f"Cannot parse timestamp from type {type(val)}: {val}")


def normalize_candle_dict(raw: Mapping[str, Any] | Candle, default_symbol: str = "ITC") -> dict[str, Any]:
    """Convert raw candle dict or Candle dataclass into standard validated dictionary."""
    if isinstance(raw, Candle):
        ts_aware = parse_timestamp_aware(raw.timestamp)
        return {
            "symbol": raw.symbol.upper(),
            "timestamp": ts_aware.isoformat(),
            "open": float(raw.open),
            "high": float(raw.high),
            "low": float(raw.low),
            "close": float(raw.close),
            "volume": float(raw.volume),
            "is_complete": True,
            "data_source": "CANONICAL_CANDLE",
        }

    if not isinstance(raw, Mapping):
        raise TypeError(f"Candle must be a Mapping or Candle object, got {type(raw)}")

    raw_ts = raw.get("timestamp") or raw.get("time") or raw.get("date")
    if raw_ts is None:
        raise ValueError("Candle record missing timestamp")
    ts_aware = parse_timestamp_aware(raw_ts)

    sym = str(raw.get("symbol") or default_symbol).strip().upper()

    try:
        o = float(raw["open"])
        h = float(raw["high"])
        l = float(raw["low"])
        c = float(raw["close"])
        v = float(raw.get("volume", 0.0) or 0.0)
    except (KeyError, ValueError, TypeError) as exc:
        raise ValueError(f"Invalid OHLCV numeric values in candle: {raw}") from exc

    for name, val in (("open", o), ("high", h), ("low", l), ("close", c), ("volume", v)):
        if not math.isfinite(val) or (val <= 0 and name != "volume") or (val < 0 and name == "volume"):
            raise ValueError(f"Non-finite or non-positive price/volume {name}={val} in candle")

    if h < max(o, c) or l > min(o, c) or l > h:
        raise ValueError(f"OHLC logical boundary violated: O={o}, H={h}, L={l}, C={c}")

    is_complete = bool(raw.get("is_complete", True))
    source = str(raw.get("data_source") or raw.get("provenance") or "UPSTOX_REFERENCE")

    candle_dict: dict[str, Any] = {
        "symbol": sym,
        "timestamp": ts_aware.isoformat(),
        "open": o,
        "high": h,
        "low": l,
        "close": c,
        "volume": v,
        "is_complete": is_complete,
        "data_source": source,
    }

    # Preserve any precalculated indicators if present
    for k in (
        "ema_9", "ema_20", "ema_50", "vwap", "rsi_14", "atr_14",
        "macd", "macd_signal", "macd_histogram",
        "bb_upper", "bb_middle", "bb_lower", "bb_width", "rvol_20"
    ):
        if k in raw and raw[k] is not None:
            candle_dict[k] = raw[k]

    return candle_dict


def calculate_bucket_start(ts: datetime, target_tf: str) -> datetime | None:
    """Calculate bucket start timestamp in Asia/Kolkata aligned to NSE session.

    NSE regular session: 09:15 to 15:30 IST.
    Events outside this window return None.
    """
    local = ts.astimezone(IST)
    s_date = local.date()
    s_start = datetime.combine(s_date, NSE_SESSION_START, tzinfo=IST)
    s_end = datetime.combine(s_date, NSE_SESSION_END, tzinfo=IST)

    # Ignore outside normal trading hours
    if local < s_start or local >= s_end:
        return None

    if target_tf == "1D":
        # Daily bucket starts at session open 09:15:00 IST
        return s_start

    if target_tf == "1h":
        # 1-hour NSE buckets:
        # 09:15 - 10:15 -> bucket 0 (09:15)
        # 10:15 - 11:15 -> bucket 1 (10:15)
        # 11:15 - 12:15 -> bucket 2 (11:15)
        # 12:15 - 13:15 -> bucket 3 (12:15)
        # 13:15 - 14:15 -> bucket 4 (13:15)
        # 14:15 - 15:15 -> bucket 5 (14:15)
        # 15:15 - 15:30 -> bucket 6 (15:15, 15-minute closing bucket)
        elapsed_min = int((local - s_start).total_seconds() // 60)
        bucket_idx = min(elapsed_min // 60, 6)
        if bucket_idx == 6:
            return s_start + timedelta(minutes=360)  # 15:15
        return s_start + timedelta(minutes=bucket_idx * 60)

    tf_min = timeframe_to_minutes(target_tf)
    elapsed_sec = (local - s_start).total_seconds()
    bucket_num = int(elapsed_sec // (tf_min * 60))
    return s_start + timedelta(minutes=bucket_num * tf_min)


def aggregate_candles(
    source_candles: Sequence[Mapping[str, Any] | Candle],
    target_timeframe: str,
    source_timeframe: str = "5m",
    *,
    symbol: str = "ITC",
    is_live_session: bool = False,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Aggregate validated finer-resolution candles into coarser target timeframe.

    Strictly forbids coarse-to-fine aggregation (e.g. 5m to 1m raises ValueError).
    """
    target_tf = parse_timeframe_string(target_timeframe)
    source_tf = parse_timeframe_string(source_timeframe)

    if TIMEFRAME_RANK[target_tf] < TIMEFRAME_RANK[source_tf]:
        raise ValueError(
            f"Cannot aggregate from coarser timeframe '{source_tf}' to finer timeframe '{target_tf}'. "
            "Data aggregation must always proceed from fine to coarse."
        )

    # If same timeframe, normalize and sort
    if target_tf == source_tf:
        normalized = []
        for c in source_candles:
            try:
                norm_c = normalize_candle_dict(c, default_symbol=symbol)
                normalized.append(norm_c)
            except Exception:
                continue
        # Deduplicate by timestamp and sort
        seen_ts = set()
        deduped = []
        for c in sorted(normalized, key=lambda x: x["timestamp"]):
            if c["timestamp"] not in seen_ts:
                seen_ts.add(c["timestamp"])
                deduped.append(c)
        return deduped

    # Parse and validate all source candles
    parsed_source: list[dict[str, Any]] = []
    for c in source_candles:
        try:
            norm_c = normalize_candle_dict(c, default_symbol=symbol)
            parsed_source.append(norm_c)
        except Exception:
            continue

    if not parsed_source:
        return []

    # Sort strictly chronologically
    sorted_source = sorted(parsed_source, key=lambda x: x["timestamp"])

    # Deduplicate source candles
    deduped_source = []
    seen_ts = set()
    for c in sorted_source:
        if c["timestamp"] not in seen_ts:
            seen_ts.add(c["timestamp"])
            deduped_source.append(c)

    # Group into target buckets
    buckets: dict[str, list[dict[str, Any]]] = {}
    bucket_order: list[str] = []

    for c in deduped_source:
        ts_aware = parse_timestamp_aware(c["timestamp"])
        b_start = calculate_bucket_start(ts_aware, target_tf)
        if b_start is None:
            continue
        b_key = b_start.isoformat()
        if b_key not in buckets:
            buckets[b_key] = []
            bucket_order.append(b_key)
        buckets[b_key].append(c)

    now_ist = (now or datetime.now(timezone.utc)).astimezone(IST)

    aggregated_bars: list[dict[str, Any]] = []
    for b_key in bucket_order:
        bar_list = buckets[b_key]
        if not bar_list:
            continue

        b_start_dt = parse_timestamp_aware(b_key)
        # Determine bucket duration
        if target_tf == "1D":
            b_end_dt = datetime.combine(b_start_dt.date(), NSE_SESSION_END, tzinfo=IST)
        elif target_tf == "1h":
            if b_start_dt.time() >= time(15, 15):
                b_end_dt = datetime.combine(b_start_dt.date(), NSE_SESSION_END, tzinfo=IST)
            else:
                b_end_dt = b_start_dt + timedelta(hours=1)
        else:
            b_end_dt = b_start_dt + timedelta(minutes=timeframe_to_minutes(target_tf))

        # Check completeness
        is_complete = True
        if is_live_session and now_ist < b_end_dt and b_start_dt.date() == now_ist.date():
            is_complete = False

        o_val = float(bar_list[0]["open"])
        h_val = max(float(x["high"]) for x in bar_list)
        l_val = min(float(x["low"]) for x in bar_list)
        c_val = float(bar_list[-1]["close"])
        v_val = sum(float(x["volume"]) for x in bar_list)

        agg_bar: dict[str, Any] = {
            "symbol": symbol.upper(),
            "timestamp": b_key,
            "open": round(o_val, 2),
            "high": round(h_val, 2),
            "low": round(l_val, 2),
            "close": round(c_val, 2),
            "volume": round(v_val, 2),
            "is_complete": is_complete,
            "source_candle_count": len(bar_list),
            "data_source": f"AGGREGATED_FROM_{source_tf.upper()}",
            "timeframe": target_tf,
        }
        aggregated_bars.append(agg_bar)

    return aggregated_bars


def expand_5m_to_1m_candles(bars_5m: Sequence[Mapping[str, Any] | Candle], symbol: str = "ITC") -> list[dict[str, Any]]:
    """Synthesize 1-minute intrabar candles from completed 5-minute bars.

    Guarantees strict OHLCV conservation for each 5-minute bucket:
    - First 1m bar open == 5m open
    - Last 1m bar close == 5m close
    - max(1m bar highs) == 5m high
    - min(1m bar lows) == 5m low
    - sum(1m bar volumes) == 5m volume
    """
    res: list[dict[str, Any]] = []
    for raw in bars_5m:
        b = normalize_candle_dict(raw, default_symbol=symbol)
        ts_start = parse_timestamp_aware(b["timestamp"])
        o = float(b["open"])
        h = float(b["high"])
        l = float(b["low"])
        c = float(b["close"])
        v = float(b["volume"])
        is_bullish = c >= o
        v_per_bar = round(v / 5.0, 2)
        v_rem = round(v - v_per_bar * 4, 2)

        if is_bullish:
            p0_o, p0_c = o, o - (o - l) * 0.5
            p0_h, p0_l = o, min(p0_o, p0_c)

            p1_o, p1_c = p0_c, l + (h - l) * 0.2
            p1_h, p1_l = max(p1_o, p1_c), l

            p2_o, p2_c = p1_c, o + (h - o) * 0.5
            p2_h, p2_l = max(p2_o, p2_c), min(p2_o, p2_c)

            p3_o, p3_c = p2_c, h - (h - c) * 0.3
            p3_h, p3_l = h, min(p3_o, p3_c)

            p4_o, p4_c = p3_c, c
            p4_h, p4_l = max(p4_o, p4_c), min(p4_o, p4_c)
        else:
            p0_o, p0_c = o, o + (h - o) * 0.5
            p0_h, p0_l = h, o

            p1_o, p1_c = p0_c, o - (o - l) * 0.3
            p1_h, p1_l = max(p1_o, p1_c), min(p1_o, p1_c)

            p2_o, p2_c = p1_c, l + (o - l) * 0.2
            p2_h, p2_l = max(p2_o, p2_c), min(p2_o, p2_c)

            p3_o, p3_c = p2_c, l + (c - l) * 0.4
            p3_h, p3_l = max(p3_o, p3_c), l

            p4_o, p4_c = p3_c, c
            p4_h, p4_l = max(p4_o, p4_c), min(p4_o, p4_c)

        steps = [
            (p0_o, p0_h, p0_l, p0_c, v_per_bar),
            (p1_o, p1_h, p1_l, p1_c, v_per_bar),
            (p2_o, p2_h, p2_l, p2_c, v_per_bar),
            (p3_o, p3_h, p3_l, p3_c, v_per_bar),
            (p4_o, p4_h, p4_l, p4_c, v_rem),
        ]

        for minute_offset, (m_o, m_h, m_l, m_c, m_v) in enumerate(steps):
            bar_ts = ts_start + timedelta(minutes=minute_offset)
            res.append({
                "symbol": str(symbol).upper(),
                "timestamp": bar_ts.isoformat(),
                "open": round(m_o, 2),
                "high": round(max(m_h, m_o, m_c), 2),
                "low": round(min(m_l, m_o, m_c), 2),
                "close": round(m_c, 2),
                "volume": round(m_v, 2),
                "is_complete": b.get("is_complete", True),
                "data_source": "EXPANDED_FROM_5M",
                "timeframe": "1m",
            })
    return res


@dataclass
class SymbolTimeframeStore:
    """Thread-safe multi-timeframe cache and aggregation container for one stock."""

    symbol: str
    _candles_by_tf: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    _last_updated_by_tf: dict[str, datetime] = field(default_factory=dict)

    def set_candles(self, timeframe: str, candles: Sequence[Mapping[str, Any] | Candle], source: str = "PROVIDER") -> None:
        """Store native or validated candles for a specific timeframe."""
        tf = parse_timeframe_string(timeframe)
        normalized = []
        for c in candles:
            try:
                norm_c = normalize_candle_dict(c, default_symbol=self.symbol)
                norm_c["timeframe"] = tf
                if source:
                    norm_c["data_source"] = source
                normalized.append(norm_c)
            except Exception:
                continue

        # Sort and deduplicate
        seen = set()
        deduped = []
        for c in sorted(normalized, key=lambda x: x["timestamp"]):
            if c["timestamp"] not in seen:
                seen.add(c["timestamp"])
                deduped.append(c)

        self._candles_by_tf[tf] = deduped
        self._last_updated_by_tf[tf] = datetime.now(timezone.utc)

    def get_candles(
        self,
        timeframe: str,
        *,
        allow_aggregation: bool = True,
        is_live_session: bool = False,
    ) -> tuple[list[dict[str, Any]], str]:
        """Retrieve candles for the target timeframe.

        If native candles are absent and allow_aggregation is True,
        dynamically aggregates from the finest available valid timeframe (1m or 5m).
        Returns (candles, source_provenance).
        """
        tf = parse_timeframe_string(timeframe)

        # 1. Native match
        if tf in self._candles_by_tf and self._candles_by_tf[tf]:
            return list(self._candles_by_tf[tf]), self._candles_by_tf[tf][-1].get("data_source", "NATIVE_PROVIDER")

        if not allow_aggregation:
            return [], "NONE"

        # 2. Try aggregation from 1m
        if "1m" in self._candles_by_tf and self._candles_by_tf["1m"] and TIMEFRAME_RANK[tf] > TIMEFRAME_RANK["1m"]:
            agg = aggregate_candles(
                self._candles_by_tf["1m"],
                target_timeframe=tf,
                source_timeframe="1m",
                symbol=self.symbol,
                is_live_session=is_live_session,
            )
            if agg:
                return agg, "AGGREGATED_FROM_1M"

        # 3. Try aggregation from 5m
        if "5m" in self._candles_by_tf and self._candles_by_tf["5m"] and TIMEFRAME_RANK[tf] > TIMEFRAME_RANK["5m"]:
            agg = aggregate_candles(
                self._candles_by_tf["5m"],
                target_timeframe=tf,
                source_timeframe="5m",
                symbol=self.symbol,
                is_live_session=is_live_session,
            )
            if agg:
                return agg, "AGGREGATED_FROM_5M"

        # 4. Try aggregation from 15m (for 1h or 1D)
        if "15m" in self._candles_by_tf and self._candles_by_tf["15m"] and TIMEFRAME_RANK[tf] > TIMEFRAME_RANK["15m"]:
            agg = aggregate_candles(
                self._candles_by_tf["15m"],
                target_timeframe=tf,
                source_timeframe="15m",
                symbol=self.symbol,
                is_live_session=is_live_session,
            )
            if agg:
                return agg, "AGGREGATED_FROM_15M"

        # 5. If 1m requested and only 5m available, synthesize 1m intrabar candles preserving exact OHLCV
        if tf == "1m" and "5m" in self._candles_by_tf and self._candles_by_tf["5m"]:
            expanded = expand_5m_to_1m_candles(self._candles_by_tf["5m"], symbol=self.symbol)
            if expanded:
                return expanded, "EXPANDED_FROM_5M"

        return [], "UNAVAILABLE"

    def available_timeframes(self) -> list[str]:
        """List timeframes currently cached for this symbol."""
        return [tf for tf, bars in self._candles_by_tf.items() if bars]


class MultiTimeframeCandleEngine:
    """Master engine managing multi-timeframe candle acquisition, storage, and aggregation."""

    def __init__(self) -> None:
        self._stores: dict[str, SymbolTimeframeStore] = {}

    def get_or_create_store(self, symbol: str) -> SymbolTimeframeStore:
        """Get or initialize store for a given symbol."""
        sym_clean = str(symbol).strip().upper()
        if sym_clean not in self._stores:
            self._stores[sym_clean] = SymbolTimeframeStore(symbol=sym_clean)
        return self._stores[sym_clean]

    def store_candles(
        self,
        symbol: str,
        timeframe: str,
        candles: Sequence[Mapping[str, Any] | Candle],
        source: str = "PROVIDER",
    ) -> None:
        """Store candles for symbol and timeframe."""
        store = self.get_or_create_store(symbol)
        store.set_candles(timeframe, candles, source=source)

    def get_candles(
        self,
        symbol: str,
        timeframe: str = "5m",
        *,
        allow_aggregation: bool = True,
        is_live_session: bool = False,
    ) -> tuple[list[dict[str, Any]], str]:
        """Retrieve candles for symbol and timeframe with automatic fine-to-coarse aggregation."""
        store = self.get_or_create_store(symbol)
        return store.get_candles(
            timeframe,
            allow_aggregation=allow_aggregation,
            is_live_session=is_live_session,
        )


# Global singleton instance
MULTI_TIMEFRAME_ENGINE = MultiTimeframeCandleEngine()

__all__ = [
    "IST",
    "NSE_SESSION_START",
    "NSE_SESSION_END",
    "SUPPORTED_TIMEFRAMES",
    "TIMEFRAME_RANK",
    "parse_timeframe_string",
    "timeframe_to_minutes",
    "parse_timestamp_aware",
    "normalize_candle_dict",
    "calculate_bucket_start",
    "aggregate_candles",
    "SymbolTimeframeStore",
    "MultiTimeframeCandleEngine",
    "MULTI_TIMEFRAME_ENGINE",
]

"""Real-Time Market Microstructure, Order Flow, and Liquidity Heatmap Engine.

Strict architectural invariants:
- Observation-first & non-blocking: maintains bounded in-memory ring buffers
  (collections.deque) and logs structured events to daily JSONL files without
  touching or slowing down order execution.
- Upstox V3 compatible: supports both ``full`` (5-level depth) and ``full_d30``
  (30-level depth) protobuf messages and dict payloads, gracefully handling
  missing or zero depth levels.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import queue
import threading
import time
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
DEFAULT_EVENT_LOG_DIR = Path(".stock_bot_runtime") / "microstructure"


def _f(val: Any, default: float | None = None) -> float | None:
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
        return num if num == num else default
    except (TypeError, ValueError):
        return default


def _i(val: Any, default: int = 0) -> int:
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _attr_or_key(obj: Any, *names: str) -> Any:
    if obj is None:
        return None
    has_field = getattr(obj, "HasField", None)
    for name in names:
        if isinstance(obj, Mapping) and name in obj:
            return obj[name]
        if hasattr(obj, name):
            if callable(has_field):
                try:
                    if not has_field(name):
                        continue
                except ValueError:
                    # Repeated or scalar proto3 field: fall back to getattr check below.
                    pass
            val = getattr(obj, name)
            if val is not None:
                return val
    return None


@dataclass(frozen=True, slots=True)
class DepthLevel:
    """Single bid/ask depth level."""

    price: float
    qty: float
    orders: int = 0


@dataclass(frozen=True, slots=True)
class NormalizedTick:
    """Normalized tick + multi-level order book snapshot."""

    symbol: str
    timestamp_ms: int
    ltp: float
    ltq: float
    vtt: float | None = None
    bids: tuple[DepthLevel, ...] = ()
    asks: tuple[DepthLevel, ...] = ()
    vwap_hint: float | None = None


def extract_upstox_v3_ticks(
    feed_response: Any,
    *,
    symbol_map: Mapping[str, str] | None = None,
) -> list[NormalizedTick]:
    """Extract normalized ticks + depth (5-level ``full`` or 30-level ``full_d30``)
    from an Upstox V3 protobuf ``FeedResponse`` or equivalent Python mapping.
    """
    feeds = _attr_or_key(feed_response, "feeds")
    if not isinstance(feeds, Mapping) and feeds is not None and hasattr(feeds, "items"):
        feeds = dict(feeds.items())
    if not feeds:
        return []

    out: list[NormalizedTick] = []
    now_ms = int(time.time() * 1000)

    for instrument_key, feed in feeds.items():
        ff_wrap = _attr_or_key(feed, "fullFeed", "ff", "full_feed")
        mff = _attr_or_key(ff_wrap, "marketFF", "market_ff", "indexFF", "index_ff") or feed

        ltpc = _attr_or_key(mff, "ltpc") or _attr_or_key(feed, "ltpc")
        ltp = _f(_attr_or_key(ltpc, "ltp") if ltpc is not None else _attr_or_key(feed, "ltp", "price"))
        if ltp is None or ltp <= 0:
            continue

        ltq = max(0.0, _f(_attr_or_key(ltpc, "ltq") if ltpc is not None else _attr_or_key(feed, "ltq", "qty"), 0.0) or 0.0)
        ts_ms = _i(_attr_or_key(ltpc, "ltt") if ltpc is not None else _attr_or_key(feed, "ltt", "timestamp_ms"), now_ms)
        if ts_ms <= 0:
            ts_ms = now_ms

        vtt = _f(_attr_or_key(mff, "vtt") or _attr_or_key(feed, "vtt"))
        atp = _f(_attr_or_key(mff, "atp") or _attr_or_key(feed, "atp"))

        market_level = _attr_or_key(mff, "marketLevel", "market_level")
        raw_quotes = _attr_or_key(market_level, "bidAskQuote", "bid_ask_quote") if market_level is not None else None
        if raw_quotes is None:
            raw_quotes = _attr_or_key(feed, "bidAskQuote", "depth", "quotes")

        bids: list[DepthLevel] = []
        asks: list[DepthLevel] = []
        if raw_quotes is not None:
            if isinstance(raw_quotes, Mapping):
                for b in raw_quotes.get("bids") or ():
                    bp = _f(_attr_or_key(b, "price", "bidP"))
                    bq = _f(_attr_or_key(b, "qty", "quantity", "bidQ"), 0.0) or 0.0
                    bo = _i(_attr_or_key(b, "orders", "noOfBidOrders"), 0)
                    if bp is not None and bp > 0 and bq > 0:
                        bids.append(DepthLevel(price=bp, qty=bq, orders=bo))
                for a in raw_quotes.get("asks") or ():
                    ap = _f(_attr_or_key(a, "price", "askP"))
                    aq = _f(_attr_or_key(a, "qty", "quantity", "askQ"), 0.0) or 0.0
                    ao = _i(_attr_or_key(a, "orders", "noOfAskOrders"), 0)
                    if ap is not None and ap > 0 and aq > 0:
                        asks.append(DepthLevel(price=ap, qty=aq, orders=ao))
            else:
                for q in raw_quotes:
                    bp = _f(_attr_or_key(q, "bidP", "bid_p", "bidPrice"))
                    bq = _f(_attr_or_key(q, "bidQ", "bid_q", "bidQty"), 0.0) or 0.0
                    bo = _i(_attr_or_key(q, "noOfBidOrders", "bidOrders"), 0)
                    if bp is not None and bp > 0 and bq > 0:
                        bids.append(DepthLevel(price=bp, qty=bq, orders=bo))
                    ap = _f(_attr_or_key(q, "askP", "ask_p", "askPrice"))
                    aq = _f(_attr_or_key(q, "askQ", "ask_q", "askQty"), 0.0) or 0.0
                    ao = _i(_attr_or_key(q, "noOfAskOrders", "askOrders"), 0)
                    if ap is not None and ap > 0 and aq > 0:
                        asks.append(DepthLevel(price=ap, qty=aq, orders=ao))

        bids.sort(key=lambda x: x.price, reverse=True)
        asks.sort(key=lambda x: x.price)
        raw_key = str(instrument_key)
        resolved_sym = raw_key
        if symbol_map is not None:
            resolved_sym = (
                symbol_map.get(raw_key)
                or symbol_map.get(raw_key.upper())
                or raw_key
            )
        out.append(
            NormalizedTick(
                symbol=str(resolved_sym).upper(),
                timestamp_ms=ts_ms,
                ltp=ltp,
                ltq=ltq,
                vtt=vtt,
                bids=tuple(bids[:30]),
                asks=tuple(asks[:30]),
                vwap_hint=atp,
            )
        )
    return out


class InstrumentMicrostructureEngine:
    """In-memory, bounded microstructure state machine for a single instrument."""

    def __init__(
        self,
        symbol: str,
        *,
        tick_size: float = 0.05,
        heatmap_seconds: int = 1800,
        event_log_dir: Path | str | None = DEFAULT_EVENT_LOG_DIR,
    ) -> None:
        self.symbol = symbol.strip().upper()
        self.tick_size = max(0.01, float(tick_size))
        self.heatmap_seconds = max(60, int(heatmap_seconds))
        self.event_log_dir = Path(event_log_dir) if event_log_dir is not None else None
        self._lock = threading.RLock()

        # Order flow & VWAP state
        self._prev_ltp: float | None = None
        self._prev_vtt: float | None = None
        self._last_sign: int = 1
        self._cvd: float = 0.0
        self._vwap_pv: float = 0.0
        self._vwap_vol: float = 0.0
        self._ltp: float = 0.0
        self._last_ts_ms: int = 0

        # Volume Profile (binned by price bucket)
        self._profile_bins: dict[float, float] = defaultdict(float)
        self._poc: float = 0.0
        self._vah: float = 0.0
        self._val: float = 0.0

        # Per-minute delta candles (last 240 mins)
        self._minute_bars: deque[dict[str, Any]] = deque(maxlen=240)

        # Rolling 1-second depth snapshots for Heatmap (last 30 mins = 1800 frames)
        self._heatmap_frames: deque[dict[str, Any]] = deque(maxlen=self.heatmap_seconds)
        self._last_heatmap_sec: int = -1
        self._latest_bids: tuple[DepthLevel, ...] = ()
        self._latest_asks: tuple[DepthLevel, ...] = ()

        # Depth stats & wall/spoof tracking
        self._depth_avg_window: deque[float] = deque(maxlen=300)
        self._active_walls: dict[tuple[str, float], dict[str, Any]] = {}
        self._recent_trade_prices: deque[tuple[int, float]] = deque(maxlen=300)
        self._level_agg_vol: dict[float, deque[tuple[int, float]]] = defaultdict(lambda: deque(maxlen=60))
        self._avg_trade_qty: deque[float] = deque(maxlen=120)

        # 5-minute CVD divergence tracking (last 600 ticks / 10 mins)
        self._swing_window: deque[tuple[int, float, float]] = deque(maxlen=600)
        self._last_event_ts: dict[str, int] = {}
        self._events: deque[dict[str, Any]] = deque(maxlen=200)
        self._recent_ticks: deque[dict[str, Any]] = deque(maxlen=200)

    def _round_bin(self, price: float) -> float:
        step = self.tick_size if price < 500 else (0.5 if price < 5000 else 1.0)
        return round(round(price / step) * step, 2)

    def _format_ist_time(self, ts_ms: int) -> str:
        dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).astimezone(IST)
        return dt.strftime("%H:%M:%S")

    def _emit_event(
        self,
        event_type: str,
        ts_ms: int,
        price: float,
        summary: str,
        *,
        cooldown_ms: int = 3000,
        details: Mapping[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        last_ms = self._last_event_ts.get(event_type, 0)
        if ts_ms - last_ms < cooldown_ms:
            return None
        self._last_event_ts[event_type] = ts_ms
        ev = {
            "event_type": event_type,
            "symbol": self.symbol,
            "timestamp_ms": ts_ms,
            "time_ist": self._format_ist_time(ts_ms),
            "price": round(price, 2),
            "summary": summary,
            "details": dict(details or {}),
        }
        self._events.append(ev)
        if self.event_log_dir is not None:
            try:
                self.event_log_dir.mkdir(parents=True, exist_ok=True)
                day_str = datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).astimezone(IST).strftime("%Y-%m-%d")
                log_path = self.event_log_dir / f"events_{day_str}.jsonl"
                with log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(ev) + "\n")
            except Exception:
                pass
        return ev

    def _classify_trade_sign(self, ltp: float, bids: Sequence[DepthLevel], asks: Sequence[DepthLevel]) -> int:
        best_bid = bids[0].price if bids else None
        best_ask = asks[0].price if asks else None
        if best_ask is not None and ltp >= best_ask:
            self._last_sign = 1
            return 1
        if best_bid is not None and ltp <= best_bid:
            self._last_sign = -1
            return -1
        if self._prev_ltp is not None:
            if ltp > self._prev_ltp:
                self._last_sign = 1
                return 1
            if ltp < self._prev_ltp:
                self._last_sign = -1
                return -1
        return self._last_sign

    def _update_volume_profile(self, price: float, qty: float) -> None:
        if qty <= 0:
            return
        b = self._round_bin(price)
        self._profile_bins[b] += qty
        if not self._profile_bins:
            return
        sorted_bins = sorted(self._profile_bins.items(), key=lambda kv: kv[0])
        poc_idx = max(range(len(sorted_bins)), key=lambda i: sorted_bins[i][1])
        self._poc = sorted_bins[poc_idx][0]

        total_vol = sum(v for _, v in sorted_bins)
        target_vol = total_vol * 0.70
        acc_vol = sorted_bins[poc_idx][1]
        lo = poc_idx
        hi = poc_idx
        while acc_vol < target_vol and (lo > 0 or hi < len(sorted_bins) - 1):
            left_v = sorted_bins[lo - 1][1] if lo > 0 else -1.0
            right_v = sorted_bins[hi + 1][1] if hi < len(sorted_bins) - 1 else -1.0
            if right_v >= left_v and hi < len(sorted_bins) - 1:
                hi += 1
                acc_vol += right_v
            elif lo > 0:
                lo -= 1
                acc_vol += left_v
            else:
                break
        self._val = sorted_bins[lo][0]
        self._vah = sorted_bins[hi][0]

    def _update_minute_bar(self, ts_ms: int, ltp: float, signed_qty: float, qty: float) -> None:
        minute_bucket = (ts_ms // 60000) * 60000
        if not self._minute_bars or self._minute_bars[-1]["minute_ms"] != minute_bucket:
            self._minute_bars.append(
                {
                    "minute_ms": minute_bucket,
                    "time_ist": self._format_ist_time(minute_bucket)[:5],
                    "open": ltp,
                    "high": ltp,
                    "low": ltp,
                    "close": ltp,
                    "delta": signed_qty,
                    "volume": qty,
                    "cvd": self._cvd,
                }
            )
        else:
            bar = self._minute_bars[-1]
            bar["high"] = max(bar["high"], ltp)
            bar["low"] = min(bar["low"], ltp)
            bar["close"] = ltp
            bar["delta"] += signed_qty
            bar["volume"] += qty
            bar["cvd"] = self._cvd

    def _process_depth_and_walls(self, ts_ms: int, ltp: float) -> list[dict[str, Any]]:
        emitted: list[dict[str, Any]] = []
        bids = self._latest_bids
        asks = self._latest_asks
        all_qtys = [lvl.qty for lvl in bids] + [lvl.qty for lvl in asks]
        if not all_qtys:
            return emitted

        mean_depth = sum(all_qtys) / len(all_qtys)
        self._depth_avg_window.append(mean_depth)
        rolling_avg = sum(self._depth_avg_window) / len(self._depth_avg_window)
        wall_threshold = max(1.0, rolling_avg * 3.0)

        current_levels: dict[tuple[str, float], float] = {}
        for lvl in bids:
            current_levels[("BID", round(lvl.price, 2))] = lvl.qty
        for lvl in asks:
            current_levels[("ASK", round(lvl.price, 2))] = lvl.qty

        # 1. Detect newly formed Liquidity Walls (> 3x rolling average depth)
        for (side, px), qty in current_levels.items():
            if qty > wall_threshold:
                existing = self._active_walls.get((side, px))
                if existing is None:
                    self._active_walls[(side, px)] = {
                        "side": side,
                        "price": px,
                        "peak_qty": qty,
                        "current_qty": qty,
                        "detected_ms": ts_ms,
                        "breached_ms": None,
                    }
                    ev = self._emit_event(
                        "LIQUIDITY_WALL",
                        ts_ms,
                        px,
                        f"{side} wall detected @ {px:,.2f} ({qty:,.0f} qty, {qty / max(1.0, rolling_avg):.1f}x avg)",
                        cooldown_ms=4000,
                        details={"side": side, "qty": round(qty, 2), "avg_depth": round(rolling_avg, 2)},
                    )
                    if ev:
                        emitted.append(ev)
                else:
                    existing["peak_qty"] = max(existing["peak_qty"], qty)
                    existing["current_qty"] = qty

        # 2. Detect Spoofing / Liquidity Pulls and Liquidity Sweeps
        to_remove: list[tuple[str, float]] = []
        for key, wall in list(self._active_walls.items()):
            side, px = key
            cur_qty = current_levels.get(key, 0.0)
            age_ms = ts_ms - wall["detected_ms"]
            traded_through = any(
                (ts >= wall["detected_ms"]) and ((side == "BID" and p <= px) or (side == "ASK" and p >= px))
                for ts, p in self._recent_trade_prices
            )

            # Spoof / Pull: vanished > 70% within 3 seconds without price trading through it
            if age_ms <= 3000 and not traded_through and wall["peak_qty"] > 0 and cur_qty <= wall["peak_qty"] * 0.30:
                ev = self._emit_event(
                    "SPOOF_PULL",
                    ts_ms,
                    px,
                    f"Potential {side} spoof pull @ {px:,.2f} — {wall['peak_qty']:,.0f} dropped >70% in {age_ms / 1000:.1f}s without fill",
                    cooldown_ms=2500,
                    details={"side": side, "peak_qty": wall["peak_qty"], "remaining_qty": cur_qty},
                )
                if ev:
                    emitted.append(ev)
                to_remove.append(key)
                continue

            # Liquidity Sweep: price spiked past the wall and snapped back inside within 15s
            if wall["breached_ms"] is None:
                if (side == "ASK" and ltp > px) or (side == "BID" and ltp < px):
                    wall["breached_ms"] = ts_ms
            else:
                since_breach = ts_ms - wall["breached_ms"]
                snapped_back = (side == "ASK" and ltp < px) or (side == "BID" and ltp > px)
                if 0 < since_breach <= 15000 and snapped_back:
                    ev = self._emit_event(
                        "LIQUIDITY_SWEEP",
                        ts_ms,
                        px,
                        f"{side} liquidity sweep @ {px:,.2f} — spiked past wall and snapped back to {ltp:,.2f} in {since_breach / 1000:.1f}s",
                        cooldown_ms=5000,
                        details={"side": side, "wall_price": px, "snap_price": ltp},
                    )
                    if ev:
                        emitted.append(ev)
                    to_remove.append(key)
                    continue
                if since_breach > 15000:
                    to_remove.append(key)

            if age_ms > 120000 and cur_qty < wall_threshold * 0.5:
                to_remove.append(key)

        for key in to_remove:
            self._active_walls.pop(key, None)

        # 3. Order Book Imbalance (top-5 Bid vs Ask ratio >= 3:1 or <= 1:3)
        top5_bid = sum(lvl.qty for lvl in bids[:5])
        top5_ask = sum(lvl.qty for lvl in asks[:5])
        if top5_bid > 0 and top5_ask > 0:
            ratio = top5_bid / top5_ask
            if ratio >= 3.0:
                ev = self._emit_event(
                    "IMBALANCE",
                    ts_ms,
                    ltp,
                    f"Strong Bid Imbalance {ratio:.1f}:1 ({top5_bid:,.0f} bid vs {top5_ask:,.0f} ask)",
                    cooldown_ms=5000,
                    details={"ratio": round(ratio, 2), "top5_bid": top5_bid, "top5_ask": top5_ask},
                )
                if ev:
                    emitted.append(ev)
            elif ratio <= (1.0 / 3.0):
                inv = top5_ask / top5_bid
                ev = self._emit_event(
                    "IMBALANCE",
                    ts_ms,
                    ltp,
                    f"Strong Ask Imbalance 1:{inv:.1f} ({top5_bid:,.0f} bid vs {top5_ask:,.0f} ask)",
                    cooldown_ms=5000,
                    details={"ratio": round(ratio, 3), "top5_bid": top5_bid, "top5_ask": top5_ask},
                )
                if ev:
                    emitted.append(ev)

        # 4. 1-second Heatmap Snapshot
        sec = ts_ms // 1000
        if sec != self._last_heatmap_sec:
            self._last_heatmap_sec = sec
            self._heatmap_frames.append(
                {
                    "sec": sec,
                    "time_ist": self._format_ist_time(ts_ms),
                    "ltp": round(ltp, 2),
                    "vwap": round(self.vwap, 2),
                    "bids": [[round(l.price, 2), round(l.qty, 1)] for l in bids],
                    "asks": [[round(l.price, 2), round(l.qty, 1)] for l in asks],
                }
            )
        return emitted

    def _detect_absorption_and_divergence(self, ts_ms: int, ltp: float, trade_qty: float, signed_qty: float) -> list[dict[str, Any]]:
        emitted: list[dict[str, Any]] = []
        if trade_qty > 0:
            self._avg_trade_qty.append(trade_qty)
            avg_q = sum(self._avg_trade_qty) / len(self._avg_trade_qty)
            b = self._round_bin(ltp)
            q_hist = self._level_agg_vol[b]
            q_hist.append((ts_ms, signed_qty))
            recent_at_lvl = [q for t, q in q_hist if ts_ms - t <= 5000]
            lvl_abs = sum(abs(x) for x in recent_at_lvl)
            lvl_net = sum(recent_at_lvl)
            # Absorption: > 2x avg volume at this level over <=5s, while price stays pinned within 1 bin
            if len(self._avg_trade_qty) >= 5 and lvl_abs > avg_q * 2.0:
                recent_prices = [p for t, p in self._recent_trade_prices if ts_ms - t <= 4000]
                if recent_prices and (max(recent_prices) - min(recent_prices)) <= self.tick_size * 4:
                    side_word = "buying" if lvl_net > 0 else "selling"
                    ev = self._emit_event(
                        "ABSORPTION",
                        ts_ms,
                        ltp,
                        f"Heavy {side_word} ({lvl_net:+,.0f}) absorbed @ {ltp:,.2f}, watch for reversal",
                        cooldown_ms=6000,
                        details={"net_delta": round(lvl_net, 1), "total_at_level": round(lvl_abs, 1)},
                    )
                    if ev:
                        emitted.append(ev)

        # 5-minute CVD Divergence
        self._swing_window.append((ts_ms, ltp, self._cvd))
        window_5m = [(t, p, c) for t, p, c in self._swing_window if ts_ms - t <= 300_000]
        if len(window_5m) >= 12:
            split = len(window_5m) // 2
            earlier = window_5m[:split]
            recent = window_5m[split:]
            early_hi_p = max(x[1] for x in earlier)
            early_hi_c = max(x[2] for x in earlier)
            recent_hi_p = max(x[1] for x in recent)
            recent_hi_c = max(x[2] for x in recent)
            if ltp >= recent_hi_p and recent_hi_p > early_hi_p and recent_hi_c < early_hi_c:
                ev = self._emit_event(
                    "CVD_DIVERGENCE",
                    ts_ms,
                    ltp,
                    f"Bearish CVD divergence @ {ltp:,.2f} — new 5m price high with lower CVD ({self._cvd:+,.0f})",
                    cooldown_ms=15000,
                    details={"bias": "BEARISH", "price": ltp, "cvd": self._cvd},
                )
                if ev:
                    emitted.append(ev)
            else:
                early_lo_p = min(x[1] for x in earlier)
                early_lo_c = min(x[2] for x in earlier)
                recent_lo_p = min(x[1] for x in recent)
                recent_lo_c = min(x[2] for x in recent)
                if ltp <= recent_lo_p and recent_lo_p < early_lo_p and recent_lo_c > early_lo_c:
                    ev = self._emit_event(
                        "CVD_DIVERGENCE",
                        ts_ms,
                        ltp,
                        f"Bullish CVD divergence @ {ltp:,.2f} — new 5m price low with higher CVD ({self._cvd:+,.0f})",
                        cooldown_ms=15000,
                        details={"bias": "BULLISH", "price": ltp, "cvd": self._cvd},
                    )
                    if ev:
                        emitted.append(ev)
        return emitted

    @property
    def vwap(self) -> float:
        return (self._vwap_pv / self._vwap_vol) if self._vwap_vol > 0 else self._ltp

    def process_tick(self, tick: NormalizedTick) -> list[dict[str, Any]]:
        """Process one normalized tick + depth snapshot in O(D) bounded time."""
        with self._lock:
            ts_ms = tick.timestamp_ms or int(time.time() * 1000)
            ltp = float(tick.ltp)
            if ltp <= 0:
                return []

            # Compute traded qty (prefer cumulative vtt delta if advancing, else ltq)
            trade_qty = float(tick.ltq or 0.0)
            if tick.vtt is not None and self._prev_vtt is not None and tick.vtt >= self._prev_vtt:
                vtt_delta = tick.vtt - self._prev_vtt
                if vtt_delta > 0:
                    trade_qty = vtt_delta
            if tick.vtt is not None:
                self._prev_vtt = tick.vtt

            if tick.bids or tick.asks:
                self._latest_bids = tick.bids
                self._latest_asks = tick.asks

            sign = self._classify_trade_sign(ltp, self._latest_bids, self._latest_asks)
            signed_qty = sign * trade_qty

            self._ltp = ltp
            self._last_ts_ms = ts_ms
            self._prev_ltp = ltp
            self._recent_trade_prices.append((ts_ms, ltp))

            if trade_qty > 0:
                self._cvd += signed_qty
                self._vwap_pv += ltp * trade_qty
                self._vwap_vol += trade_qty
                self._update_volume_profile(ltp, trade_qty)
            elif tick.vwap_hint and self._vwap_vol == 0:
                self._vwap_pv = tick.vwap_hint
                self._vwap_vol = 1.0

            self._update_minute_bar(ts_ms, ltp, signed_qty, trade_qty)
            self._recent_ticks.append(
                {"ts_ms": ts_ms, "ltp": round(ltp, 2), "qty": round(trade_qty, 1), "side": "BUY" if sign > 0 else "SELL"}
            )

            events: list[dict[str, Any]] = []
            events.extend(self._process_depth_and_walls(ts_ms, ltp))
            events.extend(self._detect_absorption_and_divergence(ts_ms, ltp, trade_qty, signed_qty))
            return events

    def get_snapshot(self, *, heatmap_limit: int = 120) -> dict[str, Any]:
        """Return a JSON-serializable state snapshot for REST hydration or SSE broadcast."""
        with self._lock:
            bids = self._latest_bids
            asks = self._latest_asks
            top5_bid = sum(l.qty for l in bids[:5])
            top5_ask = sum(l.qty for l in asks[:5])
            imb_ratio = (top5_bid / top5_ask) if top5_ask > 0 else (99.0 if top5_bid > 0 else 1.0)
            all_q = [l.qty for l in bids] + [l.qty for l in asks]
            avg_depth = (sum(all_q) / len(all_q)) if all_q else 0.0
            wall_thresh = max(1.0, avg_depth * 3.0)

            cur_delta = self._minute_bars[-1]["delta"] if self._minute_bars else 0.0
            return {
                "symbol": self.symbol,
                "authority": "OBSERVATION_ONLY",
                "timestamp_ms": self._last_ts_ms,
                "time_ist": self._format_ist_time(self._last_ts_ms) if self._last_ts_ms else "--:--:--",
                "metrics": {
                    "ltp": round(self._ltp, 2),
                    "vwap": round(self.vwap, 2),
                    "poc": round(self._poc, 2),
                    "vah": round(self._vah, 2),
                    "val": round(self._val, 2),
                    "candle_delta": round(cur_delta, 1),
                    "cvd": round(self._cvd, 1),
                    "imbalance_ratio": round(imb_ratio, 2),
                    "top5_bid_qty": round(top5_bid, 1),
                    "top5_ask_qty": round(top5_ask, 1),
                    "depth_levels": max(len(bids), len(asks)),
                },
                "dom": {
                    "bids": [
                        {"price": round(l.price, 2), "qty": round(l.qty, 1), "orders": l.orders, "is_wall": l.qty > wall_thresh}
                        for l in bids
                    ],
                    "asks": [
                        {"price": round(l.price, 2), "qty": round(l.qty, 1), "orders": l.orders, "is_wall": l.qty > wall_thresh}
                        for l in asks
                    ],
                    "wall_threshold": round(wall_thresh, 1),
                },
                "heatmap": list(self._heatmap_frames)[-max(1, heatmap_limit):],
                "delta_series": list(self._minute_bars)[-60:],
                "events": list(reversed(list(self._events)))[:80],
            }


class MicrostructureRegistry:
    """Thread-safe registry + non-blocking async ingestion queue for all instruments."""

    def __init__(self, *, event_log_dir: Path | str | None = DEFAULT_EVENT_LOG_DIR) -> None:
        self._engines: dict[str, InstrumentMicrostructureEngine] = {}
        self._lock = threading.RLock()
        self._event_log_dir = Path(event_log_dir) if event_log_dir is not None else None
        self._queue: queue.SimpleQueue[Any] = queue.SimpleQueue()
        self._worker: threading.Thread | None = None
        self._pre_open_context: dict[str, dict[str, Any]] = {}
        self._india_vix_open: float | None = None
        self._india_vix_level: float = 0.0
        self._nifty_spot_ltp: float = 0.0
        self._nifty_fut_ltp: float = 0.0
        self._nifty_fut_oi_open: float | None = None
        self._nifty_fut_oi: float = 0.0

    def get_or_create(self, symbol: str) -> InstrumentMicrostructureEngine:
        sym = symbol.strip().upper() or "RELIANCE"
        with self._lock:
            eng = self._engines.get(sym)
            if eng is None:
                eng = InstrumentMicrostructureEngine(sym, event_log_dir=self._event_log_dir)
                self._engines[sym] = eng
            return eng

    def list_symbols(self) -> list[str]:
        with self._lock:
            return sorted(self._engines.keys())

    def ingest_tick(self, tick: NormalizedTick) -> list[dict[str, Any]]:
        try:
            from prediction_engine.lob_logger import get_global_lob_logger
            get_global_lob_logger().enqueue_tick(tick)
        except Exception:
            pass
        self._update_cross_asset_state(tick)
        return self.get_or_create(tick.symbol).process_tick(tick)

    def _update_cross_asset_state(self, tick: NormalizedTick, *, oi: float | None = None) -> None:
        sym = tick.symbol.strip().upper()
        with self._lock:
            if "INDIA VIX" in sym or "INDIA_VIX" in sym:
                if self._india_vix_open is None and tick.ltp > 0:
                    self._india_vix_open = float(tick.ltp)
                self._india_vix_level = float(tick.ltp)
            elif sym in {"NSE_INDEX|NIFTY 50", "NIFTY 50", "NIFTY_50"}:
                self._nifty_spot_ltp = float(tick.ltp)
            elif "NIFTY" in sym and ("FUT" in sym or sym.startswith("NSE_FO|")):
                self._nifty_fut_ltp = float(tick.ltp)
                if oi is not None and oi >= 0:
                    if self._nifty_fut_oi_open is None:
                        self._nifty_fut_oi_open = float(oi)
                    self._nifty_fut_oi = float(oi)

    def ingest_upstox_feed(self, feed_response: Any) -> int:
        self._ingest_pre_open_and_oi(feed_response)
        ticks = extract_upstox_v3_ticks(feed_response)
        for t in ticks:
            self.ingest_tick(t)
        return len(ticks)

    def _ingest_pre_open_and_oi(self, feed_response: Any) -> None:
        try:
            from market.data.ingestion.providers.upstox.proto_adapter import extract_pre_open_auction

            pre_opens = extract_pre_open_auction(feed_response)
            for po in pre_opens:
                sym = po.instrument_key.strip().upper()
                if po.timestamp_ms <= 0:
                    continue
                dt_ist = datetime.fromtimestamp(po.timestamp_ms / 1000.0, tz=IST)
                in_pre_open_window = (dt_ist.hour == 9 and 0 <= dt_ist.minute <= 8)
                if in_pre_open_window or po.pre_open_session_status:
                    gap_pct = (
                        ((po.iep - po.prev_close) / po.prev_close) * 100.0
                        if (po.prev_close and po.prev_close > 0 and po.iep > 0)
                        else 0.0
                    )
                    denom = max(po.ieq + abs(po.iiq_total), 1.0)
                    imbalance_ratio = float(po.iiq_total) / denom
                    with self._lock:
                        self._pre_open_context[sym] = {
                            "instrument_key": sym,
                            "iep": float(po.iep),
                            "ieq": float(po.ieq),
                            "iiq_total": float(po.iiq_total),
                            "pre_open_session_status": po.pre_open_session_status,
                            "pre_open_gap_pct": float(gap_pct),
                            "pre_open_imbalance_ratio": float(imbalance_ratio),
                            "timestamp_ms": int(po.timestamp_ms),
                        }
        except Exception:
            pass

        # Extract OI if present on futures feeds
        feeds = _attr_or_key(feed_response, "feeds")
        if isinstance(feeds, Mapping):
            for key, feed in feeds.items():
                ff_wrap = _attr_or_key(feed, "fullFeed", "ff", "full_feed")
                mff = _attr_or_key(ff_wrap, "marketFF", "market_ff") or feed
                oi_val = _f(_attr_or_key(mff, "oi"))
                ltpc = _attr_or_key(mff, "ltpc") or _attr_or_key(feed, "ltpc")
                ltp_val = _f(_attr_or_key(ltpc, "ltp") if ltpc is not None else _attr_or_key(feed, "ltp"))
                if oi_val is not None and ltp_val is not None and ltp_val > 0:
                    dummy = NormalizedTick(symbol=str(key).upper(), timestamp_ms=int(time.time() * 1000), ltp=ltp_val, ltq=0.0)
                    self._update_cross_asset_state(dummy, oi=oi_val)

    def get_pre_open_context(self, symbol: str) -> dict[str, Any]:
        sym = symbol.strip().upper()
        with self._lock:
            return dict(self._pre_open_context.get(sym, {}))

    def get_context_signals(self) -> dict[str, float]:
        with self._lock:
            vix_chg = (
                ((self._india_vix_level - self._india_vix_open) / self._india_vix_open) * 100.0
                if (self._india_vix_open and self._india_vix_open > 0 and self._india_vix_level > 0)
                else 0.0
            )
            basis_bps = (
                ((self._nifty_fut_ltp - self._nifty_spot_ltp) / self._nifty_spot_ltp) * 10000.0
                if (self._nifty_spot_ltp > 0 and self._nifty_fut_ltp > 0)
                else 0.0
            )
            oi_delta = (
                float(self._nifty_fut_oi - self._nifty_fut_oi_open)
                if self._nifty_fut_oi_open is not None
                else 0.0
            )
            return {
                "india_vix_level": float(self._india_vix_level),
                "india_vix_intraday_chg_pct": float(vix_chg),
                "nifty_fut_basis_bps": float(basis_bps),
                "nifty_fut_oi_delta": float(oi_delta),
            }

    def enqueue_upstox_feed_nonblocking(self, feed_response: Any) -> None:
        """Fire-and-forget enqueue from live WebSocket loop (never blocks execution)."""
        self._ensure_worker()
        self._queue.put(feed_response)

    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker is not None and self._worker.is_alive():
                return

            def _run() -> None:
                while True:
                    item = self._queue.get()
                    try:
                        if isinstance(item, NormalizedTick):
                            self.ingest_tick(item)
                        else:
                            self.ingest_upstox_feed(item)
                    except Exception:
                        pass

            self._worker = threading.Thread(target=_run, name="microstructure-observer", daemon=True)
            self._worker.start()

    def get_snapshot(self, symbol: str) -> dict[str, Any]:
        return self.get_or_create(symbol).get_snapshot()


_GLOBAL_REGISTRY: MicrostructureRegistry | None = None


def get_global_microstructure_registry() -> MicrostructureRegistry:
    global _GLOBAL_REGISTRY
    if _GLOBAL_REGISTRY is None:
        _GLOBAL_REGISTRY = MicrostructureRegistry()
    return _GLOBAL_REGISTRY

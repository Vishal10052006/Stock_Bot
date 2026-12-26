"""Stage 2 — Pure Deterministic Strategy State Machine.

Zero network I/O, zero broker credentials, zero datetime.now() calls, and zero
unseeded RNG. Always uses event_ts injected from incoming MarketTick,
FillUpdate, or SystemTimerEvent for bit-identical replay.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
import hashlib
from zoneinfo import ZoneInfo

from engine.events import FillUpdate, MarketTick, OrderIntent, SystemTimerEvent


IST = ZoneInfo("Asia/Kolkata")


@dataclass(slots=True)
class TrackedPosition:
    symbol: str
    side: str               # "BUY" | "SELL"
    qty: float
    entry_price: float
    entry_ts: datetime
    stop_price: float
    target_price: float
    time_stop_seconds: int = 900


class DeterministicStrategyEngine:
    """Pure state machine emitting OrderIntent from ticks, fills, and timers."""

    def __init__(
        self,
        *,
        flatten_time_ist: time = time(15, 10),
        time_stop_seconds: int = 900,
    ) -> None:
        self._flatten_time_ist = flatten_time_ist
        self._time_stop_seconds = time_stop_seconds
        self._positions: dict[str, TrackedPosition] = {}
        self._last_prices: dict[str, tuple[float, float, float]] = {}  # (ltp, bid, ask)
        self._seq: int = 0

    @property
    def open_positions(self) -> dict[str, TrackedPosition]:
        return dict(self._positions)

    def _next_intent_id(self, symbol: str, purpose: str, event_ts: datetime) -> str:
        self._seq += 1
        raw = f"{symbol}|{purpose}|{event_ts.isoformat()}|{self._seq}"
        return f"INT-{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]}"

    def on_fill(
        self,
        fill: FillUpdate,
        *,
        stop_price: float | None = None,
        target_price: float | None = None,
    ) -> None:
        sym = fill.symbol.strip().upper()
        if fill.purpose == "ENTRY":
            pos = self._positions.get(sym)
            if pos is None:
                sl = stop_price if stop_price is not None else (
                    fill.fill_price * 0.995 if fill.side == "BUY" else fill.fill_price * 1.005
                )
                tp = target_price if target_price is not None else (
                    fill.fill_price * 1.0075 if fill.side == "BUY" else fill.fill_price * 0.9925
                )
                self._positions[sym] = TrackedPosition(
                    symbol=sym,
                    side=fill.side,
                    qty=fill.cum_qty,
                    entry_price=fill.fill_price,
                    entry_ts=fill.event_ts,
                    stop_price=sl,
                    target_price=tp,
                    time_stop_seconds=self._time_stop_seconds,
                )
            else:
                pos.qty = fill.cum_qty
                pos.entry_price = fill.fill_price
        else:
            pos = self._positions.get(sym)
            if pos is not None:
                remaining = pos.qty - fill.fill_qty
                if remaining <= 1e-9:
                    self._positions.pop(sym, None)
                else:
                    pos.qty = remaining

    def on_tick(self, tick: MarketTick) -> list[OrderIntent]:
        sym = tick.symbol.strip().upper()
        self._last_prices[sym] = (tick.ltp, tick.bid or tick.ltp, tick.ask or tick.ltp)
        pos = self._positions.get(sym)
        if pos is None:
            return []

        hit_sl = (tick.ltp <= pos.stop_price) if pos.side == "BUY" else (tick.ltp >= pos.stop_price)
        hit_tp = (tick.ltp >= pos.target_price) if pos.side == "BUY" else (tick.ltp <= pos.target_price)
        if hit_sl or hit_tp:
            exit_side = "SELL" if pos.side == "BUY" else "BUY"
            return [
                OrderIntent(
                    intent_id=self._next_intent_id(sym, "EXIT", tick.event_ts),
                    symbol=sym,
                    side=exit_side,
                    quantity=pos.qty,
                    reference_price=tick.ltp,
                    stop_price=None,
                    target_price=None,
                    purpose="EXIT",
                    event_ts=tick.event_ts,
                    best_bid=tick.bid or tick.ltp,
                    best_ask=tick.ask or tick.ltp,
                    metadata={"trigger": "STOP_LOSS" if hit_sl else "TARGET_PROFIT"},
                )
            ]
        return []

    def on_timer(self, timer: SystemTimerEvent) -> list[OrderIntent]:
        """Independent timer-driven time-stop and 15:10 IST EOD flatten watchdogs."""
        ts_ist = timer.event_ts.astimezone(IST)
        eod_flatten = ts_ist.time() >= self._flatten_time_ist or timer.timer_kind == "EOD_FLATTEN"
        intents: list[OrderIntent] = []

        for sym, pos in sorted(self._positions.items()):
            elapsed = (timer.event_ts - pos.entry_ts).total_seconds()
            if eod_flatten or elapsed >= pos.time_stop_seconds:
                ltp, bid, ask = self._last_prices.get(sym, (pos.entry_price, pos.entry_price, pos.entry_price))
                exit_side = "SELL" if pos.side == "BUY" else "BUY"
                intents.append(
                    OrderIntent(
                        intent_id=self._next_intent_id(sym, "FLATTEN", timer.event_ts),
                        symbol=sym,
                        side=exit_side,
                        quantity=pos.qty,
                        reference_price=ltp,
                        stop_price=None,
                        target_price=None,
                        purpose="FLATTEN",
                        event_ts=timer.event_ts,
                        best_bid=bid,
                        best_ask=ask,
                        metadata={"trigger": "EOD_FLATTEN" if eod_flatten else "TIME_STOP"},
                    )
                )
        return intents

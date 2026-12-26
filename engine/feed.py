"""Stage 1 — Feed Handler (Isolated Market-Data Parsing & Sequence Guard).

Parses raw WebSocket/tick frames, enforces monotonic sequence numbers per symbol,
drops malformed/non-finite frames, normalizes broker symbology, and emits
immutable MarketTick events stamped with exchange event_ts.
Zero REST calls, zero strategy/order coupling.
"""

from __future__ import annotations

from datetime import datetime
import math
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from engine.events import MarketTick


IST = ZoneInfo("Asia/Kolkata")


def normalize_nse_symbol(raw_symbol: str) -> str:
    s = str(raw_symbol).strip().upper()
    if "|" in s:
        s = s.split("|", 1)[1].strip()
    if s.endswith("-EQ"):
        s = s[:-3]
    return s


class FeedHandler:
    """Stateless-per-frame parser with monotonic per-symbol sequence tracking."""

    def __init__(self) -> None:
        self._last_seq: dict[str, int] = {}
        self.dropped_malformed: int = 0
        self.dropped_out_of_order: int = 0
        self.accepted_count: int = 0

    def reset(self) -> None:
        self._last_seq.clear()
        self.dropped_malformed = 0
        self.dropped_out_of_order = 0
        self.accepted_count = 0

    def parse_frame(self, frame: Mapping[str, Any]) -> MarketTick | None:
        """Parse one raw tick/quote frame; return None if malformed or out-of-order."""
        try:
            raw_sym = str(frame.get("symbol") or frame.get("instrument_key") or "").strip()
            symbol = normalize_nse_symbol(raw_sym)
            if not symbol:
                self.dropped_malformed += 1
                return None

            seq_raw = frame.get("seq_no")
            if seq_raw is None:
                self.dropped_malformed += 1
                return None
            seq_no = int(seq_raw)
            if seq_no < 0:
                self.dropped_malformed += 1
                return None

            prev_seq = self._last_seq.get(symbol)
            if prev_seq is not None and seq_no <= prev_seq:
                self.dropped_out_of_order += 1
                return None

            ltp = float(frame["ltp"])
            if not math.isfinite(ltp) or ltp <= 0:
                self.dropped_malformed += 1
                return None

            bid = float(frame.get("bid", 0.0) or 0.0)
            ask = float(frame.get("ask", 0.0) or 0.0)
            bid_qty = float(frame.get("bid_qty", 0.0) or 0.0)
            ask_qty = float(frame.get("ask_qty", 0.0) or 0.0)
            volume = float(frame.get("volume", 0.0) or 0.0)
            if not all(math.isfinite(x) and x >= 0 for x in (bid, ask, bid_qty, ask_qty, volume)):
                self.dropped_malformed += 1
                return None

            raw_ts = frame.get("event_ts")
            if isinstance(raw_ts, datetime):
                event_ts = raw_ts.astimezone(IST) if raw_ts.tzinfo else raw_ts.replace(tzinfo=IST)
            elif frame.get("timestamp_ms") is not None:
                event_ts = datetime.fromtimestamp(float(frame["timestamp_ms"]) / 1000.0, tz=IST)
            elif isinstance(raw_ts, str):
                parsed = datetime.fromisoformat(raw_ts)
                event_ts = parsed.astimezone(IST) if parsed.tzinfo else parsed.replace(tzinfo=IST)
            else:
                self.dropped_malformed += 1
                return None

            vix_raw = frame.get("india_vix")
            india_vix = float(vix_raw) if vix_raw is not None and math.isfinite(float(vix_raw)) else None

            self._last_seq[symbol] = seq_no
            self.accepted_count += 1
            return MarketTick(
                symbol=symbol,
                event_ts=event_ts,
                seq_no=seq_no,
                ltp=ltp,
                bid=bid,
                ask=ask,
                bid_qty=bid_qty,
                ask_qty=ask_qty,
                volume=volume,
                india_vix=india_vix,
            )
        except (KeyError, TypeError, ValueError):
            self.dropped_malformed += 1
            return None

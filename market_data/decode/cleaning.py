"""Versioned conservative tick & order-book cleaning rules for Phase 1 D2.

Guarantees:
- Deterministic, side-effect-free validation with an explicit ``CLEANING_VERSION``
  written into decoded Parquet metadata.
- Flags out-of-sequence timestamps, crossed/locked books, and robust rolling
  median/MAD price outliers into ``rejects`` instead of silently hiding anomalies.
- Drops invalid zero/negative-price ticks cleanly with explicit reason codes.

Does not guarantee:
- Removal of corporate-action overnight discontinuities (handled separately in
  ``corporate_actions_engine``).
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
import math
from statistics import median
from typing import Final, Sequence

CLEANING_VERSION: Final[str] = "1.0.0"

REASON_ZERO_OR_NEGATIVE_PRICE: Final[str] = "ZERO_OR_NEGATIVE_PRICE"
REASON_CROSSED_OR_LOCKED_BOOK: Final[str] = "CROSSED_OR_LOCKED_BOOK"
REASON_OUT_OF_SEQUENCE_TS: Final[str] = "OUT_OF_SEQUENCE_TS"
REASON_ROBUST_PRICE_JUMP: Final[str] = "ROBUST_PRICE_JUMP"


@dataclass(frozen=True, slots=True)
class CleaningConfig:
    """Configurable conservative tick/depth cleaning parameters."""

    mad_window: int = 20
    mad_z_threshold: float = 8.0
    min_mad_bps: float = 50.0
    drop_zero_or_negative_price: bool = True
    flag_crossed_or_locked_book: bool = True
    flag_out_of_sequence_ts: bool = True
    flag_mad_price_jump: bool = True


@dataclass(frozen=True, slots=True)
class RejectEntry:
    symbol: str
    ts_ms: int
    reason_code: str
    detail: str


class TickStreamCleaner:
    """Stateful single-pass deterministic validator over chronologically sorted ticks."""

    def __init__(self, config: CleaningConfig | None = None) -> None:
        self.config = config or CleaningConfig()
        self._last_ts_ms: dict[str, int] = {}
        self._price_windows: dict[str, deque[float]] = defaultdict(
            lambda: deque(maxlen=max(5, int(self.config.mad_window)))
        )
        self.rejects: list[RejectEntry] = []
        self.counts_by_symbol: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))

    def _record_reject(self, symbol: str, ts_ms: int, reason: str, detail: str) -> None:
        self.rejects.append(RejectEntry(symbol=symbol, ts_ms=int(ts_ms), reason_code=reason, detail=detail))
        self.counts_by_symbol[symbol][reason] += 1

    def check_tick(self, *, symbol: str, ts_ms: int, ltp: float) -> bool:
        """Return True if tick price is valid to emit; flags anomalies into ``self.rejects``."""
        if not math.isfinite(ltp) or ltp <= 0.0:
            self._record_reject(
                symbol,
                ts_ms,
                REASON_ZERO_OR_NEGATIVE_PRICE,
                f"non-positive ltp={ltp!r}",
            )
            return not self.config.drop_zero_or_negative_price

        prev_ts = self._last_ts_ms.get(symbol)
        if self.config.flag_out_of_sequence_ts and prev_ts is not None and ts_ms < prev_ts:
            self._record_reject(
                symbol,
                ts_ms,
                REASON_OUT_OF_SEQUENCE_TS,
                f"ts_ms={ts_ms} < prev_ts_ms={prev_ts}",
            )
        else:
            self._last_ts_ms[symbol] = int(ts_ms)

        win = self._price_windows[symbol]
        if self.config.flag_mad_price_jump and len(win) >= min(10, win.maxlen or 10):
            med = float(median(win))
            devs = [abs(x - med) for x in win]
            mad = float(median(devs))
            scale = max(1.4826 * mad, med * (self.config.min_mad_bps / 10_000.0), 1e-6)
            z = abs(ltp - med) / scale
            if z > self.config.mad_z_threshold:
                self._record_reject(
                    symbol,
                    ts_ms,
                    REASON_ROBUST_PRICE_JUMP,
                    f"ltp={ltp:.4f} median={med:.4f} robust_z={z:.2f}",
                )
        win.append(float(ltp))
        return True

    def check_book(
        self,
        *,
        symbol: str,
        ts_ms: int,
        bids: Sequence[tuple[float, float]],
        asks: Sequence[tuple[float, float]],
    ) -> bool:
        """Return True if book is uncrossed/valid; flags crossed or locked books."""
        if not bids or not asks:
            return True
        b1_p, b1_q = bids[0]
        a1_p, a1_q = asks[0]
        if b1_p <= 0.0 or a1_p <= 0.0 or b1_q < 0.0 or a1_q < 0.0:
            self._record_reject(
                symbol,
                ts_ms,
                REASON_ZERO_OR_NEGATIVE_PRICE,
                f"invalid level1 quote bid=({b1_p},{b1_q}) ask=({a1_p},{a1_q})",
            )
            return False
        if b1_p >= a1_p:
            if self.config.flag_crossed_or_locked_book:
                self._record_reject(
                    symbol,
                    ts_ms,
                    REASON_CROSSED_OR_LOCKED_BOOK,
                    f"bid_p_1={b1_p} >= ask_p_1={a1_p}",
                )
            return False
        return True

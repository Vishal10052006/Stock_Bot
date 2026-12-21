"""2-Tier Universe & Dynamic Pre-Open Watchlist Selector (Top 25 -> Top 5-10 Stocks in Play)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import threading
from typing import Any, Iterable, Mapping, Sequence
from zoneinfo import ZoneInfo

from prediction_engine.config import TRAINING_UNIVERSE_25, ScalpingConfig

IST = ZoneInfo("Asia/Kolkata")


def intersect_training_universe(
    available_symbols: Iterable[str],
    universe: Sequence[str] = TRAINING_UNIVERSE_25,
) -> list[str]:
    """Return ordered intersection of TRAINING_UNIVERSE_25 with available symbols."""
    avail_set = {str(s).strip().upper() for s in available_symbols if str(s).strip()}
    return [sym for sym in universe if sym in avail_set]


@dataclass(frozen=True, slots=True)
class PreOpenMetric:
    """Per-symbol liquidity & momentum metrics for 09:08-09:15 IST ranking."""

    symbol: str
    opening_volume: float
    avg_20d_opening_volume: float
    prev_close: float
    ltp: float
    bid1: float
    ask1: float
    vwap: float = 0.0

    @property
    def rvol(self) -> float:
        if self.avg_20d_opening_volume <= 0:
            return 1.0
        return max(0.0, self.opening_volume / self.avg_20d_opening_volume)

    @property
    def gap_pct(self) -> float:
        if self.prev_close <= 0:
            return 0.0
        return ((self.ltp - self.prev_close) / self.prev_close) * 100.0

    @property
    def spread_pct(self) -> float:
        mid = 0.5 * (self.bid1 + self.ask1) if (self.bid1 > 0 and self.ask1 > 0) else self.ltp
        if mid <= 0 or self.ask1 <= 0 or self.bid1 <= 0:
            return 0.05
        return max(0.0, ((self.ask1 - self.bid1) / mid) * 100.0)


@dataclass(frozen=True, slots=True)
class WatchlistEntry:
    symbol: str
    rvol: float
    gap_pct: float
    spread_pct: float
    score: float
    ltp: float
    vwap: float
    vwap_alignment: str   # "ABOVE_VWAP", "BELOW_VWAP", or "NEUTRAL"

    def to_dict(self, cooldown_sec: int = 0) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "rvol": round(self.rvol, 2),
            "gap_pct": round(self.gap_pct, 2),
            "spread_pct": round(self.spread_pct, 4),
            "score": round(self.score, 4),
            "ltp": round(self.ltp, 2),
            "vwap": round(self.vwap, 2),
            "vwap_alignment": self.vwap_alignment,
            "cooldown_sec": cooldown_sec,
        }


class WatchlistSelector:
    """Selects Top 5-10 'Stocks in Play' from TRAINING_UNIVERSE_25 during 09:08-09:15 IST."""

    def __init__(self, config: ScalpingConfig | None = None) -> None:
        self.config = config or ScalpingConfig()
        self._lock = threading.RLock()
        self._selected: list[WatchlistEntry] = []
        self._last_refresh_ist: str | None = None
        self._nifty_ltp: float = 0.0
        self._nifty_vwap: float = 0.0

    def update_nifty(self, ltp: float, vwap: float) -> None:
        with self._lock:
            if ltp > 0:
                self._nifty_ltp = float(ltp)
            if vwap > 0:
                self._nifty_vwap = float(vwap)

    def get_nifty_regime(self) -> str:
        with self._lock:
            if self._nifty_ltp <= 0 or self._nifty_vwap <= 0:
                return "CHOP"
            diff_pct = (self._nifty_ltp - self._nifty_vwap) / self._nifty_vwap
            if diff_pct > 0.0005:
                return "BULLISH"
            if diff_pct < -0.0005:
                return "BEARISH"
            return "CHOP"

    def rank_and_select(
        self,
        metrics: Sequence[PreOpenMetric],
        *,
        top_n: int | None = None,
    ) -> list[WatchlistEntry]:
        """Rank TRAINING_UNIVERSE_25 candidates: 50% RVOL + 30% |Gap%| (<=5%) + 20% Tightest Spread%."""
        n_target = max(5, min(10, int(top_n if top_n is not None else self.config.live_watchlist_size)))
        allowed = set(TRAINING_UNIVERSE_25)
        eligible = [
            m for m in metrics
            if m.symbol.strip().upper() in allowed and abs(m.gap_pct) <= 5.0 and m.ltp > 0
        ]
        if not eligible:
            return []

        max_rvol = max((m.rvol for m in eligible), default=1.0) or 1.0
        max_gap = max((abs(m.gap_pct) for m in eligible), default=1.0) or 1.0
        spreads = [m.spread_pct for m in eligible]
        min_sp, max_sp = min(spreads), max(spreads)
        sp_span = max(max_sp - min_sp, 1e-6)

        ranked: list[WatchlistEntry] = []
        for m in eligible:
            rvol_norm = m.rvol / max_rvol
            gap_norm = abs(m.gap_pct) / max_gap
            # Lower spread -> higher tightness score
            spread_norm = 1.0 - ((m.spread_pct - min_sp) / sp_span) if max_sp > min_sp else 1.0
            score = 0.50 * rvol_norm + 0.30 * gap_norm + 0.20 * spread_norm

            vwap_ref = m.vwap if m.vwap > 0 else m.ltp
            if m.ltp > vwap_ref:
                align = "ABOVE_VWAP"
            elif m.ltp < vwap_ref:
                align = "BELOW_VWAP"
            else:
                align = "NEUTRAL"

            ranked.append(
                WatchlistEntry(
                    symbol=m.symbol.strip().upper(),
                    rvol=m.rvol,
                    gap_pct=m.gap_pct,
                    spread_pct=m.spread_pct,
                    score=score,
                    ltp=m.ltp,
                    vwap=vwap_ref,
                    vwap_alignment=align,
                )
            )

        ranked.sort(key=lambda e: e.score, reverse=True)
        selected = ranked[:n_target]
        with self._lock:
            self._selected = selected
            self._last_refresh_ist = datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")
        return selected

    def get_active_symbols(self, *, include_nifty: bool = True) -> list[str]:
        with self._lock:
            syms = [e.symbol for e in self._selected] if self._selected else list(TRAINING_UNIVERSE_25[: self.config.live_watchlist_size])
            if include_nifty and "NIFTY 50" not in syms:
                syms.append("NIFTY 50")
            return syms

    def get_watchlist_payload(self, cooldown_map: Mapping[str, int] | None = None) -> dict[str, Any]:
        cd = cooldown_map or {}
        with self._lock:
            if self._selected:
                items = [e.to_dict(cooldown_sec=int(cd.get(e.symbol, 0))) for e in self._selected]
            else:
                items = [
                    WatchlistEntry(
                        symbol=sym,
                        rvol=1.0,
                        gap_pct=0.0,
                        spread_pct=0.02,
                        score=0.5,
                        ltp=0.0,
                        vwap=0.0,
                        vwap_alignment="NEUTRAL",
                    ).to_dict(cooldown_sec=int(cd.get(sym, 0)))
                    for sym in TRAINING_UNIVERSE_25[: self.config.live_watchlist_size]
                ]
            return {
                "nifty_regime": self.get_nifty_regime(),
                "nifty_ltp": round(self._nifty_ltp, 2),
                "nifty_vwap": round(self._nifty_vwap, 2),
                "last_refresh_ist": self._last_refresh_ist,
                "watchlist_size": len(items),
                "training_universe_size": len(TRAINING_UNIVERSE_25),
                "stocks_in_play": items,
            }


_GLOBAL_WATCHLIST_SELECTOR: WatchlistSelector | None = None
_GLOBAL_WL_LOCK = threading.Lock()


def get_global_watchlist_selector() -> WatchlistSelector:
    global _GLOBAL_WATCHLIST_SELECTOR
    with _GLOBAL_WL_LOCK:
        if _GLOBAL_WATCHLIST_SELECTOR is None:
            _GLOBAL_WATCHLIST_SELECTOR = WatchlistSelector()
        return _GLOBAL_WATCHLIST_SELECTOR

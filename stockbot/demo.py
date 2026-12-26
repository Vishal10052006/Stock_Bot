"""Runnable multi-symbol watchlist demo for MultiStrategyStockBot + BestTradeRecommender."""

from __future__ import annotations

import numpy as np
import pandas as pd

from stockbot.engine import MultiStrategyStockBot
from stockbot.models import MarketSnapshot
from stockbot.recommender import BestTradeRecommender


def build_synthetic_snapshot(symbol: str, *, seed: int = 7, drift_after_or: float = 1.45) -> MarketSnapshot:
    """Generate realistic synthetic 5m OHLCV, peer close, and L1 quote data."""
    rng = np.random.default_rng(seed)
    n_bars = 75
    timestamps = pd.date_range("2026-12-17 09:15:00+05:30", periods=n_bars, freq="5min")

    px = 1300.0 if symbol == "RELIANCE" else (2700.0 if symbol == "TCS" else 1400.0)
    opens, highs, lows, closes, vols = [], [], [], [], []
    for i in range(n_bars):
        drift = 0.05 if i < 15 else drift_after_or
        step = drift + float(rng.normal(0.0, 0.7))
        o = px
        c = max(100.0, o + step)
        h = max(o, c) + abs(float(rng.normal(0.4, 0.25)))
        l = min(o, c) - abs(float(rng.normal(0.35, 0.2)))
        v = int(12000 + (8000 if (i >= 15 and abs(drift_after_or) > 0.5) else 0) + rng.integers(0, 4000))
        opens.append(o)
        highs.append(h)
        lows.append(l)
        closes.append(c)
        vols.append(v)
        px = c

    bars = pd.DataFrame({"timestamp": timestamps, "open": opens, "high": highs, "low": lows, "close": closes, "volume": vols})
    peer_close = pd.Series(25800.0 + np.cumsum(rng.normal(1.2, 4.0, size=n_bars)), name="peer_close")
    quotes = pd.DataFrame(
        {
            "bid": [px - 0.15, px - 0.10, px - 0.05, px - 0.05, px],
            "ask": [px + 0.15, px + 0.20, px + 0.20, px + 0.25, px + 0.20],
            "bid_size": [150, 180, 220, 260, 480],
            "ask_size": [200, 190, 170, 150, 90],
        }
    )

    return MarketSnapshot(
        symbol=symbol,
        bars=bars,
        peer_close=peer_close,
        quotes=quotes,
        slippage_bps=2.0,
        commission_bps=5.0,
    )


def main() -> None:
    # === LIVE BROKER HOOK (MANUAL RECOMMENDATION ONLY — NO AUTO-EXECUTION) ===
    # from maahi.market_feed import MaahiMarketFeed
    # feed = MaahiMarketFeed()
    # watchlist = [feed.get_snapshot(sym) for sym in ("RELIANCE", "TCS", "INFY")]
    watchlist = [
        build_synthetic_snapshot("RELIANCE", seed=7, drift_after_or=1.45),
        build_synthetic_snapshot("TCS", seed=19, drift_after_or=0.05),   # Choppy -> HOLD
        build_synthetic_snapshot("INFY", seed=31, drift_after_or=-1.10), # Moderate SELL
    ]

    bot = MultiStrategyStockBot()
    recommender = BestTradeRecommender()
    consensus_list = [bot.evaluate(snap) for snap in watchlist]
    best = recommender.recommend(consensus_list)

    print(best.format_card())
    print("\n--- Best Trade JSON (Dashboard / Telegram Ready) ---")
    print(best.to_json())


if __name__ == "__main__":
    main()

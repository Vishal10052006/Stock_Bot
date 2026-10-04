"""Tests for the non-paper historical market-data fallback."""

import pandas as pd

from trading.live.multi_stock_runtime import _latest_historical_candles


class _History:
    def __init__(self, frames):
        self.frames = frames

    def frame(self, symbol, cutoff, *, include_cutoff=False):
        return self.frames[symbol]


def _frame(symbol, timestamps):
    rows = []
    for i, timestamp in enumerate(timestamps):
        rows.append(
            {
                "timestamp": pd.Timestamp(timestamp),
                "symbol": symbol,
                "open": 100.0 + i,
                "high": 101.0 + i,
                "low": 99.0 + i,
                "close": 100.5 + i,
                "volume": 1000.0 + i,
            }
        )
    return pd.DataFrame(rows)


def test_latest_historical_fallback_uses_common_completed_timestamp():
    common = "2026-10-02T09:30:00Z"
    history = _History(
        {
            "AAA": _frame(
                "AAA",
                [
                    "2026-10-02T09:25:00Z",
                    common,
                ],
            ),
            "BBB": _frame(
                "BBB",
                [
                    "2026-10-02T09:25:00Z",
                    common,
                ],
            ),
        }
    )

    candles, cutoff = _latest_historical_candles(
        history,
        ("AAA", "BBB"),
    )

    assert cutoff == pd.Timestamp(common)
    assert {candle.symbol for candle in candles} == {"AAA", "BBB"}
    assert {pd.Timestamp(candle.timestamp) for candle in candles} == {
        pd.Timestamp(common)
    }


def test_latest_historical_fallback_excludes_symbols_without_common_bar():
    common = "2026-10-02T09:30:00Z"
    history = _History(
        {
            "AAA": _frame("AAA", [common]),
            "BBB": _frame("BBB", ["2026-10-02T09:25:00Z"]),
        }
    )

    candles, cutoff = _latest_historical_candles(
        history,
        ("AAA", "BBB"),
    )

    assert cutoff == pd.Timestamp("2026-10-02T09:25:00Z")
    assert [candle.symbol for candle in candles] == ["BBB"]

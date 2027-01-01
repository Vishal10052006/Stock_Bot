"""Task 6: Verify volume merge alignment and prove no-lookahead."""

from __future__ import annotations

import pandas as pd
import pytest

from backtesting.engine import BacktestConfig, FillTimingMode, HistoricalBacktestEngine


def test_volume_merge_has_no_future_lookahead() -> None:
    strat = pd.DataFrame(
        [
            {
                "timestamp": "2026-01-01 09:20:00+05:30",
                "symbol": "ITC",
                "close": 100.0,
                "regime": "TREND_UP",
                "regime_probability": 0.90,
                "vwap_distance_pct": 1.0,
                "rvol_20": 1.5,
                "higher_high": True,
                "higher_low": True,
                "lower_low": False,
                "lower_high": False,
                "atr_14": 2.0,
                "support_20": 98.0,
                "resistance_20": 103.0,
            },
            {
                "timestamp": "2026-01-01 09:25:00+05:30",
                "symbol": "ITC",
                "close": 101.0,
                "regime": "RANGE",
                "regime_probability": 0.90,
                "vwap_distance_pct": 0.0,
                "rvol_20": 1.0,
                "higher_high": False,
                "higher_low": False,
                "lower_low": False,
                "lower_high": False,
                "atr_14": 2.0,
                "support_20": 99.0,
                "resistance_20": 103.0,
            },
        ]
    )
    ohlcv_base = pd.DataFrame(
        [
            {
                "timestamp": "2026-01-01 09:20:00+05:30",
                "symbol": "ITC",
                "open": 99.8,
                "high": 100.5,
                "low": 99.5,
                "close": 100.0,
                "volume": 50_000.0,
            },
            {
                "timestamp": "2026-01-01 09:25:00+05:30",
                "symbol": "ITC",
                "open": 100.2,
                "high": 101.5,
                "low": 100.0,
                "close": 101.0,
                "volume": 60_000.0,
            },
        ]
    )
    ohlcv_perturbed = ohlcv_base.copy()
    # Perturb bar 0 high/low AND bar 1 (future) high/low/volume dramatically.
    ohlcv_perturbed.loc[0, "high"] = 120.0
    ohlcv_perturbed.loc[0, "low"] = 80.0
    ohlcv_perturbed.loc[1, "high"] = 150.0
    ohlcv_perturbed.loc[1, "low"] = 50.0
    ohlcv_perturbed.loc[1, "volume"] = 1_000.0

    m1 = strat.merge(
        ohlcv_base[["timestamp", "symbol", "open", "high", "low", "volume"]],
        on=["timestamp", "symbol"],
        how="left",
    )
    m2 = strat.merge(
        ohlcv_perturbed[["timestamp", "symbol", "open", "high", "low", "volume"]],
        on=["timestamp", "symbol"],
        how="left",
    )

    cfg = BacktestConfig.realistic(fill_timing_mode=FillTimingMode.SAME_BAR_CLOSE)
    r1 = HistoricalBacktestEngine(config=cfg).run(m1)
    r2 = HistoricalBacktestEngine(config=cfg).run(m2)

    assert len(r1.orders) == 1
    assert len(r2.orders) == 1
    assert r1.orders[0].fill_price == pytest.approx(r2.orders[0].fill_price)
    assert r1.orders[0].slippage_cost == pytest.approx(r2.orders[0].slippage_cost)

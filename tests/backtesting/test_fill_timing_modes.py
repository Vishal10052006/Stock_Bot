"""Tests for fill-timing modes: SAME_BAR_CLOSE, NEXT_BAR_OPEN, DELAY_N_BARS."""

from __future__ import annotations

import pandas as pd
import pytest

from backtesting.engine import (
    BacktestConfig,
    FillTimingMode,
    HistoricalBacktestEngine,
)
from paper.runtime import PaperTradingConfig, PaperTradingRuntime


def _row(ts: str, *, open_p: float, close_p: float, regime: str = "TREND_UP") -> dict:
    return {
        "timestamp": ts,
        "symbol": "ITC",
        "open": open_p,
        "high": max(open_p, close_p) + 0.5,
        "low": min(open_p, close_p) - 0.5,
        "close": close_p,
        "volume": 100_000.0,
        "regime": regime,
        "regime_probability": 0.90,
        "vwap_distance_pct": 1.0,
        "rvol_20": 1.5,
        "higher_high": True,
        "higher_low": True,
        "lower_low": False,
        "lower_high": False,
        "atr_14": 2.0,
        "support_20": close_p - 50.0,
        "resistance_20": close_p + 50.0,
    }


def test_next_bar_open_is_default_and_same_bar_close_is_opt_in() -> None:
    default_cfg = BacktestConfig()
    assert default_cfg.fill_timing_mode is FillTimingMode.NEXT_BAR_OPEN
    assert default_cfg.cost_mode == "zerodha_discount"

    df = pd.DataFrame(
        [
            _row("2026-01-01 09:15:00+05:30", open_p=99.0, close_p=100.0),
            _row("2026-01-01 09:20:00+05:30", open_p=102.0, close_p=103.0),
            _row("2026-01-01 09:25:00+05:30", open_p=104.0, close_p=105.0),
        ]
    )
    rt = PaperTradingRuntime(config=PaperTradingConfig(slippage_bps=0.0, fee_bps=0.0))
    cfg = BacktestConfig(fill_timing_mode=FillTimingMode.SAME_BAR_CLOSE, partial_exit_fraction=1.0)
    res = HistoricalBacktestEngine(config=cfg, runtime=rt).run(df)
    assert len(res.outcomes) == 1
    assert res.outcomes[0].entry_time == pd.Timestamp("2026-01-01 09:15:00+05:30")
    assert res.outcomes[0].entry_price == pytest.approx(100.0)


def test_next_bar_open_fills_on_bar_t_plus_1_open() -> None:
    df = pd.DataFrame(
        [
            _row("2026-01-01 09:15:00+05:30", open_p=99.0, close_p=100.0),
            _row("2026-01-01 09:20:00+05:30", open_p=102.0, close_p=103.0, regime="RANGE"),
            _row("2026-01-01 09:25:00+05:30", open_p=104.0, close_p=105.0, regime="RANGE"),
        ]
    )
    rt = PaperTradingRuntime(config=PaperTradingConfig(slippage_bps=0.0, fee_bps=0.0))
    cfg = BacktestConfig(
        fill_timing_mode=FillTimingMode.NEXT_BAR_OPEN,
        partial_exit_fraction=1.0,
        cost_mode="legacy_bps",
        slippage_mode="legacy_fixed",
    )
    res = HistoricalBacktestEngine(config=cfg, runtime=rt).run(df)
    assert len(res.outcomes) == 1
    assert res.outcomes[0].entry_time == pd.Timestamp("2026-01-01 09:20:00+05:30")
    assert res.outcomes[0].entry_price == pytest.approx(102.0)


def test_delay_n_bars_fills_after_n_bars_at_open() -> None:
    df = pd.DataFrame(
        [
            _row("2026-01-01 09:15:00+05:30", open_p=99.0, close_p=100.0),
            _row("2026-01-01 09:20:00+05:30", open_p=101.0, close_p=102.0, regime="RANGE"),
            _row("2026-01-01 09:25:00+05:30", open_p=104.0, close_p=105.0, regime="RANGE"),
            _row("2026-01-01 09:30:00+05:30", open_p=106.0, close_p=107.0, regime="RANGE"),
        ]
    )
    rt = PaperTradingRuntime(config=PaperTradingConfig(slippage_bps=0.0, fee_bps=0.0))
    cfg = BacktestConfig(
        fill_timing_mode=FillTimingMode.DELAY_N_BARS,
        fill_delay_bars=2,
        partial_exit_fraction=1.0,
        cost_mode="legacy_bps",
        slippage_mode="legacy_fixed",
    )
    res = HistoricalBacktestEngine(config=cfg, runtime=rt).run(df)
    assert len(res.outcomes) == 1
    assert res.outcomes[0].entry_time == pd.Timestamp("2026-01-01 09:25:00+05:30")
    assert res.outcomes[0].entry_price == pytest.approx(104.0)


def test_delay_n_bars_requires_positive_delay() -> None:
    with pytest.raises(ValueError, match="fill_delay_bars"):
        BacktestConfig(fill_timing_mode=FillTimingMode.DELAY_N_BARS, fill_delay_bars=0)

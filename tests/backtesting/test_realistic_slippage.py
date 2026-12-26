"""Phase 2 tests for realistic dynamic slippage and fill participation limits."""

from __future__ import annotations

import pandas as pd
import pytest

from backtesting.engine import BacktestConfig, FillTimingMode, HistoricalBacktestEngine
from backtesting.fills import FillConfig, FillModel
from backtesting.leakage_audit import audit_training_dataset
from trading.strategy.models import StrategyDirection


def test_slippage_config_loads_from_json() -> None:
    cfg = FillConfig.nse_intraday()
    assert cfg.mode == "nse_intraday"
    assert cfg.config_id == "nse_intraday_slippage_v1"
    assert cfg.base_bps == pytest.approx(2.0)
    assert cfg.k_vol == pytest.approx(0.10)
    assert cfg.k_size == pytest.approx(50.0)
    assert cfg.min_bps == pytest.approx(1.0)
    assert cfg.max_bps == pytest.approx(50.0)
    assert cfg.open_close_window_minutes == 15
    assert cfg.open_close_multiplier == pytest.approx(1.5)
    assert cfg.max_participation_rate == pytest.approx(0.10)
    assert cfg.unfilled_behavior == "CANCEL"


def test_slippage_is_always_adverse() -> None:
    model = FillModel(FillConfig.nse_intraday())
    ts = pd.Timestamp("2026-01-01 12:00:00+05:30")

    buy_fill = model.fill(
        price=100.0,
        quantity=100.0,
        direction=StrategyDirection.LONG,
        volatility_bps=50.0,
        bar_volume=100_000.0,
        timestamp=ts,
    )
    sell_fill = model.fill(
        price=100.0,
        quantity=100.0,
        direction=StrategyDirection.SHORT,
        volatility_bps=50.0,
        bar_volume=100_000.0,
        timestamp=ts,
    )

    assert not buy_fill.rejected
    assert not sell_fill.rejected
    assert buy_fill.fill_price > 100.0
    assert sell_fill.fill_price < 100.0
    assert buy_fill.slippage_bps_applied == pytest.approx(sell_fill.slippage_bps_applied)


def test_slippage_monotonic_in_volatility_and_size() -> None:
    model = FillModel(FillConfig.nse_intraday())
    ts = pd.Timestamp("2026-01-01 12:00:00+05:30")

    low_vol = model.fill(
        price=100.0,
        quantity=100.0,
        direction=StrategyDirection.LONG,
        volatility_bps=10.0,
        bar_volume=100_000.0,
        timestamp=ts,
    )
    high_vol = model.fill(
        price=100.0,
        quantity=100.0,
        direction=StrategyDirection.LONG,
        volatility_bps=200.0,
        bar_volume=100_000.0,
        timestamp=ts,
    )
    assert high_vol.slippage_bps_applied > low_vol.slippage_bps_applied

    small_size = model.fill(
        price=100.0,
        quantity=100.0,
        direction=StrategyDirection.LONG,
        volatility_bps=20.0,
        bar_volume=100_000.0,
        timestamp=ts,
    )
    large_size = model.fill(
        price=100.0,
        quantity=5_000.0,
        direction=StrategyDirection.LONG,
        volatility_bps=20.0,
        bar_volume=100_000.0,
        timestamp=ts,
    )
    assert large_size.slippage_bps_applied > small_size.slippage_bps_applied


def test_open_and_close_window_multiplier() -> None:
    model = FillModel(FillConfig.nse_intraday())

    open_fill = model.fill(
        price=100.0,
        quantity=100.0,
        direction=StrategyDirection.LONG,
        volatility_bps=20.0,
        bar_volume=100_000.0,
        timestamp=pd.Timestamp("2026-01-01 09:20:00+05:30"),
    )
    mid_fill = model.fill(
        price=100.0,
        quantity=100.0,
        direction=StrategyDirection.LONG,
        volatility_bps=20.0,
        bar_volume=100_000.0,
        timestamp=pd.Timestamp("2026-01-01 12:00:00+05:30"),
    )
    close_fill = model.fill(
        price=100.0,
        quantity=100.0,
        direction=StrategyDirection.LONG,
        volatility_bps=20.0,
        bar_volume=100_000.0,
        timestamp=pd.Timestamp("2026-01-01 15:20:00+05:30"),
    )

    assert open_fill.slippage_bps_applied == pytest.approx(
        mid_fill.slippage_bps_applied * 1.5
    )
    assert close_fill.slippage_bps_applied == pytest.approx(
        mid_fill.slippage_bps_applied * 1.5
    )


def test_participation_cap_and_unfilled_quantity() -> None:
    model = FillModel(FillConfig.nse_intraday())
    ts = pd.Timestamp("2026-01-01 12:00:00+05:30")

    # bar_volume = 1000 -> 10% cap = 100 shares max
    res = model.fill(
        price=100.0,
        quantity=250.0,
        direction=StrategyDirection.LONG,
        volatility_bps=20.0,
        bar_volume=1_000.0,
        timestamp=ts,
    )
    assert not res.rejected
    assert res.quantity == pytest.approx(100.0)
    assert res.unfilled_quantity == pytest.approx(150.0)


@pytest.mark.parametrize("bad_vol", [0.0, -10.0, None, float("nan")])
def test_zero_or_missing_volume_is_rejected(bad_vol: float | None) -> None:
    model = FillModel(FillConfig.nse_intraday())
    res = model.fill(
        price=100.0,
        quantity=50.0,
        direction=StrategyDirection.LONG,
        volatility_bps=20.0,
        bar_volume=bad_vol,
        timestamp=pd.Timestamp("2026-01-01 12:00:00+05:30"),
    )
    assert res.rejected
    assert res.quantity == 0.0
    assert res.unfilled_quantity == pytest.approx(50.0)
    assert res.rejection_reason == "missing_or_zero_volume"


def test_engine_slippage_is_causal_and_deterministic() -> None:
    def _row(ts: str, *, close: float, high: float, low: float) -> dict:
        return {
            "timestamp": ts,
            "symbol": "ITC",
            "close": close,
            "high": high,
            "low": low,
            "volume": 100_000.0,
            "regime": "TREND_UP",
            "regime_probability": 0.90,
            "vwap_distance_pct": 1.0,
            "rvol_20": 1.5,
            "higher_high": True,
            "higher_low": True,
            "lower_low": False,
            "lower_high": False,
            "atr_14": 2.0,
            "support_20": close - 2.0,
            "resistance_20": close + 2.0,
        }

    df1 = pd.DataFrame(
        [
            _row("2026-01-01 11:00:00+05:30", close=100.0, high=100.5, low=99.5),
            _row("2026-01-01 11:05:00+05:30", close=101.0, high=101.5, low=100.5),
        ]
    )
    # Perturb high/low of bar 0 and bar 1 (future relative to entry at bar 0)
    df2 = pd.DataFrame(
        [
            _row("2026-01-01 11:00:00+05:30", close=100.0, high=115.0, low=85.0),
            _row("2026-01-01 11:05:00+05:30", close=101.0, high=101.5, low=100.5),
        ]
    )

    cfg = BacktestConfig.realistic(fill_timing_mode=FillTimingMode.SAME_BAR_CLOSE)
    res1 = HistoricalBacktestEngine(config=cfg).run(df1)
    res2 = HistoricalBacktestEngine(config=cfg).run(df2)

    # Entry at bar 0 must NOT depend on bar 0's own high/low!
    assert res1.orders[0].fill_price == pytest.approx(res2.orders[0].fill_price)
    # Determinism check
    res1_repeat = HistoricalBacktestEngine(config=cfg).run(df1)
    assert res1.fingerprint == res1_repeat.fingerprint


def test_legacy_fill_config_reproduces_old_numbers() -> None:
    legacy = FillModel(FillConfig.legacy(slippage_bps=5.0))
    fill = legacy.fill(
        price=100.0,
        quantity=10.0,
        direction=StrategyDirection.LONG,
    )
    assert fill.fill_price == pytest.approx(100.05)
    assert fill.slippage_cost == pytest.approx(0.5)


def test_leakage_audit_passes_with_backtest_dataset() -> None:
    df = pd.DataFrame(
        [
            {
                "timestamp": "2026-01-01 09:15:00+05:30",
                "symbol": "ITC",
                "rvol_20": 1.5,
                "vwap_distance_pct": 1.0,
                "label": 1,
            },
            {
                "timestamp": "2026-01-01 09:20:00+05:30",
                "symbol": "ITC",
                "rvol_20": 1.2,
                "vwap_distance_pct": 0.5,
                "label": 0,
            },
        ]
    )
    report = audit_training_dataset(
        df,
        feature_columns=("rvol_20", "vwap_distance_pct"),
    )
    assert report.passed

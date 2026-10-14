"""Automated verification tests for EMP-03 causal strategy dataset generation."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from scripts.trading.generate_emp03_dataset import (
    STRATEGY_READY_V2_COLUMNS,
    STRATEGY_READY_V3_COLUMNS,
    build_strategy_ready_dataset,
)


def _make_synthetic_session(
    symbols: list[str],
    periods: int = 150,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Construct deterministic multi-symbol equity and benchmark frames."""
    timestamps = pd.date_range(
        "2026-01-05 03:45:00+00:00",
        periods=periods,
        freq="5min",
    )

    stock_records = []
    for s_idx, sym in enumerate(symbols):
        base = 100.0 + s_idx * 50.0
        for i, ts in enumerate(timestamps):
            price = base + i * 0.05 + np.sin(i * 0.1) * 2.0
            stock_records.append(
                {
                    "timestamp": ts,
                    "symbol": sym,
                    "open": price - 0.1,
                    "high": price + 0.3,
                    "low": price - 0.3,
                    "close": price,
                    "volume": 50000.0 + (i % 20) * 1000.0,
                }
            )

    stocks_df = pd.DataFrame(stock_records)

    market_records = []
    for i, ts in enumerate(timestamps):
        m_price = 24000.0 + i * 1.5 + np.cos(i * 0.1) * 10.0
        market_records.append(
            {
                "timestamp": ts,
                "symbol": "NIFTY50",
                "open": m_price - 2.0,
                "high": m_price + 5.0,
                "low": m_price - 5.0,
                "close": m_price,
                "volume": 0.0,
            }
        )
    market_df = pd.DataFrame(market_records)

    return stocks_df, market_df


def test_schema_and_column_contract() -> None:
    stocks, market = _make_synthetic_session(["RELIANCE", "TCS"], periods=120)
    result, metrics = build_strategy_ready_dataset(stocks, market)

    assert tuple(result.columns) == STRATEGY_READY_V3_COLUMNS
    assert set(result["symbol"].unique()) == {"RELIANCE", "TCS"}
    assert not result.empty
    assert metrics["total_warm_up_dropped_rows"] > 0
    assert metrics["total_output_rows"] == 120 * 2 - metrics["total_warm_up_dropped_rows"]

    # Check finite values and bounds
    assert result["regime_probability"].between(0.0, 1.0).all()
    assert (result["close"] > 0).all()
    assert (result["open"] > 0).all()
    assert (result["high"] > 0).all()
    assert (result["low"] > 0).all()
    assert (result["high"] >= result["low"]).all()
    assert (result["high"] >= result["open"]).all()
    assert (result["high"] >= result["close"]).all()
    assert (result["low"] <= result["open"]).all()
    assert (result["low"] <= result["close"]).all()
    assert (result["atr_14"] > 0).all()


def test_future_row_mutation_leakage_audit() -> None:
    """Modifying future prices must have zero effect on earlier rows."""
    stocks, market = _make_synthetic_session(["RELIANCE"], periods=150)
    baseline, _ = build_strategy_ready_dataset(stocks, market)

    # Mutate future rows at cutoff = 100
    cutoff = 100
    cutoff_ts = stocks.loc[cutoff, "timestamp"]

    mutated_stocks = stocks.copy()
    mutated_market = market.copy()
    mutated_stocks.loc[cutoff:, ["open", "high", "low", "close", "volume"]] *= 3.5
    mutated_market.loc[cutoff:, ["open", "high", "low", "close"]] *= 0.5

    after_mutation, _ = build_strategy_ready_dataset(mutated_stocks, mutated_market)

    # Compare rows strictly prior to cutoff
    pre_cutoff_base = baseline[baseline["timestamp"] < cutoff_ts].reset_index(drop=True)
    pre_cutoff_mut = after_mutation[after_mutation["timestamp"] < cutoff_ts].reset_index(drop=True)

    assert len(pre_cutoff_base) > 0
    assert len(pre_cutoff_base) == len(pre_cutoff_mut)

    for col in STRATEGY_READY_V2_COLUMNS:
        left = pre_cutoff_base[col]
        right = pre_cutoff_mut[col]
        if pd.api.types.is_numeric_dtype(left):
            np.testing.assert_allclose(
                left.to_numpy(dtype=float),
                right.to_numpy(dtype=float),
                rtol=1e-10,
                atol=1e-10,
                err_msg=f"Future leakage detected in column {col}",
            )
        else:
            pd.testing.assert_series_equal(left, right, check_names=False)


def test_symbol_isolation_prevents_cross_contamination() -> None:
    """Symbol A calculation must not change when symbol B data is added/modified."""
    stocks_single, market = _make_synthetic_session(["RELIANCE"], periods=120)
    res_single, _ = build_strategy_ready_dataset(stocks_single, market)

    stocks_multi, _ = _make_synthetic_session(["RELIANCE", "INFY"], periods=120)
    res_multi, _ = build_strategy_ready_dataset(stocks_multi, market)

    rel_from_single = res_single[res_single["symbol"] == "RELIANCE"].reset_index(drop=True)
    rel_from_multi = res_multi[res_multi["symbol"] == "RELIANCE"].reset_index(drop=True)

    pd.testing.assert_frame_equal(rel_from_single, rel_from_multi)


def test_determinism_identical_runs() -> None:
    stocks, market = _make_synthetic_session(["ITC"], periods=100)
    res1, _ = build_strategy_ready_dataset(stocks, market)
    res2, _ = build_strategy_ready_dataset(stocks, market)

    pd.testing.assert_frame_equal(res1, res2)

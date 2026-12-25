"""Unit tests for Phase 1 core modules: costs, fills, data pipeline, and fail-closed gates."""

from __future__ import annotations

from pathlib import Path
import math
import pandas as pd
import polars as pl
import pytest

from core.costs import BrokerPreset, CostModel2026, LiquidityTier, break_even_win_rate
from core.data_pipeline import ParquetDataPipeline
from core.fills import ExitReason, IntrabarOrder, resolve_intrabar_exit, simulate_passive_limit_fill
from safety.safety_manager import is_safe
from trading.risk.graded_downside_gate import ProbabilityCalibrator, calibrate_probability, evaluate_graded_downside_allocation


def test_cost_model_2026_presets_and_gst_base() -> None:
    # 1. navia_zero: 0 brokerage, 3.54812 bps statutory RT at 100,000 notional (Mar 1, 2026: gst_on_ipft=True)
    navia = CostModel2026(BrokerPreset.NAVIA_ZERO, LiquidityTier.NIFTY50)
    rt_navia = navia.round_trip_cost(entry_price=1000.0, exit_price=1000.0, quantity=100.0, round_to_paise=False)
    assert rt_navia.entry_leg.brokerage_inr == 0.0
    assert rt_navia.exit_leg.brokerage_inr == 0.0
    assert math.isclose(rt_navia.explicit_bps, 3.54812, rel_tol=1e-4)
    assert rt_navia.slippage_bps == 4.0

    # 2. zerodha_discount: min(0.03%, 20) per leg -> 20 INR cap at 100,000 notional
    zerodha = CostModel2026(BrokerPreset.ZERODHA_DISCOUNT, LiquidityTier.NIFTY50)
    rt_z = zerodha.round_trip_cost(entry_price=1000.0, exit_price=1000.0, quantity=100.0)
    assert rt_z.entry_leg.brokerage_inr == 20.0
    assert rt_z.exit_leg.brokerage_inr == 20.0
    # GST is 18% on (brokerage + exchange_txn + sebi_fee + ipft when gst_on_ipft=True), never STT or stamp duty
    expected_gst_entry = round(0.18 * (20.0 + rt_z.entry_leg.exchange_txn_inr + rt_z.entry_leg.sebi_fee_inr + rt_z.entry_leg.ipft_inr), 2)
    assert math.isclose(rt_z.entry_leg.gst_inr, expected_gst_entry, abs_tol=0.01)

    # 3. upstox_standard: 0.1% capped at 20 -> 20 INR at 50,000 notional vs 15 INR for zerodha
    upstox = CostModel2026(BrokerPreset.UPSTOX_STANDARD, LiquidityTier.MIDCAP)
    leg_u = upstox.leg_cost(side="BUY", price=500.0, quantity=100.0)
    leg_z = zerodha.leg_cost(side="BUY", price=500.0, quantity=100.0)
    assert leg_u.brokerage_inr == 20.0
    assert leg_z.brokerage_inr == 15.0


def test_break_even_win_rate_formula() -> None:
    p_be = break_even_win_rate(stop_bps=50.0, reward_risk_ratio=1.5, friction_bps=16.25)
    assert math.isclose(p_be, (50.0 + 16.25) / (50.0 * 2.5), rel_tol=1e-9)


def test_intrabar_dual_mode_and_gap_through() -> None:
    # Ambiguous bar where both SL (99) and TP (102) are inside [98, 103]
    res_stop = resolve_intrabar_exit(
        direction="LONG", bar_open=100.0, bar_high=103.0, bar_low=98.0,
        stop_price=99.0, target_price=102.0, mode=IntrabarOrder.STOP_FIRST,
    )
    assert res_stop.triggered and res_stop.ambiguous_bar
    assert res_stop.reason is ExitReason.STOP_LOSS
    assert res_stop.exit_price == 99.0

    res_tgt = resolve_intrabar_exit(
        direction="LONG", bar_open=100.0, bar_high=103.0, bar_low=98.0,
        stop_price=99.0, target_price=102.0, mode=IntrabarOrder.TARGET_FIRST,
    )
    assert res_tgt.triggered and res_tgt.ambiguous_bar
    assert res_tgt.reason is ExitReason.TARGET_PROFIT
    assert res_tgt.exit_price == 102.0

    # Gap-through stop at open fills at bar_open (97.5), not stop_price (99.0)
    res_gap = resolve_intrabar_exit(
        direction="LONG", bar_open=97.5, bar_high=100.0, bar_low=97.0,
        stop_price=99.0, target_price=102.0, mode=IntrabarOrder.STOP_FIRST,
    )
    assert res_gap.gapped_through
    assert res_gap.reason is ExitReason.STOP_LOSS
    assert res_gap.exit_price == 97.5


def test_passive_limit_requires_trade_through_by_one_tick() -> None:
    # Touch-equals-fill must NOT fill
    touch = simulate_passive_limit_fill(side="BUY", limit_price=100.00, bar_low=100.00, bar_high=101.00, tick_size=0.05)
    assert not touch.filled

    # 1 tick trade-through MUST fill
    through = simulate_passive_limit_fill(side="BUY", limit_price=100.00, bar_low=99.95, bar_high=101.00, tick_size=0.05)
    assert through.filled
    assert through.fill_price == 100.00


def test_parquet_pipeline_polars_duckdb_roundtrip(tmp_path: Path) -> None:
    df = pd.DataFrame(
        {
            "symbol": ["INFY", "INFY", "TCS", "TCS"],
            "timestamp": pd.to_datetime(["2026-06-01 09:15", "2026-06-01 09:20", "2026-06-01 09:15", "2026-06-01 09:20"]),
            "open": [1500.0, 1502.0, 3800.0, 3805.0],
            "high": [1505.0, 1506.0, 3810.0, 3812.0],
            "low": [1498.0, 1500.0, 3795.0, 3801.0],
            "close": [1502.0, 1504.0, 3805.0, 3808.0],
            "volume": [10000.0, 12000.0, 8000.0, 9000.0],
        }
    )
    pipe = ParquetDataPipeline()
    out_dir = pipe.write_partitioned_parquet(df, tmp_path / "bars", partition_by=("symbol",))
    loaded = pipe.load_polars(f"{out_dir}/**/*.parquet", symbols=["INFY"])
    assert isinstance(loaded, pl.DataFrame)
    assert loaded.height == 2
    assert set(loaded["symbol"].to_list()) == {"INFY"}
    back_to_pd = pipe.to_pandas_zero_copy(loaded)
    assert len(back_to_pd) == 2


def test_graded_downside_gate_and_safety_fail_closed_on_nan_and_none() -> None:
    assert calibrate_probability(float("nan")) == 1.0
    assert ProbabilityCalibrator().transform(float("nan")) == 1.0

    for bad_prob in (float("nan"), float("inf"), float("-inf")):
        dec = evaluate_graded_downside_allocation(symbol="RELIANCE", downside_prob=bad_prob)
        assert dec.allocation_multiplier == 0.0
        assert dec.action == "VETO_INVALID_INPUT"

    dec_none = evaluate_graded_downside_allocation(symbol="RELIANCE", downside_prob=None)  # type: ignore[arg-type]
    assert dec_none.allocation_multiplier == 0.0
    assert dec_none.action == "VETO_INVALID_INPUT"

    dec_atr_nan = evaluate_graded_downside_allocation(
        symbol="RELIANCE", downside_prob=0.10, realized_atr_pct=float("nan"),
    )
    assert dec_atr_nan.allocation_multiplier == 0.0

    assert not is_safe({})
    assert not is_safe({"risk": None})
    assert not is_safe({"risk": float("nan")})
    assert not is_safe({"risk": -0.1})
    assert is_safe({"risk": 0.5})

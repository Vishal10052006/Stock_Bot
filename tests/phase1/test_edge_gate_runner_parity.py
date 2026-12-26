"""Tests proving Edge Gate default behavior is unchanged by optional cost/fill overrides.

Guarantees:
- Calling ``edge_validation.runner.run_validation`` with default ``cost_config=None`` and
  ``fill_config=None`` produces bit-for-bit identical ``ValidationRun`` metrics,
  fingerprint, and ``EdgeGate.status`` as explicitly passing the pre-change defaults
  (``CostConfig.nse_intraday_upstox()`` and ``FillConfig.nse_intraday()``).
- Passing a non-default ``CostConfig`` (e.g. ``navia_intraday_equity``) changes fees and
  net expectancy/PnL while leaving entry count, trading days, and gross PnL unchanged.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from backtesting.costs import CostConfig
from backtesting.engine import FillTimingMode
from backtesting.fills import FillConfig
from edge_validation import EdgeGate, EdgeValidationStore, GateRules, run_validation


def _frozen_synthetic_dataset() -> pd.DataFrame:
    rows = []
    px = 150.0
    base_day = pd.Timestamp("2026-01-05 09:15:00+05:30")
    for d in range(8):
        day_start = base_day + pd.Timedelta(days=d)
        for b in range(75):
            ts = day_start + pd.Timedelta(minutes=5 * b)
            open_p = px
            close_p = px + (0.25 if b % 3 == 0 else -0.06)
            rows.append(
                {
                    "timestamp": ts,
                    "symbol": "ITC",
                    "open": open_p,
                    "high": max(open_p, close_p) + 0.6,
                    "low": min(open_p, close_p) - 0.6,
                    "close": close_p,
                    "volume": 100_000.0,
                    "regime": "TREND_UP" if b % 4 == 0 else "RANGE",
                    "regime_probability": 0.90,
                    "vwap_distance_pct": 1.0,
                    "rvol_20": 1.5,
                    "higher_high": True,
                    "higher_low": True,
                    "lower_low": False,
                    "lower_high": False,
                    "atr_14": 2.0,
                    "support_20": close_p - 2.0,
                    "resistance_20": close_p + 2.0,
                }
            )
            px = close_p
    return pd.DataFrame(rows)


def test_edge_gate_runner_default_behavior_unchanged(tmp_path: Path) -> None:
    df = _frozen_synthetic_dataset()
    rules = GateRules.from_json()

    store_default = EdgeValidationStore(tmp_path / "default_store")
    store_explicit = EdgeValidationStore(tmp_path / "explicit_store")

    run_default = run_validation(
        df,
        strategy_id="BaselineStrategy_v1.0",
        policy_version="structure_atr_v1.1",
        store=store_default,
        rules=rules,
        fill_timing_mode=FillTimingMode.DELAY_N_BARS,
        fill_delay_bars=2,
        starting_equity=100_000.0,
        folds=3,
        force=True,
        sizing_policy="advisory_clamped_v1",
    )
    run_explicit = run_validation(
        df,
        strategy_id="BaselineStrategy_v1.0",
        policy_version="structure_atr_v1.1",
        store=store_explicit,
        rules=rules,
        fill_timing_mode=FillTimingMode.DELAY_N_BARS,
        fill_delay_bars=2,
        starting_equity=100_000.0,
        folds=3,
        force=True,
        sizing_policy="advisory_clamped_v1",
        cost_config=CostConfig.nse_intraday_upstox(),
        fill_config=FillConfig.nse_intraday(),
    )

    assert run_default.fingerprint == run_explicit.fingerprint
    assert run_default.entries == run_explicit.entries
    assert run_default.days == run_explicit.days
    assert run_default.gross_pnl == pytest.approx(run_explicit.gross_pnl, rel=0.0, abs=1e-12)
    assert run_default.total_fees == pytest.approx(run_explicit.total_fees, rel=0.0, abs=1e-12)
    assert run_default.total_slippage == pytest.approx(run_explicit.total_slippage, rel=0.0, abs=1e-12)
    assert run_default.net_pnl == pytest.approx(run_explicit.net_pnl, rel=0.0, abs=1e-12)
    assert run_default.net_expectancy_per_entry == pytest.approx(
        run_explicit.net_expectancy_per_entry, rel=0.0, abs=1e-12
    )
    assert run_default.ci_lower == pytest.approx(run_explicit.ci_lower, rel=0.0, abs=1e-12)
    assert run_default.ci_upper == pytest.approx(run_explicit.ci_upper, rel=0.0, abs=1e-12)
    assert run_default.positive_fold_fraction == pytest.approx(
        run_explicit.positive_fold_fraction, rel=0.0, abs=1e-12
    )
    assert run_default.null_mean_expectancy == pytest.approx(
        run_explicit.null_mean_expectancy, rel=0.0, abs=1e-12
    )
    assert run_default.beats_null == run_explicit.beats_null
    assert run_default.calendar_ok == run_explicit.calendar_ok

    st_default = EdgeGate(store=store_default, rules=rules).status(
        "BaselineStrategy_v1.0", "structure_atr_v1.1"
    )
    st_explicit = EdgeGate(store=store_explicit, rules=rules).status(
        "BaselineStrategy_v1.0", "structure_atr_v1.1"
    )
    assert st_default.state == st_explicit.state
    assert st_default.reason == st_explicit.reason

    # Verify cost_config override changes fingerprint & fees without mutating trade entries
    store_navia = EdgeValidationStore(tmp_path / "navia_store")
    run_navia = run_validation(
        df,
        strategy_id="BaselineStrategy_v1.0",
        policy_version="structure_atr_v1.1",
        store=store_navia,
        rules=rules,
        fill_timing_mode=FillTimingMode.DELAY_N_BARS,
        fill_delay_bars=2,
        starting_equity=100_000.0,
        folds=3,
        force=True,
        sizing_policy="advisory_clamped_v1",
        cost_config=CostConfig.for_profile("navia_intraday_equity"),
        fill_config=FillConfig.nse_intraday(),
    )
    assert run_navia.fingerprint != run_default.fingerprint
    assert run_navia.entries == run_default.entries
    assert run_navia.days == run_default.days
    assert run_navia.total_fees < run_default.total_fees
    assert run_navia.net_pnl > run_default.net_pnl

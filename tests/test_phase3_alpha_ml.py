"""Unit tests for Phase 3 Triple-Barrier Labeling, Meta-Model M2, and Chapter 10 Sizing M3."""

from __future__ import annotations

from datetime import datetime, timedelta
import math
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from alpha.regime import compute_causal_regime_features, generate_structural_m1_sleeves
from alpha.screener import ScreenerConfig, StocksInPlayScreener
from ml.labeling import TripleBarrierConfig, build_triple_barrier_events
from ml.meta_model import MetaModelConfig, build_meta_features, run_purged_oof_meta_model, select_min_frac_diff_d
from ml.sizing import (
    BetSizingConfig,
    PurgedProbabilityCalibrator,
    brier_score,
    chapter10_bet_size,
    expected_calibration_error,
    size_portfolio_bet,
)


def _make_sample_bars() -> pd.DataFrame:
    rng = np.random.default_rng(123)
    ist = ZoneInfo("Asia/Kolkata")
    rows = []
    for sym, base in (("RELIANCE", 2500.0), ("INFY", 1500.0)):
        px = base
        for d in range(20):
            day_dt = datetime(2026, 4, 1, 9, 15, tzinfo=ist) + timedelta(days=d)
            for b in range(30):
                ts = day_dt + timedelta(minutes=5 * b)
                ret = rng.normal(0.0002, 0.004)
                o = px
                c = px * (1.0 + ret)
                h = max(o, c) * (1.0 + abs(rng.normal(0.002, 0.001)))
                l = min(o, c) * (1.0 - abs(rng.normal(0.002, 0.001)))
                v = float(rng.integers(50_000, 200_000))
                rows.append({"timestamp": ts, "symbol": sym, "open": o, "high": h, "low": l, "close": c, "volume": v})
                px = c
    return pd.DataFrame(rows)


def test_triple_barrier_labeling_and_oof_meta_model() -> None:
    df = _make_sample_bars()
    sc = StocksInPlayScreener(ScreenerConfig(min_rvol=0.5, min_atr_14d_bps=10.0)).score_bars(df)
    reg = compute_causal_regime_features(sc)
    slv = generate_structural_m1_sleeves(reg)
    # Ensure enough events by testing on structural sleeves (or fallback synthetic triggers if sparse)
    if (slv["m1_sleeve_dir"] != 0).sum() < 40:
        slv["m1_sleeve_dir"] = np.where(np.arange(len(slv)) % 15 == 0, 1, 0)

    events = build_triple_barrier_events(slv, config=TripleBarrierConfig(min_stop_bps=50.0, reward_risk_ratio=1.5))
    assert not events.empty
    assert (events["sl_bps"] >= 50.0).all()
    assert (events["tp_bps"] >= 75.0).all()
    assert (pd.to_datetime(events["entry_ts"]) < pd.to_datetime(events["exit_ts"]) + pd.Timedelta(seconds=1)).all()

    feat_df, cols = build_meta_features(slv)
    X_ev = feat_df.iloc[events["row_idx"].to_numpy()][list(cols)].to_numpy(dtype=np.float64)
    oof = run_purged_oof_meta_model(events, X_ev, config=MetaModelConfig(model_type="rf", n_oof_folds=3))
    assert len(oof.oof_probs) == len(events)
    assert len(oof.pareto_table) >= 1


def test_frac_diff_d_selection_on_train_only() -> None:
    rng = np.random.default_rng(9)
    rw = np.cumsum(rng.normal(0.0, 0.01, size=300)) + 7.0
    d = select_min_frac_diff_d(rw)
    assert 0.0 < d < 1.0


def test_chapter10_sizing_and_calibration() -> None:
    assert chapter10_bet_size(0.50) == 0.0
    assert chapter10_bet_size(0.42) == 0.0
    assert 0.0 < chapter10_bet_size(0.60) <= 0.50
    assert chapter10_bet_size(0.95) == 0.50  # Half-Kelly cap

    # Notional floor under zerodha_discount
    assert size_portfolio_bet([0.55], base_unit_notional_inr=200_000.0, config=BetSizingConfig(min_notional_inr=100_000.0)) == 0.0
    assert size_portfolio_bet([0.85], base_unit_notional_inr=250_000.0, config=BetSizingConfig(min_notional_inr=100_000.0)) == 125_000.0

    # Calibration & Brier/ECE
    rng = np.random.default_rng(42)
    p = rng.uniform(0.2, 0.8, size=100)
    y = (rng.uniform(0.0, 1.0, size=100) < p).astype(int)
    cal = PurgedProbabilityCalibrator("sigmoid").fit(p[:60], y[:60])
    p_cal = cal.transform(p[60:])
    assert 0.0 <= brier_score(y[60:], p_cal) <= 1.0
    assert 0.0 <= expected_calibration_error(y[60:], p_cal) <= 1.0

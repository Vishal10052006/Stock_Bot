"""Automated Anti-Leakage & Prefix-Invariance Test Suite.

Verifies that truncating historical data at any timestamp t and recomputing:
- Polars causal OHLCV features (core/data_pipeline.py)
- Market IndicatorEngine features (market/indicators/engine.py)
- PointInTimeRegimeClassifier regime labels (trading/market_structure/regime_classifier.py)
- BaselineStrategy signal decisions (trading/strategy/baseline.py)
produces bit-identical outputs for all bars <= t.

Also verifies lag-1 execution defaults and time-based PurgedWalkForwardCV embargo.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
import polars as pl
import pytest

from backtesting.engine import BacktestConfig, FillTimingMode
from core.data_pipeline import ParquetDataPipeline
from market.indicators.engine import IndicatorEngine
from prediction_engine.labeling import PurgedWalkForwardCV
from trading.market_structure.regime_classifier import PointInTimeRegimeClassifier
from trading.signals.models import CandidateConfig
from trading.strategy.baseline import BaselineStrategyConfig, evaluate_row


def _make_synthetic_ohlcv(n_bars: int = 120, symbol: str = "RELIANCE", seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    ist = ZoneInfo("Asia/Kolkata")
    start = datetime(2026, 6, 1, 9, 15, tzinfo=ist)
    timestamps = []
    cur = start
    for i in range(n_bars):
        if cur.hour == 15 and cur.minute >= 30:
            cur = (cur + timedelta(days=1)).replace(hour=9, minute=15)
        timestamps.append(cur)
        cur = cur + timedelta(minutes=5)

    rets = rng.normal(0.0002, 0.003, size=n_bars)
    close = 2500.0 * np.cumprod(1.0 + rets)
    open_px = np.roll(close, 1)
    open_px[0] = 2500.0
    spread = np.abs(rng.normal(0.0015, 0.0008, size=n_bars))
    high = np.maximum(open_px, close) * (1.0 + spread)
    low = np.minimum(open_px, close) * (1.0 - spread)
    volume = rng.integers(10_000, 120_000, size=n_bars).astype(float)

    return pd.DataFrame(
        {
            "timestamp": pd.to_datetime(timestamps),
            "symbol": symbol,
            "open": open_px,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
        }
    )


def test_polars_causal_features_prefix_invariance() -> None:
    pdf = _make_synthetic_ohlcv(100)
    pl_full = ParquetDataPipeline.add_causal_ohlcv_features(pl.from_pandas(pdf))

    for cut_idx in (30, 55, 80):
        pl_trunc = ParquetDataPipeline.add_causal_ohlcv_features(pl.from_pandas(pdf.iloc[:cut_idx]))
        for col in ("bar_range_pct", "clv_position", "log_volume", "atr_14", "rvol_20"):
            full_vals = pl_full[col].to_numpy()[:cut_idx]
            trunc_vals = pl_trunc[col].to_numpy()
            np.testing.assert_allclose(trunc_vals, full_vals, rtol=0.0, atol=0.0, equal_nan=True)


def test_indicator_engine_prefix_invariance() -> None:
    df = _make_synthetic_ohlcv(100)
    eng = IndicatorEngine()
    full_ind = eng.calculate(df)

    cols = [
        "vwap_distance_pct",
        "rvol_20",
        "atr_14",
        "higher_high",
        "higher_low",
        "lower_low",
        "lower_high",
        "swing_high",
        "swing_low",
        "support_20",
        "resistance_20",
    ]
    for cut_idx in (40, 65, 90):
        trunc_ind = eng.calculate(df.iloc[:cut_idx].copy())
        for col in cols:
            if col not in full_ind.columns:
                continue
            v_full = full_ind[col].iloc[:cut_idx].to_numpy(dtype=float)
            v_trunc = trunc_ind[col].to_numpy(dtype=float)
            np.testing.assert_allclose(v_trunc, v_full, rtol=0.0, atol=1e-12, equal_nan=True)


def test_regime_and_signal_prefix_invariance() -> None:
    df = _make_synthetic_ohlcv(90)
    eng = IndicatorEngine()
    ind_full = eng.calculate(df)
    clf = PointInTimeRegimeClassifier()
    cfg = BaselineStrategyConfig()

    def _run_at_cut(frame: pd.DataFrame, ind: pd.DataFrame, idx: int) -> tuple[str, float, str]:
        row = ind.iloc[idx].copy()
        ts = pd.Timestamp(row["timestamp"])
        regime_res = clf.classify(frame.iloc[: idx + 1], ts)
        row["regime"] = regime_res.regime
        row["regime_probability"] = float(regime_res.confidence)
        if pd.isna(row.get("vwap_distance_pct")):
            row["vwap_distance_pct"] = 0.0
        if pd.isna(row.get("rvol_20")):
            row["rvol_20"] = 0.0
        sig = evaluate_row(row, config=cfg)
        return regime_res.regime, float(regime_res.confidence), sig.direction.value

    for cut_idx in (35, 60, 85):
        trunc_df = df.iloc[:cut_idx].copy()
        ind_trunc = eng.calculate(trunc_df)
        for check_idx in (cut_idx - 5, cut_idx - 1):
            full_out = _run_at_cut(df, ind_full, check_idx)
            trunc_out = _run_at_cut(trunc_df, ind_trunc, check_idx)
            assert trunc_out == full_out


def test_lag1_execution_defaults() -> None:
    bt_cfg = BacktestConfig()
    assert bt_cfg.fill_timing_mode is FillTimingMode.NEXT_BAR_OPEN
    assert bt_cfg.cost_mode == "zerodha_discount"
    assert bt_cfg.slippage_mode == "nse_intraday"

    cand_cfg = CandidateConfig()
    assert cand_cfg.entry_method == "NEXT_BAR_OPEN"


def test_purged_walk_forward_cv_time_embargo_on_interleaved_symbols() -> None:
    # 10 symbols interleaved per 5m bar -> 10 rows per timestamp
    base_ts = 1_700_000_000_000
    ts_list = []
    exit_list = []
    for bar in range(40):
        t = base_ts + bar * 300_000
        for _ in range(10):
            ts_list.append(t)
            exit_list.append(t + 600_000)  # 2-bar label horizon

    ts_arr = np.array(ts_list, dtype=np.int64)
    exit_arr = np.array(exit_list, dtype=np.int64)
    cv = PurgedWalkForwardCV(n_splits=3, embargo_bars=3, min_train_size=120, bar_interval_ms=300_000)
    splits = list(cv.split(ts_arr, exit_arr))
    assert len(splits) >= 1
    for train_idx, test_idx in splits:
        test_start_ts = int(ts_arr[test_idx[0]])
        assert np.all(ts_arr[train_idx] < test_start_ts - 3 * 300_000)
        assert np.all(exit_arr[train_idx] < test_start_ts)


def _make_multiday_ohlcv(n_days: int = 20, bars_per_day: int = 20, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    ist = ZoneInfo("Asia/Kolkata")
    rows = []
    for sym, base_px in (("INFY", 1500.0), ("TCS", 3800.0)):
        px = base_px
        for d in range(n_days):
            day_dt = datetime(2026, 5, 1, 9, 15, tzinfo=ist) + timedelta(days=d)
            for b in range(bars_per_day):
                ts = day_dt + timedelta(minutes=5 * b)
                ret = rng.normal(0.0001, 0.003)
                o = px
                c = px * (1.0 + ret)
                h = max(o, c) * (1.0 + abs(rng.normal(0.001, 0.0005)))
                l = min(o, c) * (1.0 - abs(rng.normal(0.001, 0.0005)))
                v = float(rng.integers(30_000, 120_000))
                rows.append({"timestamp": ts, "symbol": sym, "open": o, "high": h, "low": l, "close": c, "volume": v})
                px = c
    return pd.DataFrame(rows)


def test_phase3_screener_regime_hmm_fracdiff_prefix_invariance() -> None:
    from alpha.regime import CausalRegimeHMM, compute_causal_regime_features
    from alpha.screener import ScreenerConfig, StocksInPlayScreener
    from ml.meta_model import apply_frac_diff_causal, build_meta_features

    df = _make_multiday_ohlcv(n_days=20, bars_per_day=20)
    screener = StocksInPlayScreener(ScreenerConfig(min_rvol=1.0, min_atr_14d_bps=10.0))

    full_sc = screener.score_bars(df)
    full_reg = compute_causal_regime_features(full_sc)
    full_meta, _ = build_meta_features(full_reg, frac_diff_d=0.4)

    # Truncate at end of day 16 (before days 17..19)
    cutoff_ts = sorted(df["timestamp"].unique())[16 * 20 - 1]
    trunc_df = df[df["timestamp"] <= cutoff_ts].copy()
    tr_sc = screener.score_bars(trunc_df)
    tr_reg = compute_causal_regime_features(tr_sc)
    tr_meta, _ = build_meta_features(tr_reg, frac_diff_d=0.4)

    # Compare every row up to cutoff_ts for INFY
    f_infy = full_meta[(full_meta["symbol"] == "INFY") & (full_meta["timestamp"] <= cutoff_ts)].reset_index(drop=True)
    t_infy = tr_meta[tr_meta["symbol"] == "INFY"].reset_index(drop=True)
    assert len(f_infy) == len(t_infy)
    for col in ("adv_14d", "atr_14d_bps", "opening_rvol", "chop_14", "adx_14", "vwap_atr_z", "bar_vol_z", "frac_diff_close"):
        np.testing.assert_allclose(
            t_infy[col].to_numpy(dtype=float),
            f_infy[col].to_numpy(dtype=float),
            rtol=0.0,
            atol=1e-12,
            equal_nan=True,
        )

    # CausalRegimeHMM forward filter prefix invariance
    rets = np.diff(np.log(df[df["symbol"] == "INFY"]["close"].to_numpy()), prepend=np.nan)
    hmm = CausalRegimeHMM(min_dwell_bars=3).fit(rets[:200])
    p_full, s_full = hmm.filter_series(rets)
    p_trunc, s_trunc = hmm.filter_series(rets[:250])
    np.testing.assert_allclose(p_trunc, p_full[:250], rtol=0.0, atol=1e-12)
    np.testing.assert_array_equal(s_trunc, s_full[:250])

    # FracDiff prefix invariance
    fd_full = apply_frac_diff_causal(np.log(df[df["symbol"] == "INFY"]["close"].to_numpy()), d=0.4)
    fd_trunc = apply_frac_diff_causal(np.log(df[df["symbol"] == "INFY"]["close"].to_numpy()[:250]), d=0.4)
    np.testing.assert_allclose(fd_trunc, fd_full[:250], rtol=0.0, atol=1e-12, equal_nan=True)


def test_phase5_lob_features_prefix_invariance() -> None:
    from alpha.lob_features import extract_causal_lob_features

    rng = np.random.default_rng(77)
    ist = ZoneInfo("Asia/Kolkata")
    rows = []
    for sym, base_px in (("RELIANCE", 2500.0), ("NIFTY_FUT", 24000.0)):
        px = base_px
        for i in range(80):
            ts = datetime(2026, 12, 21, 9, 30, tzinfo=ist) + timedelta(seconds=i)
            px = px * (1.0 + rng.normal(0.0, 0.0002))
            row = {
                "symbol": sym,
                "event_ts": ts,
                "volume": float(rng.integers(100, 2000)),
            }
            for lvl in range(1, 6):
                row[f"bid_p{lvl}"] = round(px - 0.05 * lvl, 2)
                row[f"ask_p{lvl}"] = round(px + 0.05 * lvl, 2)
                row[f"bid_q{lvl}"] = float(rng.integers(50, 500))
                row[f"ask_q{lvl}"] = float(rng.integers(50, 500))
            rows.append(row)

    full_pl = pl.from_pandas(pd.DataFrame(rows))
    full_feats = extract_causal_lob_features(full_pl)

    cut_ts = datetime(2026, 12, 21, 9, 30, 50, tzinfo=ist)
    trunc_pl = full_pl.filter(pl.col("event_ts") <= cut_ts)
    trunc_feats = extract_causal_lob_features(trunc_pl)

    f_rel = full_feats.filter((pl.col("symbol") == "RELIANCE") & (pl.col("event_ts") <= cut_ts))
    t_rel = trunc_feats.filter(pl.col("symbol") == "RELIANCE")
    assert f_rel.height == t_rel.height
    for col in (
        "lob_ofi_10s", "lob_ofi_30s", "lob_ofi_60s", "lob_ofi",
        "book_imbalance", "microprice_bps", "spread_bps", "top5_depth_ratio",
        "vpin_z", "kyle_lambda", "nifty_fut_impulse_bps", "nifty_fut_ofi",
    ):
        np.testing.assert_allclose(
            t_rel[col].to_numpy(),
            f_rel[col].to_numpy(),
            rtol=0.0,
            atol=1e-12,
            equal_nan=True,
        )

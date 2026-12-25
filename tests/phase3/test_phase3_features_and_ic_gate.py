"""Phase 3 tests: causal VWAP bands, 5m tick-rule CVD, exclusion rules & IC drop gate."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from alpha.feature_gate import FeatureGateConfig, compute_forward_net_returns, evaluate_phase3_feature_gate
from alpha.features import EXCLUDED_5M_FEATURES, PHASE3_CANDIDATE_FEATURES, build_phase3_causal_features
from backtesting.leakage_audit import audit_feature_prefix_invariance
from market.indicators.trend import vwap_bands
from market.indicators.volume import cvd_5m_indicators

IST = ZoneInfo("Asia/Kolkata")


def _make_multiday_5m_ohlcv(n_days: int = 12, bars_per_day: int = 35, seed: int = 101) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for sym, p0 in (("RELIANCE", 1400.0), ("INFY", 1600.0)):
        px = p0
        for d in range(n_days):
            day0 = datetime(2026, 3, 2, 9, 15, tzinfo=IST) + timedelta(days=d)
            if d > 0:
                px *= 1.0 + float(rng.choice([-0.015, 0.0, 0.015]))
            for b in range(bars_per_day):
                ts = day0 + timedelta(minutes=5 * b)
                ret = float(rng.normal(0.0, 0.0025))
                o = px
                c = max(100.0, o * (1.0 + ret))
                h = max(o, c) * (1.0 + abs(float(rng.normal(0.001, 0.0005))))
                l = min(o, c) * (1.0 - abs(float(rng.normal(0.001, 0.0005))))
                v = float(rng.integers(50_000, 250_000))
                rows.append({"timestamp": ts, "symbol": sym, "open": o, "high": h, "low": l, "close": c, "volume": v})
                px = c
    return pd.DataFrame(rows)


def test_vwap_bands_and_cvd_5m_prefix_invariance_and_session_reset() -> None:
    df = _make_multiday_5m_ohlcv(n_days=4, bars_per_day=30, seed=7)
    rel = df[df["symbol"] == "RELIANCE"].sort_values("timestamp").reset_index(drop=True)
    cuts = sorted(int(c) for c in range(20, len(rel) - 1, 5))

    chk_vwap = audit_feature_prefix_invariance(vwap_bands, rel, cut_indices=cuts, rtol=1e-9, atol=1e-9)
    assert chk_vwap.passed, chk_vwap.detail

    chk_cvd = audit_feature_prefix_invariance(cvd_5m_indicators, rel, cut_indices=cuts, rtol=1e-9, atol=1e-9)
    assert chk_cvd.passed, chk_cvd.detail

    # Assert exact 09:15 IST session reset on day 2 bar 0 (index 30)
    vb = vwap_bands(rel)
    assert vb.loc[30, "vwap_std"] == 0.0
    cv = cvd_5m_indicators(rel)
    day2_b0 = rel.loc[30]
    hl = float(day2_b0["high"] - day2_b0["low"])
    clv0 = ((day2_b0["close"] - day2_b0["low"]) - (day2_b0["high"] - day2_b0["close"])) / hl
    assert abs(float(cv.loc[30, "cvd_5m"]) - float(day2_b0["volume"] * clv0)) <= 1e-6


def test_phase3_excludes_kyle_lambda_and_roll_spread_on_5m_bars(tmp_path: Path) -> None:
    df = _make_multiday_5m_ohlcv(n_days=8, bars_per_day=25, seed=19)
    # Deliberately attach L2-only fields to verify build_phase3_causal_features strips them on 5m
    df_dirty = df.copy()
    df_dirty["kyle_lambda"] = 0.5
    df_dirty["roll_spread"] = 2.0

    feat = build_phase3_causal_features(df_dirty, include_corporate_actions=False)
    for col in EXCLUDED_5M_FEATURES:
        assert col not in feat.columns
    for col in ("vwap_std", "vwap_upper_1s", "vwap_lower_1s", "vwap_upper_2s", "vwap_lower_2s", "vwap_zscore", "cvd_5m", "cvd_5m_zscore", "cvd_5m_slope_5"):
        assert col in feat.columns


def test_ic_gate_drops_noise_and_leaky_features_but_keeps_planted_signal(tmp_path: Path) -> None:
    df = _make_multiday_5m_ohlcv(n_days=24, bars_per_day=25, seed=55)
    # Construct a strictly causal continuation where planted_alpha[k] drives bar returns starting at bar k+2
    # (never bar k+1 open, so entry_open = bar[k+1].open and exit_close = bar[k+6].close preserves the causal edge).
    rng = np.random.default_rng(88)
    work = df.sort_values(["symbol", "timestamp"]).reset_index(drop=True)
    causal_signal = np.zeros(len(work), dtype=np.float64)
    for sym, grp in work.groupby("symbol", sort=False):
        idxs = grp.index.to_numpy()
        signals_sym = rng.normal(0.0, 1.0, size=len(idxs))
        causal_signal[idxs] = signals_sym
        px = float(work.loc[idxs[0], "open"])
        for t in range(len(idxs)):
            idx = idxs[t]
            o = px
            alpha_ret = 0.004 * signals_sym[t - 2] if t >= 2 else 0.0
            noise_ret = float(rng.normal(0.0, 0.001))
            c = max(10.0, o * (1.0 + alpha_ret + noise_ret))
            spread = max(0.5, 0.001 * o)
            h = max(o, c) + spread
            l = min(o, c) - spread
            work.loc[idx, "open"] = o
            work.loc[idx, "high"] = h
            work.loc[idx, "low"] = l
            work.loc[idx, "close"] = c
            px = c

    work["planted_alpha"] = causal_signal
    work["random_noise"] = rng.normal(0.0, 1.0, size=len(work))

    def _builder(sub: pd.DataFrame) -> pd.DataFrame:
        out = sub.copy()
        # Causal features stay causal on sub-slices; leaky_shift uses future bar shift(-1)
        if "planted_alpha" not in out.columns:
            out["planted_alpha"] = 0.0
        if "random_noise" not in out.columns:
            out["random_noise"] = 0.0
        out["leaky_future"] = out["close"].shift(-1) - out["close"]
        return out

    work["leaky_future"] = _builder(work)["leaky_future"]
    ret_df = compute_forward_net_returns(work, horizon_bars=6, cost_bps=11.55)
    report_p = tmp_path / "phase3_gate.json"

    rep = evaluate_phase3_feature_gate(
        work[["timestamp", "symbol", "open", "high", "low", "close", "volume", "planted_alpha", "random_noise"]],
        feature_builder=_builder,
        candidate_features=("planted_alpha", "random_noise", "leaky_future", "kyle_lambda", "roll_spread"),
        config=FeatureGateConfig(
            horizon_bars=6,
            n_permutations=200,
            alpha=0.05,
            min_abs_ic=0.02,
            min_valid_samples=100,
            prefix_check_cuts=10,
            seed=42,
        ),
        report_path=report_p,
        precomputed_features_df=ret_df,
    )
    assert report_p.is_file()
    by_name = {r.feature: r for r in rep.results}
    assert by_name["planted_alpha"].status == "SURVIVED"
    assert by_name["planted_alpha"].mean_daily_ic > 0.10
    assert by_name["planted_alpha"].p_value < 0.05

    assert by_name["random_noise"].status == "DROPPED"
    assert by_name["leaky_future"].status == "DROPPED"
    assert by_name["leaky_future"].reason == "LEAKAGE_FAIL"
    assert by_name["kyle_lambda"].status == "DROPPED"
    assert by_name["kyle_lambda"].reason == "EXCLUDED_5M_RULE"
    assert by_name["roll_spread"].status == "DROPPED"
    assert by_name["roll_spread"].reason == "EXCLUDED_5M_RULE"

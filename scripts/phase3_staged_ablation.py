"""Phase 3 Staged Development-Only Ablation (First 80% / 391 Days ONLY).

Strictly reads experiments/holdout_split.json and enforces timestamp <= dev_end.
Never reads, fits, or evaluates on the sequestered Holdout slice.
Logs all tiers (including losers and placebo) to experiments/trial_ledger.jsonl.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path

import numpy as np
import pandas as pd

from alpha.regime import ClockWindow, compute_causal_regime_features, generate_structural_m1_sleeves
from alpha.screener import ScreenerConfig, StocksInPlayScreener
from core.costs import BrokerPreset, CostModel2026, LiquidityTier, break_even_win_rate
from core.data_pipeline import ParquetDataPipeline
from ml.labeling import TripleBarrierConfig, build_triple_barrier_events
from ml.meta_model import MetaModelConfig, build_meta_features, run_purged_oof_meta_model, select_min_frac_diff_d
from ml.sizing import (
    PurgedProbabilityCalibrator,
    brier_score,
    chapter10_bet_size,
    expected_calibration_error,
)


SPLIT_PATH = Path("experiments/holdout_split.json")
OHLCV_PATH = Path("data/paper/ohlcv_5m_20220101_20261208.parquet")
STRAT_PATH = Path("data/paper/strategy_ready_5m_20220101_20261208.parquet")
LEDGER_PATH = Path("experiments/trial_ledger.jsonl")


def _summarize_events(
    tier_name: str,
    events_z: pd.DataFrame,
    events_n: pd.DataFrame,
    all_dev_dates: list[str],
    *,
    weights: np.ndarray | None = None,
    extra: dict[str, object] | None = None,
) -> dict[str, object]:
    n_trades = len(events_z)
    if n_trades == 0:
        row = {
            "trial_id": f"phase3_{tier_name}",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "phase": "Phase3_Dev",
            "trades": 0,
            "gross_exp_bps": 0.0,
            "net_exp_zerodha_bps": 0.0,
            "net_exp_navia_bps": 0.0,
            "win_rate_zerodha": 0.0,
            "win_rate_navia": 0.0,
            "p_be_zerodha": 0.498,
            "p_be_navia": 0.460,
            "pf_zerodha": 0.0,
            "pf_navia": 0.0,
            "comp_ret_zerodha_pct": 0.0,
            "max_dd_zerodha_pct": 0.0,
            "sharpe_zerodha": 0.0,
            "comp_ret_navia_pct": 0.0,
            "max_dd_navia_pct": 0.0,
            "sharpe_navia": 0.0,
        }
        if extra:
            row.update(extra)
        return row

    w = weights if weights is not None else np.ones(n_trades, dtype=np.float64)
    gross = events_z["gross_bps"].to_numpy(dtype=np.float64)
    net_z = events_z["net_bps"].to_numpy(dtype=np.float64) * w
    net_n = events_n["net_bps"].to_numpy(dtype=np.float64) * w
    dates = events_z["date"].to_numpy()

    def _stats(net_arr: np.ndarray) -> tuple[float, float, float, float]:
        daily = {d: 0.0 for d in all_dev_dates}
        for d, r in zip(dates, net_arr):
            if d in daily:
                daily[d] += float(r) / 10_000.0
        dr = np.array([daily[d] for d in all_dev_dates], dtype=np.float64)
        std = float(np.std(dr, ddof=1)) if len(dr) > 1 else 0.0
        sharpe = (float(np.mean(dr)) / std * np.sqrt(252.0)) if std > 0 else 0.0
        eq = [1.0]
        for r in dr:
            eq.append(max(0.0, eq[-1] * (1.0 + float(r))))
        eq_arr = np.array(eq[1:], dtype=np.float64)
        comp_ret = (eq_arr[-1] - 1.0) * 100.0
        pk = np.maximum.accumulate(np.insert(eq_arr, 0, 1.0))[1:]
        max_dd = float(np.max((pk - eq_arr) / np.where(pk > 0, pk, 1.0)) * 100.0)
        pos = float(np.sum(net_arr[net_arr > 0]))
        neg = float(-np.sum(net_arr[net_arr < 0]))
        pf = (pos / neg) if neg > 0 else 0.0
        return pf, comp_ret, max_dd, sharpe

    pf_z, ret_z, dd_z, sh_z = _stats(net_z)
    pf_n, ret_n, dd_n, sh_n = _stats(net_n)
    avg_sl = float(np.mean(events_z["sl_bps"]))

    cz = CostModel2026(BrokerPreset.ZERODHA_DISCOUNT, LiquidityTier.NIFTY50).explicit_round_trip_bps() + 4.0
    cn = CostModel2026(BrokerPreset.NAVIA_ZERO, LiquidityTier.NIFTY50).explicit_round_trip_bps() + 4.0

    row = {
        "trial_id": f"phase3_{tier_name}",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "phase": "Phase3_Dev",
        "trades": n_trades,
        "gross_exp_bps": round(float(np.mean(gross)), 2),
        "net_exp_zerodha_bps": round(float(np.mean(net_z)), 2),
        "net_exp_navia_bps": round(float(np.mean(net_n)), 2),
        "win_rate_zerodha": round(float(np.mean(net_z > 0)), 4),
        "win_rate_navia": round(float(np.mean(net_n > 0)), 4),
        "p_be_zerodha": round(break_even_win_rate(stop_bps=avg_sl, reward_risk_ratio=1.5, friction_bps=cz), 4),
        "p_be_navia": round(break_even_win_rate(stop_bps=avg_sl, reward_risk_ratio=1.5, friction_bps=cn), 4),
        "pf_zerodha": round(pf_z, 3),
        "pf_navia": round(pf_n, 3),
        "comp_ret_zerodha_pct": round(ret_z, 2),
        "max_dd_zerodha_pct": round(dd_z, 2),
        "sharpe_zerodha": round(sh_z, 3),
        "comp_ret_navia_pct": round(ret_n, 2),
        "max_dd_navia_pct": round(dd_n, 2),
        "sharpe_navia": round(sh_n, 3),
        "sr_daily_unannualized": round(sh_z / np.sqrt(252.0), 6),
        "trial_category": (
            "diagnostic_baseline"
            if ("tier0_raw_m1" in tier_name or "placebo" in tier_name)
            else "strategy_search"
        ),
    }
    if extra:
        row.update(extra)
    return row


def run_ablation() -> list[dict[str, object]]:
    split = json.loads(SPLIT_PATH.read_text(encoding="utf-8"))
    dev_start = split["dev_start"]
    dev_end = split["dev_end"]  # Strictly Development 80% ONLY; Holdout never touched!

    pipe = ParquetDataPipeline()
    ohlcv_pl = pipe.load_polars(
        str(OHLCV_PATH),
        start_ts=dev_start,
        end_ts=f"{dev_end} 23:59:59",
        columns=["timestamp", "symbol", "open", "high", "low", "close", "volume"],
    )
    strat_pl = pipe.load_polars(
        str(STRAT_PATH),
        start_ts=dev_start,
        end_ts=f"{dev_end} 23:59:59",
        columns=[
            "timestamp", "symbol", "vwap_distance_pct", "rvol_20",
            "higher_high", "higher_low", "lower_low", "lower_high",
        ],
    )
    df = pipe.to_pandas_zero_copy(ohlcv_pl.join(strat_pl, on=["symbol", "timestamp"], how="inner"))
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)
    all_dev_dates = sorted(df["timestamp"].dt.tz_convert("Asia/Kolkata").dt.strftime("%Y-%m-%d").unique())

    # Screener + Causal Regime + Structural M1 Sleeves
    sc_df = StocksInPlayScreener(ScreenerConfig(min_rvol=1.5, min_atr_14d_bps=100.0, top_k=10)).score_bars(df)
    reg_df = compute_causal_regime_features(sc_df)
    slv_df = generate_structural_m1_sleeves(reg_df)

    # Legacy M1 signal
    m1_raw = np.where(
        (slv_df["vwap_distance_pct"] > 0.0) & (slv_df["rvol_20"] >= 1.0) & (slv_df["higher_high"] == True) & (slv_df["higher_low"] == True),
        1,
        np.where(
            (slv_df["vwap_distance_pct"] < 0.0) & (slv_df["rvol_20"] >= 1.0) & (slv_df["lower_low"] == True) & (slv_df["lower_high"] == True),
            -1,
            0,
        ),
    )
    slv_df["tier0_sig"] = m1_raw
    slv_df["tier1_sig"] = np.where(slv_df["is_stock_in_play"].fillna(False), m1_raw, 0)
    trend_ok = (slv_df["clock_window"] == ClockWindow.TREND_SESSION.value) & (slv_df["chop_14"].fillna(50.0) <= 61.8) & (~slv_df["vix_crisis_block"].fillna(False))
    slv_df["tier2_sig"] = np.where(trend_ok, slv_df["tier1_sig"], 0)
    slv_df["tier3_sig"] = slv_df["m1_sleeve_dir"]

    tb_cfg_z = TripleBarrierConfig(preset=BrokerPreset.ZERODHA_DISCOUNT, liquidity_tier=LiquidityTier.NIFTY50)
    tb_cfg_n = TripleBarrierConfig(preset=BrokerPreset.NAVIA_ZERO, liquidity_tier=LiquidityTier.NIFTY50)
    tb_htc_z = TripleBarrierConfig(preset=BrokerPreset.ZERODHA_DISCOUNT, liquidity_tier=LiquidityTier.NIFTY50, horizon_bars=80, reward_risk_ratio=10.0)
    tb_htc_n = TripleBarrierConfig(preset=BrokerPreset.NAVIA_ZERO, liquidity_tier=LiquidityTier.NIFTY50, horizon_bars=80, reward_risk_ratio=10.0)

    slv_df["tier3b_bo_sig"] = np.where(slv_df["m1_sleeve_name"] == "M1_BREAKOUT", slv_df["m1_sleeve_dir"], 0)

    report_rows: list[dict[str, object]] = []
    tier_events: dict[str, tuple[pd.DataFrame, pd.DataFrame]] = {}

    for t_name, col, cz_cfg, cn_cfg in (
        ("tier0_raw_m1", "tier0_sig", tb_cfg_z, tb_cfg_n),
        ("tier1_m1_rvol_screener", "tier1_sig", tb_cfg_z, tb_cfg_n),
        ("tier2_m1_screener_regime", "tier2_sig", tb_cfg_z, tb_cfg_n),
        ("tier3_structural_sleeves", "tier3_sig", tb_cfg_z, tb_cfg_n),
        ("tier3b_bo_hold_to_close", "tier3b_bo_sig", tb_htc_z, tb_htc_n),
    ):
        ez = build_triple_barrier_events(slv_df, signal_col=col, config=cz_cfg)
        en = build_triple_barrier_events(slv_df, signal_col=col, config=cn_cfg)
        tier_events[t_name] = (ez, en)
        report_rows.append(_summarize_events(t_name, ez, en, all_dev_dates))

    # Select best M1 tier (by net_exp_navia_bps with >= 200 trades)
    best_t_name = max(
        ("tier1_m1_rvol_screener", "tier2_m1_screener_regime", "tier3_structural_sleeves", "tier3b_bo_hold_to_close"),
        key=lambda k: (len(tier_events[k][1]) >= 200, float(tier_events[k][1]["net_bps"].mean()) if len(tier_events[k][1]) else -999.0),
    )
    best_ez, best_en = tier_events[best_t_name]

    # Sample-matched placebo: preserve exact eligibility mask, clock, & trade count; permute only direction
    rng_pl = np.random.default_rng(42)
    best_col = {
        "tier1_m1_rvol_screener": "tier1_sig",
        "tier2_m1_screener_regime": "tier2_sig",
        "tier3_structural_sleeves": "tier3_sig",
        "tier3b_bo_hold_to_close": "tier3b_bo_sig",
    }[best_t_name]
    pl_sig = slv_df[best_col].to_numpy(dtype=np.int32).copy()
    nz_idx = np.where(pl_sig != 0)[0]
    pl_sig[nz_idx] = rng_pl.permutation(pl_sig[nz_idx])
    slv_df["placebo_matched_sig"] = pl_sig
    pl_cfg_z = tb_htc_z if best_t_name == "tier3b_bo_hold_to_close" else tb_cfg_z
    pl_cfg_n = tb_htc_n if best_t_name == "tier3b_bo_hold_to_close" else tb_cfg_n
    pl_ez = build_triple_barrier_events(slv_df, signal_col="placebo_matched_sig", config=pl_cfg_z)
    pl_en = build_triple_barrier_events(slv_df, signal_col="placebo_matched_sig", config=pl_cfg_n)
    report_rows.append(
        _summarize_events(
            "placebo_sample_matched",
            pl_ez,
            pl_en,
            all_dev_dates,
            extra={"matched_to": best_t_name},
        )
    )

    # Select FracDiff d strictly on first 50% of dev slice
    first_sym = slv_df["symbol"].iloc[0]
    sym_log_c = np.log(np.maximum(slv_df[slv_df["symbol"] == first_sym]["close"].to_numpy(dtype=np.float64), 1e-6))
    d_opt = select_min_frac_diff_d(sym_log_c[: len(sym_log_c) // 2])
    feat_df, feat_cols = build_meta_features(slv_df, frac_diff_d=d_opt)

    if len(best_ez) >= 60:
        X_ev = feat_df.iloc[best_ez["row_idx"].to_numpy()][list(feat_cols)].to_numpy(dtype=np.float64)
        oof_res = run_purged_oof_meta_model(best_ez, X_ev, config=MetaModelConfig(model_type="lgbm", n_oof_folds=4))
        valid = oof_res.oof_valid_mask
        y_val = best_ez["y_meta"].to_numpy(dtype=np.int32)[valid]
        p_raw = oof_res.oof_probs[valid]

        # Purged chronological calibration (fit on first half of OOF, eval on all OOF or expanding)
        half = max(20, len(p_raw) // 2)
        cal = PurgedProbabilityCalibrator("sigmoid").fit(p_raw[:half], y_val[:half])
        p_cal = cal.transform(p_raw)
        brier_before = brier_score(y_val, p_raw)
        brier_after = brier_score(y_val, p_cal)
        ece_before = expected_calibration_error(y_val, p_raw)
        ece_after = expected_calibration_error(y_val, p_cal)

        # Tier 4: M2 Meta-Labeler (p_cal >= 0.50)
        sel_t4 = np.zeros(len(best_ez), dtype=bool)
        sel_t4[valid] = p_cal >= 0.50
        report_rows.append(
            _summarize_events(
                "tier4_meta_model_m2",
                best_ez[sel_t4].reset_index(drop=True),
                best_en[sel_t4].reset_index(drop=True),
                all_dev_dates,
                extra={
                    "base_tier": best_t_name,
                    "oof_auc": round(oof_res.oof_auc, 4),
                    "leakage_suspected": oof_res.leakage_suspected,
                    "brier_before": round(brier_before, 4),
                    "brier_after": round(brier_after, 4),
                    "ece_before": round(ece_before, 4),
                    "ece_after": round(ece_after, 4),
                },
            )
        )

        # Tier 5: M3 Chapter 10 Half-Kelly Bet Sizing
        m_weights = np.array([chapter10_bet_size(float(p)) for p in p_cal[p_cal >= 0.50]], dtype=np.float64)
        report_rows.append(
            _summarize_events(
                "tier5_ch10_sizing_m3",
                best_ez[sel_t4].reset_index(drop=True),
                best_en[sel_t4].reset_index(drop=True),
                all_dev_dates,
                weights=m_weights if len(m_weights) == int(np.sum(sel_t4)) else None,
                extra={"base_tier": best_t_name, "oof_auc": round(oof_res.oof_auc, 4)},
            )
        )

        # (Sample-matched directional placebo already logged above)

    with LEDGER_PATH.open("a", encoding="utf-8") as f:
        for r in report_rows:
            f.write(json.dumps(r) + "\n")

    return report_rows


if __name__ == "__main__":
    rows = run_ablation()
    print(json.dumps(rows, indent=2))

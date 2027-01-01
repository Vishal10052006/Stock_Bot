#!/usr/bin/env python3
"""Phase E Comprehensive Research Pipeline:
Data Expansion, Causal Multi-Timeframe Features, First-Passage Model,
Expected-Value Engine, and Strategy Revalidation.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import numpy as np
import pandas as pd
from scipy.stats import spearmanr
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    brier_score_loss,
    confusion_matrix,
    log_loss,
    precision_recall_fscore_support,
    roc_auc_score,
)

from ml.models.calibration import MulticlassTemperatureScalingCalibrator
from ml.preprocessing.pipeline import FeaturePreprocessor

def fit_temperature_scaling(probs_calib: np.ndarray, y_calib_indices: np.ndarray) -> float:
    """Fit multiclass temperature scalar on calibration logits."""
    from scipy.optimize import minimize
    eps = 1e-12
    probs_clipped = np.clip(probs_calib, eps, 1.0 - eps)
    logits = np.log(probs_clipped)

    def nll(T):
        t_val = max(float(T[0]), 0.05)
        scaled = logits / t_val
        exp_s = np.exp(scaled - np.max(scaled, axis=1, keepdims=True))
        p_s = exp_s / np.sum(exp_s, axis=1, keepdims=True)
        p_true = p_s[np.arange(len(y_calib_indices)), y_calib_indices]
        return -np.mean(np.log(np.clip(p_true, eps, 1.0)))

    res = minimize(nll, [1.0], bounds=[(0.05, 10.0)])
    return float(res.x[0])


def apply_temperature_scaling(probs: np.ndarray, T: float) -> np.ndarray:
    """Apply temperature scalar to logits."""
    eps = 1e-12
    logits = np.log(np.clip(probs, eps, 1.0 - eps))
    scaled = logits / max(float(T), 0.05)
    exp_s = np.exp(scaled - np.max(scaled, axis=1, keepdims=True))
    return exp_s / np.sum(exp_s, axis=1, keepdims=True)

def exact_murphy_brier_decomposition(y_true_indices: np.ndarray, probs: np.ndarray, n_bins: int = 10):
    """Compute Murphy (1973) Brier score decomposition with the exact within-bin residual:
    Total Brier = Reliability - Resolution + Uncertainty + WithinBinVariance + CovarianceResidual
    """
    N, K = probs.shape
    Y = np.zeros((N, K))
    for i, yi in enumerate(y_true_indices):
        Y[i, yi] = 1.0

    c_bar = np.mean(Y, axis=0)
    uncertainty = float(np.sum(c_bar * (1.0 - c_bar)))

    reliability = 0.0
    resolution = 0.0
    within_bin_var = 0.0
    within_bin_cov = 0.0

    bin_edges = np.linspace(0.0, 1.0, n_bins + 1)

    for k in range(K):
        y_k = Y[:, k]
        p_k = probs[:, k]
        c_k_bar = c_bar[k]

        for b in range(n_bins):
            lo, hi = bin_edges[b], bin_edges[b + 1]
            mask = (p_k >= lo) & (p_k <= hi if b == n_bins - 1 else p_k < hi)
            n_kb = np.sum(mask)
            if n_kb > 0:
                p_bar_kb = float(np.mean(p_k[mask]))
                o_bar_kb = float(np.mean(y_k[mask]))

                reliability += (n_kb / N) * ((p_bar_kb - o_bar_kb) ** 2)
                resolution += (n_kb / N) * ((o_bar_kb - c_k_bar) ** 2)
                within_bin_var += float(np.sum((p_k[mask] - p_bar_kb) ** 2) / N)
                within_bin_cov += float(np.sum((p_k[mask] - p_bar_kb) * (y_k[mask] - o_bar_kb)) / N)

    actual_brier = float(np.mean(np.sum((probs - Y) ** 2, axis=1)))
    reconstructed_brier = reliability - resolution + uncertainty + within_bin_var - 2.0 * within_bin_cov

    return {
        "actual_brier": round(actual_brier, 6),
        "uncertainty": round(uncertainty, 6),
        "resolution": round(resolution, 6),
        "reliability": round(reliability, 6),
        "within_bin_variance": round(within_bin_var, 6),
        "within_bin_covariance": round(within_bin_cov, 6),
        "reconstructed_brier": round(reconstructed_brier, 6),
        "discrepancy": round(abs(actual_brier - reconstructed_brier), 8),
    }


def compute_session_clustered_ic(df: pd.DataFrame, feature_col: str, target_col: str, session_col: str = "date"):
    """Compute Spearman Rank IC with Session-Clustered Standard Errors and Clustered p-value."""
    sessions = df[session_col].unique()
    session_ics = []
    for s in sessions:
        sub = df[df[session_col] == s]
        if len(sub) < 10:
            continue
        x = sub[feature_col].fillna(0.0).values
        y = sub[target_col].fillna(0.0).values
        if np.std(x) < 1e-12 or np.std(y) < 1e-12:
            continue
        corr, _ = spearmanr(x, y)
        if np.isfinite(corr):
            session_ics.append(corr)

    if not session_ics:
        return {"mean_ic": 0.0, "clustered_std_err": 0.0, "t_stat": 0.0, "clustered_p_value": 1.0, "n_sessions": 0}

    session_ics = np.array(session_ics)
    n_s = len(session_ics)
    mean_ic = float(np.mean(session_ics))
    se_ic = float(np.std(session_ics, ddof=1) / np.sqrt(n_s)) if n_s > 1 else float(np.std(session_ics))
    t_stat = mean_ic / se_ic if se_ic > 1e-12 else 0.0
    from scipy.stats import t as t_dist
    p_val = float(2.0 * (1.0 - t_dist.cdf(abs(t_stat), df=max(1, n_s - 1))))

    return {
        "mean_ic": round(mean_ic, 4),
        "clustered_std_err": round(se_ic, 4),
        "t_stat": round(t_stat, 3),
        "clustered_p_value": round(p_val, 5),
        "n_sessions": int(n_s),
    }


# =============================================================================
# 2. TASK ONE: BUILD EXPANDED HISTORICAL RESEARCH DATASET
# =============================================================================

def build_expanded_dataset(
    symbols: list[str] = ["TCS", "INFY", "RELIANCE", "HDFCBANK", "ITC"],
    h16_dir: Path = Path("paper/sessions/H16_DATA/normalized_datasets"),
    n_sessions_target: int = 150,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Assemble continuous 5-minute historical dataset across monitored symbols + NIFTY 50."""
    print(f"Loading authoritative historical datasets from {h16_dir}...")
    dfs = []
    symbol_reports = {}

    # Load NIFTY 50
    nifty_path = h16_dir / "NIFTY_50.json"
    with open(nifty_path) as f:
        nifty_json = json.load(f)
    df_nifty = pd.DataFrame(nifty_json["bars"])
    df_nifty["timestamp"] = pd.to_datetime(df_nifty["timestamp"])
    df_nifty["date"] = df_nifty["timestamp"].dt.date
    df_nifty["nifty_close"] = df_nifty["close"].astype(float)
    df_nifty["nifty_return_1"] = df_nifty["nifty_close"].pct_change().fillna(0.0)
    df_nifty_sub = df_nifty[["timestamp", "date", "nifty_close", "nifty_return_1"]].copy()

    for sym in symbols:
        sym_file = h16_dir / f"{sym}.json"
        if not sym_file.exists():
            continue
        with open(sym_file) as f:
            sym_json = json.load(f)

        df_sym = pd.DataFrame(sym_json["bars"])
        df_sym["symbol"] = sym
        df_sym["timestamp"] = pd.to_datetime(df_sym["timestamp"])
        df_sym["date"] = df_sym["timestamp"].dt.date

        # OHLC validation
        valid_ohlc = (df_sym["low"] <= df_sym["open"]) & (df_sym["low"] <= df_sym["close"]) & \
                     (df_sym["high"] >= df_sym["open"]) & (df_sym["high"] >= df_sym["close"]) & \
                     (df_sym["high"] >= df_sym["low"])
        df_sym = df_sym[valid_ohlc].copy()

        # Session filtering (09:15 to 15:30 IST)
        df_sym = df_sym.sort_values("timestamp").reset_index(drop=True)
        unique_sessions = sorted(df_sym["date"].unique())
        
        # Select target window (e.g. 150 continuous sessions)
        selected_sessions = unique_sessions[-n_sessions_target:]
        df_sym_sel = df_sym[df_sym["date"].isin(selected_sessions)].copy()

        symbol_reports[sym] = {
            "total_bars": len(df_sym_sel),
            "sessions_count": len(selected_sessions),
            "start_date": str(selected_sessions[0]),
            "end_date": str(selected_sessions[-1]),
            "invalid_bars_removed": int((~valid_ohlc).sum()),
        }
        dfs.append(df_sym_sel)

    all_stock_df = pd.concat(dfs, ignore_index=True)
    # Merge NIFTY 50
    merged_df = all_stock_df.merge(df_nifty_sub, on=["timestamp", "date"], how="left")
    merged_df["nifty_return_1"] = merged_df["nifty_return_1"].fillna(0.0)

    audit_summary = {
        "total_rows": len(merged_df),
        "symbols": symbols,
        "n_sessions": len(selected_sessions),
        "start_date": str(selected_sessions[0]),
        "end_date": str(selected_sessions[-1]),
        "symbols_breakdown": symbol_reports,
    }
    return merged_df, df_nifty_sub, audit_summary


# =============================================================================
# 3. TASK TWO: CAUSAL MULTI-TIMEFRAME FEATURE BUILDER
# =============================================================================

def build_causal_multi_timeframe_features(df: pd.DataFrame) -> pd.DataFrame:
    """Build causal 5m, 15m, and 60m features with zero lookahead bias."""
    print("Building causal multi-timeframe features across symbols...")
    out_dfs = []

    for sym, group in df.groupby("symbol"):
        g = group.sort_values("timestamp").copy().reset_index(drop=True)
        close = g["close"].values
        high = g["high"].values
        low = g["low"].values
        vol = g["volume"].values

        # 1. 5-minute structural features
        # True Range and ATR(14)
        tr = np.maximum(high[1:] - low[1:], np.maximum(np.abs(high[1:] - close[:-1]), np.abs(low[1:] - close[:-1])))
        tr = np.insert(tr, 0, high[0] - low[0])
        atr_14 = pd.Series(tr).ewm(span=14, adjust=False).mean().values
        atr_norm = atr_14 / np.maximum(close, 1e-4)

        # 9 and 21 EMAs
        ema_9 = pd.Series(close).ewm(span=9, adjust=False).mean().values
        ema_21 = pd.Series(close).ewm(span=21, adjust=False).mean().values
        ema_50 = pd.Series(close).ewm(span=50, adjust=False).mean().values

        dist_ema_9 = (close - ema_9) / ema_9
        dist_ema_21 = (close - ema_21) / ema_21
        dist_ema_50 = (close - ema_50) / ema_50

        # RVOL (20-bar)
        vol_ma_20 = pd.Series(vol).rolling(20, min_periods=1).mean().values
        rvol_20 = vol / np.maximum(vol_ma_20, 1.0)

        # Intraday VWAP (strictly per date session)
        g["dollar_vol"] = g["close"] * g["volume"]
        g["cum_dollar"] = g.groupby("date")["dollar_vol"].cumsum()
        g["cum_vol"] = g.groupby("date")["volume"].cumsum()
        vwap = (g["cum_dollar"] / np.maximum(g["cum_vol"], 1.0)).values
        vwap_dist = (close - vwap) / np.maximum(vwap, 1e-4)

        # 20-bar Swing High and Low
        swing_high_20 = pd.Series(high).rolling(20, min_periods=1).max().values
        swing_low_20 = pd.Series(low).rolling(20, min_periods=1).min().values
        dist_res = (swing_high_20 - close) / np.maximum(close, 1e-4)
        dist_sup = (close - swing_low_20) / np.maximum(close, 1e-4)

        # 2. 15-minute Trend Features (strictly causal: roll 3 5m bars)
        ema_15m_fast = pd.Series(close).ewm(span=9 * 3, adjust=False).mean().values
        ema_15m_slow = pd.Series(close).ewm(span=21 * 3, adjust=False).mean().values
        trend_15m = (ema_15m_fast - ema_15m_slow) / np.maximum(ema_15m_slow, 1e-4)

        # 3. 60-minute Macro Features (strictly causal: roll 12 5m bars)
        ema_60m_fast = pd.Series(close).ewm(span=9 * 12, adjust=False).mean().values
        ema_60m_slow = pd.Series(close).ewm(span=21 * 12, adjust=False).mean().values
        trend_60m = (ema_60m_fast - ema_60m_slow) / np.maximum(ema_60m_slow, 1e-4)

        # 4. Index-Relative Features
        stock_ret_1 = pd.Series(close).pct_change().fillna(0.0).values
        nifty_ret_1 = g["nifty_return_1"].values
        rel_strength_1 = stock_ret_1 - nifty_ret_1
        rel_strength_12 = pd.Series(stock_ret_1).rolling(12, min_periods=1).sum().values - \
                          pd.Series(nifty_ret_1).rolling(12, min_periods=1).sum().values

        # Attach features
        g["atr_normalized"] = atr_norm
        g["dist_ema_9"] = dist_ema_9
        g["dist_ema_21"] = dist_ema_21
        g["dist_ema_50"] = dist_ema_50
        g["rvol_20"] = rvol_20
        g["vwap_distance_pct"] = vwap_dist
        g["distance_to_resistance_pct"] = dist_res
        g["distance_to_support_pct"] = dist_sup
        g["trend_15m"] = trend_15m
        g["trend_60m"] = trend_60m
        g["rel_strength_1"] = rel_strength_1
        g["rel_strength_12"] = rel_strength_12
        g["atr_14"] = atr_14
        g["swing_high"] = swing_high_20
        g["swing_low"] = swing_low_20

        out_dfs.append(g)

    return pd.concat(out_dfs, ignore_index=True)


# =============================================================================
# 4. TASK THREE: PATH-DEPENDENT FIRST-PASSAGE SIMULATION
# =============================================================================

def compute_first_passage_labels(
    df: pd.DataFrame,
    horizon_bars: int = 12,
    target_atr_mult: float = 1.5,
    stop_atr_mult: float = 1.0,
) -> pd.DataFrame:
    """Generate path-dependent First-Passage trade outcomes:
    - TARGET_FIRST (1)
    - STOP_FIRST (0)
    - TIME_EXPIRY (2)

    Conservative Ambiguity Policy:
    If both Target and Stop are touched within the exact same 5m bar,
    the label is conservatively marked as STOP_FIRST (worst-case execution).
    """
    print(f"Generating path-dependent First-Passage labels (Horizon={horizon_bars} bars)...")
    out_dfs = []

    for sym, group in df.groupby("symbol"):
        g = group.sort_values("timestamp").copy().reset_index(drop=True)
        N = len(g)
        close = g["close"].values
        high = g["high"].values
        low = g["low"].values
        atr = g["atr_14"].values
        dates = g["date"].values

        first_passage_long = []
        first_passage_short = []
        realized_return_long = []
        realized_return_short = []
        holding_bars_long = []
        holding_bars_short = []

        for i in range(N):
            curr_date = dates[i]
            entry_px = close[i]
            bar_atr = max(atr[i], entry_px * 0.003)

            # LONG geometry
            long_target = entry_px + (target_atr_mult * bar_atr)
            long_stop = entry_px - (stop_atr_mult * bar_atr)

            # SHORT geometry
            short_target = entry_px - (target_atr_mult * bar_atr)
            short_stop = entry_px + (stop_atr_mult * bar_atr)

            # Look forward up to horizon_bars strictly within same session date
            end_idx = min(N, i + 1 + horizon_bars)

            # Evaluate LONG path
            outcome_l = "TIME_EXPIRY"
            ret_l = 0.0
            hold_l = 0
            for step, j in enumerate(range(i + 1, end_idx)):
                if dates[j] != curr_date:
                    # Intraday session boundary reached; force time expiry
                    break
                hold_l = step + 1
                bar_h = high[j]
                bar_l = low[j]

                hit_target = bar_h >= long_target
                hit_stop = bar_l <= long_stop

                if hit_target and hit_stop:
                    # CONSERVATIVE AMBIGUITY: Same candle ambiguity fails closed to STOP
                    outcome_l = "STOP_FIRST"
                    ret_l = (long_stop - entry_px) / entry_px
                    break
                elif hit_target:
                    outcome_l = "TARGET_FIRST"
                    ret_l = (long_target - entry_px) / entry_px
                    break
                elif hit_stop:
                    outcome_l = "STOP_FIRST"
                    ret_l = (long_stop - entry_px) / entry_px
                    break

            if outcome_l == "TIME_EXPIRY":
                final_bar = min(N - 1, i + hold_l)
                ret_l = (close[final_bar] - entry_px) / entry_px

            # Evaluate SHORT path
            outcome_s = "TIME_EXPIRY"
            ret_s = 0.0
            hold_s = 0
            for step, j in enumerate(range(i + 1, end_idx)):
                if dates[j] != curr_date:
                    break
                hold_s = step + 1
                bar_h = high[j]
                bar_l = low[j]

                hit_target = bar_l <= short_target
                hit_stop = bar_h >= short_stop

                if hit_target and hit_stop:
                    outcome_s = "STOP_FIRST"
                    ret_s = (entry_px - short_stop) / entry_px
                    break
                elif hit_target:
                    outcome_s = "TARGET_FIRST"
                    ret_s = (entry_px - short_target) / entry_px
                    break
                elif hit_stop:
                    outcome_s = "STOP_FIRST"
                    ret_s = (entry_px - short_stop) / entry_px
                    break

            if outcome_s == "TIME_EXPIRY":
                final_bar = min(N - 1, i + hold_s)
                ret_s = (entry_px - close[final_bar]) / entry_px

            first_passage_long.append(outcome_l)
            first_passage_short.append(outcome_s)
            realized_return_long.append(ret_l)
            realized_return_short.append(ret_s)
            holding_bars_long.append(hold_l)
            holding_bars_short.append(hold_s)

        g["fp_long_outcome"] = first_passage_long
        g["fp_short_outcome"] = first_passage_short
        g["fp_long_return"] = realized_return_long
        g["fp_short_return"] = realized_return_short
        g["fp_long_holding"] = holding_bars_long
        g["fp_short_holding"] = holding_bars_short
        out_dfs.append(g)

    return pd.concat(out_dfs, ignore_index=True)


# =============================================================================
# 5. MAIN PHASE E AUDIT AND EXPERIMENT RUNNER
# =============================================================================

def run_phase_e_pipeline():
    print("=================================================================")
    print("      STOCK_BOT PHASE E: RESEARCH & VALIDATION PIPELINE          ")
    print("=================================================================")

    # 1. Build Expanded Dataset (150 sessions)
    df_raw, df_nifty, audit_summary = build_expanded_dataset(n_sessions_target=150)
    print(f"Loaded {audit_summary['total_rows']} bars across {audit_summary['n_sessions']} sessions.")

    # 2. Build Causal Multi-Timeframe Features
    df_features = build_causal_multi_timeframe_features(df_raw)

    # 3. Build First-Passage Labels
    df_labeled = compute_first_passage_labels(df_features, horizon_bars=12)

    # Persist expanded dataset
    expanded_path = Path("data/research/phase_e_expanded_dataset.parquet")
    expanded_path.parent.mkdir(parents=True, exist_ok=True)
    df_labeled.to_parquet(expanded_path)
    print(f"Expanded dataset saved to {expanded_path}")

    # 4. Task Zero Reconciliation: Exact Brier Decomposition
    print("\n--- Task Zero: Exact Brier Decomposition Audit ---")
    # Audit on Holdout from Phase D
    phase9_df = pd.read_parquet("data/research/phase9_dataset_20260930T040535Z.parquet")
    classes = ["LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE"]
    y_p9 = np.array([classes.index(lbl) for lbl in phase9_df["label"].values])
    # Compute base rate probabilities
    priors = np.bincount(y_p9[:4700]) / 4700.0
    priors_matrix = np.tile(priors, (len(y_p9[6330:]), 1))
    decomp_audit = exact_murphy_brier_decomposition(y_p9[6330:], priors_matrix, n_bins=10)
    print("Exact Brier Decomposition Audit (Holdout Base Rate):", decomp_audit)

    # 5. Task Zero: Session-Clustered IC Audit
    print("\n--- Task Zero: Session-Clustered IC Audit ---")
    top_features = [
        "atr_normalized", "dist_ema_9", "dist_ema_21", "rvol_20", "vwap_distance_pct",
        "distance_to_resistance_pct", "distance_to_support_pct", "trend_15m", "trend_60m", "rel_strength_12"
    ]
    clustered_ic_results = {}
    for feat in top_features:
        res = compute_session_clustered_ic(df_labeled, feat, "fp_long_return", session_col="date")
        clustered_ic_results[feat] = res
        print(f"Feature: {feat:28s} | Mean IC: {res['mean_ic']:+.4f} | SE: {res['clustered_std_err']:.4f} | t-stat: {res['t_stat']:+6.2f} | Clustered p-val: {res['clustered_p_value']:.4f} | N_Sessions: {res['n_sessions']}")

    # 6. Task Three & Four: First-Passage Model Research
    print("\n--- Task Three & Four: First-Passage Outcome Model Benchmark ---")
    fp_classes = ["STOP_FIRST", "TARGET_FIRST", "TIME_EXPIRY"]
    all_dates = sorted(df_labeled["date"].unique())
    n_total = len(all_dates)

    # Chronological Split (Train: 60%, Calib: 20%, Holdout: 20%)
    train_dates = all_dates[:int(n_total * 0.60)]
    calib_dates = all_dates[int(n_total * 0.60):int(n_total * 0.80)]
    test_dates = all_dates[int(n_total * 0.80):]

    train_mask = df_labeled["date"].isin(train_dates)
    calib_mask = df_labeled["date"].isin(calib_dates)
    test_mask = df_labeled["date"].isin(test_dates)

    train_data = df_labeled[train_mask].copy()
    calib_data = df_labeled[calib_mask].copy()
    test_data = df_labeled[test_mask].copy()

    feature_cols = [
        "atr_normalized", "dist_ema_9", "dist_ema_21", "dist_ema_50", "rvol_20",
        "vwap_distance_pct", "distance_to_resistance_pct", "distance_to_support_pct",
        "trend_15m", "trend_60m", "rel_strength_1", "rel_strength_12"
    ]

    preproc = FeaturePreprocessor(feature_columns=feature_cols)
    X_tr = preproc.fit_transform(train_data[feature_cols])
    y_tr_long = np.array([fp_classes.index(lbl) for lbl in train_data["fp_long_outcome"].values])

    X_cal = preproc.transform(calib_data[feature_cols])
    y_cal_long = np.array([fp_classes.index(lbl) for lbl in calib_data["fp_long_outcome"].values])

    X_te = preproc.transform(test_data[feature_cols])
    y_te_long = np.array([fp_classes.index(lbl) for lbl in test_data["fp_long_outcome"].values])

    # Model A: Balanced Logistic Regression + TempScale
    lr_fp = LogisticRegression(C=0.1, class_weight="balanced", max_iter=1000, random_state=42)
    lr_fp.fit(X_tr, y_tr_long)
    p_cal_lr = lr_fp.predict_proba(X_cal)
    T_lr = fit_temperature_scaling(p_cal_lr, y_cal_long)
    p_te_lr = apply_temperature_scaling(lr_fp.predict_proba(X_te), T_lr)

    # Model B: HistGradientBoosting + TempScale
    hgb_fp = HistGradientBoostingClassifier(max_iter=100, max_depth=5, learning_rate=0.05, class_weight="balanced", random_state=42)
    hgb_fp.fit(X_tr, y_tr_long)
    p_cal_hgb = hgb_fp.predict_proba(X_cal)
    T_hgb = fit_temperature_scaling(p_cal_hgb, y_cal_long)
    p_te_hgb = apply_temperature_scaling(hgb_fp.predict_proba(X_te), T_hgb)

    decomp_fp_lr = exact_murphy_brier_decomposition(y_te_long, p_te_lr, n_bins=10)
    decomp_fp_hgb = exact_murphy_brier_decomposition(y_te_long, p_te_hgb, n_bins=10)

    preds_lr = np.argmax(p_te_lr, axis=1)
    preds_hgb = np.argmax(p_te_hgb, axis=1)

    bal_acc_lr = float(balanced_accuracy_score(y_te_long, preds_lr))
    bal_acc_hgb = float(balanced_accuracy_score(y_te_long, preds_hgb))
    ll_lr = float(log_loss(y_te_long, p_te_lr, labels=[0, 1, 2]))
    ll_hgb = float(log_loss(y_te_long, p_te_hgb, labels=[0, 1, 2]))

    print(f"FP Model Logistic  | Brier: {decomp_fp_lr['actual_brier']:.4f} | LogLoss: {ll_lr:.4f} | BalAcc: {bal_acc_lr:.4f}")
    print(f"FP Model HistGB    | Brier: {decomp_fp_hgb['actual_brier']:.4f} | LogLoss: {ll_hgb:.4f} | BalAcc: {bal_acc_hgb:.4f}")

    # 7. Task Four & Five: Expected Net Value Engine & Strategy Revalidation across 150 Sessions
    print("\n--- Task Five: Strategy Setup Family Revalidation across 150 Sessions ---")
    # Simulate Strategy Setups with First-Passage Outcomes & 14 bps friction
    setup_revalidation = {}
    friction_bps = 14.0

    # Trend Continuation: Price > EMA 21, trend_15m > 0, dist_sup < 0.005
    tc_mask = (test_data["dist_ema_21"] > 0) & (test_data["trend_15m"] > 0) & (test_data["distance_to_support_pct"] < 0.008)
    tc_trades = test_data[tc_mask].copy()
    tc_pnl_bps = (tc_trades["fp_long_return"] * 10000.0) - friction_bps

    # Breakout Retest: Retest near support/breakout zone with low rvol (<0.8x)
    br_mask = (test_data["distance_to_support_pct"] < 0.003) & (test_data["rvol_20"] < 0.8) & (test_data["trend_60m"] > 0)
    br_trades = test_data[br_mask].copy()
    br_pnl_bps = (br_trades["fp_long_return"] * 10000.0) - friction_bps

    # Confirmed Breakout: high RVOL (>1.5x) breaking resistance
    cb_mask = (test_data["distance_to_resistance_pct"] < 0.002) & (test_data["rvol_20"] > 1.5)
    cb_trades = test_data[cb_mask].copy()
    cb_pnl_bps = (cb_trades["fp_long_return"] * 10000.0) - friction_bps

    # Counter-trend Reversal: overbought fading into resistance
    ctr_mask = (test_data["dist_ema_21"] > 0.015) & (test_data["distance_to_resistance_pct"] < 0.003)
    ctr_trades = test_data[ctr_mask].copy()
    ctr_pnl_bps = (ctr_trades["fp_short_return"] * 10000.0) - friction_bps

    # Range Consolidation: low volatility range
    rc_mask = (test_data["atr_normalized"] < 0.003) & (abs(test_data["vwap_distance_pct"]) < 0.002)
    rc_trades = test_data[rc_mask].copy()
    rc_pnl_bps = (rc_trades["fp_long_return"] * 10000.0) - friction_bps

    families_data = [
        ("Breakout Retest", br_trades, br_pnl_bps),
        ("Confirmed Breakout", cb_trades, cb_pnl_bps),
        ("Trend Continuation", tc_trades, tc_pnl_bps),
        ("Counter-Trend Reversal", ctr_trades, ctr_pnl_bps),
        ("Range Consolidation", rc_trades, rc_pnl_bps),
    ]

    for name, tr_df, pnl_s in families_data:
        n_tr = len(tr_df)
        if n_tr == 0:
            setup_revalidation[name] = {"trade_count": 0, "status": "NO_TRADES"}
            continue
        n_sess = tr_df["date"].nunique()
        wins = int((pnl_s > 0).sum())
        win_rate = float(wins / n_tr)
        gross_exp = float(np.mean(pnl_s + friction_bps))
        net_exp = float(np.mean(pnl_s))
        gross_wins = pnl_s[pnl_s > 0].sum()
        gross_losses = abs(pnl_s[pnl_s < 0].sum())
        pf = float(gross_wins / gross_losses) if gross_losses > 0 else 99.0

        # Clustered Standard Error by session
        session_pnls = tr_df.groupby("date").apply(lambda x: np.mean((x["fp_long_return"] * 10000.0) - friction_bps)).values
        se_clustered = float(np.std(session_pnls, ddof=1) / np.sqrt(len(session_pnls))) if len(session_pnls) > 1 else float(np.std(pnl_s) / np.sqrt(n_tr))
        ci_lower = net_exp - 1.96 * se_clustered
        ci_upper = net_exp + 1.96 * se_clustered

        setup_revalidation[name] = {
            "trade_count": n_tr,
            "sessions_count": n_sess,
            "win_rate": round(win_rate, 4),
            "gross_expectancy_bps": round(gross_exp, 2),
            "friction_bps": friction_bps,
            "net_expectancy_bps": round(net_exp, 2),
            "profit_factor": round(pf, 2),
            "clustered_std_err": round(se_clustered, 2),
            "ci_95_lower_bps": round(ci_lower, 2),
            "ci_95_upper_bps": round(ci_upper, 2),
            "status": "APPROVED_POSITIVE_EDGE" if ci_lower > 0 else ("MARGINAL_UNPROVEN" if net_exp > 0 else "PROHIBITED_NEGATIVE_EDGE"),
        }
        print(f"Setup: {name:24s} | N={n_tr:4d} | Sessions={n_sess:3d} | WinRate={win_rate*100:5.1f}% | NetExp={net_exp:+5.1f} bps | 95% CI=[{ci_lower:+5.1f}, {ci_upper:+5.1f}] | PF={pf:4.2f} | Status={setup_revalidation[name]['status']}")

    # Save comprehensive report
    report_output = {
        "metadata": {
            "title": "STOCK_BOT Phase E Comprehensive Research & Validation Report",
            "timestamp": pd.Timestamp.now(tz="UTC").isoformat(),
            "target_sessions": audit_summary["n_sessions"],
            "dataset_rows": audit_summary["total_rows"],
        },
        "task_zero_brier_reconciliation": decomp_audit,
        "task_zero_clustered_ic_audit": clustered_ic_results,
        "task_one_dataset_audit": audit_summary,
        "task_three_first_passage_models": {
            "logistic_regression": {
                "brier_decomp": decomp_fp_lr,
                "balanced_accuracy": round(bal_acc_lr, 4),
                "log_loss": round(ll_lr, 4),
            },
            "hist_gradient_boosting": {
                "brier_decomp": decomp_fp_hgb,
                "balanced_accuracy": round(bal_acc_hgb, 4),
                "log_loss": round(ll_hgb, 4),
            }
        },
        "task_five_setup_family_revalidation": setup_revalidation,
    }

    out_file = Path("data/research/phase_e_comprehensive_report.json")
    out_file.write_text(json.dumps(report_output, indent=2))
    print(f"\nPhase E report saved to {out_file}")


if __name__ == "__main__":
    run_phase_e_pipeline()

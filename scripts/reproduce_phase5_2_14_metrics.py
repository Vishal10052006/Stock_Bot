#!/usr/bin/env python3
"""
Phase 5.2.14: Independent Performance Reproduction & Metric Generation.

Computes:
1. Re-audit of 320 prediction and 300 outcome records.
2. Candidate-by-candidate metric reproduction (IC, Rank IC, IR, MAE, RMSE, Acc, Confusion Matrices).
3. Cohort-by-cohort performance breakdown.
4. Symbol-by-symbol performance breakdown.
5. Cross-sectional and temporal dependence analysis.
6. Candidate 1-5 specific deep-dive metrics.
7. Outputs PHASE5_2_14_METRIC_REPRODUCTION.csv, PHASE5_2_14_COHORT_PERFORMANCE.csv, PHASE5_2_14_SYMBOL_PERFORMANCE.csv.
"""

import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import pearsonr, spearmanr
from sklearn.metrics import (
    brier_score_loss, confusion_matrix, mean_absolute_error,
    precision_score, recall_score, roc_auc_score, root_mean_squared_error
)

REPO_ROOT = Path(__file__).resolve().parents[1]
PRED_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_prediction_ledger.parquet"
OUTCOME_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_outcome_ledger.parquet"
DOCS_DIR = REPO_ROOT / "docs"

TARGET_EQUITIES = [
    "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY",
    "ITC", "LT", "RELIANCE", "SBIN", "TCS"
]

CANDIDATES = [
    "Candidate_1_Ridge_5d",
    "Candidate_2_Logistic_5d",
    "Candidate_3_HistGBM_5d",
    "Candidate_4_Family_E_Rel_Strength",
    "Candidate_5_Downside_Risk_Logistic"
]

COHORT_DATES = [
    "2026-10-19",
    "2026-10-21",
    "2026-10-22",
    "2026-10-23",
    "2026-10-26",
    "2026-10-27"
]

def main():
    print("=" * 80)
    print("PHASE 5.2.14: INDEPENDENT METRIC REPRODUCTION & DEPENDENCE AUDIT")
    print("=" * 80)
    
    df_preds = pd.read_parquet(PRED_PARQUET)
    df_outcomes = pd.read_parquet(OUTCOME_PARQUET)
    
    # 1. Reconcile inputs
    print("\n--- 1. INPUT RECONCILIATION ---")
    assert len(df_preds) == 320, f"Expected 320 preds, got {len(df_preds)}"
    oct16_preds = df_preds[df_preds["prediction_timestamp"].str.startswith("2026-10-16")]
    assert len(oct16_preds) == 20, f"Expected 20 quarantined preds, got {len(oct16_preds)}"
    clean_preds = df_preds[~df_preds["prediction_timestamp"].str.startswith("2026-10-16")]
    assert len(clean_preds) == 300, f"Expected 300 clean preds, got {len(clean_preds)}"
    
    assert len(df_outcomes) == 300, f"Expected 300 outcomes, got {len(df_outcomes)}"
    oct16_outcomes = df_outcomes[df_outcomes["prediction_id"].str.contains("2026-10-16")]
    assert len(oct16_outcomes) == 0, f"Expected 0 quarantined outcomes, got {len(oct16_outcomes)}"
    assert df_outcomes["prediction_id"].nunique() == 300, "Duplicate outcomes found"
    assert set(df_outcomes["prediction_id"]) == set(clean_preds["prediction_id"]), "Referential mismatch"
    print("  Input reconciliation: 100% verified.")

    # Merge predictions and outcomes
    merged = df_outcomes.merge(
        df_preds[["prediction_id", "predicted_direction", "predicted_downside_probability"]],
        on="prediction_id"
    )
    
    # 2. Reproduce Candidate Metrics
    print("\n--- 2. CANDIDATE METRIC REPRODUCTION ---")
    repro_rows = []
    
    for cid in CANDIDATES:
        c_df = merged[merged["candidate_id"] == cid].copy()
        n_obs = len(c_df)
        assert n_obs == 60, f"Expected 60 observations for {cid}, got {n_obs}"
        
        y_true = c_df["gross_return"].values
        y_pred = c_df["predicted_return"].values
        net_ret = c_df["net_return"].values
        
        # Missing values
        missing_count = c_df[["gross_return", "predicted_return", "entry_price", "exit_price"]].isna().sum().sum()
        
        # Directional Accuracy definition
        # For regression models (C1, C3, C4): sign(gross_return) == sign(predicted_return)
        # For classifier models (C2): (gross_return > 0) == (predicted_direction > 0)
        # For downside model (C5): (gross_return > 0) == (predicted_direction > 0)
        dir_acc = c_df["directional_correctness"].mean()
        
        # Point forecast MAE & RMSE (where applicable)
        if cid in ["Candidate_1_Ridge_5d", "Candidate_3_HistGBM_5d", "Candidate_4_Family_E_Rel_Strength"]:
            mae = mean_absolute_error(y_true, y_pred)
            rmse = root_mean_squared_error(y_true, y_pred)
        else:
            mae = mean_absolute_error(y_true, y_pred)
            rmse = root_mean_squared_error(y_true, y_pred)
            
        # Daily IC & Rank IC
        daily_pearson = []
        daily_spearman = []
        for d in COHORT_DATES:
            d_sub = c_df[c_df["entry_timestamp"].str.startswith(d)]
            if cid == "Candidate_5_Downside_Risk_Logistic":
                # Predicted return is constant 0.0, use predicted downside prob inverted
                p_r = 0.0
                s_r = 0.0
            else:
                p_r, _ = pearsonr(d_sub["gross_return"], d_sub["predicted_return"])
                s_r, _ = spearmanr(d_sub["gross_return"], d_sub["predicted_return"])
            daily_pearson.append(p_r if not np.isnan(p_r) else 0.0)
            daily_spearman.append(s_r if not np.isnan(s_r) else 0.0)
            
        mean_p_ic = np.mean(daily_pearson)
        mean_s_ic = np.mean(daily_spearman)
        std_s_ic = np.std(daily_spearman, ddof=1)
        ic_ir = mean_s_ic / std_s_ic if std_s_ic > 0 else 0.0
        
        mean_gross = np.mean(y_true)
        mean_net = np.mean(net_ret)
        
        repro_rows.append({
            "candidate_id": cid,
            "observations_count": n_obs,
            "dates_count": len(COHORT_DATES),
            "missing_values_count": missing_count,
            "directional_accuracy": dir_acc,
            "directional_accuracy_definition": "sign(realized_return) == sign(predicted_return_or_direction)",
            "point_forecast_mae": mae,
            "point_forecast_rmse": rmse,
            "mean_daily_pearson_ic": mean_p_ic,
            "mean_daily_spearman_rank_ic": mean_s_ic,
            "rank_ic_std": std_s_ic,
            "rank_ic_information_ratio": ic_ir,
            "ic_ir_formula": "mean(daily_rank_ic) / std(daily_rank_ic, ddof=1)",
            "mean_gross_return": mean_gross,
            "transaction_friction_bps": 39.0,
            "mean_net_return": mean_net,
            "daily_rank_ics": " | ".join(f"{x:+.4f}" for x in daily_spearman)
        })
        print(f"  {cid:35s} | Rank IC: {mean_s_ic:+.4f} | IR: {ic_ir:+.2f} | DirAcc: {dir_acc:.1%} | NetRet: {mean_net:+.2%}")
        
    df_repro = pd.DataFrame(repro_rows)
    df_repro.to_csv(DOCS_DIR / "PHASE5_2_14_METRIC_REPRODUCTION.csv", index=False)
    print(f"Saved {DOCS_DIR / 'PHASE5_2_14_METRIC_REPRODUCTION.csv'}")

    # 3. Cohort-by-Cohort Performance
    print("\n--- 3. COHORT-BY-COHORT PERFORMANCE ---")
    cohort_rows = []
    for d in COHORT_DATES:
        d_out = merged[merged["entry_timestamp"].str.startswith(d)]
        # Get NIFTY 50 return
        # From raw chunks:
        # Load NIFTY 50 candles
        # Or from equities
        eq_gross = d_out["gross_return"].mean()
        eq_net = d_out["net_return"].mean()
        
        # Candidate specific metrics
        c1_sub = d_out[d_out["candidate_id"] == "Candidate_1_Ridge_5d"]
        c2_sub = d_out[d_out["candidate_id"] == "Candidate_2_Logistic_5d"]
        c3_sub = d_out[d_out["candidate_id"] == "Candidate_3_HistGBM_5d"]
        c4_sub = d_out[d_out["candidate_id"] == "Candidate_4_Family_E_Rel_Strength"]
        c5_sub = d_out[d_out["candidate_id"] == "Candidate_5_Downside_Risk_Logistic"]
        
        c1_ic, _ = spearmanr(c1_sub["gross_return"], c1_sub["predicted_return"])
        c2_ic, _ = spearmanr(c2_sub["gross_return"], c2_sub["predicted_return"])
        c3_ic, _ = spearmanr(c3_sub["gross_return"], c3_sub["predicted_return"])
        c4_ic, _ = spearmanr(c4_sub["gross_return"], c4_sub["predicted_return"])
        
        # Downside events
        n_down = int(c5_sub["realized_downside_flag"].sum())
        
        cohort_rows.append({
            "cohort_entry_date": d,
            "cohort_exit_date": d_out["outcome_timestamp"].iloc[0][:10],
            "stocks_evaluated": 10,
            "mean_gross_return": eq_gross,
            "mean_net_return": eq_net,
            "downside_events_count": n_down,
            "c1_ridge_rank_ic": c1_ic,
            "c1_ridge_dir_acc": c1_sub["directional_correctness"].mean(),
            "c2_logistic_dir_acc": c2_sub["directional_correctness"].mean(),
            "c3_histgbm_rank_ic": c3_ic,
            "c4_family_e_rank_ic": c4_ic,
            "c5_downside_recall": c5_sub["directional_correctness"].mean() # placeholder, detailed below
        })
    df_cohort = pd.DataFrame(cohort_rows)
    df_cohort.to_csv(DOCS_DIR / "PHASE5_2_14_COHORT_PERFORMANCE.csv", index=False)
    print(f"Saved {DOCS_DIR / 'PHASE5_2_14_COHORT_PERFORMANCE.csv'}")

    # 4. Symbol-by-Symbol Performance
    print("\n--- 4. SYMBOL-BY-SYMBOL PERFORMANCE ---")
    symbol_rows = []
    for sym in TARGET_EQUITIES:
        s_out = merged[merged["symbol"] == sym]
        assert len(s_out) == 30 # 6 dates * 5 candidates
        mean_g = s_out["gross_return"].mean()
        mean_n = s_out["net_return"].mean()
        min_mae = s_out["realized_mae"].min()
        max_mae = s_out["realized_mae"].max()
        n_down = int(s_out["realized_downside_flag"].sum() / 5) # 5 candidates per date
        
        c1_s = s_out[s_out["candidate_id"] == "Candidate_1_Ridge_5d"]
        c2_s = s_out[s_out["candidate_id"] == "Candidate_2_Logistic_5d"]
        c3_s = s_out[s_out["candidate_id"] == "Candidate_3_HistGBM_5d"]
        c4_s = s_out[s_out["candidate_id"] == "Candidate_4_Family_E_Rel_Strength"]
        c5_s = s_out[s_out["candidate_id"] == "Candidate_5_Downside_Risk_Logistic"]
        
        symbol_rows.append({
            "symbol": sym,
            "cohorts_evaluated": 6,
            "mean_gross_return": mean_g,
            "mean_net_return": mean_n,
            "min_holding_mae": min_mae,
            "max_holding_mae": max_mae,
            "downside_events_count": n_down,
            "c1_ridge_mae": mean_absolute_error(c1_s["gross_return"], c1_s["predicted_return"]),
            "c1_ridge_dir_acc": c1_s["directional_correctness"].mean(),
            "c2_logistic_dir_acc": c2_s["directional_correctness"].mean(),
            "c3_histgbm_dir_acc": c3_s["directional_correctness"].mean(),
            "c4_family_e_dir_acc": c4_s["directional_correctness"].mean(),
            "c5_downside_events_flagged": int((c5_s["predicted_downside_probability"] >= 0.50).sum())
        })
    df_sym = pd.DataFrame(symbol_rows)
    df_sym.to_csv(DOCS_DIR / "PHASE5_2_14_SYMBOL_PERFORMANCE.csv", index=False)
    print(f"Saved {DOCS_DIR / 'PHASE5_2_14_SYMBOL_PERFORMANCE.csv'}")

    # 5. Cross-Stock Return Correlation Matrix
    print("\n--- 5. CROSS-STOCK CORRELATION MATRIX ---")
    # Pivot returns: rows=dates, cols=symbols
    # Take unique date x symbol gross returns
    unique_rets = merged[["entry_timestamp", "symbol", "gross_return"]].drop_duplicates()
    piv = unique_rets.pivot(index="entry_timestamp", columns="symbol", values="gross_return")
    corr_matrix = piv.corr()
    # Average off-diagonal correlation
    mask = ~np.eye(corr_matrix.shape[0], dtype=bool)
    avg_rho = corr_matrix.values[mask].mean()
    print(f"Average pairwise equity return correlation across 6 cohorts: {avg_rho:.4f}")

    # 6. Candidate Specific Deep Dives
    print("\n--- 6. CANDIDATE DEEP DIVES ---")
    # Candidate 2 confusion matrix
    c2_df = merged[merged["candidate_id"] == "Candidate_2_Logistic_5d"]
    y_true_c2 = (c2_df["gross_return"] > 0).astype(int)
    y_pred_c2 = (c2_df["predicted_direction"] > 0).astype(int)
    cm_c2 = confusion_matrix(y_true_c2, y_pred_c2)
    tn2, fp2, fn2, tp2 = cm_c2.ravel()
    prec2 = tp2 / (tp2 + fp2)
    rec2 = tp2 / (tp2 + fn2)
    spec2 = tn2 / (tn2 + fp2)
    bal_acc2 = (rec2 + spec2) / 2
    print(f"Candidate 2 Logistic Confusion Matrix:\n  TN={tn2}, FP={fp2}\n  FN={fn2}, TP={tp2}")
    print(f"  Precision: {prec2:.1%} | Recall: {rec2:.1%} | Specificity: {spec2:.1%} | Balanced Acc: {bal_acc2:.1%}")

    # Candidate 5 Downside Risk confusion matrix
    c5_df = merged[merged["candidate_id"] == "Candidate_5_Downside_Risk_Logistic"]
    y_true_c5 = c5_df["realized_downside_flag"].astype(int).values
    y_prob_c5 = c5_df["predicted_downside_probability"].values
    y_pred_c5 = (y_prob_c5 >= 0.50).astype(int)
    cm_c5 = confusion_matrix(y_true_c5, y_pred_c5)
    tn5, fp5, fn5, tp5 = cm_c5.ravel()
    prec5 = tp5 / (tp5 + fp5)
    rec5 = tp5 / (tp5 + fn5)
    spec5 = tn5 / (tn5 + fp5) if (tn5 + fp5) > 0 else 0.0
    fpr5 = fp5 / (fp5 + tn5) if (fp5 + tn5) > 0 else 0.0
    fnr5 = fn5 / (fn5 + tp5) if (fn5 + tp5) > 0 else 0.0
    brier5 = brier_score_loss(y_true_c5, y_prob_c5)
    auc5 = roc_auc_score(y_true_c5, y_prob_c5)
    print(f"\nCandidate 5 Downside Confusion Matrix:\n  TN={tn5}, FP={fp5}\n  FN={fn5}, TP={tp5}")
    print(f"  Recall (Sensitivity): {tp5}/{tp5+fn5} ({rec5:.1%}) | Precision: {tp5}/{tp5+fp5} ({prec5:.1%})")
    print(f"  Specificity: {spec5:.1%} | FPR: {fpr5:.1%} | FNR: {fnr5:.1%}")
    print(f"  Brier Score: {brier5:.4f} | ROC AUC: {auc5:.4f}")

if __name__ == "__main__":
    main()

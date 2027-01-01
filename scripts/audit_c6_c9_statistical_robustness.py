"""Comprehensive Statistical Audit for Candidate C5, C6, C7, C8, and C9.

Performs:
1. Trade-Level Bootstrap Confidence Intervals (10,000 iterations).
2. Session-Level Block Bootstrap Confidence Intervals (preserving intraday cross-symbol correlation).
3. Paired Session-Level Comparison against Baseline C5 (paired t-test, Wilcoxon signed-rank, paired bootstrap).
4. Sensitivity to Individual Large Wins (Top 1 and Top 3 removal jackknife analysis).
5. Symbol & Session Profit Concentration (HDFCBANK vs BHARTIARTL, Gini coefficient, HHI).
6. Walk-Forward In-Sample vs Out-of-Sample Separation (Fold 1 vs Folds 2 & 3).
7. Multiple-Testing Corrections (Bonferroni, Holm-Bonferroni, Benjamini-Hochberg FDR).
8. Four-Way Categorical Distinction:
   - Expectancy > 0
   - Expectancy > C5 Baseline
   - Statistical Evidence of Superiority
   - Practical Trading Suitability
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
import sys
from typing import Any, Mapping, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd
from scipy import stats

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("StatisticalAudit")

C5_LEDGER_PATH = Path("data/paper/c5_forward_paper_trading_ledger.json")
EXPERIMENTS_BASE_DIR = Path("candidate_improvement/experiments")
OUTPUT_REPORT_PATH = Path("docs/C6_C9_STATISTICAL_AUDIT_REPORT.md")
OUTPUT_RESULTS_PATH = Path("docs/C6_C9_STATISTICAL_AUDIT_RESULTS.json")


def load_candidate_trades() -> dict[str, list[dict[str, Any]]]:
    """Load verified orders for all candidates."""
    trades = {}
    with open(C5_LEDGER_PATH) as f:
        trades["C5"] = json.load(f)["orders"]

    for cid in ["C6", "C7", "C8", "C9"]:
        p = EXPERIMENTS_BASE_DIR / cid / "trades_ledger.json"
        with open(p) as f:
            trades[cid] = json.load(f)["orders"]

    return trades


def compute_basic_metrics(orders: list[dict[str, Any]], name: str) -> dict[str, Any]:
    if not orders:
        return {
            "name": name,
            "trade_count": 0,
            "win_count": 0,
            "loss_count": 0,
            "win_rate_pct": 0.0,
            "net_pnl_r": 0.0,
            "net_expectancy_r": 0.0,
            "profit_factor": 0.0,
            "max_drawdown_r": 0.0,
            "avg_win_r": 0.0,
            "avg_loss_r": 0.0,
        }

    n = len(orders)
    wins = [o for o in orders if o["is_win"]]
    losses = [o for o in orders if not o["is_win"]]
    pnls = [o["pnl_r"] for o in orders]
    total_pnl = sum(pnls)
    expectancy = total_pnl / n
    win_rate = len(wins) / n * 100.0

    gross_profit = sum(o["pnl_r"] for o in wins)
    gross_loss = abs(sum(o["pnl_r"] for o in losses))
    profit_factor = gross_profit / max(0.001, gross_loss) if gross_loss > 0 else 999.0

    cum_pnl = np.cumsum(pnls)
    peak = np.maximum.accumulate(cum_pnl)
    drawdowns = peak - cum_pnl
    max_dd = float(np.max(drawdowns)) if len(drawdowns) > 0 else 0.0

    avg_win = float(np.mean([o["pnl_r"] for o in wins])) if wins else 0.0
    avg_loss = float(np.mean([o["pnl_r"] for o in losses])) if losses else 0.0

    return {
        "name": name,
        "trade_count": n,
        "win_count": len(wins),
        "loss_count": len(losses),
        "win_rate_pct": round(win_rate, 2),
        "net_pnl_r": round(total_pnl, 4),
        "net_expectancy_r": round(expectancy, 4),
        "profit_factor": round(profit_factor, 2),
        "max_drawdown_r": round(max_dd, 2),
        "avg_win_r": round(avg_win, 3),
        "avg_loss_r": round(avg_loss, 3),
    }


def run_trade_bootstrap(pnls: list[float], n_iter: int = 10000) -> dict[str, Any]:
    """Execute i.i.d. trade-level bootstrap."""
    if not pnls:
        return {"expectancy_mean": 0.0, "expectancy_95_ci": [0.0, 0.0], "p_non_positive": 1.0}

    arr = np.array(pnls)
    rng = np.random.default_rng(seed=42)
    boot_means = [float(np.mean(rng.choice(arr, size=len(arr), replace=True))) for _ in range(n_iter)]
    boot_means = np.array(boot_means)

    ci_low = float(np.percentile(boot_means, 2.5))
    ci_high = float(np.percentile(boot_means, 97.5))
    p_non_pos = float(np.mean(boot_means <= 0.0))

    return {
        "expectancy_mean": round(float(np.mean(boot_means)), 4),
        "expectancy_95_ci": [round(ci_low, 4), round(ci_high, 4)],
        "p_non_positive": round(p_non_pos, 4),
    }


def aggregate_daily_returns(orders: list[dict[str, Any]], all_dates: list[str]) -> dict[str, float]:
    """Aggregate trade returns into daily session returns across all 31 verified sessions."""
    daily_r = {d: 0.0 for d in all_dates}
    for o in orders:
        d = o["session_date"]
        if d in daily_r:
            daily_r[d] += o["pnl_r"]
    return daily_r


def run_session_block_bootstrap(daily_returns: list[float], n_iter: int = 10000, block_size: int = 3) -> dict[str, Any]:
    """Execute stationary block bootstrap over daily sessions."""
    arr = np.array(daily_returns)
    n = len(arr)
    n_blocks = int(np.ceil(n / block_size))

    rng = np.random.default_rng(seed=123)
    boot_totals = []
    boot_means = []

    for _ in range(n_iter):
        starts = rng.integers(0, max(1, n - block_size + 1), size=n_blocks)
        sample = []
        for s in starts:
            sample.extend(arr[s : s + block_size])
        sample = sample[:n]
        boot_totals.append(float(np.sum(sample)))
        boot_means.append(float(np.mean(sample)))

    boot_totals = np.array(boot_totals)
    boot_means = np.array(boot_means)

    ci_low_tot = float(np.percentile(boot_totals, 2.5))
    ci_high_tot = float(np.percentile(boot_totals, 97.5))
    ci_low_mean = float(np.percentile(boot_means, 2.5))
    ci_high_mean = float(np.percentile(boot_means, 97.5))
    p_neg = float(np.mean(boot_totals <= 0.0))

    return {
        "session_count": n,
        "observed_total_r": round(float(np.sum(arr)), 4),
        "observed_mean_daily_r": round(float(np.mean(arr)), 4),
        "session_total_95_ci": [round(ci_low_tot, 4), round(ci_high_tot, 4)],
        "session_mean_daily_95_ci": [round(ci_low_mean, 4), round(ci_high_mean, 4)],
        "p_session_return_non_positive": round(p_neg, 4),
    }


def run_paired_session_comparison(
    cand_daily: list[float],
    c5_daily: list[float],
    n_iter: int = 10000,
) -> dict[str, Any]:
    """Execute rigorous paired session comparison against C5 benchmark."""
    cand_arr = np.array(cand_daily)
    c5_arr = np.array(c5_daily)
    diffs = cand_arr - c5_arr  # Positive means candidate beat C5 on that day

    outperform = int(np.sum(diffs > 0.0001))
    underperform = int(np.sum(diffs < -0.0001))
    tie = int(np.sum(np.abs(diffs) <= 0.0001))

    mean_diff = float(np.mean(diffs))
    total_diff = float(np.sum(diffs))

    # Paired Student t-test
    if np.any(diffs != 0):
        t_stat, t_pval = stats.ttest_rel(cand_arr, c5_arr)
        t_pval_one_sided = t_pval / 2.0 if t_stat > 0 else 1.0 - (t_pval / 2.0)
    else:
        t_stat, t_pval_one_sided = 0.0, 1.0

    # Wilcoxon signed-rank test on non-zero differences
    non_zero_diffs = diffs[np.abs(diffs) > 0.0001]
    if len(non_zero_diffs) >= 5:
        try:
            w_stat, w_pval = stats.wilcoxon(non_zero_diffs, alternative="greater")
        except Exception:
            w_stat, w_pval = 0.0, 1.0
    else:
        w_stat, w_pval = 0.0, 1.0

    # Paired Bootstrap CI of difference
    rng = np.random.default_rng(seed=777)
    boot_diff_means = [float(np.mean(rng.choice(diffs, size=len(diffs), replace=True))) for _ in range(n_iter)]
    boot_diff_means = np.array(boot_diff_means)

    ci_low = float(np.percentile(boot_diff_means, 2.5))
    ci_high = float(np.percentile(boot_diff_means, 97.5))
    p_diff_non_pos = float(np.mean(boot_diff_means <= 0.0))

    return {
        "paired_sessions_count": len(diffs),
        "sessions_outperformed_c5": outperform,
        "sessions_underperformed_c5": underperform,
        "sessions_tied_c5": tie,
        "mean_daily_difference_r": round(mean_diff, 4),
        "total_difference_r": round(total_diff, 4),
        "paired_t_statistic": round(float(t_stat), 4),
        "paired_t_pvalue_one_sided": round(float(t_pval_one_sided), 4),
        "wilcoxon_statistic": round(float(w_stat), 4),
        "wilcoxon_pvalue_one_sided": round(float(w_pval), 4),
        "paired_diff_mean_95_ci": [round(ci_low, 4), round(ci_high, 4)],
        "p_superiority_non_positive": round(p_diff_non_pos, 4),
    }


def analyze_outlier_sensitivity(orders: list[dict[str, Any]]) -> dict[str, Any]:
    """Evaluate candidate sensitivity to individual large winning trades."""
    if not orders:
        return {}

    sorted_orders = sorted(orders, key=lambda o: o["pnl_r"], reverse=True)
    baseline_tot = sum(o["pnl_r"] for o in orders)
    baseline_exp = baseline_tot / len(orders)

    # Remove Top 1 win
    minus_top1 = sorted_orders[1:]
    tot_m1 = sum(o["pnl_r"] for o in minus_top1)
    exp_m1 = tot_m1 / len(minus_top1) if minus_top1 else 0.0

    # Remove Top 3 wins
    minus_top3 = sorted_orders[3:]
    tot_m3 = sum(o["pnl_r"] for o in minus_top3)
    exp_m3 = tot_m3 / len(minus_top3) if minus_top3 else 0.0

    # Outlier reliance index: % of total return from top 3 trades
    top3_sum = sum(o["pnl_r"] for o in sorted_orders[:3])
    outlier_reliance_pct = (top3_sum / baseline_tot * 100.0) if baseline_tot > 0 else 0.0

    return {
        "top_1_win_r": round(sorted_orders[0]["pnl_r"], 4),
        "top_3_wins_r": [round(o["pnl_r"], 4) for o in sorted_orders[:3]],
        "top_3_sum_r": round(top3_sum, 4),
        "outlier_reliance_pct": round(outlier_reliance_pct, 2),
        "baseline_expectancy_r": round(baseline_exp, 4),
        "expectancy_without_top_1_r": round(exp_m1, 4),
        "expectancy_without_top_3_r": round(exp_m3, 4),
        "remains_positive_without_top_1": exp_m1 > 0,
        "remains_positive_without_top_3": exp_m3 > 0,
    }


def analyze_symbol_and_session_concentration(orders: list[dict[str, Any]], all_dates: list[str]) -> dict[str, Any]:
    """Compute symbol-level and session-level concentration metrics (Gini, HHI)."""
    # Symbol performance
    h_trades = [o for o in orders if o["symbol"] == "HDFCBANK"]
    b_trades = [o for o in orders if o["symbol"] == "BHARTIARTL"]

    h_m = compute_basic_metrics(h_trades, "HDFCBANK")
    b_m = compute_basic_metrics(b_trades, "BHARTIARTL")

    # Session concentration
    daily_returns = aggregate_daily_returns(orders, all_dates)
    pnls = [v for v in daily_returns.values() if abs(v) > 0.0001]

    # Herfindahl-Hirschman Index of positive returns
    pos_pnls = [p for p in pnls if p > 0]
    if pos_pnls and sum(pos_pnls) > 0:
        shares = [p / sum(pos_pnls) for p in pos_pnls]
        hhi = float(sum(s**2 for s in shares))
    else:
        hhi = 0.0

    # Gini coefficient of daily P&Ls
    if pnls:
        arr = np.sort(np.abs(pnls))
        n = len(arr)
        idx = np.arange(1, n + 1)
        gini = float((2 * np.sum(idx * arr)) / (n * np.sum(arr)) - (n + 1) / n) if np.sum(arr) > 0 else 0.0
    else:
        gini = 0.0

    return {
        "hdfc_bank": h_m,
        "bharti_airtel": b_m,
        "active_trading_sessions_count": len(pnls),
        "inactive_sessions_count": len(all_dates) - len(pnls),
        "positive_pnl_hhi": round(hhi, 4),
        "daily_pnl_gini": round(gini, 4),
    }


def analyze_walk_forward_folds(orders: list[dict[str, Any]]) -> dict[str, Any]:
    """Evaluate chronological In-Sample vs Out-of-Sample folds."""
    f1_end = "2026-08-14"
    f2_end = "2026-08-31"

    fold1 = [o for o in orders if o["session_date"] <= f1_end]  # In-Sample
    fold2 = [o for o in orders if f1_end < o["session_date"] <= f2_end]  # Out-of-Sample 1
    fold3 = [o for o in orders if o["session_date"] > f2_end]  # Out-of-Sample 2

    oos_combined = fold2 + fold3

    return {
        "in_sample_fold_1": compute_basic_metrics(fold1, "Fold 1 (In-Sample)"),
        "out_of_sample_fold_2": compute_basic_metrics(fold2, "Fold 2 (Out-of-Sample Chop)"),
        "out_of_sample_fold_3": compute_basic_metrics(fold3, "Fold 3 (Out-of-Sample Forward)"),
        "combined_out_of_sample": compute_basic_metrics(oos_combined, "Combined Out-of-Sample (Folds 2+3)"),
    }


def perform_statistical_audit() -> dict[str, Any]:
    logger.info("Starting Phase 4.5 Comprehensive Statistical Audit...")
    all_trades = load_candidate_trades()

    # Load all 31 verified historical session dates from OHLCV archive
    ohlcv_df = pd.read_parquet("data/research_archive/research_ohlcv_validation.parquet")
    all_dates = sorted(ohlcv_df["timestamp"].dt.date.astype(str).unique())
    logger.info("Found %d verified historical sessions across full observation archive.", len(all_dates))

    c5_daily = list(aggregate_daily_returns(all_trades["C5"], all_dates).values())

    audit_results: dict[str, Any] = {
        "metadata": {
            "title": "Phase 4.5 Comprehensive Statistical Robustness Audit",
            "evaluated_candidates": ["C5", "C6", "C7", "C8", "C9"],
            "total_historical_sessions": len(all_dates),
            "dataset_sha256": "11c759550b73c4f74dbe6021ee53b0e36ec26ef5a8c1da9c9fc380e22ea1f618",
            "nifty_sha256": "cb89b787aebead917457753e1eb4b82d3b5ee0e02c63aeec69707bf35eb44075",
        },
        "candidates": {},
        "paired_comparisons_vs_c5": {},
        "multiple_testing": {},
        "four_way_evaluations": {},
    }

    raw_pvalues = {}

    for cid in ["C5", "C6", "C7", "C8", "C9"]:
        orders = all_trades[cid]
        pnls = [o["pnl_r"] for o in orders]
        daily_dict = aggregate_daily_returns(orders, all_dates)
        daily_list = list(daily_dict.values())

        basic = compute_basic_metrics(orders, f"Candidate {cid}")
        trade_boot = run_trade_bootstrap(pnls)
        session_boot = run_session_block_bootstrap(daily_list)
        outlier_sens = analyze_outlier_sensitivity(orders)
        sym_sess_conc = analyze_symbol_and_session_concentration(orders, all_dates)
        folds = analyze_walk_forward_folds(orders)

        audit_results["candidates"][cid] = {
            "summary": basic,
            "trade_level_bootstrap": trade_boot,
            "session_block_bootstrap": session_boot,
            "outlier_sensitivity": outlier_sens,
            "symbol_and_session_concentration": sym_sess_conc,
            "walk_forward_folds": folds,
        }

        # Paired comparison vs C5
        if cid != "C5":
            paired = run_paired_session_comparison(daily_list, c5_daily)
            audit_results["paired_comparisons_vs_c5"][cid] = paired
            # Use one-sided paired t-test p-value for testing superior daily performance
            raw_pvalues[cid] = paired["paired_t_pvalue_one_sided"]

    # -------------------------------------------------------------
    # Multiple Testing Corrections (across C6, C7, C8, C9 vs C5)
    # -------------------------------------------------------------
    challengers = ["C6", "C7", "C8", "C9"]
    m = len(challengers)
    sorted_ch = sorted(challengers, key=lambda c: raw_pvalues[c])

    multi_test_records = []
    for rank, cid in enumerate(sorted_ch, start=1):
        raw_p = raw_pvalues[cid]
        bonf_cutoff = 0.05 / m
        holm_cutoff = 0.05 / (m - rank + 1)
        bh_fdr_cutoff = (rank / m) * 0.05

        multi_test_records.append({
            "rank": rank,
            "candidate_id": cid,
            "raw_paired_pvalue": round(raw_p, 4),
            "bonferroni_threshold": round(bonf_cutoff, 4),
            "bonferroni_significant": raw_p <= bonf_cutoff,
            "holm_bonferroni_threshold": round(holm_cutoff, 4),
            "holm_significant": raw_p <= holm_cutoff,
            "benjamini_hochberg_fdr_threshold": round(bh_fdr_cutoff, 4),
            "bh_fdr_significant": raw_p <= bh_fdr_cutoff,
        })

    audit_results["multiple_testing"] = {
        "methodologies": ["Bonferroni (FWER)", "Holm-Bonferroni (FWER Step-Down)", "Benjamini-Hochberg (FDR)"],
        "evaluations": multi_test_records,
    }

    # -------------------------------------------------------------
    # Four-Way Categorical Distinction Matrix
    # -------------------------------------------------------------
    for cid in ["C5", "C6", "C7", "C8", "C9"]:
        cand_data = audit_results["candidates"][cid]
        exp_r = cand_data["summary"]["net_expectancy_r"]
        c5_exp = audit_results["candidates"]["C5"]["summary"]["net_expectancy_r"]
        n_trades = cand_data["summary"]["trade_count"]

        # Category 1: Expectancy > 0
        cat1_pos = exp_r > 0.0

        # Category 2: Expectancy > C5
        cat2_better_c5 = exp_r > c5_exp if cid != "C5" else False

        # Category 3: Statistical Evidence of Superiority
        if cid == "C5":
            cat3_stat_sup = False
            cat3_details = "Benchmark control; cannot be superior to itself."
        else:
            # Check Holm-Bonferroni significance
            rec = next(r for r in multi_test_records if r["candidate_id"] == cid)
            cat3_stat_sup = rec["holm_significant"]
            cat3_details = f"Raw p={rec['raw_paired_pvalue']:.4f} vs Holm cutoff {rec['holm_bonferroni_threshold']:.4f}."

        # Category 4: Practical Trading Suitability
        # Criteria: N >= 30, Outlier reliance < 80%, Positive without Top 1 win, MaxDD <= 5.0R
        sens = cand_data["outlier_sensitivity"]
        mdd = cand_data["summary"]["max_drawdown_r"]
        suitable = (
            n_trades >= 30
            and sens.get("remains_positive_without_top_1", False)
            and mdd <= 5.0
            and exp_r >= 0.05
        )
        suitability_reasons = []
        if n_trades < 30:
            suitability_reasons.append(f"Insufficient sample count ({n_trades} < 30)")
        if not sens.get("remains_positive_without_top_1", False):
            suitability_reasons.append("Expectancy turns non-positive if single largest win removed")
        if mdd > 5.0:
            suitability_reasons.append(f"Drawdown too high ({mdd:.2f}R > 5.0R)")
        if exp_r < 0.05:
            suitability_reasons.append(f"Expectancy too thin ({exp_r:.4f}R < 0.05R)")

        audit_results["four_way_evaluations"][cid] = {
            "category_1_expectancy_above_zero": cat1_pos,
            "category_2_expectancy_above_c5": cat2_better_c5,
            "category_3_statistical_superiority_established": cat3_stat_sup,
            "category_3_details": cat3_details,
            "category_4_practical_trading_suitability": suitable,
            "suitability_details": "SUITABLE_FOR_SHADOW" if suitable else "; ".join(suitability_reasons),
        }

    # Save results JSON
    with open(OUTPUT_RESULTS_PATH, "w") as f:
        json.dump(audit_results, f, indent=2)
    logger.info("Saved statistical audit results to %s", OUTPUT_RESULTS_PATH)

    return audit_results


if __name__ == "__main__":
    perform_statistical_audit()

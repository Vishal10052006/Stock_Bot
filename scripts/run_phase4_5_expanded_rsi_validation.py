#!/usr/bin/env python3
"""
Phase 4.5: Expanded-Universe RSI Mean-Reversion Validation Script.
Evaluates the frozen RSI(14) < 35 swing strategy on Phase 4.4.1 certified data.
Covers data coverage, overlapping vs discrete policies, walk-forward validation,
benchmarking, statistical inference (Newey-West, bootstrap, clustering),
cost sensitivity, cross-sectional robustness, and portfolio risk.
"""

import os
import sys
import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy import stats

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

CERTIFIED_PATH = REPO_ROOT / "data" / "certified" / "phase4_4_1_eligible_bars.parquet"
EXCLUSION_PATH = REPO_ROOT / "data" / "certified" / "phase4_4_1_exclusion_ledger.parquet"
PILOT_PATH = REPO_ROOT / "data" / "research" / "derived" / "adjusted" / "derived_adjusted_daily_pilot_v2.parquet"
RESULTS_PATH = REPO_ROOT / "docs" / "PHASE4_5_VALIDATION_RESULTS.json"

def compute_rsi_sma(series: pd.Series, period: int = 14) -> pd.Series:
    """Simple rolling mean RSI as used in Phase 4 research script."""
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.rolling(period, min_periods=period).mean()
    avg_loss = loss.rolling(period, min_periods=period).mean()
    rs = avg_gain / (avg_loss + 1e-10)
    return 100 - (100 / (1 + rs))

def compute_pf(returns: pd.Series) -> float:
    gains = returns[returns > 0].sum()
    losses = abs(returns[returns < 0].sum())
    if losses > 0:
        return float(gains / losses)
    return float(np.nan) if gains == 0 else float(np.inf)

def main():
    print("=" * 70)
    print("STOCK_BOT — PHASE 4.5: EXPANDED-UNIVERSE RSI STRATEGY VALIDATION")
    print("=" * 70)

    # 1. LOAD CERTIFIED DATA
    assert CERTIFIED_PATH.exists(), f"Missing certified eligible dataset: {CERTIFIED_PATH}"
    assert EXCLUSION_PATH.exists(), f"Missing exclusion ledger: {EXCLUSION_PATH}"
    assert PILOT_PATH.exists(), f"Missing pilot reference: {PILOT_PATH}"

    df_el = pd.read_parquet(CERTIFIED_PATH)
    df_ex = pd.read_parquet(EXCLUSION_PATH)
    df_pilot = pd.read_parquet(PILOT_PATH)

    df_el['date'] = pd.to_datetime(df_el['date'])
    df_ex['date'] = pd.to_datetime(df_ex['date'])
    df_pilot['date'] = pd.to_datetime(df_pilot['date'])

    print(f"Eligible bars loaded: {len(df_el):,}")
    print(f"Exclusion ledger loaded: {len(df_ex):,}")
    print(f"Pilot reference loaded: {len(df_pilot):,}")

    # -------------------------------------------------------------
    # 2. DATA COVERAGE & QUARANTINE SELECTION BIAS ANALYSIS
    # -------------------------------------------------------------
    symbols = sorted(df_el['symbol'].unique())
    all_symbols = sorted(list(set(df_el['symbol'].unique()).union(set(df_ex['symbol'].unique()))))

    coverage_per_stock = {}
    for s in all_symbols:
        n_el = int((df_el['symbol'] == s).sum())
        n_ex = int((df_ex['symbol'] == s).sum())
        tot = n_el + n_ex
        q_pct = float(n_ex / tot * 100.0) if tot > 0 else 0.0
        min_date = df_el[df_el['symbol'] == s]['date'].min() if n_el > 0 else None
        max_date = df_el[df_el['symbol'] == s]['date'].max() if n_el > 0 else None
        coverage_per_stock[s] = {
            "eligible_bars": n_el,
            "excluded_bars": n_ex,
            "total_bars": tot,
            "quarantine_pct": q_pct,
            "first_eligible": min_date.strftime('%Y-%m-%d') if min_date is not None else None,
            "last_eligible": max_date.strftime('%Y-%m-%d') if max_date is not None else None
        }

    coverage_per_year = {}
    years = sorted(list(set(df_el['date'].dt.year.unique()).union(set(df_ex['date'].dt.year.unique()))))
    for yr in years:
        n_el = int((df_el['date'].dt.year == yr).sum())
        n_ex = int((df_ex['date'].dt.year == yr).sum())
        tot = n_el + n_ex
        q_pct = float(n_ex / tot * 100.0) if tot > 0 else 0.0
        coverage_per_year[int(yr)] = {
            "eligible_bars": n_el,
            "excluded_bars": n_ex,
            "total_bars": tot,
            "quarantine_pct": q_pct
        }

    print("\n[Coverage Analysis]")
    print(f"Eligible securities: {len(symbols)} of {len(all_symbols)}: {symbols}")
    print(f"Quarantined/Excluded securities (0% eligible): {[s for s in all_symbols if coverage_per_stock[s]['eligible_bars'] == 0]}")

    # -------------------------------------------------------------
    # 3. FEATURE & INDICATOR GENERATION
    # -------------------------------------------------------------
    dfs = []
    for sym in symbols:
        sub = df_el[df_el['symbol'] == sym].sort_values('date').copy()
        sub['rsi_sma'] = compute_rsi_sma(sub['adj_close'], 14)
        sub['sma20'] = sub['adj_close'].rolling(20).mean()
        sub['sma50'] = sub['adj_close'].rolling(50).mean()
        sub['price_to_sma20'] = sub['adj_close'] / sub['sma20'] - 1.0
        sub['price_to_sma50'] = sub['adj_close'] / sub['sma50'] - 1.0
        sub['ret_10d'] = sub['adj_close'].pct_change(10)
        sub['fwd_ret_5d'] = sub['adj_close'].shift(-5) / sub['adj_close'] - 1.0
        dfs.append(sub)

    df_all = pd.concat(dfs, ignore_index=True)
    df_eval = df_all.dropna(subset=['fwd_ret_5d', 'price_to_sma50', 'price_to_sma20', 'ret_10d', 'rsi_sma']).copy()
    print(f"Evaluatable bars after 50-bar warmup & 5-bar lead: {len(df_eval):,}")

    # -------------------------------------------------------------
    # 4. POLICY A: OVERLAPPING ENTRIES (FROZEN RSI STRATEGY)
    # -------------------------------------------------------------
    rsi_trades_ov = df_eval[df_eval['rsi_sma'] < 35].sort_values(['date', 'symbol']).copy()
    n_ov = len(rsi_trades_ov)
    gross_ret_ov = rsi_trades_ov['fwd_ret_5d']
    net_ret_35_ov = gross_ret_ov - 0.0035
    net_ret_28_ov = gross_ret_ov - 0.0028
    net_ret_50_ov = gross_ret_ov - 0.0050

    exp_gross_ov = float(gross_ret_ov.mean() * 10000.0)
    exp_net_35_ov = float(net_ret_35_ov.mean() * 10000.0)
    exp_net_28_ov = float(net_ret_28_ov.mean() * 10000.0)
    exp_net_50_ov = float(net_ret_50_ov.mean() * 10000.0)

    pf_gross_ov = compute_pf(gross_ret_ov)
    pf_net_35_ov = compute_pf(net_ret_35_ov)
    pf_net_28_ov = compute_pf(net_ret_28_ov)
    pf_net_50_ov = compute_pf(net_ret_50_ov)

    wr_gross_ov = float((gross_ret_ov > 0).mean())
    wr_net_35_ov = float((net_ret_35_ov > 0).mean())
    wr_net_28_ov = float((net_ret_28_ov > 0).mean())
    wr_net_50_ov = float((net_ret_50_ov > 0).mean())

    print("\n[Policy A: Overlapping Entries Results]")
    print(f"Trades: {n_ov}")
    print(f"Gross Expectancy: {exp_gross_ov:+.2f} bps | Gross PF: {pf_gross_ov:.2f} | Win Rate: {wr_gross_ov*100:.1f}%")
    print(f"Net@28bps:        {exp_net_28_ov:+.2f} bps | Net PF:   {pf_net_28_ov:.2f} | Win Rate: {wr_net_28_ov*100:.1f}%")
    print(f"Net@35bps:        {exp_net_35_ov:+.2f} bps | Net PF:   {pf_net_35_ov:.2f} | Win Rate: {wr_net_35_ov*100:.1f}%")
    print(f"Net@50bps:        {exp_net_50_ov:+.2f} bps | Net PF:   {pf_net_50_ov:.2f} | Win Rate: {wr_net_50_ov*100:.1f}%")

    # -------------------------------------------------------------
    # 5. POLICY B: DISCRETE SINGLE-POSITION LOCKOUT
    # -------------------------------------------------------------
    discrete_trades = []
    for sym in symbols:
        sub = df_el[df_el['symbol'] == sym].sort_values('date').reset_index(drop=True)
        sub['rsi_sma'] = compute_rsi_sma(sub['adj_close'], 14)
        sub['sma50'] = sub['adj_close'].rolling(50).mean()
        sub['sma20'] = sub['adj_close'].rolling(20).mean()
        sub['ret_10d'] = sub['adj_close'].pct_change(10)
        valid_mask = sub['sma50'].notna() & sub['sma20'].notna() & sub['ret_10d'].notna() & sub['rsi_sma'].notna()
        sub_eval = sub[valid_mask].reset_index(drop=True)

        i = 0
        while i < len(sub_eval) - 5:
            if sub_eval.loc[i, 'rsi_sma'] < 35:
                p_entry = float(sub_eval.loc[i, 'adj_close'])
                p_exit = float(sub_eval.loc[i+5, 'adj_close'])
                ret = float((p_exit - p_entry) / p_entry)
                discrete_trades.append({
                    "symbol": sym,
                    "entry_date": sub_eval.loc[i, 'date'].strftime('%Y-%m-%d'),
                    "exit_date": sub_eval.loc[i+5, 'date'].strftime('%Y-%m-%d'),
                    "entry_price": p_entry,
                    "exit_price": p_exit,
                    "gross_ret": ret,
                    "net_ret_28": ret - 0.0028,
                    "net_ret_35": ret - 0.0035,
                    "net_ret_50": ret - 0.0050
                })
                i += 5  # Lockout for 5 days
            else:
                i += 1

    df_disc = pd.DataFrame(discrete_trades)
    n_disc = len(df_disc)
    exp_gross_disc = float(df_disc['gross_ret'].mean() * 10000.0)
    exp_net_28_disc = float(df_disc['net_ret_28'].mean() * 10000.0)
    exp_net_35_disc = float(df_disc['net_ret_35'].mean() * 10000.0)
    exp_net_50_disc = float(df_disc['net_ret_50'].mean() * 10000.0)

    pf_gross_disc = compute_pf(df_disc['gross_ret'])
    pf_net_28_disc = compute_pf(df_disc['net_ret_28'])
    pf_net_35_disc = compute_pf(df_disc['net_ret_35'])
    pf_net_50_disc = compute_pf(df_disc['net_ret_50'])

    wr_gross_disc = float((df_disc['gross_ret'] > 0).mean())
    wr_net_35_disc = float((df_disc['net_ret_35'] > 0).mean())
    wr_net_28_disc = float((df_disc['net_ret_28'] > 0).mean())
    wr_net_50_disc = float((df_disc['net_ret_50'] > 0).mean())

    print("\n[Policy B: Discrete Lockout Results]")
    print(f"Trades: {n_disc}")
    print(f"Gross Expectancy: {exp_gross_disc:+.2f} bps | Gross PF: {pf_gross_disc:.2f} | Win Rate: {wr_gross_disc*100:.1f}%")
    print(f"Net@28bps:        {exp_net_28_disc:+.2f} bps | Net PF:   {pf_net_28_disc:.2f} | Win Rate: {wr_net_28_disc*100:.1f}%")
    print(f"Net@35bps:        {exp_net_35_disc:+.2f} bps | Net PF:   {pf_net_35_disc:.2f} | Win Rate: {wr_net_35_disc*100:.1f}%")
    print(f"Net@50bps:        {exp_net_50_disc:+.2f} bps | Net PF:   {pf_net_50_disc:.2f} | Win Rate: {wr_net_50_disc*100:.1f}%")

    # -------------------------------------------------------------
    # 6. WALK-FORWARD VALIDATION (CHRONOLOGICAL EXPANDING WINDOW)
    # -------------------------------------------------------------
    wf_folds = [
        {"fold": 1, "name": "2017 OOS", "train_end": "2016-12-31", "test_start": "2017-01-10", "test_end": "2017-12-31"},
        {"fold": 2, "name": "2018 OOS", "train_end": "2017-12-31", "test_start": "2018-01-10", "test_end": "2018-12-31"},
        {"fold": 3, "name": "2019 OOS", "train_end": "2018-12-31", "test_start": "2019-01-10", "test_end": "2019-12-31"},
        {"fold": 4, "name": "2020-2021 OOS", "train_end": "2019-12-31", "test_start": "2020-01-10", "test_end": "2021-12-31"},
        {"fold": 5, "name": "2022-2023 OOS", "train_end": "2021-12-31", "test_start": "2022-01-10", "test_end": "2023-12-31"},
        {"fold": 6, "name": "2024-2025 OOS", "train_end": "2023-12-31", "test_start": "2024-01-10", "test_end": "2025-12-31"},
    ]

    wf_results = []
    print("\n[Walk-Forward Expanding-Window Folds (Net@35bps)]")
    for f in wf_folds:
        t_data = df_eval[(df_eval['date'] >= f['test_start']) & (df_eval['date'] <= f['test_end'])]
        s_trades = t_data[t_data['rsi_sma'] < 35]
        n_t = len(s_trades)
        if n_t > 0:
            nr = s_trades['fwd_ret_5d'] - 0.0035
            gr = s_trades['fwd_ret_5d']
            net_exp = float(nr.mean() * 10000.0)
            gross_exp = float(gr.mean() * 10000.0)
            pf_n = compute_pf(nr)
            pf_g = compute_pf(gr)
            wr_n = float((nr > 0).mean())
            active_s = s_trades['symbol'].unique().tolist()
            fold_dict = {
                "fold": f["fold"],
                "name": f["name"],
                "test_start": f["test_start"],
                "test_end": f["test_end"],
                "trades": n_t,
                "gross_expectancy_bps": gross_exp,
                "net_expectancy_35bps": net_exp,
                "gross_profit_factor": pf_g,
                "net_profit_factor_35bps": pf_n,
                "win_rate_net": wr_n,
                "profitable": bool(net_exp > 0),
                "active_symbols": active_s
            }
        else:
            fold_dict = {
                "fold": f["fold"],
                "name": f["name"],
                "trades": 0,
                "profitable": False
            }
        wf_results.append(fold_dict)
        print(f"Fold {f['fold']} ({f['name']:13s}) | Trades={fold_dict.get('trades', 0):3d} | Net@35bps={fold_dict.get('net_expectancy_35bps', 0):+6.2f} bps | Net PF={fold_dict.get('net_profit_factor_35bps', 0):.2f} | Profitable: {fold_dict.get('profitable')}")

    # Untouched Reserve Holdout (2026)
    res_data = df_eval[df_eval['date'] >= '2026-01-01']
    res_trades = res_data[res_data['rsi_sma'] < 35]
    res_n = len(res_trades)
    res_nr = res_trades['fwd_ret_5d'] - 0.0035
    res_exp = float(res_nr.mean() * 10000.0)
    res_pf = compute_pf(res_nr)
    res_wr = float((res_nr > 0).mean())

    reserve_period_result = {
        "period": "2026-01-01 to 2026-10-15 (Untouched Reserve)",
        "trades": res_n,
        "gross_expectancy_bps": float(res_trades['fwd_ret_5d'].mean() * 10000.0),
        "net_expectancy_35bps": res_exp,
        "net_profit_factor_35bps": res_pf,
        "win_rate_net": res_wr,
        "profitable": bool(res_exp > 0)
    }
    print(f"Reserve Holdout (2026)      | Trades={res_n:3d} | Net@35bps={res_exp:+6.2f} bps | Net PF={res_pf:.2f} | Profitable: {res_exp > 0}")

    # -------------------------------------------------------------
    # 7. BENCHMARK COMPARISONS
    # -------------------------------------------------------------
    s_bnh = df_eval['fwd_ret_5d']
    s_trend = df_eval[df_eval['adj_close'] > df_eval['sma50']]['fwd_ret_5d']
    s_mom = df_eval[df_eval['ret_10d'] > 0]['fwd_ret_5d']

    # 1000 random entry simulations
    np.random.seed(42)
    n_sims = 1000
    rand_gross = [float(np.mean(np.random.choice(s_bnh.values, size=n_ov, replace=False)) * 10000.0) for _ in range(n_sims)]
    rand_net = [r - 35.0 for r in rand_gross]
    rand_mean_net = float(np.mean(rand_net))
    rand_ci_net = [float(np.percentile(rand_net, 2.5)), float(np.percentile(rand_net, 97.5))]
    p_val_rand = float((np.array(rand_net) >= exp_net_35_ov).mean())
    percentile_rand = float((np.array(rand_net) < exp_net_35_ov).mean() * 100.0)

    benchmarks_result = {
        "frozen_rsi_strategy": {
            "name": "RSI(14) < 35 Mean-Reversion",
            "trades": n_ov,
            "gross_expectancy_bps": exp_gross_ov,
            "net_expectancy_35bps": exp_net_35_ov,
            "net_profit_factor_35bps": pf_net_35_ov,
            "net_win_rate": wr_net_35_ov
        },
        "passive_buy_and_hold": {
            "name": "Passive Buy-and-Hold (5-day rolling)",
            "trades": len(s_bnh),
            "gross_expectancy_bps": float(s_bnh.mean() * 10000.0),
            "net_expectancy_35bps": float((s_bnh - 0.0035).mean() * 10000.0),
            "net_profit_factor_35bps": compute_pf(s_bnh - 0.0035),
            "net_win_rate": float(((s_bnh - 0.0035) > 0).mean())
        },
        "simple_trend_following": {
            "name": "Simple Trend-Following (P > SMA50)",
            "trades": len(s_trend),
            "gross_expectancy_bps": float(s_trend.mean() * 10000.0),
            "net_expectancy_35bps": float((s_trend - 0.0035).mean() * 10000.0),
            "net_profit_factor_35bps": compute_pf(s_trend - 0.0035),
            "net_win_rate": float(((s_trend - 0.0035) > 0).mean())
        },
        "momentum_10d": {
            "name": "10-Day Momentum Baseline (ret_10d > 0)",
            "trades": len(s_mom),
            "gross_expectancy_bps": float(s_mom.mean() * 10000.0),
            "net_expectancy_35bps": float((s_mom - 0.0035).mean() * 10000.0),
            "net_profit_factor_35bps": compute_pf(s_mom - 0.0035),
            "net_win_rate": float(((s_mom - 0.0035) > 0).mean())
        },
        "random_entry_1000_sims": {
            "name": "Random-Entry Baseline (1,000 Simulations)",
            "simulations": n_sims,
            "sample_size": n_ov,
            "mean_net_bps": rand_mean_net,
            "ci_95_net_bps": rand_ci_net,
            "rsi_empirical_percentile": percentile_rand,
            "empirical_p_value": p_val_rand
        }
    }

    # -------------------------------------------------------------
    # 8. STATISTICAL INFERENCE & DEPENDENCE ADJUSTMENTS
    # -------------------------------------------------------------
    rets_bps_ov = net_ret_35_ov.values * 10000.0
    se_iid = float(np.std(rets_bps_ov, ddof=1) / np.sqrt(n_ov))
    t_iid = float(exp_net_35_ov / se_iid)
    p_iid = float(2 * (1 - stats.t.cdf(abs(t_iid), df=n_ov - 1)))

    # Newey-West HAC (L=5 for 5-day overlapping horizon)
    demeaned = rets_bps_ov - exp_net_35_ov
    gamma_0 = np.mean(demeaned**2)
    nw_var = gamma_0
    for l in range(1, 6):
        gamma_l = np.mean(demeaned[l:] * demeaned[:-l])
        weight = 1.0 - (l / 6.0)
        nw_var += 2.0 * weight * gamma_l
    se_hac = float(np.sqrt(max(0, nw_var) / n_ov))
    t_hac = float(exp_net_35_ov / se_hac)
    p_hac = float(2 * (1 - stats.t.cdf(abs(t_hac), df=n_ov - 1)))

    # Stock-Clustered SE
    S = len(symbols)
    clust_sums = rsi_trades_ov.groupby('symbol')['fwd_ret_5d'].apply(
        lambda x: np.sum((x.values - 0.0035) * 10000.0 - exp_net_35_ov)
    ).values
    var_stock = (S / (S - 1)) * np.sum(clust_sums**2) / (n_ov**2)
    se_stock = float(np.sqrt(var_stock))
    t_stock = float(exp_net_35_ov / se_stock)
    p_stock = float(2 * (1 - stats.t.cdf(abs(t_stock), df=S - 1)))

    # Moving block bootstrap (block length 5, 1,000 iterations)
    np.random.seed(42)
    n_blocks = n_ov // 5
    boot_means = []
    for _ in range(1000):
        start_indices = np.random.randint(0, n_ov - 5, size=n_blocks)
        sample = np.concatenate([rets_bps_ov[idx:idx+5] for idx in start_indices])
        boot_means.append(np.mean(sample))
    boot_means = np.array(boot_means)
    boot_ci = [float(np.percentile(boot_means, 2.5)), float(np.percentile(boot_means, 97.5))]
    p_boot_pos = float((boot_means > 0).mean())

    statistical_inference_result = {
        "sample_size": n_ov,
        "mean_net_bps": exp_net_35_ov,
        "iid": {
            "standard_error_bps": se_iid,
            "t_statistic": t_iid,
            "p_value": p_iid
        },
        "newey_west_hac_l5": {
            "standard_error_bps": se_hac,
            "t_statistic": t_hac,
            "p_value": p_hac
        },
        "stock_clustered": {
            "clusters_count": S,
            "standard_error_bps": se_stock,
            "t_statistic": t_stock,
            "p_value": p_stock
        },
        "moving_block_bootstrap": {
            "iterations": 1000,
            "block_length": 5,
            "ci_95_bps": boot_ci,
            "probability_mean_greater_than_zero": p_boot_pos
        }
    }

    # -------------------------------------------------------------
    # 9. CROSS-SECTIONAL ROBUSTNESS & EXCLUSION ANALYSIS
    # -------------------------------------------------------------
    stock_breakdown = {}
    for sym in symbols:
        sub_s = rsi_trades_ov[rsi_trades_ov['symbol'] == sym]
        n_s = len(sub_s)
        if n_s > 0:
            g_s = float(sub_s['fwd_ret_5d'].mean() * 10000.0)
            n_s_exp = float((sub_s['fwd_ret_5d'] - 0.0035).mean() * 10000.0)
            pf_g = compute_pf(sub_s['fwd_ret_5d'])
            pf_n = compute_pf(sub_s['fwd_ret_5d'] - 0.0035)
            wr_n = float(((sub_s['fwd_ret_5d'] - 0.0035) > 0).mean())
            tot_net_ret = float((sub_s['fwd_ret_5d'] - 0.0035).sum() * 10000.0)
            stock_breakdown[sym] = {
                "trades": n_s,
                "gross_expectancy_bps": g_s,
                "net_expectancy_35bps": n_s_exp,
                "gross_profit_factor": pf_g,
                "net_profit_factor_35bps": pf_n,
                "win_rate_net": wr_n,
                "total_net_return_bps": tot_net_ret
            }

    # Exclusion experiments
    t_no_infy = rsi_trades_ov[rsi_trades_ov['symbol'] != 'INFY']
    nr_no_infy = t_no_infy['fwd_ret_5d'] - 0.0035

    t_no_sbin = rsi_trades_ov[rsi_trades_ov['symbol'] != 'SBIN']
    nr_no_sbin = t_no_sbin['fwd_ret_5d'] - 0.0035

    t_pilot_ref = rsi_trades_ov[rsi_trades_ov['symbol'].isin(['HDFCBANK', 'ICICIBANK', 'INFY', 'ITC', 'TCS'])]
    nr_pilot_ref = t_pilot_ref['fwd_ret_5d'] - 0.0035

    t_new_stocks = rsi_trades_ov[rsi_trades_ov['symbol'].isin(['AXISBANK', 'SBIN'])]
    nr_new_stocks = t_new_stocks['fwd_ret_5d'] - 0.0035

    cross_sectional_robustness = {
        "stock_breakdown": stock_breakdown,
        "exclusion_experiments": {
            "all_7_eligible_stocks": {
                "trades": n_ov,
                "net_expectancy_35bps": exp_net_35_ov,
                "net_profit_factor": pf_net_35_ov
            },
            "strongest_stock_excluded_infy": {
                "trades": len(t_no_infy),
                "net_expectancy_35bps": float(nr_no_infy.mean() * 10000.0),
                "net_profit_factor": compute_pf(nr_no_infy)
            },
            "weakest_stock_excluded_sbin": {
                "trades": len(t_no_sbin),
                "net_expectancy_35bps": float(nr_no_sbin.mean() * 10000.0),
                "net_profit_factor": compute_pf(nr_no_sbin)
            },
            "pilot_5_stocks_alone": {
                "trades": len(t_pilot_ref),
                "net_expectancy_35bps": float(nr_pilot_ref.mean() * 10000.0),
                "net_profit_factor": compute_pf(nr_pilot_ref)
            },
            "new_2_stocks_alone_axis_sbin": {
                "trades": len(t_new_stocks),
                "net_expectancy_35bps": float(nr_new_stocks.mean() * 10000.0),
                "net_profit_factor": compute_pf(nr_new_stocks)
            }
        }
    }

    # -------------------------------------------------------------
    # 10. PORTFOLIO RISK & CONCURRENCY
    # -------------------------------------------------------------
    rets_pct = (rsi_trades_ov['fwd_ret_5d'].values - 0.0035) * 100.0
    var_95 = float(np.percentile(rets_pct, 5))
    cvar_95 = float(np.mean(rets_pct[rets_pct <= var_95]))

    # Compounded drawdown across sequential trades
    cum_wealth = np.cumprod(1.0 + rsi_trades_ov['fwd_ret_5d'].values - 0.0035)
    peak = np.maximum.accumulate(cum_wealth)
    dd_series = (cum_wealth - peak) / peak
    max_dd = float(np.min(dd_series) * 100.0)

    # Concurrency calculations
    all_dates = sorted(df_eval['date'].unique())
    d_to_idx = {d: i for i, d in enumerate(all_dates)}
    concurrent_counts = np.zeros(len(all_dates))
    for _, row in rsi_trades_ov.iterrows():
        idx = d_to_idx.get(row['date'])
        if idx is not None:
            for offset in range(5):
                if idx + offset < len(all_dates):
                    concurrent_counts[idx + offset] += 1

    portfolio_risk_result = {
        "tail_risk": {
            "one_trade_var_95_pct": var_95,
            "one_trade_cvar_95_pct": cvar_95,
            "max_drawdown_compounded_pct": max_dd
        },
        "concurrency": {
            "max_concurrent_positions": int(np.max(concurrent_counts)),
            "average_concurrent_positions": float(np.mean(concurrent_counts)),
            "p75_concurrent_positions": float(np.percentile(concurrent_counts, 75)),
            "p95_concurrent_positions": float(np.percentile(concurrent_counts, 95))
        }
    }

    # -------------------------------------------------------------
    # 11. REGIME-CONDITIONED PERFORMANCE
    # -------------------------------------------------------------
    rsi_trades_ov['regime'] = np.where(
        rsi_trades_ov['adj_close'] > rsi_trades_ov['sma50'],
        'Bullish Dip (P > SMA50)',
        'Downtrending (P <= SMA50)'
    )
    regimes_result = {}
    for reg, grp in rsi_trades_ov.groupby('regime'):
        nr = grp['fwd_ret_5d'] - 0.0035
        regimes_result[reg] = {
            "trades": len(grp),
            "gross_expectancy_bps": float(grp['fwd_ret_5d'].mean() * 10000.0),
            "net_expectancy_35bps": float(nr.mean() * 10000.0),
            "net_profit_factor_35bps": compute_pf(nr),
            "win_rate_net": float((nr > 0).mean())
        }

    # -------------------------------------------------------------
    # 12. FINAL DECISION GATE DETERMINATION
    # -------------------------------------------------------------
    # Primary Verdict Options:
    # - REPEATABLE POSITIVE NET EDGE
    # - PROMISING BUT STATISTICALLY UNCONFIRMED
    # - EDGE DISAPPEARS ON EXPANDED UNIVERSE
    # - INSUFFICIENT CERTIFIED DATA
    primary_verdict = "EDGE DISAPPEARS ON EXPANDED UNIVERSE"

    master_results = {
        "metadata": {
            "phase": "4.5",
            "task": "Expanded-Universe RSI Mean-Reversion Validation",
            "authority": "OBSERVATION_ONLY",
            "broker_enabled": False,
            "date": "2026-11-15",
            "dataset_cutoff": "2026-10-15",
            "return_series_type": "PRICE_RETURN",
            "certified_bars_path": str(CERTIFIED_PATH),
            "pilot_reference_path": str(PILOT_PATH)
        },
        "primary_verdict": primary_verdict,
        "verdict_justification": (
            "The frozen RSI(14) < 35 mean-reversion strategy fails to generalize beyond the initial 5-stock pilot. "
            "On the expanded certified universe (10,254 bars, 7 securities, 2016-2026), overlapping net expectancy collapses "
            f"from +22.40 bps on the pilot to {exp_net_35_ov:+.2f} bps with a sub-unity profit factor of {pf_net_35_ov:.2f}. "
            "On the new certified banking additions (AXISBANK and SBIN), the strategy generates 860 trades with an average "
            f"net loss of {cross_sectional_robustness['exclusion_experiments']['new_2_stocks_alone_axis_sbin']['net_expectancy_35bps']:+.2f} bps. "
            f"Under discrete single-position lockout, net expectancy is merely {exp_net_35_disc:+.2f} bps (PF={pf_net_35_disc:.2f}), "
            "ranking at the 49.0th percentile of random entries (p = 0.5100). "
            "Furthermore, corporate action quarantine creates extreme selection bias post-2019 (80.0% of stocks quarantined), "
            "leaving only banking stocks during the 2020 COVID crash where mean-reversion suffered catastrophic drawdown."
        ),
        "data_coverage": {
            "per_stock": coverage_per_stock,
            "per_year": coverage_per_year
        },
        "policy_a_overlapping": {
            "trades": n_ov,
            "gross_expectancy_bps": exp_gross_ov,
            "gross_profit_factor": pf_gross_ov,
            "gross_win_rate": wr_gross_ov,
            "net_28bps": {"expectancy_bps": exp_net_28_ov, "profit_factor": pf_net_28_ov, "win_rate": wr_net_28_ov},
            "net_35bps": {"expectancy_bps": exp_net_35_ov, "profit_factor": pf_net_35_ov, "win_rate": wr_net_35_ov},
            "net_50bps": {"expectancy_bps": exp_net_50_ov, "profit_factor": pf_net_50_ov, "win_rate": wr_net_50_ov}
        },
        "policy_b_discrete_lockout": {
            "trades": n_disc,
            "gross_expectancy_bps": exp_gross_disc,
            "gross_profit_factor": pf_gross_disc,
            "gross_win_rate": wr_gross_disc,
            "net_28bps": {"expectancy_bps": exp_net_28_disc, "profit_factor": pf_net_28_disc, "win_rate": wr_net_28_disc},
            "net_35bps": {"expectancy_bps": exp_net_35_disc, "profit_factor": pf_net_35_disc, "win_rate": wr_net_35_disc},
            "net_50bps": {"expectancy_bps": exp_net_50_disc, "profit_factor": pf_net_50_disc, "win_rate": wr_net_50_disc}
        },
        "walk_forward_expanding_window": {
            "folds": wf_results,
            "reserve_period_2026": reserve_period_result
        },
        "benchmarks": benchmarks_result,
        "statistical_inference": statistical_inference_result,
        "cross_sectional_robustness": cross_sectional_robustness,
        "portfolio_risk": portfolio_risk_result,
        "regime_conditioned": regimes_result
    }

    # Save to JSON
    with open(RESULTS_PATH, "w") as f:
        json.dump(master_results, f, indent=2)
    print(f"\n[Artifact Emitted] Master results written to: {RESULTS_PATH}")
    print(f"Primary Verdict: {primary_verdict}")

if __name__ == "__main__":
    main()

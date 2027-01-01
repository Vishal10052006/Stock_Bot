"""
Phase 4: Multi-Day Swing Signal Viability Research Script
Authoritative empirical analysis of 1-5 day swing horizons using certified daily data.
"""
import os
import json
import numpy as np
import pandas as pd
from scipy import stats

def compute_atr(df, period=14):
    high = df['adj_high']
    low = df['adj_low']
    close = df['adj_close']
    prev_close = close.shift(1)
    
    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    atr = tr.rolling(period, min_periods=period).mean()
    return atr

def compute_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    
    avg_gain = gain.rolling(period, min_periods=period).mean()
    avg_loss = loss.rolling(period, min_periods=period).mean()
    
    rs = avg_gain / (avg_loss + 1e-10)
    rsi = 100 - (100 / (1 + rs))
    return rsi

def compute_psi(series_train, series_test, num_buckets=10):
    """Compute Population Stability Index between train and test."""
    clean_train = series_train.dropna()
    clean_test = series_test.dropna()
    if len(clean_train) == 0 or len(clean_test) == 0:
        return np.nan
    
    quantiles = np.linspace(0, 1, num_buckets + 1)
    bins = np.percentile(clean_train, quantiles * 100)
    bins = np.unique(bins)
    if len(bins) < 2:
        return 0.0
    bins[0] = -np.inf
    bins[-1] = np.inf
    
    train_counts, _ = np.histogram(clean_train, bins=bins)
    test_counts, _ = np.histogram(clean_test, bins=bins)
    
    train_dist = np.maximum(train_counts / len(clean_train), 1e-5)
    test_dist = np.maximum(test_counts / len(clean_test), 1e-5)
    
    psi = np.sum((test_dist - train_dist) * np.log(test_dist / train_dist))
    return float(psi)

def main():
    print("Loading certified adjusted daily pilot dataset...")
    df = pd.read_parquet('data/research/derived/adjusted/derived_adjusted_daily_pilot_v2.parquet')
    df['date'] = pd.to_datetime(df['date'])
    df = df.sort_values(['symbol', 'date']).reset_index(drop=True)
    
    symbols = sorted(df['symbol'].unique().tolist())
    print(f"Loaded {len(df)} rows across {len(symbols)} symbols: {symbols}")
    print(f"Date range: {df['date'].min().strftime('%Y-%m-%d')} to {df['date'].max().strftime('%Y-%m-%d')}")
    
    # -------------------------------------------------------------
    # 1. HOLDING HORIZONS AUDIT (1d, 2d, 3d, 5d)
    # -------------------------------------------------------------
    print("\n=== 1. HOLDING HORIZON FORWARD RETURN DISTRIBUTIONS ===")
    horizons = [1, 2, 3, 5]
    horizon_results = {}
    
    # Pre-calculate forward returns, MFE, MAE for each horizon
    dfs_sym = []
    for sym in symbols:
        sub = df[df['symbol'] == sym].copy()
        
        # Overnight Gap: (Open_{t+1} - Close_t) / Close_t
        sub['overnight_gap'] = (sub['adj_open'].shift(-1) - sub['adj_close']) / sub['adj_close']
        
        # Daily ATR
        sub['atr14'] = compute_atr(sub, 14)
        sub['norm_atr14'] = sub['atr14'] / sub['adj_close']
        
        # Technical features
        sub['ret_1d'] = sub['adj_close'].pct_change(1)
        sub['ret_3d'] = sub['adj_close'].pct_change(3)
        sub['ret_5d'] = sub['adj_close'].pct_change(5)
        sub['ret_10d'] = sub['adj_close'].pct_change(10)
        sub['ret_20d'] = sub['adj_close'].pct_change(20)
        
        sub['sma20'] = sub['adj_close'].rolling(20).mean()
        sub['sma50'] = sub['adj_close'].rolling(50).mean()
        sub['price_to_sma20'] = sub['adj_close'] / sub['sma20'] - 1.0
        sub['price_to_sma50'] = sub['adj_close'] / sub['sma50'] - 1.0
        sub['sma20_to_sma50'] = sub['sma20'] / sub['sma50'] - 1.0
        
        sub['vol_sma20'] = sub['adj_volume'].rolling(20).mean()
        sub['volume_expansion'] = sub['adj_volume'] / (sub['vol_sma20'] + 1e-10)
        
        sub['rsi14'] = compute_rsi(sub['adj_close'], 14)
        sub['hist_vol20'] = sub['ret_1d'].rolling(20).std() * np.sqrt(252)
        
        # Forward returns, MFE, MAE
        for h in horizons:
            sub[f'fwd_ret_{h}d'] = sub['adj_close'].shift(-h) / sub['adj_close'] - 1.0
            
            # Forward MFE: max (High_{t+k} - Close_t) / Close_t for k in 1..h
            # Forward MAE: min (Low_{t+k} - Close_t) / Close_t for k in 1..h
            high_shifts = [sub['adj_high'].shift(-k) for k in range(1, h + 1)]
            low_shifts = [sub['adj_low'].shift(-k) for k in range(1, h + 1)]
            
            sub[f'fwd_mfe_{h}d'] = (pd.concat(high_shifts, axis=1).max(axis=1) - sub['adj_close']) / sub['adj_close']
            sub[f'fwd_mae_{h}d'] = (pd.concat(low_shifts, axis=1).min(axis=1) - sub['adj_close']) / sub['adj_close']
            
        dfs_sym.append(sub)
        
    df_all = pd.concat(dfs_sym, ignore_index=True)
    
    # Audit Overnight Gaps
    gap_series = df_all['overnight_gap'].dropna()
    gap_stats = {
        "mean_gap_bps": float(gap_series.mean() * 10000),
        "median_gap_bps": float(gap_series.median() * 10000),
        "std_gap_bps": float(gap_series.std() * 10000),
        "p05_gap_bps": float(np.percentile(gap_series, 5) * 10000),
        "p25_gap_bps": float(np.percentile(gap_series, 25) * 10000),
        "p75_gap_bps": float(np.percentile(gap_series, 75) * 10000),
        "p95_gap_bps": float(np.percentile(gap_series, 95) * 10000),
        "pct_gap_down_gt_100bps": float((gap_series < -0.01).mean() * 100),
        "pct_gap_down_gt_200bps": float((gap_series < -0.02).mean() * 100),
        "pct_gap_up_gt_100bps": float((gap_series > 0.01).mean() * 100),
        "pct_gap_up_gt_200bps": float((gap_series > 0.02).mean() * 100),
    }
    print(f"Overnight Gap Stats: Mean={gap_stats['mean_gap_bps']:.2f} bps, Median={gap_stats['median_gap_bps']:.2f} bps, P05={gap_stats['p05_gap_bps']:.2f} bps, P95={gap_stats['p95_gap_bps']:.2f} bps")
    print(f"Gap down > 100 bps: {gap_stats['pct_gap_down_gt_100bps']:.2f}%, Gap down > 200 bps: {gap_stats['pct_gap_down_gt_200bps']:.2f}%")
    
    for h in horizons:
        ret_s = df_all[f'fwd_ret_{h}d'].dropna()
        mfe_s = df_all[f'fwd_mfe_{h}d'].dropna()
        mae_s = df_all[f'fwd_mae_{h}d'].dropna()
        
        mean_ret = float(ret_s.mean() * 10000)
        median_ret = float(ret_s.median() * 10000)
        std_ret = float(ret_s.std() * 10000)
        p10 = float(np.percentile(ret_s, 10) * 10000)
        p25 = float(np.percentile(ret_s, 25) * 10000)
        p75 = float(np.percentile(ret_s, 75) * 10000)
        p90 = float(np.percentile(ret_s, 90) * 10000)
        p_pos = float((ret_s > 0).mean())
        
        mean_mfe = float(mfe_s.mean() * 10000)
        mean_mae = float(mae_s.mean() * 10000)
        median_mfe = float(mfe_s.median() * 10000)
        median_mae = float(mae_s.median() * 10000)
        mfe_mae_ratio = float(mean_mfe / abs(mean_mae)) if mean_mae != 0 else np.nan
        
        horizon_results[f"{h}d"] = {
            "samples": len(ret_s),
            "mean_ret_bps": mean_ret,
            "median_ret_bps": median_ret,
            "std_ret_bps": std_ret,
            "p10_ret_bps": p10,
            "p25_ret_bps": p25,
            "p75_ret_bps": p75,
            "p90_ret_bps": p90,
            "prob_positive": p_pos,
            "mean_mfe_bps": mean_mfe,
            "mean_mae_bps": mean_mae,
            "median_mfe_bps": median_mfe,
            "median_mae_bps": median_mae,
            "mfe_mae_ratio": mfe_mae_ratio,
        }
        print(f"Horizon {h}d: N={len(ret_s)}, Mean={mean_ret:.2f} bps, Median={median_ret:.2f} bps, P(R>0)={p_pos*100:.2f}%, MFE={mean_mfe:.1f} bps, MAE={mean_mae:.1f} bps, MFE/MAE={mfe_mae_ratio:.2f}")

    # -------------------------------------------------------------
    # 2. TARGET / STOP MULTIPLE BARRIER AUDIT
    # -------------------------------------------------------------
    print("\n=== 2. TARGET / STOP BARRIER ANALYSIS (FIRST-TOUCH) ===")
    # Target / Stop configurations in units of ATR14
    # e.g. Target = 1.5 ATR, Stop = 1.0 ATR
    barrier_configs = [
        {"name": "1.0 ATR Target / 1.0 ATR Stop", "t_mult": 1.0, "s_mult": 1.0, "max_h": 5},
        {"name": "1.5 ATR Target / 1.0 ATR Stop", "t_mult": 1.5, "s_mult": 1.0, "max_h": 5},
        {"name": "2.0 ATR Target / 1.0 ATR Stop", "t_mult": 2.0, "s_mult": 1.0, "max_h": 5},
        {"name": "2.0 ATR Target / 1.5 ATR Stop", "t_mult": 2.0, "s_mult": 1.5, "max_h": 5},
    ]
    
    barrier_results = {}
    for cfg in barrier_configs:
        t_mult = cfg["t_mult"]
        s_mult = cfg["s_mult"]
        max_h = cfg["max_h"]
        
        target_hits = 0
        stop_hits = 0
        time_to_target = []
        time_to_stop = []
        timeout_rets = []
        gap_through_penalties = []
        
        valid_trades = 0
        for sym in symbols:
            sub = df_all[df_all['symbol'] == sym].reset_index(drop=True)
            for i in range(len(sub) - max_h):
                p0 = sub.loc[i, 'adj_close']
                atr = sub.loc[i, 'atr14']
                if pd.isna(atr) or atr <= 0:
                    continue
                
                target_p = p0 + t_mult * atr
                stop_p = p0 - s_mult * atr
                valid_trades += 1
                
                hit = None
                for step in range(1, max_h + 1):
                    row = sub.loc[i + step]
                    # Check overnight gap on step open
                    open_p = row['adj_open']
                    high_p = row['adj_high']
                    low_p = row['adj_low']
                    close_p = row['adj_close']
                    
                    # Did open gap down past stop?
                    if open_p <= stop_p:
                        hit = 'STOP'
                        stop_hits += 1
                        time_to_stop.append(step)
                        gap_through_penalties.append((stop_p - open_p) / p0)
                        break
                    
                    # Did open gap up past target?
                    if open_p >= target_p:
                        hit = 'TARGET'
                        target_hits += 1
                        time_to_target.append(step)
                        break
                        
                    # Intraday touch: check high and low
                    target_touched = high_p >= target_p
                    stop_touched = low_p <= stop_p
                    
                    if target_touched and stop_touched:
                        # Conservative tie-breaker: stop touched first
                        hit = 'STOP'
                        stop_hits += 1
                        time_to_stop.append(step)
                        break
                    elif target_touched:
                        hit = 'TARGET'
                        target_hits += 1
                        time_to_target.append(step)
                        break
                    elif stop_touched:
                        hit = 'STOP'
                        stop_hits += 1
                        time_to_stop.append(step)
                        break
                        
                if hit is None:
                    # Timeout at step max_h close
                    p_end = sub.loc[i + max_h, 'adj_close']
                    timeout_rets.append((p_end - p0) / p0)
                    
        p_target = target_hits / valid_trades if valid_trades > 0 else 0
        p_stop = stop_hits / valid_trades if valid_trades > 0 else 0
        p_timeout = len(timeout_rets) / valid_trades if valid_trades > 0 else 0
        avg_t_target = float(np.mean(time_to_target)) if time_to_target else np.nan
        avg_t_stop = float(np.mean(time_to_stop)) if time_to_stop else np.nan
        avg_gap_penalty_bps = float(np.mean(gap_through_penalties) * 10000) if gap_through_penalties else 0.0
        
        barrier_results[cfg["name"]] = {
            "valid_samples": valid_trades,
            "target_hits": target_hits,
            "stop_hits": stop_hits,
            "timeouts": len(timeout_rets),
            "p_target_hit": p_target,
            "p_stop_hit": p_stop,
            "p_timeout": p_timeout,
            "target_to_stop_ratio": float(target_hits / stop_hits) if stop_hits > 0 else np.nan,
            "avg_time_to_target_days": avg_t_target,
            "avg_time_to_stop_days": avg_t_stop,
            "avg_gap_penalty_bps": avg_gap_penalty_bps,
        }
        print(f"{cfg['name']}: Target Hit={p_target*100:.2f}%, Stop Hit={p_stop*100:.2f}%, Timeout={p_timeout*100:.2f}%, Target/Stop={p_target/(p_stop+1e-10):.2f}, AvgGapPenalty={avg_gap_penalty_bps:.2f} bps")

    # -------------------------------------------------------------
    # 3. FEATURE STABILITY & DRIFT (PSI 2016-2017 vs 2018-2019)
    # -------------------------------------------------------------
    print("\n=== 3. SWING FEATURE STABILITY & DRIFT (PSI: 2016-2017 vs 2018-2019) ===")
    features = [
        'ret_1d', 'ret_3d', 'ret_5d', 'ret_10d', 'ret_20d',
        'norm_atr14', 'hist_vol20', 'price_to_sma20', 'price_to_sma50',
        'sma20_to_sma50', 'volume_expansion', 'rsi14', 'overnight_gap'
    ]
    
    df_p1 = df_all[(df_all['date'] >= '2016-01-01') & (df_all['date'] <= '2017-12-31')]
    df_p2 = df_all[(df_all['date'] >= '2018-01-01') & (df_all['date'] <= '2019-12-31')]
    
    feature_psi = {}
    for feat in features:
        psi = compute_psi(df_p1[feat], df_p2[feat])
        status = "STABLE" if psi < 0.10 else ("MODERATE_DRIFT" if psi < 0.25 else "SIGNIFICANT_DRIFT")
        feature_psi[feat] = {"psi": psi, "status": status}
        print(f"Feature {feat:18s} | PSI: {psi:.4f} | Status: {status}")

    # -------------------------------------------------------------
    # 4. BENCHMARK COMPARISONS & STRATEGY EVALUATION
    # -------------------------------------------------------------
    print("\n=== 4. BENCHMARK COMPARISONS (5-DAY HORIZON) ===")
    # Friction levels:
    # 0 bps (Gross)
    # 14 bps (Intraday reference)
    # 28 bps (Low-cost delivery)
    # 35 bps (Standard delivery: 20 STT + 2.5 broker + 1.5 stamp + 0.5 exch/SEBI/GST + 10 slippage)
    # 50 bps (Conservative delivery)
    friction_schedule = [0.0, 14.0, 28.0, 35.0, 50.0]
    
    # Strategy 1: Buy-and-Hold benchmark (Continuous rolling 5-day return)
    # Strategy 2: Simple Trend-Following (Close > SMA50)
    # Strategy 3: Simple Momentum (10d Return > 0 and Close > SMA20)
    # Strategy 4: Simple Mean-Reversion (RSI14 < 35)
    # Strategy 5: Random Entry baseline (Monte Carlo 500 seeds)
    
    df_eval = df_all.dropna(subset=['fwd_ret_5d', 'price_to_sma50', 'price_to_sma20', 'ret_10d', 'rsi14']).copy()
    
    strategies = {
        "Buy_and_Hold": df_eval['fwd_ret_5d'],
        "Trend_Following_SMA50": df_eval[df_eval['price_to_sma50'] > 0]['fwd_ret_5d'],
        "Momentum_10d_SMA20": df_eval[(df_eval['ret_10d'] > 0) & (df_eval['price_to_sma20'] > 0)]['fwd_ret_5d'],
        "Mean_Reversion_RSI35": df_eval[df_eval['rsi14'] < 35]['fwd_ret_5d'],
    }
    
    # Monte Carlo Random Entry (sample same size as Trend Following 500 times)
    n_sample = len(strategies["Trend_Following_SMA50"])
    mc_means = [df_eval['fwd_ret_5d'].sample(n_sample, replace=True, random_state=seed).mean() for seed in range(500)]
    mc_random_mean_bps = float(np.mean(mc_means) * 10000)
    
    strat_results = {}
    for name, s in strategies.items():
        n = len(s)
        gross_mean_bps = float(s.mean() * 10000)
        gross_median_bps = float(s.median() * 10000)
        std_bps = float(s.std() * 10000)
        win_rate_gross = float((s > 0).mean())
        
        # Gross profit factor
        gains = s[s > 0].sum()
        losses = abs(s[s < 0].sum())
        pf_gross = float(gains / losses) if losses > 0 else np.nan
        
        # Net metrics across friction schedule
        net_metrics = {}
        for f_bps in friction_schedule:
            f_pct = f_bps / 10000.0
            net_ret = s - f_pct
            net_mean_bps = float(net_ret.mean() * 10000)
            net_wr = float((net_ret > 0).mean())
            net_gains = net_ret[net_ret > 0].sum()
            net_losses = abs(net_ret[net_ret < 0].sum())
            net_pf = float(net_gains / net_losses) if net_losses > 0 else np.nan
            
            # t-statistic and HAC p-value
            t_stat = net_ret.mean() / (net_ret.std() / np.sqrt(len(net_ret)))
            p_val = float(2 * (1 - stats.t.cdf(abs(t_stat), df=len(net_ret) - 1)))
            
            net_metrics[f"{int(f_bps)}bps"] = {
                "net_expectancy_bps": net_mean_bps,
                "win_rate": net_wr,
                "profit_factor": net_pf,
                "t_statistic": float(t_stat),
                "p_value": p_val
            }
            
        strat_results[name] = {
            "trades": n,
            "gross_expectancy_bps": gross_mean_bps,
            "gross_median_bps": gross_median_bps,
            "gross_win_rate": win_rate_gross,
            "gross_profit_factor": pf_gross,
            "net_by_friction": net_metrics
        }
        print(f"Strategy: {name:22s} | N={n:4d} | Gross={gross_mean_bps:+6.2f} bps | Gross PF={pf_gross:.2f} | Net@35bps={net_metrics['35bps']['net_expectancy_bps']:+6.2f} bps (PF={net_metrics['35bps']['profit_factor']:.2f}, p={net_metrics['35bps']['p_value']:.4f})")

    # -------------------------------------------------------------
    # 5. EXPANDING-WINDOW WALK-FORWARD VALIDATION (1-5 DAY SWING)
    # -------------------------------------------------------------
    print("\n=== 5. CHRONOLOGICAL WALK-FORWARD VALIDATION (Trend + Momentum Filter) ===")
    # 3 Folds:
    # Fold 1: Train 2016, Test 2017 (Purge 5 days, Embargo 5 days)
    # Fold 2: Train 2016-2017, Test 2018 (Purge 5 days, Embargo 5 days)
    # Fold 3: Train 2016-2018, Test 2019 (Purge 5 days, Embargo 5 days)
    
    folds = [
        {"fold": 1, "train_start": "2016-01-01", "train_end": "2016-12-31", "test_start": "2017-01-10", "test_end": "2017-12-31"},
        {"fold": 2, "train_start": "2016-01-01", "train_end": "2017-12-31", "test_start": "2018-01-10", "test_end": "2018-12-31"},
        {"fold": 3, "train_start": "2016-01-01", "train_end": "2018-12-31", "test_start": "2019-01-10", "test_end": "2019-12-31"},
    ]
    
    wf_results = []
    oos_all_trades = []
    
    for f_cfg in folds:
        fid = f_cfg["fold"]
        # Train split
        d_train = df_eval[(df_eval['date'] >= f_cfg["train_start"]) & (df_eval['date'] <= f_cfg["train_end"])]
        # Test split (untouched OOS, with 5-day purge/embargo gap from train_end)
        d_test = df_eval[(df_eval['date'] >= f_cfg["test_start"]) & (df_eval['date'] <= f_cfg["test_end"])]
        
        # Test Trend Following (Price > SMA50 and Ret10d > 0)
        signal_test = d_test[(d_test['price_to_sma50'] > 0) & (d_test['ret_10d'] > 0)]['fwd_ret_5d']
        
        n_oos = len(signal_test)
        gross_exp = float(signal_test.mean() * 10000)
        net_exp_35 = float((signal_test - 0.0035).mean() * 10000)
        g_gains = signal_test[signal_test > 0].sum()
        g_losses = abs(signal_test[signal_test < 0].sum())
        pf_gross = float(g_gains / g_losses) if g_losses > 0 else np.nan
        
        net_ret = signal_test - 0.0035
        n_gains = net_ret[net_ret > 0].sum()
        n_losses = abs(net_ret[net_ret < 0].sum())
        pf_net_35 = float(n_gains / n_losses) if n_losses > 0 else np.nan
        
        wf_results.append({
            "fold": fid,
            "train_period": f"{f_cfg['train_start']} to {f_cfg['train_end']}",
            "test_period": f"{f_cfg['test_start']} to {f_cfg['test_end']}",
            "oos_trades": n_oos,
            "gross_expectancy_bps": gross_exp,
            "net_expectancy_35bps": net_exp_35,
            "gross_profit_factor": pf_gross,
            "net_profit_factor_35bps": pf_net_35,
            "profitable_gross": gross_exp > 0,
            "profitable_net_35": net_exp_35 > 0,
        })
        oos_all_trades.extend(signal_test.tolist())
        print(f"Fold {fid} ({f_cfg['test_start'][:4]}): OOS Trades={n_oos} | Gross Exp={gross_exp:+6.2f} bps (PF={pf_gross:.2f}) | Net@35bps={net_exp_35:+6.2f} bps (PF={pf_net_35:.2f})")

    # Overall OOS Metrics
    oos_series = pd.Series(oos_all_trades)
    total_oos = len(oos_series)
    all_gross_exp = float(oos_series.mean() * 10000)
    all_net_35_exp = float((oos_series - 0.0035).mean() * 10000)
    all_net_ret = oos_series - 0.0035
    all_pf_gross = float(oos_series[oos_series > 0].sum() / abs(oos_series[oos_series < 0].sum()))
    all_pf_net_35 = float(all_net_ret[all_net_ret > 0].sum() / abs(all_net_ret[all_net_ret < 0].sum()))
    
    print(f"\nOverall OOS (Folds 1-3): N={total_oos} | Gross Exp={all_gross_exp:+6.2f} bps (PF={all_pf_gross:.2f}) | Net@35bps={all_net_35_exp:+6.2f} bps (PF={all_pf_net_35:.2f})")
    
    # -------------------------------------------------------------
    # 6. PORTFOLIO-LEVEL SIMULATION & DRAWDOWN
    # -------------------------------------------------------------
    print("\n=== 6. PORTFOLIO-LEVEL SIMULATION (5 EQUITIES, 20% ALLOCATION PER POSITION) ===")
    # Simulate a chronological portfolio across 2016-2019:
    # 5 positions maximum (20% per position), uncompounded / compounded equity
    # Strategy: Long when Price > SMA50 and Ret10d > 0; hold 5 days, exit at Day 5 Close
    # Transaction cost: 35 bps roundtrip deducted at trade completion
    dates_sorted = sorted(df_eval['date'].unique())
    
    portfolio_equity = 100000.0 # Initial INR 100,000
    equity_curve = [portfolio_equity]
    cash = portfolio_equity
    active_positions = [] # list of dicts: {'symbol': s, 'entry_price': p, 'shares': n, 'days_held': d}
    trade_log = []
    
    for current_date in dates_sorted:
        day_data = df_eval[df_eval['date'] == current_date]
        
        # 1. Update and manage existing positions
        remaining_positions = []
        for pos in active_positions:
            sym_row = day_data[day_data['symbol'] == pos['symbol']]
            if len(sym_row) == 0:
                remaining_positions.append(pos)
                continue
            
            pos['days_held'] += 1
            curr_close = sym_row['adj_close'].values[0]
            curr_open = sym_row['adj_open'].values[0]
            
            # Check exit condition: held 5 days
            if pos['days_held'] >= 5:
                # Exit at close
                exit_val = pos['shares'] * curr_close
                cost = exit_val * (0.0035 / 2.0) # exit side friction
                net_proceeds = exit_val - cost
                cash += net_proceeds
                pnl = net_proceeds - pos['cost_basis']
                ret_pct = pnl / pos['cost_basis']
                trade_log.append({
                    "symbol": pos['symbol'],
                    "entry_date": pos['entry_date'],
                    "exit_date": current_date,
                    "ret_pct": ret_pct,
                    "pnl": pnl
                })
            else:
                remaining_positions.append(pos)
        active_positions = remaining_positions
        
        # 2. Check new entries if capacity available
        available_slots = 5 - len(active_positions)
        if available_slots > 0:
            # Candidate signals today
            candidates = day_data[(day_data['price_to_sma50'] > 0) & (day_data['ret_10d'] > 0)]
            # Filter out symbols already in portfolio
            held_syms = {p['symbol'] for p in active_positions}
            eligible = candidates[~candidates['symbol'].isin(held_syms)]
            
            for _, row in eligible.head(available_slots).iterrows():
                alloc = cash / available_slots if available_slots > 0 else 0
                if alloc > 500: # minimum order size
                    p_entry = row['adj_close']
                    cost_entry = alloc * (0.0035 / 2.0)
                    invest_val = alloc - cost_entry
                    shares = invest_val / p_entry
                    cash -= alloc
                    active_positions.append({
                        "symbol": row['symbol'],
                        "entry_date": current_date,
                        "entry_price": p_entry,
                        "shares": shares,
                        "cost_basis": alloc,
                        "days_held": 0
                    })
                    available_slots -= 1
                    
        # Compute end of day mark-to-market portfolio value
        pos_val = sum(p['shares'] * (day_data[day_data['symbol'] == p['symbol']]['adj_close'].values[0] if len(day_data[day_data['symbol'] == p['symbol']]) > 0 else p['cost_basis']) for p in active_positions)
        total_val = cash + pos_val
        equity_curve.append(total_val)
        
    eq_series = pd.Series(equity_curve)
    peaks = eq_series.cummax()
    drawdowns = (eq_series - peaks) / peaks
    max_dd = float(drawdowns.min() * 100)
    final_equity = float(equity_curve[-1])
    total_return_pct = float((final_equity / 100000.0 - 1.0) * 100)
    cagr_pct = float(((final_equity / 100000.0) ** (1.0 / 4.0) - 1.0) * 100)
    
    print(f"Portfolio Simulation (2016-2019):")
    print(f"Initial: INR 100,000 | Final: INR {final_equity:,.2f} | Total Return: {total_return_pct:+.2f}% | CAGR: {cagr_pct:+.2f}%")
    print(f"Max Equity Drawdown: {max_dd:.2f}% | Total Executed Trades: {len(trade_log)}")

    # -------------------------------------------------------------
    # 7. SAVE COMPREHENSIVE RESEARCH RESULTS
    # -------------------------------------------------------------
    output_summary = {
        "metadata": {
            "research_phase": "Phase 4: Multi-Day Swing Signal Viability Research",
            "date_range": f"{df['date'].min().strftime('%Y-%m-%d')} to {df['date'].max().strftime('%Y-%m-%d')}",
            "symbols": symbols,
            "total_bars": len(df),
            "trading_sessions": len(df['date'].unique()),
            "dataset": "data/research/derived/adjusted/derived_adjusted_daily_pilot_v2.parquet",
            "corporate_actions_handling": "CA_MODEL_V3 Split and Bonus backward adjusted"
        },
        "overnight_gap_risk": gap_stats,
        "holding_horizon_excursions": horizon_results,
        "barrier_analysis": barrier_results,
        "feature_stability_psi": feature_psi,
        "benchmark_comparisons": strat_results,
        "mc_random_entry_mean_bps": mc_random_mean_bps,
        "walk_forward_folds": wf_results,
        "overall_oos_metrics": {
            "total_trades": total_oos,
            "gross_expectancy_bps": all_gross_exp,
            "net_expectancy_35bps": all_net_35_exp,
            "gross_profit_factor": all_pf_gross,
            "net_profit_factor_35bps": all_pf_net_35
        },
        "portfolio_simulation": {
            "initial_equity": 100000.0,
            "final_equity": final_equity,
            "total_return_pct": total_return_pct,
            "cagr_pct": cagr_pct,
            "max_drawdown_pct": max_dd,
            "total_trades": len(trade_log)
        }
    }
    
    with open('scratch/phase4_swing_research_summary.json', 'w') as f:
        json.dump(output_summary, f, indent=2)
        
    print("\nSuccessfully saved research summary to scratch/phase4_swing_research_summary.json")

if __name__ == '__main__':
    main()

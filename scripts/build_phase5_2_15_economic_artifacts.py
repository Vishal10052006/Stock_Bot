#!/usr/bin/env python3
"""
Phase 5.2.15: Model-to-Strategy Economic Validation & Artifact Generation.

Generates:
1. docs/PHASE5_2_15_CANDIDATE_STRATEGY_RESULTS.csv
2. docs/PHASE5_2_15_TRADE_LEVEL_LEDGER.csv
3. docs/PHASE5_2_15_COHORT_STRATEGY_PERFORMANCE.csv
4. docs/PHASE5_2_15_SYMBOL_SECTOR_EXPOSURE.csv
5. docs/PHASE5_2_15_BENCHMARK_COMPARISON.csv
"""

import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import spearmanr

REPO_ROOT = Path(__file__).resolve().parents[1]
PRED_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_prediction_ledger.parquet"
OUTCOME_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_outcome_ledger.parquet"
RAW_CHUNKS_DIR = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"
DOCS_DIR = REPO_ROOT / "docs"

TARGET_EQUITIES = [
    "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY",
    "ITC", "LT", "RELIANCE", "SBIN", "TCS"
]

SECTOR_MAP = {
    "AXISBANK": "Banking",
    "HDFCBANK": "Banking",
    "ICICIBANK": "Banking",
    "SBIN": "Banking",
    "INFY": "Information Technology",
    "TCS": "Information Technology",
    "RELIANCE": "Energy & Conglomerate",
    "BHARTIARTL": "Telecommunications",
    "ITC": "Consumer Goods (FMCG)",
    "LT": "Infrastructure & Capital Goods"
}

COHORT_DATES = [
    ("2026-10-19", "2026-10-27"),
    ("2026-10-21", "2026-10-28"),
    ("2026-10-22", "2026-10-29"),
    ("2026-10-23", "2026-10-30"),
    ("2026-10-26", "2026-11-02"),
    ("2026-10-27", "2026-11-03"),
]

def load_nifty_returns():
    files = sorted(RAW_CHUNKS_DIR.glob("NIFTY_50_chunk_*.json"))
    candles = []
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        candles.extend(data.get("data", {}).get("candles", []))
    candles.sort(key=lambda x: x[0])
    seen = set()
    dedup = []
    for c in candles:
        if c[0] not in seen:
            seen.add(c[0])
            dedup.append(c)
    df = pd.DataFrame(dedup, columns=["ts", "open", "high", "low", "close", "vol", "oi"])
    df["date"] = df["ts"].str[:10]
    
    nifty_map = {}
    for entry_d, exit_d in COHORT_DATES:
        p_in = float(df[df["date"] == entry_d].iloc[-1]["close"])
        p_out = float(df[df["date"] == exit_d].iloc[-1]["close"])
        nifty_map[entry_d] = (p_out / p_in) - 1.0
    return nifty_map

def main():
    print("=" * 80)
    print("PHASE 5.2.15: ECONOMIC VALIDATION & TRADE-LEVEL SIMULATION")
    print("=" * 80)
    
    df_p = pd.read_parquet(PRED_PARQUET)
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    merged = df_o.merge(
        df_p[["prediction_id", "predicted_return", "predicted_direction", "predicted_downside_probability"]],
        on="prediction_id",
        suffixes=("", "_pred")
    )
    nifty_rets = load_nifty_returns()
    
    trade_ledger_rows = []
    
    # Define strategies to simulate
    # 1. Candidate 1 Top-1 Long
    # 2. Candidate 1 Top-2 Long
    # 3. Candidate 1 Top-3 Long
    # 4. Candidate 1 Top-2 vs Bot-2 Long-Short
    # 5. Candidate 2 Logistic Long-Only (dir > 0)
    # 6. Candidate 3 HistGBM Top-2 Long
    # 7. Candidate 4 Family E Top-2 Long
    # 8. Candidate 1 Top-2 + C5 Risk Filter (P_downside < 0.50)
    # 9. Benchmark Equal-Weight Universe
    # 10. Benchmark Random Top-2 (Seed 42)
    # 11. Benchmark NIFTY 50
    # 12. Benchmark Cash (No-Trade)
    
    np.random.seed(42)
    
    strategy_cohort_perf = {
        "Candidate_1_Ridge_Top1": [],
        "Candidate_1_Ridge_Top2": [],
        "Candidate_1_Ridge_Top3": [],
        "Candidate_1_Ridge_LongShort": [],
        "Candidate_2_Logistic_LongOnly": [],
        "Candidate_3_HistGBM_Top2": [],
        "Candidate_4_Family_E_Top2": [],
        "Candidate_1_Top2_C5_Filtered": [],
        "Benchmark_EqualWeight_Universe": [],
        "Benchmark_Random_Top2": [],
        "Benchmark_NIFTY_50": [],
        "Benchmark_Cash_NoTrade": []
    }
    
    for entry_d, exit_d in COHORT_DATES:
        c_sub = merged[merged["entry_timestamp"].str.startswith(entry_d)]
        
        # Candidate 1 ranking
        c1_sub = c_sub[c_sub["candidate_id"] == "Candidate_1_Ridge_5d"].sort_values("predicted_return", ascending=False)
        # Candidate 2
        c2_sub = c_sub[c_sub["candidate_id"] == "Candidate_2_Logistic_5d"]
        # Candidate 3
        c3_sub = c_sub[c_sub["candidate_id"] == "Candidate_3_HistGBM_5d"].sort_values("predicted_return", ascending=False)
        # Candidate 4
        c4_sub = c_sub[c_sub["candidate_id"] == "Candidate_4_Family_E_Rel_Strength"].sort_values("predicted_return", ascending=False)
        # Candidate 5
        c5_sub = c_sub[c_sub["candidate_id"] == "Candidate_5_Downside_Risk_Logistic"]
        safe_syms = set(c5_sub[c5_sub["predicted_downside_probability"] < 0.50]["symbol"])
        
        # --- Sim 1: C1 Top 1 ---
        t1 = c1_sub.iloc[:1]
        for r in t1.itertuples():
            trade_ledger_rows.append({
                "strategy_id": "Candidate_1_Ridge_Top1",
                "cohort_date": entry_d,
                "exit_date": exit_d,
                "symbol": r.symbol,
                "sector": SECTOR_MAP[r.symbol],
                "direction": "LONG",
                "weight": 1.0,
                "entry_price": r.entry_price,
                "exit_price": r.exit_price,
                "gross_return": r.gross_return,
                "transaction_friction": 0.00390,
                "net_return": r.net_return,
            })
        strategy_cohort_perf["Candidate_1_Ridge_Top1"].append({
            "cohort_date": entry_d, "gross": t1["gross_return"].mean(), "net": t1["net_return"].mean()
        })
        
        # --- Sim 2: C1 Top 2 ---
        t2 = c1_sub.iloc[:2]
        for r in t2.itertuples():
            trade_ledger_rows.append({
                "strategy_id": "Candidate_1_Ridge_Top2",
                "cohort_date": entry_d,
                "exit_date": exit_d,
                "symbol": r.symbol,
                "sector": SECTOR_MAP[r.symbol],
                "direction": "LONG",
                "weight": 0.5,
                "entry_price": r.entry_price,
                "exit_price": r.exit_price,
                "gross_return": r.gross_return,
                "transaction_friction": 0.00390,
                "net_return": r.net_return,
            })
        strategy_cohort_perf["Candidate_1_Ridge_Top2"].append({
            "cohort_date": entry_d, "gross": t2["gross_return"].mean(), "net": t2["net_return"].mean()
        })

        # --- Sim 3: C1 Top 3 ---
        t3 = c1_sub.iloc[:3]
        for r in t3.itertuples():
            trade_ledger_rows.append({
                "strategy_id": "Candidate_1_Ridge_Top3",
                "cohort_date": entry_d,
                "exit_date": exit_d,
                "symbol": r.symbol,
                "sector": SECTOR_MAP[r.symbol],
                "direction": "LONG",
                "weight": 0.333333,
                "entry_price": r.entry_price,
                "exit_price": r.exit_price,
                "gross_return": r.gross_return,
                "transaction_friction": 0.00390,
                "net_return": r.net_return,
            })
        strategy_cohort_perf["Candidate_1_Ridge_Top3"].append({
            "cohort_date": entry_d, "gross": t3["gross_return"].mean(), "net": t3["net_return"].mean()
        })

        # --- Sim 4: C1 Top 2 vs Bot 2 Long-Short ---
        b2 = c1_sub.iloc[-2:]
        t2_g = t2["gross_return"].mean()
        b2_g = b2["gross_return"].mean()
        # Long-Short spread gross = t2_g - b2_g
        # Friction: 39 bps on long, 39 bps on short, plus ~8 bps SLBM borrow fee = 86 bps total friction
        ls_gross = t2_g - b2_g
        ls_net = ls_gross - 0.00860
        strategy_cohort_perf["Candidate_1_Ridge_LongShort"].append({
            "cohort_date": entry_d, "gross": ls_gross, "net": ls_net
        })

        # --- Sim 5: C2 Logistic Long-Only ---
        c2_pos = c2_sub[c2_sub["predicted_direction"] > 0]
        if len(c2_pos) > 0:
            w = 1.0 / len(c2_pos)
            for r in c2_pos.itertuples():
                trade_ledger_rows.append({
                    "strategy_id": "Candidate_2_Logistic_LongOnly",
                    "cohort_date": entry_d,
                    "exit_date": exit_d,
                    "symbol": r.symbol,
                    "sector": SECTOR_MAP[r.symbol],
                    "direction": "LONG",
                    "weight": w,
                    "entry_price": r.entry_price,
                    "exit_price": r.exit_price,
                    "gross_return": r.gross_return,
                    "transaction_friction": 0.00390,
                    "net_return": r.net_return,
                })
            strategy_cohort_perf["Candidate_2_Logistic_LongOnly"].append({
                "cohort_date": entry_d, "gross": c2_pos["gross_return"].mean(), "net": c2_pos["net_return"].mean()
            })
        else:
            strategy_cohort_perf["Candidate_2_Logistic_LongOnly"].append({
                "cohort_date": entry_d, "gross": 0.0, "net": 0.0
            })

        # --- Sim 6: C3 HistGBM Top 2 ---
        t2_c3 = c3_sub.iloc[:2]
        for r in t2_c3.itertuples():
            trade_ledger_rows.append({
                "strategy_id": "Candidate_3_HistGBM_Top2",
                "cohort_date": entry_d,
                "exit_date": exit_d,
                "symbol": r.symbol,
                "sector": SECTOR_MAP[r.symbol],
                "direction": "LONG",
                "weight": 0.5,
                "entry_price": r.entry_price,
                "exit_price": r.exit_price,
                "gross_return": r.gross_return,
                "transaction_friction": 0.00390,
                "net_return": r.net_return,
            })
        strategy_cohort_perf["Candidate_3_HistGBM_Top2"].append({
            "cohort_date": entry_d, "gross": t2_c3["gross_return"].mean(), "net": t2_c3["net_return"].mean()
        })

        # --- Sim 7: C4 Family E Top 2 ---
        t2_c4 = c4_sub.iloc[:2]
        for r in t2_c4.itertuples():
            trade_ledger_rows.append({
                "strategy_id": "Candidate_4_Family_E_Top2",
                "cohort_date": entry_d,
                "exit_date": exit_d,
                "symbol": r.symbol,
                "sector": SECTOR_MAP[r.symbol],
                "direction": "LONG",
                "weight": 0.5,
                "entry_price": r.entry_price,
                "exit_price": r.exit_price,
                "gross_return": r.gross_return,
                "transaction_friction": 0.00390,
                "net_return": r.net_return,
            })
        strategy_cohort_perf["Candidate_4_Family_E_Top2"].append({
            "cohort_date": entry_d, "gross": t2_c4["gross_return"].mean(), "net": t2_c4["net_return"].mean()
        })

        # --- Sim 8: C1 Top 2 + C5 Filter ---
        t2_filtered = t2[t2["symbol"].isin(safe_syms)]
        if len(t2_filtered) > 0:
            w = 1.0 / len(t2_filtered)
            for r in t2_filtered.itertuples():
                trade_ledger_rows.append({
                    "strategy_id": "Candidate_1_Top2_C5_Filtered",
                    "cohort_date": entry_d,
                    "exit_date": exit_d,
                    "symbol": r.symbol,
                    "sector": SECTOR_MAP[r.symbol],
                    "direction": "LONG",
                    "weight": w,
                    "entry_price": r.entry_price,
                    "exit_price": r.exit_price,
                    "gross_return": r.gross_return,
                    "transaction_friction": 0.00390,
                    "net_return": r.net_return,
                })
            strategy_cohort_perf["Candidate_1_Top2_C5_Filtered"].append({
                "cohort_date": entry_d, "gross": t2_filtered["gross_return"].mean(), "net": t2_filtered["net_return"].mean()
            })
        else:
            strategy_cohort_perf["Candidate_1_Top2_C5_Filtered"].append({
                "cohort_date": entry_d, "gross": 0.0, "net": 0.0
            })

        # --- Sim 9: Benchmark Equal Weight Universe ---
        strategy_cohort_perf["Benchmark_EqualWeight_Universe"].append({
            "cohort_date": entry_d, "gross": c1_sub["gross_return"].mean(), "net": c1_sub["net_return"].mean()
        })

        # --- Sim 10: Benchmark Random Top-2 ---
        rand_idx = np.random.choice(len(c1_sub), 2, replace=False)
        rand_t2 = c1_sub.iloc[rand_idx]
        strategy_cohort_perf["Benchmark_Random_Top2"].append({
            "cohort_date": entry_d, "gross": rand_t2["gross_return"].mean(), "net": rand_t2["net_return"].mean()
        })

        # --- Sim 11: Benchmark NIFTY 50 ---
        n_ret = nifty_rets[entry_d]
        strategy_cohort_perf["Benchmark_NIFTY_50"].append({
            "cohort_date": entry_d, "gross": n_ret, "net": n_ret - 0.00390
        })

        # --- Sim 12: Benchmark Cash ---
        strategy_cohort_perf["Benchmark_Cash_NoTrade"].append({
            "cohort_date": entry_d, "gross": 0.0, "net": 0.0
        })

    # Export Trade-Level Ledger
    df_trades = pd.DataFrame(trade_ledger_rows)
    df_trades.to_csv(DOCS_DIR / "PHASE5_2_15_TRADE_LEVEL_LEDGER.csv", index=False)
    print(f"Generated {DOCS_DIR / 'PHASE5_2_15_TRADE_LEVEL_LEDGER.csv'} ({len(df_trades)} trade entries)")

    # Build Strategy Performance Summary
    results_rows = []
    for strat, perfs in strategy_cohort_perf.items():
        g_rets = [p["gross"] for p in perfs]
        n_rets = [p["net"] for p in perfs]
        
        strat_trades = df_trades[df_trades["strategy_id"] == strat]
        n_trades = len(strat_trades)
        
        # Trade metrics
        if n_trades > 0:
            winners = strat_trades[strat_trades["net_return"] > 0]
            losers = strat_trades[strat_trades["net_return"] <= 0]
            trade_win_rate = len(winners) / n_trades
            avg_win = winners["net_return"].mean() if len(winners) > 0 else 0.0
            avg_loss = losers["net_return"].mean() if len(losers) > 0 else 0.0
            gross_win_sum = strat_trades[strat_trades["gross_return"] > 0]["gross_return"].sum()
            gross_loss_sum = abs(strat_trades[strat_trades["gross_return"] < 0]["gross_return"].sum())
            profit_factor = gross_win_sum / gross_loss_sum if gross_loss_sum > 0 else 999.0
        else:
            trade_win_rate = 0.0
            avg_win = 0.0
            avg_loss = 0.0
            profit_factor = 0.0
            
        mean_g = np.mean(g_rets)
        mean_n = np.mean(n_rets)
        cum_net = np.prod([1 + r for r in n_rets]) - 1.0
        vol_net = np.std(n_rets, ddof=1) if len(n_rets) > 1 else 0.0
        
        # Max drawdown across cohort equity curve
        curve = np.cumprod([1 + r for r in n_rets])
        peak = np.maximum.accumulate(curve)
        dd = (curve - peak) / peak
        max_dd = np.min(dd) if len(dd) > 0 else 0.0
        
        cohort_win_rate = (pd.Series(n_rets) > 0).mean()
        
        results_rows.append({
            "strategy_id": strat,
            "completed_trades": n_trades,
            "cohorts_count": 6,
            "mean_gross_return_per_cohort": mean_g,
            "mean_net_return_per_cohort": mean_n,
            "cumulative_net_return": cum_net,
            "cohort_win_rate": cohort_win_rate,
            "trade_level_win_rate": trade_win_rate,
            "average_winner_net": avg_win,
            "average_loser_net": avg_loss,
            "profit_factor": profit_factor,
            "net_return_volatility": vol_net,
            "maximum_drawdown": max_dd,
            "market_coverage_pct": (n_trades / 60) * 100.0 if "Benchmark" not in strat else 100.0,
        })
        
    df_results = pd.DataFrame(results_rows)
    df_results.to_csv(DOCS_DIR / "PHASE5_2_15_CANDIDATE_STRATEGY_RESULTS.csv", index=False)
    print(f"Generated {DOCS_DIR / 'PHASE5_2_15_CANDIDATE_STRATEGY_RESULTS.csv'}")

    # Build Cohort Strategy Performance CSV
    cohort_perf_rows = []
    for i, (entry_d, exit_d) in enumerate(COHORT_DATES):
        row = {"cohort_entry_date": entry_d, "cohort_exit_date": exit_d}
        for strat, perfs in strategy_cohort_perf.items():
            row[f"{strat}_gross"] = perfs[i]["gross"]
            row[f"{strat}_net"] = perfs[i]["net"]
        cohort_perf_rows.append(row)
    df_cohort_perf = pd.DataFrame(cohort_perf_rows)
    df_cohort_perf.to_csv(DOCS_DIR / "PHASE5_2_15_COHORT_STRATEGY_PERFORMANCE.csv", index=False)
    print(f"Generated {DOCS_DIR / 'PHASE5_2_15_COHORT_STRATEGY_PERFORMANCE.csv'}")

    # Build Symbol and Sector Exposure CSV for active strategies
    exposure_rows = []
    for strat in ["Candidate_1_Ridge_Top2", "Candidate_2_Logistic_LongOnly", "Candidate_3_HistGBM_Top2", "Candidate_4_Family_E_Top2"]:
        strat_trades = df_trades[df_trades["strategy_id"] == strat]
        sym_counts = strat_trades["symbol"].value_counts()
        sec_counts = strat_trades["sector"].value_counts()
        total = len(strat_trades)
        
        for sym in TARGET_EQUITIES:
            cnt = sym_counts.get(sym, 0)
            sec = SECTOR_MAP[sym]
            exposure_rows.append({
                "strategy_id": strat,
                "symbol": sym,
                "sector": sec,
                "trades_count": cnt,
                "portfolio_weight_share_pct": (cnt / total) * 100.0 if total > 0 else 0.0,
                "mean_net_return": strat_trades[strat_trades["symbol"] == sym]["net_return"].mean() if cnt > 0 else 0.0
            })
    df_exposure = pd.DataFrame(exposure_rows)
    df_exposure.to_csv(DOCS_DIR / "PHASE5_2_15_SYMBOL_SECTOR_EXPOSURE.csv", index=False)
    print(f"Generated {DOCS_DIR / 'PHASE5_2_15_SYMBOL_SECTOR_EXPOSURE.csv'}")

    # Build Benchmark Comparison CSV
    bench_rows = [
        r for r in results_rows if r["strategy_id"] in [
            "Candidate_1_Ridge_Top1",
            "Candidate_1_Ridge_Top2",
            "Candidate_1_Ridge_Top3",
            "Candidate_1_Ridge_LongShort",
            "Candidate_2_Logistic_LongOnly",
            "Benchmark_EqualWeight_Universe",
            "Benchmark_NIFTY_50",
            "Benchmark_Random_Top2",
            "Benchmark_Cash_NoTrade"
        ]
    ]
    df_bench = pd.DataFrame(bench_rows)
    df_bench.to_csv(DOCS_DIR / "PHASE5_2_15_BENCHMARK_COMPARISON.csv", index=False)
    print(f"Generated {DOCS_DIR / 'PHASE5_2_15_BENCHMARK_COMPARISON.csv'}")

if __name__ == "__main__":
    main()

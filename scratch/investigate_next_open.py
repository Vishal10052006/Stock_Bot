import sys
from pathlib import Path
REPO_ROOT = Path("/home/vishal-rajbans/STOCK_MODEL/Stock_Bot")
sys.path.insert(0, str(REPO_ROOT))
import pandas as pd
from scripts.build_phase5_2_17_execution_audit import load_candles_and_prices, get_calendar_mapping, COHORT_DATES

daily_closes, daily_opens = load_candles_and_prices()
cal_mapping = get_calendar_mapping()

df_p = pd.read_parquet(REPO_ROOT / "data/evaluation/phase5_2_prediction_ledger.parquet")
clean_p = df_p[~df_p["prediction_timestamp"].str.startswith("2026-10-16")].copy()

header = f"{'Cohort':<8} {'Symbol':<12} {'EntryDate':<11} {'CloseP':<10} {'OpenDate':<11} {'OpenP':<10} {'GapPct':<10} {'ExitDate':<11} {'ExitP':<10} {'CloseRet':<10} {'OpenRet':<10}"
print(header)
print("-" * len(header))

all_gaps = []
close_rets = []
open_rets = []

for c_idx, (entry_d, exit_d) in enumerate(COHORT_DATES):
    c_sub = clean_p[clean_p["prediction_timestamp"].str.startswith(entry_d)]
    c1_sub = c_sub[c_sub["model_name"] == "Candidate_1_Ridge_5d"].sort_values("predicted_return", ascending=False)
    top2 = c1_sub.head(2)["symbol"].tolist()
    next_open_d = cal_mapping[entry_d]["t1"]
    
    for sym in top2:
        close_p = daily_closes[sym][entry_d]
        open_p = daily_opens[sym][next_open_d]
        gap = (open_p / close_p - 1.0) * 100.0
        exit_p = daily_closes[sym][exit_d]
        close_ret = (exit_p / close_p - 1.0) * 100.0
        open_ret = (exit_p / open_p - 1.0) * 100.0
        
        all_gaps.append(gap)
        close_rets.append(close_ret)
        open_rets.append(open_ret)
        
        print(f"C{c_idx+1:<7} {sym:<12} {entry_d:<11} {close_p:<10.2f} {next_open_d:<11} {open_p:<10.2f} {gap:<+10.2f} {exit_d:<11} {exit_p:<10.2f} {close_ret:<+10.2f} {open_ret:<+10.2f}")

print("\n" + "=" * 60)
print(f"Candidate 1 Top-2 (12 trades):")
print(f"Mean Overnight Gap: {sum(all_gaps)/len(all_gaps):+.4f}%")
print(f"Mean Close-to-Close Return: {sum(close_rets)/len(close_rets):+.4f}%")
print(f"Mean Open-to-Close Return:  {sum(open_rets)/len(open_rets):+.4f}%")
print(f"Difference: {(sum(open_rets)/len(open_rets)) - (sum(close_rets)/len(close_rets)):+.4f}%")

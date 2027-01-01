import sys
from pathlib import Path
REPO_ROOT = Path("/home/vishal-rajbans/STOCK_MODEL/Stock_Bot")
sys.path.insert(0, str(REPO_ROOT))

import pandas as pd
import numpy as np

# Load daily closes
from scripts.build_phase5_2_17_execution_audit import (
    load_candles_and_prices, get_calendar_mapping, COHORT_DATES, TRADING_DATES, SECTOR_MAP,
    calculate_comprehensive_costs, INITIAL_PORTFOLIO_CAPITAL
)

daily_closes, daily_opens = load_candles_and_prices()
cal_mapping = get_calendar_mapping()

PRED_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_prediction_ledger.parquet"
df_p = pd.read_parquet(PRED_PARQUET)
clean_p = df_p[~df_p["prediction_timestamp"].str.startswith("2026-10-16")].copy()

# Strategy trades for Candidate_1_Ridge_Top2
c1_top2_cohorts = []
for c_idx, (entry_d, exit_d) in enumerate(COHORT_DATES):
    cohort_id = f"C{c_idx+1}_{entry_d}"
    c_sub = clean_p[clean_p["prediction_timestamp"].str.startswith(entry_d)]
    c1_sub = c_sub[c_sub["model_name"] == "Candidate_1_Ridge_5d"].sort_values("predicted_return", ascending=False)
    top2 = c1_sub.head(2)["symbol"].tolist()
    c1_top2_cohorts.append({
        "cohort_idx": c_idx, "cohort_id": cohort_id, "entry_date": entry_d, "exit_date": exit_d,
        "positions": [{"symbol": s, "weight": 0.5, "direction": "LONG"} for s in top2]
    })

# Run tranche simulation for zero_brokerage, slippage 9.7 bps
num_tranches = 5
tr_cap = INITIAL_PORTFOLIO_CAPITAL / num_tranches
tranches = {i: {"cash": tr_cap, "positions": [], "realized": 0.0, "history": []} for i in range(num_tranches)}

for d_idx, current_date in enumerate(TRADING_DATES):
    # Process exits
    for tr_id, tr_st in tranches.items():
        kept = []
        for pos in tr_st["positions"]:
            if pos["exit_date"] == current_date:
                exit_p = daily_closes[pos["symbol"]][current_date]
                gross_pnl = pos["shares"] * (exit_p - pos["entry_price"])
                f = calculate_comprehensive_costs(pos["cap"], direction=pos["direction"], scenario="zero_brokerage", slippage_bps=9.7)
                net_pnl = gross_pnl - f["total_inr"]
                tr_st["cash"] += (pos["cap"] + net_pnl)
                tr_st["realized"] += net_pnl
                tr_st["history"].append({
                    "action": "EXIT", "date": current_date, "cohort": pos["cohort_id"],
                    "symbol": pos["symbol"], "entry_p": pos["entry_price"], "exit_p": exit_p,
                    "cap": pos["cap"], "gross_pnl": gross_pnl, "friction": f["total_inr"],
                    "net_pnl": net_pnl, "post_cash": tr_st["cash"]
                })
            else:
                kept.append(pos)
        tr_st["positions"] = kept

    # Process entries
    for c_info in c1_top2_cohorts:
        if c_info["entry_date"] == current_date:
            tr_id = c_info["cohort_idx"] % num_tranches
            tr_st = tranches[tr_id]
            avail_cap = tr_st["cash"]
            for p_def in c_info["positions"]:
                sym = p_def["symbol"]
                w = p_def["weight"]
                p_cap = avail_cap * w
                entry_p = daily_closes[sym][current_date]
                tr_st["cash"] -= p_cap
                pos_record = {
                    "cohort_id": c_info["cohort_id"],
                    "exit_date": c_info["exit_date"],
                    "symbol": sym,
                    "direction": p_def["direction"],
                    "cap": p_cap,
                    "entry_price": entry_p,
                    "shares": p_cap / entry_p
                }
                tr_st["positions"].append(pos_record)
                tr_st["history"].append({
                    "action": "ENTRY", "date": current_date, "cohort": c_info["cohort_id"],
                    "symbol": sym, "entry_p": entry_p, "exit_p": None,
                    "cap": p_cap, "gross_pnl": 0.0, "friction": 0.0, "net_pnl": 0.0,
                    "post_cash": tr_st["cash"]
                })

print("="*80)
print("EXACT SIMULATION UNDER 9.7 BPS SLIPPAGE (ZERO BROKERAGE):")
total_final_97 = 0.0
for tr_id in range(num_tranches):
    bal = tranches[tr_id]["cash"]
    total_final_97 += bal
    print(f"Tranche {tr_id}: ₹{bal:,.2f}")
print(f"SUM OF TRANCHES: ₹{total_final_97:,.2f} (TWR = {(total_final_97/INITIAL_PORTFOLIO_CAPITAL - 1)*100:.6f}%)")

# Now check under 10.0 BPS SLIPPAGE
tranches_10 = {i: {"cash": tr_cap, "positions": [], "realized": 0.0, "history": []} for i in range(num_tranches)}
for d_idx, current_date in enumerate(TRADING_DATES):
    for tr_id, tr_st in tranches_10.items():
        kept = []
        for pos in tr_st["positions"]:
            if pos["exit_date"] == current_date:
                exit_p = daily_closes[pos["symbol"]][current_date]
                gross_pnl = pos["shares"] * (exit_p - pos["entry_price"])
                f = calculate_comprehensive_costs(pos["cap"], direction=pos["direction"], scenario="zero_brokerage", slippage_bps=10.0)
                net_pnl = gross_pnl - f["total_inr"]
                tr_st["cash"] += (pos["cap"] + net_pnl)
                tr_st["realized"] += net_pnl
            else:
                kept.append(pos)
        tr_st["positions"] = kept

    for c_info in c1_top2_cohorts:
        if c_info["entry_date"] == current_date:
            tr_id = c_info["cohort_idx"] % num_tranches
            tr_st = tranches_10[tr_id]
            avail_cap = tr_st["cash"]
            for p_def in c_info["positions"]:
                sym = p_def["symbol"]
                w = p_def["weight"]
                p_cap = avail_cap * w
                entry_p = daily_closes[sym][current_date]
                tr_st["cash"] -= p_cap
                tr_st["positions"].append({
                    "cohort_id": c_info["cohort_id"],
                    "exit_date": c_info["exit_date"],
                    "symbol": sym,
                    "direction": p_def["direction"],
                    "cap": p_cap,
                    "entry_price": entry_p,
                    "shares": p_cap / entry_p
                })

print("\n" + "="*80)
print("EXACT SIMULATION UNDER 10.0 BPS SLIPPAGE (ZERO BROKERAGE):")
total_final_10 = 0.0
for tr_id in range(num_tranches):
    bal = tranches_10[tr_id]["cash"]
    total_final_10 += bal
    print(f"Tranche {tr_id}: ₹{bal:,.2f}")
print(f"SUM OF TRANCHES: ₹{total_final_10:,.2f} (TWR = {(total_final_10/INITIAL_PORTFOLIO_CAPITAL - 1)*100:.6f}%)")

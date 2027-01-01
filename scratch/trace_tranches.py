import sys
from pathlib import Path
REPO_ROOT = Path("/home/vishal-rajbans/STOCK_MODEL/Stock_Bot")
sys.path.insert(0, str(REPO_ROOT))

import pandas as pd
from scripts.build_phase5_2_17_execution_audit import *

strat_id = "Candidate_1_Ridge_Top2"
cohorts = strategy_trades[strat_id]
num_tranches = 5
tr_cap = INITIAL_PORTFOLIO_CAPITAL / num_tranches
tranches = {i: {"cash": tr_cap, "positions": [], "realized": 0.0} for i in range(num_tranches)}

for d_idx, current_date in enumerate(TRADING_DATES):
    # Exits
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
                print(f"EXIT on {current_date}: Tranche {tr_id} Cohort {pos['cohort_id']} {pos['symbol']}: gross={gross_pnl:.2f}, friction={f['total_inr']:.2f}, net={net_pnl:.2f}, tranche_cash={tr_st['cash']:,.2f}")
            else:
                kept.append(pos)
        tr_st["positions"] = kept
        
    # Entries
    for c_info in cohorts:
        if c_info["entry_date"] == current_date:
            tr_id = c_info["cohort_idx"] % num_tranches
            tr_st = tranches[tr_id]
            avail_cap = tr_st["cash"]
            print(f"ENTRY on {current_date}: Tranche {tr_id} Cohort {c_info['cohort_id']}: deploying {avail_cap:,.2f}")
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

print("\nFINAL TRANCHE BALANCES (at 2026-11-03 close):")
total_final = 0
for tr_id in range(num_tranches):
    bal = tranches[tr_id]["cash"]
    total_final += bal
    print(f"Tranche {tr_id}: {bal:,.2f}")
print(f"TOTAL: {total_final:,.2f}")

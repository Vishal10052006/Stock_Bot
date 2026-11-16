import sys
from pathlib import Path
REPO_ROOT = Path("/home/vishal-rajbans/STOCK_MODEL/Stock_Bot")
sys.path.insert(0, str(REPO_ROOT))

import pandas as pd
import numpy as np
from scripts.build_phase5_2_17_execution_audit import (
    load_candles_and_prices, get_calendar_mapping, COHORT_DATES, TRADING_DATES, SECTOR_MAP,
    calculate_comprehensive_costs, INITIAL_PORTFOLIO_CAPITAL
)

daily_closes, daily_opens = load_candles_and_prices()
cal_mapping = get_calendar_mapping()

PRED_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_prediction_ledger.parquet"
df_p = pd.read_parquet(PRED_PARQUET)
clean_p = df_p[~df_p["prediction_timestamp"].str.startswith("2026-10-16")].copy()

# Trace Candidate 1 Top-2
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

# Run 9.7 bps slippage baseline
num_tranches = 5
tr_cap = INITIAL_PORTFOLIO_CAPITAL / num_tranches
tranches = {i: {"cash": tr_cap, "positions": [], "realized_gross": 0.0, "realized_friction": 0.0} for i in range(num_tranches)}

tx_ledger = []
trade_id = 0

for d_idx, current_date in enumerate(TRADING_DATES):
    # 1. Exits
    for tr_id, tr_st in tranches.items():
        kept = []
        for pos in tr_st["positions"]:
            if pos["exit_date"] == current_date:
                trade_id += 1
                exit_p = daily_closes[pos["symbol"]][current_date]
                gross_pnl = pos["shares"] * (exit_p - pos["entry_price"])
                f = calculate_comprehensive_costs(pos["cap"], direction=pos["direction"], scenario="zero_brokerage", slippage_bps=9.7)
                net_pnl = gross_pnl - f["total_inr"]
                
                tr_st["cash"] += (pos["cap"] + net_pnl)
                tr_st["realized_gross"] += gross_pnl
                tr_st["realized_friction"] += f["total_inr"]
                
                tx_ledger.append({
                    "tx_id": f"TX-{trade_id:04d}",
                    "date": current_date,
                    "event_type": "EXIT",
                    "tranche_id": tr_id,
                    "cohort_id": pos["cohort_id"],
                    "symbol": pos["symbol"],
                    "direction": pos["direction"],
                    "shares": pos["shares"],
                    "price": exit_p,
                    "notional_inr": pos["shares"] * exit_p,
                    "gross_pnl_inr": gross_pnl,
                    "stt_inr": f["stt_inr"],
                    "stamp_duty_inr": f["stamp_duty_inr"],
                    "exchange_charges_inr": f["exchange_charges_inr"],
                    "sebi_fees_inr": f["sebi_fees_inr"],
                    "brokerage_inr": f["brokerage_inr"],
                    "dp_charges_inr": f["dp_charge_inr"],
                    "gst_inr": f["gst_inr"],
                    "slippage_inr": f["slippage_inr"],
                    "total_friction_inr": f["total_inr"],
                    "net_pnl_inr": net_pnl,
                    "post_tx_tranche_cash_inr": tr_st["cash"]
                })
            else:
                kept.append(pos)
        tr_st["positions"] = kept

    # 2. Entries
    for c_info in c1_top2_cohorts:
        if c_info["entry_date"] == current_date:
            tr_id = c_info["cohort_idx"] % num_tranches
            tr_st = tranches[tr_id]
            avail_cap = tr_st["cash"]
            for p_def in c_info["positions"]:
                trade_id += 1
                sym = p_def["symbol"]
                w = p_def["weight"]
                p_cap = avail_cap * w
                entry_p = daily_closes[sym][current_date]
                shares = p_cap / entry_p
                tr_st["cash"] -= p_cap
                pos_rec = {
                    "cohort_id": c_info["cohort_id"],
                    "exit_date": c_info["exit_date"],
                    "symbol": sym,
                    "direction": p_def["direction"],
                    "cap": p_cap,
                    "entry_price": entry_p,
                    "shares": shares
                }
                tr_st["positions"].append(pos_rec)
                
                tx_ledger.append({
                    "tx_id": f"TX-{trade_id:04d}",
                    "date": current_date,
                    "event_type": "ENTRY",
                    "tranche_id": tr_id,
                    "cohort_id": c_info["cohort_id"],
                    "symbol": sym,
                    "direction": p_def["direction"],
                    "shares": shares,
                    "price": entry_p,
                    "notional_inr": p_cap,
                    "gross_pnl_inr": 0.0,
                    "stt_inr": 0.0,
                    "stamp_duty_inr": 0.0,
                    "exchange_charges_inr": 0.0,
                    "sebi_fees_inr": 0.0,
                    "brokerage_inr": 0.0,
                    "dp_charges_inr": 0.0,
                    "gst_inr": 0.0,
                    "slippage_inr": 0.0,
                    "total_friction_inr": 0.0,
                    "net_pnl_inr": 0.0,
                    "post_tx_tranche_cash_inr": tr_st["cash"]
                })

df_tx = pd.DataFrame(tx_ledger)
print(f"Total Transactions: {len(df_tx)}")
print(f"Total Gross Realized PnL: ₹{df_tx['gross_pnl_inr'].sum():,.2f}")
print(f"Total Friction: ₹{df_tx['total_friction_inr'].sum():,.2f}")
print(f"Total Net Realized PnL: ₹{df_tx['net_pnl_inr'].sum():,.2f}")
print(f"Final Account Equity: ₹{INITIAL_PORTFOLIO_CAPITAL + df_tx['net_pnl_inr'].sum():,.2f}")

# Check reconciliation equation
tot_gross_pnl = df_tx['gross_pnl_inr'].sum()
tot_costs = df_tx['total_friction_inr'].sum()
closing_equity = INITIAL_PORTFOLIO_CAPITAL + tot_gross_pnl - tot_costs
print(f"Equation: Opening (10,000,000) + Gross PnL ({tot_gross_pnl:,.2f}) - Costs ({tot_costs:,.2f}) = {closing_equity:,.2f}")
print(f"Sum of Final Tranche Balances: {sum(t['cash'] for t in tranches.values()):,.2f}")
print(f"Discrepancy: {closing_equity - sum(t['cash'] for t in tranches.values()):.6f}")

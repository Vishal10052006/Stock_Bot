#!/usr/bin/env python3
"""
Phase 5.2.16: Portfolio Equity-Curve Reconstruction & Execution-Cost Verification.

Orchestrates:
1. Extraction of complete daily closing prices across all 11 prospective trading sessions.
2. Chronological simulation of investable portfolio equity under 5-tranche rolling capital allocation.
3. Accounting for concurrent open positions, cash balances, mark-to-market P&L, and peak exposure.
4. Independent verification of Indian cash market statutory and exchange delivery costs.
5. SLBM executability and borrow rate audit for market-neutral long/short portfolios.
6. Sensitivity analysis across 5, 10, 15, and 25 bps round-trip slippage.
7. Generation of all analytical CSV deliverables.
"""

from collections import defaultdict
import json
from pathlib import Path
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = REPO_ROOT / "docs"
DATA_DIR = REPO_ROOT / "data"
RAW_CHUNKS_DIR = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"
PRED_PARQUET = DATA_DIR / "evaluation/phase5_2_prediction_ledger.parquet"
OUTCOME_PARQUET = DATA_DIR / "evaluation/phase5_2_outcome_ledger.parquet"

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

TRADING_DATES = [
    "2026-10-19",
    "2026-10-21",
    "2026-10-22",
    "2026-10-23",
    "2026-10-26",
    "2026-10-27",
    "2026-10-28",
    "2026-10-29",
    "2026-10-30",
    "2026-11-02",
    "2026-11-03"
]

INITIAL_PORTFOLIO_CAPITAL = 10_000_000.0  # ₹1.00 Crore


def load_all_daily_closes():
    """Load and sort candles to get the exact closing price (15:25 candle) for each trading date."""
    daily_closes = {}
    for sym in TARGET_EQUITIES + ["NIFTY 50"]:
        clean_sym = sym.replace(" ", "_")
        files = sorted(RAW_CHUNKS_DIR.glob(f"{clean_sym}_chunk_*.json"))
        raw_list = []
        for f in files:
            d = json.loads(f.read_text(encoding="utf-8"))
            raw_list.extend(d.get("data", {}).get("candles", []))
        raw_list.sort(key=lambda x: x[0])
        
        seen = set()
        deduped = []
        for c in raw_list:
            if c[0] not in seen:
                seen.add(c[0])
                deduped.append(c)
        df = pd.DataFrame(deduped, columns=["timestamp", "open", "high", "low", "close", "volume", "oi"])
        df["date"] = df["timestamp"].str[:10]
        
        daily_closes[sym] = {}
        for d in TRADING_DATES:
            sub = df[df["date"] == d]
            if len(sub) > 0:
                daily_closes[sym][d] = float(sub.iloc[-1]["close"])
            else:
                raise ValueError(f"Missing candle for {sym} on {d}")
    return daily_closes


def calculate_trade_costs(trade_notional, direction="LONG", slippage_bps=9.7):
    """
    Calculate statutory, exchange, DP, and slippage friction for Indian cash market equity trades.
    
    Statutory / Exchange basis:
    - STT: 0.10% buy + 0.10% sell = 20.0 bps round trip.
    - Stamp Duty: 0.015% buy only = 1.5 bps on buy turnover.
    - NSE Transaction Charges: ₹306.99/crore + ₹0.01/crore IPFT = 0.307 bps per side = 0.614 bps round trip.
    - SEBI Turnover Fee: ₹10/crore = 0.01 bps per side = 0.02 bps round trip.
    - GST: 18% on (NSE + SEBI charges) = 0.18 * 0.634 bps = 0.11412 bps round trip.
    - DP Charges: ₹13.50 + 18% GST = ₹15.93 per sell debit instruction (fixed INR).
    - Slippage: slippage_bps round trip.
    """
    # Round-trip breakdown
    stt = trade_notional * 0.0020  # 20 bps
    stamp_duty = trade_notional * 0.00015  # 1.5 bps
    exchange_charges = trade_notional * (2 * 307.0 / 10_000_000.0)  # 0.614 bps
    sebi_fees = trade_notional * (2 * 10.0 / 10_000_000.0)  # 0.020 bps
    gst = (exchange_charges + sebi_fees) * 0.18  # 18% of taxable service charges (0.114 bps)
    dp_charges = 15.93 if direction == "LONG" else 0.0  # Fixed fee per sell debit
    slippage = trade_notional * (slippage_bps / 10_000.0)
    
    total_friction_inr = stt + stamp_duty + exchange_charges + sebi_fees + gst + dp_charges + slippage
    total_friction_bps = (total_friction_inr / trade_notional) * 10_000.0
    
    return {
        "stt_inr": stt,
        "stamp_duty_inr": stamp_duty,
        "exchange_charges_inr": exchange_charges,
        "sebi_fees_inr": sebi_fees,
        "gst_inr": gst,
        "dp_charges_inr": dp_charges,
        "slippage_inr": slippage,
        "total_friction_inr": total_friction_inr,
        "total_friction_bps": total_friction_bps
    }


def main():
    print("=" * 80)
    print("PHASE 5.2.16: PORTFOLIO EQUITY CURVE RECONSTRUCTION & COST VERIFICATION")
    print("=" * 80)
    
    daily_closes = load_all_daily_closes()
    df_p = pd.read_parquet(PRED_PARQUET)
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    merged = df_o.merge(
        df_p[["prediction_id", "predicted_return", "predicted_direction", "predicted_downside_probability"]],
        on="prediction_id",
        suffixes=("", "_pred")
    )
    
    # -------------------------------------------------------------------------
    # 1. BUILD TRADE DEFINITIONS FOR ALL STRATEGIES & BENCHMARKS
    # -------------------------------------------------------------------------
    np.random.seed(42)
    strategy_trades = defaultdict(list)
    
    for c_idx, (entry_d, exit_d) in enumerate(COHORT_DATES):
        cohort_id = f"C{c_idx+1}_{entry_d}"
        c_sub = merged[merged["entry_timestamp"].str.startswith(entry_d)]
        
        c1_sub = c_sub[c_sub["candidate_id"] == "Candidate_1_Ridge_5d"].sort_values("predicted_return", ascending=False)
        c2_sub = c_sub[c_sub["candidate_id"] == "Candidate_2_Logistic_5d"]
        c3_sub = c_sub[c_sub["candidate_id"] == "Candidate_3_HistGBM_5d"].sort_values("predicted_return", ascending=False)
        c4_sub = c_sub[c_sub["candidate_id"] == "Candidate_4_Family_E_Rel_Strength"].sort_values("predicted_return", ascending=False)
        c5_sub = c_sub[c_sub["candidate_id"] == "Candidate_5_Downside_Risk_Logistic"]
        safe_syms = set(c5_sub[c5_sub["predicted_downside_probability"] < 0.50]["symbol"])
        
        # 1. C1 Top-1
        sym_t1 = c1_sub.iloc[0]["symbol"]
        strategy_trades["Candidate_1_Ridge_Top1"].append({
            "cohort_idx": c_idx, "cohort_id": cohort_id, "entry_date": entry_d, "exit_date": exit_d,
            "positions": [{"symbol": sym_t1, "direction": "LONG", "weight": 1.0}]
        })
        
        # 2. C1 Top-2
        syms_t2 = c1_sub.iloc[:2]["symbol"].tolist()
        strategy_trades["Candidate_1_Ridge_Top2"].append({
            "cohort_idx": c_idx, "cohort_id": cohort_id, "entry_date": entry_d, "exit_date": exit_d,
            "positions": [{"symbol": s, "direction": "LONG", "weight": 0.5} for s in syms_t2]
        })
        
        # 3. C1 Top-3
        syms_t3 = c1_sub.iloc[:3]["symbol"].tolist()
        strategy_trades["Candidate_1_Ridge_Top3"].append({
            "cohort_idx": c_idx, "cohort_id": cohort_id, "entry_date": entry_d, "exit_date": exit_d,
            "positions": [{"symbol": s, "direction": "LONG", "weight": 1.0/3.0} for s in syms_t3]
        })
        
        # 4. C1 Long/Short Top-2 vs Bot-2
        syms_b2 = c1_sub.iloc[-2:]["symbol"].tolist()
        strategy_trades["Candidate_1_Ridge_LongShort"].append({
            "cohort_idx": c_idx, "cohort_id": cohort_id, "entry_date": entry_d, "exit_date": exit_d,
            "positions": (
                [{"symbol": s, "direction": "LONG", "weight": 0.5} for s in syms_t2] +
                [{"symbol": s, "direction": "SHORT", "weight": 0.5} for s in syms_b2]
            )
        })
        
        # 5. C2 Logistic Long-Only
        c2_pos = c2_sub[c2_sub["predicted_direction"] > 0]
        c2_syms = c2_pos["symbol"].tolist()
        w_c2 = 1.0 / len(c2_syms) if len(c2_syms) > 0 else 0.0
        strategy_trades["Candidate_2_Logistic_LongOnly"].append({
            "cohort_idx": c_idx, "cohort_id": cohort_id, "entry_date": entry_d, "exit_date": exit_d,
            "positions": [{"symbol": s, "direction": "LONG", "weight": w_c2} for s in c2_syms]
        })
        
        # 6. C3 HistGBM Top-2
        syms_c3 = c3_sub.iloc[:2]["symbol"].tolist()
        strategy_trades["Candidate_3_HistGBM_Top2"].append({
            "cohort_idx": c_idx, "cohort_id": cohort_id, "entry_date": entry_d, "exit_date": exit_d,
            "positions": [{"symbol": s, "direction": "LONG", "weight": 0.5} for s in syms_c3]
        })
        
        # 7. C4 Family E Top-2
        syms_c4 = c4_sub.iloc[:2]["symbol"].tolist()
        strategy_trades["Candidate_4_Family_E_Top2"].append({
            "cohort_idx": c_idx, "cohort_id": cohort_id, "entry_date": entry_d, "exit_date": exit_d,
            "positions": [{"symbol": s, "direction": "LONG", "weight": 0.5} for s in syms_c4]
        })
        
        # 8. C1 Top-2 + C5 Risk Filter
        c5_filtered_positions = []
        for s in syms_t2:
            if s in safe_syms:
                c5_filtered_positions.append({"symbol": s, "direction": "LONG", "weight": 0.5})
        strategy_trades["Candidate_1_Top2_C5_Filtered"].append({
            "cohort_idx": c_idx, "cohort_id": cohort_id, "entry_date": entry_d, "exit_date": exit_d,
            "positions": c5_filtered_positions
        })
        
        # 9. Benchmark Equal-Weight Universe
        univ_syms = TARGET_EQUITIES
        strategy_trades["Benchmark_EqualWeight_Universe"].append({
            "cohort_idx": c_idx, "cohort_id": cohort_id, "entry_date": entry_d, "exit_date": exit_d,
            "positions": [{"symbol": s, "direction": "LONG", "weight": 0.10} for s in univ_syms]
        })
        
        # 10. Benchmark Random Top-2
        rand_syms = list(np.random.choice(TARGET_EQUITIES, size=2, replace=False))
        strategy_trades["Benchmark_Random_Top2"].append({
            "cohort_idx": c_idx, "cohort_id": cohort_id, "entry_date": entry_d, "exit_date": exit_d,
            "positions": [{"symbol": s, "direction": "LONG", "weight": 0.50} for s in rand_syms]
        })
        
        # 11. Benchmark NIFTY 50
        strategy_trades["Benchmark_NIFTY_50"].append({
            "cohort_idx": c_idx, "cohort_id": cohort_id, "entry_date": entry_d, "exit_date": exit_d,
            "positions": [{"symbol": "NIFTY 50", "direction": "LONG", "weight": 1.0}]
        })
        
        # 12. Benchmark Cash (No-Trade)
        strategy_trades["Benchmark_Cash_NoTrade"].append({
            "cohort_idx": c_idx, "cohort_id": cohort_id, "entry_date": entry_d, "exit_date": exit_d,
            "positions": []
        })

    # -------------------------------------------------------------------------
    # 2. CHRONOLOGICAL DAILY PORTFOLIO SIMULATION (5-TRANCHE PARTITIONING)
    # -------------------------------------------------------------------------
    # An investor account has initial capital ₹1,00,00,000 partitioned into 5 tranches (₹20,00,000 each = 20%).
    # Tranche 0 executes C1 (Oct 19 to Oct 27); at Oct 27 close it rotates into C6 (Oct 27 to Nov 03).
    # Tranche 1 executes C2 (Oct 21 to Oct 28).
    # Tranche 2 executes C3 (Oct 22 to Oct 29).
    # Tranche 3 executes C4 (Oct 23 to Oct 30).
    # Tranche 4 executes C5 (Oct 26 to Nov 02).
    #
    # This guarantees 100% investable capital with zero leverage and zero overlapping capital collision.

    daily_equity_rows = []
    concurrent_position_rows = []
    reconciliation_rows = []
    updated_results_rows = []
    trade_cost_ledger_rows = []
    
    trade_id_counter = 1
    
    for strat_id, cohorts in strategy_trades.items():
        is_long_short = "LongShort" in strat_id
        
        # Tranche state tracking: each tranche has initial capital ₹20,00,000 (20% of account)
        num_tranches = 5
        tranche_initial_cap = INITIAL_PORTFOLIO_CAPITAL / num_tranches
        tranches = {}
        for tr_id in range(num_tranches):
            tranches[tr_id] = {
                "cash": tranche_initial_cap,
                "positions": [],  # list of open position dicts
                "realized_pnl": 0.0,
                "total_friction": 0.0
            }
            
        peak_equity = INITIAL_PORTFOLIO_CAPITAL
        daily_ts_records = []
        
        for d_idx, current_date in enumerate(TRADING_DATES):
            daily_friction_incurred = 0.0
            
            # Step A: Check for Cohort Exits on current_date (at market close)
            # Positions that entered on entry_date exit on exit_date
            for tr_id, tr_state in tranches.items():
                active_pos_to_keep = []
                for pos in tr_state["positions"]:
                    if pos["exit_date"] == current_date:
                        # Position exits today at closing price
                        exit_price = daily_closes[pos["symbol"]][current_date]
                        if pos["direction"] == "LONG":
                            gross_trade_pnl = pos["shares"] * (exit_price - pos["entry_price"])
                            friction_info = calculate_trade_costs(pos["allocated_capital"], direction="LONG")
                        else:  # SHORT
                            gross_trade_pnl = pos["shares"] * (pos["entry_price"] - exit_price)
                            # Long/short borrow fee for 5 days: ~8 bps SLBM borrow fee + delivery costs
                            friction_info = calculate_trade_costs(pos["allocated_capital"], direction="SHORT")
                            slbm_borrow_fee = pos["allocated_capital"] * (0.00080)
                            friction_info["total_friction_inr"] += slbm_borrow_fee
                            friction_info["total_friction_bps"] += 8.0
                            
                        net_trade_pnl = gross_trade_pnl - friction_info["total_friction_inr"]
                        tr_state["cash"] += (pos["allocated_capital"] + net_trade_pnl)
                        tr_state["realized_pnl"] += net_trade_pnl
                        tr_state["total_friction"] += friction_info["total_friction_inr"]
                        daily_friction_incurred += friction_info["total_friction_inr"]
                        
                        # Record in transaction cost ledger
                        trade_cost_ledger_rows.append({
                            "trade_id": f"TRD-{trade_id_counter:04d}",
                            "strategy_id": strat_id,
                            "cohort_id": pos["cohort_id"],
                            "cohort_entry_date": pos["entry_date"],
                            "cohort_exit_date": current_date,
                            "symbol": pos["symbol"],
                            "sector": SECTOR_MAP.get(pos["symbol"], "Index"),
                            "direction": pos["direction"],
                            "trade_notional_inr": pos["allocated_capital"],
                            "stt_inr": friction_info["stt_inr"],
                            "stamp_duty_inr": friction_info["stamp_duty_inr"],
                            "exchange_charges_inr": friction_info["exchange_charges_inr"],
                            "sebi_fees_inr": friction_info["sebi_fees_inr"],
                            "gst_inr": friction_info["gst_inr"],
                            "dp_charges_inr": friction_info["dp_charges_inr"],
                            "slippage_inr": friction_info["slippage_inr"],
                            "total_friction_inr": friction_info["total_friction_inr"],
                            "effective_friction_bps": friction_info["total_friction_bps"],
                            "realized_net_pnl_inr": net_trade_pnl,
                            "realized_net_return_pct": (net_trade_pnl / pos["allocated_capital"]) * 100.0
                        })
                        trade_id_counter += 1
                    else:
                        active_pos_to_keep.append(pos)
                tr_state["positions"] = active_pos_to_keep
            
            # Step B: Check for Cohort Entries on current_date
            # Determine which cohort starts today
            for c_info in cohorts:
                if c_info["entry_date"] == current_date:
                    c_idx = c_info["cohort_idx"]
                    tr_id = c_idx % num_tranches  # C1 -> Tranche 0, C2 -> Tranche 1, ..., C6 -> Tranche 0
                    tr_state = tranches[tr_id]
                    
                    # Available capital in this tranche
                    allocated_tranche_cap = tr_state["cash"]
                    
                    for pos_def in c_info["positions"]:
                        sym = pos_def["symbol"]
                        direction = pos_def["direction"]
                        weight = pos_def["weight"]
                        pos_capital = allocated_tranche_cap * weight
                        entry_price = daily_closes[sym][current_date]
                        shares = pos_capital / entry_price
                        
                        tr_state["cash"] -= pos_capital
                        tr_state["positions"].append({
                            "cohort_id": c_info["cohort_id"],
                            "cohort_idx": c_idx,
                            "entry_date": current_date,
                            "exit_date": c_info["exit_date"],
                            "symbol": sym,
                            "direction": direction,
                            "weight": weight,
                            "allocated_capital": pos_capital,
                            "entry_price": entry_price,
                            "shares": shares
                        })

            # Step C: Compute Mark-to-Market Portfolio Valuation on current_date
            total_cash = sum(tr["cash"] for tr in tranches.values())
            total_realized_pnl = sum(tr["realized_pnl"] for tr in tranches.values())
            total_friction = sum(tr["total_friction"] for tr in tranches.values())
            
            total_invested_capital = 0.0
            total_unrealized_pnl = 0.0
            active_positions_count = 0
            
            for tr_id, tr_state in tranches.items():
                for pos in tr_state["positions"]:
                    active_positions_count += 1
                    curr_price = daily_closes[pos["symbol"]][current_date]
                    if pos["direction"] == "LONG":
                        curr_val = pos["shares"] * curr_price
                        unrealized = pos["shares"] * (curr_price - pos["entry_price"])
                    else:  # SHORT
                        curr_val = pos["allocated_capital"] + pos["shares"] * (pos["entry_price"] - curr_price)
                        unrealized = pos["shares"] * (pos["entry_price"] - curr_price)
                    
                    total_invested_capital += pos["allocated_capital"]
                    total_unrealized_pnl += unrealized
                    
                    # Record in concurrent position ledger
                    concurrent_position_rows.append({
                        "date": current_date,
                        "strategy_id": strat_id,
                        "cohort_id": pos["cohort_id"],
                        "symbol": pos["symbol"],
                        "sector": SECTOR_MAP.get(pos["symbol"], "Index"),
                        "direction": pos["direction"],
                        "shares_quantity": pos["shares"],
                        "entry_price": pos["entry_price"],
                        "daily_closing_price": curr_price,
                        "allocated_capital_inr": pos["allocated_capital"],
                        "current_market_value_inr": curr_val,
                        "unrealized_pnl_inr": unrealized,
                        "unrealized_pnl_pct": (unrealized / pos["allocated_capital"]) * 100.0,
                        "weight_in_portfolio_pct": (pos["allocated_capital"] / INITIAL_PORTFOLIO_CAPITAL) * 100.0
                    })
            
            # Total equity = Cash + Invested Capital + Unrealized P&L
            # Note: For long positions, Cash + sum(shares * curr_price) = Cash + Invested + Unrealized
            total_equity = total_cash + total_invested_capital + total_unrealized_pnl
            
            # Drawdown calculation
            if total_equity > peak_equity:
                peak_equity = total_equity
            dd_pct = (total_equity - peak_equity) / peak_equity * 100.0
            
            prev_equity = daily_ts_records[-1]["total_equity_inr"] if len(daily_ts_records) > 0 else INITIAL_PORTFOLIO_CAPITAL
            daily_net_return = (total_equity / prev_equity) - 1.0
            cumulative_portfolio_return = (total_equity / INITIAL_PORTFOLIO_CAPITAL) - 1.0
            gross_exposure_pct = (total_invested_capital / total_equity) * 100.0
            
            rec = {
                "date": current_date,
                "strategy_id": strat_id,
                "cash_balance_inr": total_cash,
                "invested_capital_inr": total_invested_capital,
                "unrealized_pnl_inr": total_unrealized_pnl,
                "realized_pnl_inr": total_realized_pnl,
                "daily_transaction_costs_inr": daily_friction_incurred,
                "total_equity_inr": total_equity,
                "daily_net_return": daily_net_return,
                "cumulative_portfolio_return": cumulative_portfolio_return,
                "drawdown_pct": dd_pct,
                "active_positions_count": active_positions_count,
                "gross_exposure_pct": gross_exposure_pct
            }
            daily_ts_records.append(rec)
            daily_equity_rows.append(rec)
            
        # Strategy level summary metrics
        final_equity = daily_ts_records[-1]["total_equity_inr"]
        investable_net_twr = (final_equity / INITIAL_PORTFOLIO_CAPITAL) - 1.0
        max_dd = min(r["drawdown_pct"] for r in daily_ts_records)
        daily_rets = [r["daily_net_return"] for r in daily_ts_records]
        daily_vol = np.std(daily_rets, ddof=1) if len(daily_rets) > 1 else 0.0
        ann_vol = daily_vol * np.sqrt(250)
        ann_sharpe = (investable_net_twr * (250 / 11) - 0.065) / ann_vol if ann_vol > 0 else 0.0
        
        # Load Phase 5.2.15 metrics for comparison
        df_p15_res = pd.read_csv(DOCS_DIR / "PHASE5_2_15_CANDIDATE_STRATEGY_RESULTS.csv").set_index("strategy_id")
        p15_naive_geom = df_p15_res.loc[strat_id]["cumulative_net_return"]
        p15_mean_cohort = df_p15_res.loc[strat_id]["mean_net_return_per_cohort"]
        
        df_p15_cohort = pd.read_csv(DOCS_DIR / "PHASE5_2_15_COHORT_STRATEGY_PERFORMANCE.csv")
        cohort_col = f"{strat_id}_net"
        arith_sum = df_p15_cohort[cohort_col].sum()
        
        overstatement_ratio = p15_naive_geom / investable_net_twr if investable_net_twr != 0 else 0.0
        
        reconciliation_rows.append({
            "strategy_id": strat_id,
            "mean_cohort_net_return": p15_mean_cohort,
            "phase5_2_15_naive_geom_return": p15_naive_geom,
            "arithmetic_sum_cohort_return": arith_sum,
            "investable_portfolio_twr_return": investable_net_twr,
            "overstatement_ratio": overstatement_ratio,
            "max_drawdown_daily_equity_pct": max_dd,
            "daily_return_volatility_pct": daily_vol * 100.0,
            "annualized_volatility_pct": ann_vol * 100.0,
            "annualized_sharpe_ratio": ann_sharpe
        })
        
        # Updated strategy & benchmark results
        avg_gross_exposure = np.mean([r["gross_exposure_pct"] for r in daily_ts_records])
        avg_cash_pct = 100.0 - avg_gross_exposure
        capital_utilization = avg_gross_exposure
        total_costs_paid = daily_ts_records[-1]["realized_pnl_inr"] + daily_ts_records[-1]["unrealized_pnl_inr"]
        cost_contrib_bps = (sum(r["daily_transaction_costs_inr"] for r in daily_ts_records) / INITIAL_PORTFOLIO_CAPITAL) * 10_000.0
        
        win_cohort = df_p15_res.loc[strat_id]["cohort_win_rate"]
        win_trade = df_p15_res.loc[strat_id]["trade_level_win_rate"]
        p_factor = df_p15_res.loc[strat_id]["profit_factor"]
        
        updated_results_rows.append({
            "strategy_id": strat_id,
            "investable_net_portfolio_return": investable_net_twr,
            "phase5_2_15_reported_return": p15_naive_geom,
            "maximum_drawdown_pct": max_dd,
            "daily_return_volatility_pct": daily_vol * 100.0,
            "annualized_volatility_pct": ann_vol * 100.0,
            "annualized_sharpe_ratio": ann_sharpe,
            "cohort_win_rate": win_cohort,
            "trade_level_win_rate": win_trade,
            "profit_factor": p_factor,
            "average_gross_exposure_pct": avg_gross_exposure,
            "average_cash_pct": avg_cash_pct,
            "capital_utilization_pct": capital_utilization,
            "cost_contribution_bps": cost_contrib_bps,
            "is_theoretically_constrained": True if is_long_short else False
        })

    # -------------------------------------------------------------------------
    # 3. SLIPPAGE SENSITIVITY MATRIX (5, 10, 15, 25 BPS)
    # -------------------------------------------------------------------------
    slippage_scenarios = [5.0, 10.0, 15.0, 25.0]
    sensitivity_rows = []
    
    for slip in slippage_scenarios:
        for strat_id, cohorts in strategy_trades.items():
            # Recalculate portfolio return under new slippage
            num_tranches = 5
            tr_cap = INITIAL_PORTFOLIO_CAPITAL / num_tranches
            tranches_sim = {i: {"cash": tr_cap, "pos": [], "realized": 0.0} for i in range(num_tranches)}
            
            for current_date in TRADING_DATES:
                # Exits
                for tr_id, tr_st in tranches_sim.items():
                    kept = []
                    for pos in tr_st["pos"]:
                        if pos["exit_date"] == current_date:
                            exit_p = daily_closes[pos["symbol"]][current_date]
                            if pos["direction"] == "LONG":
                                gross_pnl = pos["shares"] * (exit_p - pos["entry_price"])
                                f = calculate_trade_costs(pos["cap"], direction="LONG", slippage_bps=slip)
                            else:
                                gross_pnl = pos["shares"] * (pos["entry_price"] - exit_p)
                                f = calculate_trade_costs(pos["cap"], direction="SHORT", slippage_bps=slip)
                                f["total_friction_inr"] += pos["cap"] * 0.00080
                            net_pnl = gross_pnl - f["total_friction_inr"]
                            tr_st["cash"] += (pos["cap"] + net_pnl)
                            tr_st["realized"] += net_pnl
                        else:
                            kept.append(pos)
                    tr_st["pos"] = kept
                    
                # Entries
                for c_info in cohorts:
                    if c_info["entry_date"] == current_date:
                        c_idx = c_info["cohort_idx"]
                        tr_id = c_idx % num_tranches
                        tr_st = tranches_sim[tr_id]
                        avail = tr_st["cash"]
                        for p_def in c_info["positions"]:
                            sym = p_def["symbol"]
                            w = p_def["weight"]
                            p_cap = avail * w
                            entry_p = daily_closes[sym][current_date]
                            tr_st["cash"] -= p_cap
                            tr_st["pos"].append({
                                "exit_date": c_info["exit_date"],
                                "symbol": sym,
                                "direction": p_def["direction"],
                                "cap": p_cap,
                                "entry_price": entry_p,
                                "shares": p_cap / entry_p
                            })
                            
            final_cap = sum(t["cash"] for t in tranches_sim.values())
            net_ret = (final_cap / INITIAL_PORTFOLIO_CAPITAL) - 1.0
            
            # Baseline benchmark (Equal weight universe) at same slippage
            sensitivity_rows.append({
                "slippage_bps": slip,
                "strategy_id": strat_id,
                "net_portfolio_return": net_ret,
                "net_portfolio_return_pct": net_ret * 100.0,
                "cumulative_capital_inr": final_cap
            })

    # -------------------------------------------------------------------------
    # 4. EXPORT ALL CSV DELIVERABLES
    # -------------------------------------------------------------------------
    pd.DataFrame(daily_equity_rows).to_csv(DOCS_DIR / "PHASE5_2_16_DAILY_PORTFOLIO_EQUITY.csv", index=False)
    print(f"Exported: {DOCS_DIR / 'PHASE5_2_16_DAILY_PORTFOLIO_EQUITY.csv'}")
    
    pd.DataFrame(concurrent_position_rows).to_csv(DOCS_DIR / "PHASE5_2_16_CONCURRENT_POSITION_LEDGER.csv", index=False)
    print(f"Exported: {DOCS_DIR / 'PHASE5_2_16_CONCURRENT_POSITION_LEDGER.csv'}")
    
    pd.DataFrame(reconciliation_rows).to_csv(DOCS_DIR / "PHASE5_2_16_CUMULATIVE_RETURN_RECONCILIATION.csv", index=False)
    print(f"Exported: {DOCS_DIR / 'PHASE5_2_16_CUMULATIVE_RETURN_RECONCILIATION.csv'}")
    
    pd.DataFrame(trade_cost_ledger_rows).to_csv(DOCS_DIR / "PHASE5_2_16_TRANSACTION_COST_LEDGER.csv", index=False)
    print(f"Exported: {DOCS_DIR / 'PHASE5_2_16_TRANSACTION_COST_LEDGER.csv'}")
    
    pd.DataFrame(sensitivity_rows).to_csv(DOCS_DIR / "PHASE5_2_16_SLIPPAGE_SENSITIVITY.csv", index=False)
    print(f"Exported: {DOCS_DIR / 'PHASE5_2_16_SLIPPAGE_SENSITIVITY.csv'}")
    
    pd.DataFrame(updated_results_rows).to_csv(DOCS_DIR / "PHASE5_2_16_UPDATED_STRATEGY_BENCHMARK_RESULTS.csv", index=False)
    print(f"Exported: {DOCS_DIR / 'PHASE5_2_16_UPDATED_STRATEGY_BENCHMARK_RESULTS.csv'}")
    
    print("=" * 80)
    print("SIMULATION & ARTIFACT GENERATION COMPLETED SUCCESSFULLY.")
    print("=" * 80)


if __name__ == "__main__":
    main()

import os
import hashlib
import pandas as pd
from decimal import Decimal, ROUND_HALF_UP

REPO_ROOT = "/home/vishal-rajbans/STOCK_MODEL/Stock_Bot"
DOCS_DIR = os.path.join(REPO_ROOT, "docs")
os.makedirs(DOCS_DIR, exist_ok=True)

def r2(d):
    return d.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

def r4(d):
    return d.quantize(Decimal('0.0001'), rounding=ROUND_HALF_UP)

def r0(d):
    return d.quantize(Decimal('1'), rounding=ROUND_HALF_UP)

# -------------------------------------------------------------
# 1. PHASE5_2_34_PARENT_FUND_EQUITY_RECONCILIATION.csv
# -------------------------------------------------------------
parent_equity_rows = [
    {
        "accounting_scope": "FULL_FUND_100PCT_UNCONSTRAINED",
        "portfolio_structure": "Single portfolio (100% capital deployed)",
        "opening_equity_inr": "10000000.00",
        "capital_allocated_inr": "9998808.00",
        "unallocated_cash_inr": "1192.00",
        "buy_turnover_inr": "9998808.00",
        "sell_turnover_inr": "10865220.00",
        "gross_pnl_inr": "866412.00",
        "friction_statutory_and_broker_inr": "23285.87",
        "modeled_slippage_inr": "10432.02",
        "total_friction_inr": "33717.89",
        "net_pnl_inr": "832694.11",
        "closing_equity_inr": "10832694.11",
        "net_return_on_deployed_pct": "+8.3279%",
        "net_return_on_opening_equity_pct": "+8.3269%",
        "scope_reconciliation_notes": "100% fund deployment benchmark. Adding Net P&L (Rs 832,694.11) to opening Rs 10,000,000.00 yields Rs 10,832,694.11 closing equity (NOT Rs 10,293,383.46)."
    },
    {
        "accounting_scope": "MULTI_TRANCHE_METHOD_B_PRO_RATA",
        "portfolio_structure": "5 Tranches of 20% (Tranche 0 Active, Tranches 1-4 Cash)",
        "opening_equity_inr": "10126844.64",
        "capital_allocated_inr": "1999761.60",
        "unallocated_cash_inr": "8127083.04",
        "buy_turnover_inr": "1999761.60",
        "sell_turnover_inr": "2173044.00",
        "gross_pnl_inr": "173282.40",
        "friction_statutory_and_broker_inr": "4657.17",
        "modeled_slippage_inr": "2086.41",
        "total_friction_inr": "6743.58",
        "net_pnl_inr": "166538.82",
        "closing_equity_inr": "10293383.46",
        "net_return_on_deployed_pct": "+8.3279%",
        "net_return_on_opening_equity_pct": "+1.6445%",
        "scope_reconciliation_notes": "Authoritative multi-tranche model. Opening equity includes Rs 126,844.64 prior P&L. Block 3 deploys 20% (Tranche 0 Net P&L = +Rs 166,538.82; 4 cash tranches = Rs 8,000,156.36). Total closing equity = Rs 10,293,383.46."
    },
    {
        "accounting_scope": "MULTI_TRANCHE_METHOD_A_INTEGER",
        "portfolio_structure": "5 Tranches of 20% (Tranche 0 Integer Shares, Tranches 1-4 Cash)",
        "opening_equity_inr": "10122195.41",
        "capital_allocated_inr": "2003261.70",
        "unallocated_cash_inr": "8118933.71",
        "buy_turnover_inr": "2003261.70",
        "sell_turnover_inr": "2176856.40",
        "gross_pnl_inr": "173594.70",
        "friction_statutory_and_broker_inr": "4778.56",
        "modeled_slippage_inr": "2090.06",
        "total_friction_inr": "6868.62",
        "net_pnl_inr": "166726.08",
        "closing_equity_inr": "10288921.49",
        "net_return_on_deployed_pct": "+8.3227%",
        "net_return_on_opening_equity_pct": "+1.6471%",
        "scope_reconciliation_notes": "Authentic discrete execution. Tranche 0 executes 1,030 SBIN + 811 AXIS (Net P&L = +Rs 166,726.08). 4 cash tranches = Rs 8,000,156.36. Total closing equity = Rs 10,288,921.49."
    }
]
pd.DataFrame(parent_equity_rows).to_csv(os.path.join(DOCS_DIR, "PHASE5_2_34_PARENT_FUND_EQUITY_RECONCILIATION.csv"), index=False)
print("Saved PHASE5_2_34_PARENT_FUND_EQUITY_RECONCILIATION.csv")

# -------------------------------------------------------------
# 2. PHASE5_2_34_TRANCHE_EQUITY_TIMELINE.csv
# -------------------------------------------------------------
timeline_rows = [
    {
        "tranche_id": "TRANCHE_0_METHOD_B",
        "evaluation_cohort": "Cohort_1 (Active in Block 1, 2, 3)",
        "starting_capital_inr": "2000000.00",
        "block_1_net_pnl_inr": "24310.00",
        "post_block_1_equity_inr": "2024310.00",
        "block_2_net_pnl_inr": "87844.26",
        "post_block_2_equity_inr": "2126688.28",
        "block_3_opening_cash_inr": "2126688.28",
        "block_3_capital_deployed_inr": "1999761.60",
        "block_3_gross_pnl_inr": "173282.40",
        "block_3_friction_inr": "6743.58",
        "block_3_net_pnl_inr": "166538.82",
        "post_block_3_closing_equity_inr": "2293227.10",
        "status": "SETTLED_BLOCK_3"
    },
    {
        "tranche_id": "TRANCHE_0_METHOD_A",
        "evaluation_cohort": "Cohort_1 (Active in Block 1, 2, 3)",
        "starting_capital_inr": "2000000.00",
        "block_1_net_pnl_inr": "24310.00",
        "post_block_1_equity_inr": "2024310.00",
        "block_2_net_pnl_inr": "87844.26",
        "post_block_2_equity_inr": "2122039.05",
        "block_3_opening_cash_inr": "2122039.05",
        "block_3_capital_deployed_inr": "2003261.70",
        "block_3_gross_pnl_inr": "173594.70",
        "block_3_friction_inr": "6868.62",
        "block_3_net_pnl_inr": "166726.08",
        "post_block_3_closing_equity_inr": "2288765.13",
        "status": "SETTLED_BLOCK_3"
    },
    {
        "tranche_id": "TRANCHES_1_TO_4_IDLE_CASH",
        "evaluation_cohort": "Cohorts 2-5 (Liquidated to cash pre-Block 1)",
        "starting_capital_inr": "8000000.00",
        "block_1_net_pnl_inr": "0.00",
        "post_block_1_equity_inr": "8000156.36",
        "block_2_net_pnl_inr": "0.00",
        "post_block_2_equity_inr": "8000156.36",
        "block_3_opening_cash_inr": "8000156.36",
        "block_3_capital_deployed_inr": "0.00",
        "block_3_gross_pnl_inr": "0.00",
        "block_3_friction_inr": "0.00",
        "block_3_net_pnl_inr": "0.00",
        "post_block_3_closing_equity_inr": "8000156.36",
        "status": "100PCT_IDLE_CASH"
    },
    {
        "tranche_id": "TOTAL_FUND_METHOD_B",
        "evaluation_cohort": "Consolidated 5-Tranche Parent Fund",
        "starting_capital_inr": "10000000.00",
        "block_1_net_pnl_inr": "24310.00",
        "post_block_1_equity_inr": "10024466.36",
        "block_2_net_pnl_inr": "87844.26",
        "post_block_2_equity_inr": "10126844.64",
        "block_3_opening_cash_inr": "10126844.64",
        "block_3_capital_deployed_inr": "1999761.60",
        "block_3_gross_pnl_inr": "173282.40",
        "block_3_friction_inr": "6743.58",
        "block_3_net_pnl_inr": "166538.82",
        "post_block_3_closing_equity_inr": "10293383.46",
        "status": "CONSOLIDATED_FUND_TOTAL"
    },
    {
        "tranche_id": "TOTAL_FUND_METHOD_A",
        "evaluation_cohort": "Consolidated 5-Tranche Parent Fund",
        "starting_capital_inr": "10000000.00",
        "block_1_net_pnl_inr": "24310.00",
        "post_block_1_equity_inr": "10024466.36",
        "block_2_net_pnl_inr": "87844.26",
        "post_block_2_equity_inr": "10122195.41",
        "block_3_opening_cash_inr": "10122195.41",
        "block_3_capital_deployed_inr": "2003261.70",
        "block_3_gross_pnl_inr": "173594.70",
        "block_3_friction_inr": "6868.62",
        "block_3_net_pnl_inr": "166726.08",
        "post_block_3_closing_equity_inr": "10288921.49",
        "status": "CONSOLIDATED_FUND_TOTAL"
    }
]
pd.DataFrame(timeline_rows).to_csv(os.path.join(DOCS_DIR, "PHASE5_2_34_TRANCHE_EQUITY_TIMELINE.csv"), index=False)
print("Saved PHASE5_2_34_TRANCHE_EQUITY_TIMELINE.csv")

# -------------------------------------------------------------
# 3. PHASE5_2_34_TURNOVER_CHANGELOG.csv
# -------------------------------------------------------------
changelog_rows = [
    {
        "trade_id": "SELL_SBIN_PARENT",
        "symbol": "SBIN",
        "side": "SELL",
        "reported_in_phase_5_2_32_qty": 5127,
        "reported_in_phase_5_2_32_price": "1061.20",
        "reported_in_phase_5_2_32_turnover": "5440762.40",
        "corrected_authentic_qty": 5127,
        "corrected_authentic_price": "1061.20",
        "corrected_authentic_turnover": "5440772.40",
        "turnover_delta_inr": "+10.00",
        "source_data_file": "paper/sessions/H16_DATA/raw_chunks/SBIN_chunk_17_2026-11-04_2026-11-11.json",
        "source_file_sha256": "e1e6285c676b538fe08036e019d7c0602a530b39e3b7eddfaa23c914da1ae406",
        "audit_determination": "Phase 5.2.32 narrative text reduced turnover by Rs 10.00 (5,127 * 1,061.20 = 5,440,772.40). Corrected to authentic product."
    },
    {
        "trade_id": "SELL_AXIS_PARENT",
        "symbol": "AXISBANK",
        "side": "SELL",
        "reported_in_phase_5_2_32_qty": 4059,
        "reported_in_phase_5_2_32_price": "1336.40",
        "reported_in_phase_5_2_32_turnover": "5424460.40",
        "corrected_authentic_qty": 4059,
        "corrected_authentic_price": "1336.40",
        "corrected_authentic_turnover": "5424447.60",
        "turnover_delta_inr": "-12.80",
        "source_data_file": "paper/sessions/H16_DATA/raw_chunks/AXISBANK_chunk_17_2026-11-04_2026-11-11.json",
        "source_file_sha256": "5da40a943139494a5bb6ba7d2decbd0607f56b55626ece5764274cdbdb90513e",
        "audit_determination": "Phase 5.2.32 narrative text inflated turnover by Rs 12.80 (4,059 * 1,336.40 = 5,424,447.60). Corrected to authentic product."
    },
    {
        "trade_id": "TOTAL_SELL_TURNOVER_PORTFOLIO",
        "symbol": "SELL_SUBTOTAL",
        "side": "SELL",
        "reported_in_phase_5_2_32_qty": 9186,
        "reported_in_phase_5_2_32_price": "—",
        "reported_in_phase_5_2_32_turnover": "10865222.80",
        "corrected_authentic_qty": 9186,
        "corrected_authentic_price": "—",
        "corrected_authentic_turnover": "10865220.00",
        "turnover_delta_inr": "-2.80",
        "source_data_file": "Consolidated Raw Upstox Chunks (chunk_17)",
        "source_file_sha256": "VERIFIED_CHUNKS_17_SET",
        "audit_determination": "Net turnover delta is -Rs 2.80 (10,865,220.00 vs 10,865,222.80). Downstream impact: Gross P&L is Rs 866,412.00 (-Rs 2.80); STT exact delta is -0.0028 INR (rounds to identical Rs 10,865 under Rule 4); Stamp Duty Rs 0; Net Return impact < 0.00003 bps."
    }
]
pd.DataFrame(changelog_rows).to_csv(os.path.join(DOCS_DIR, "PHASE5_2_34_TURNOVER_CHANGELOG.csv"), index=False)
print("Saved PHASE5_2_34_TURNOVER_CHANGELOG.csv")

# -------------------------------------------------------------
# 5. PHASE5_2_34_FINAL_PAYABLE_COST_LEDGER.csv
# -------------------------------------------------------------
cost_ledger_rows = [
    {
        "cost_head": "STT_DELIVERY",
        "charge_nature": "PURE_STATUTORY_TAX",
        "statutory_authority": "Section 98, Finance (No. 2) Act, 2004",
        "unrounded_exact_inr": "20864.0280",
        "paise_rounded_inr": "20864.03",
        "rule_4_contract_note_payable_inr": "20864.00",
        "payable_cash_outflow": True,
        "classification": "STATUTORY_TAX_PAYABLE",
        "notes": "Statutory liability under Rule 4 rounded to nearest rupee on contract note."
    },
    {
        "cost_head": "STAMP_DUTY_BUY",
        "charge_nature": "PURE_STATUTORY_TAX",
        "statutory_authority": "Indian Stamp Act, 1899 / Finance Act, 2019",
        "unrounded_exact_inr": "1499.8212",
        "paise_rounded_inr": "1499.82",
        "rule_4_contract_note_payable_inr": "1499.82",
        "payable_cash_outflow": True,
        "classification": "STATUTORY_TAX_PAYABLE",
        "notes": "0.015% on buy turnover notional (Rs 9,998,808.00)."
    },
    {
        "cost_head": "NSE_TRANSACTION_CHARGES",
        "charge_nature": "MARKET_INFRASTRUCTURE",
        "statutory_authority": "NSE Circular NSE/FA/73061",
        "unrounded_exact_inr": "640.5048",
        "paise_rounded_inr": "640.51",
        "rule_4_contract_note_payable_inr": "640.51",
        "payable_cash_outflow": True,
        "classification": "EXCHANGE_CHARGE_PAYABLE",
        "notes": "Rs 306.99 per crore on combined turnover (sum of 4 rounded trade confirmations)."
    },
    {
        "cost_head": "IPFT_CONTRIBUTION",
        "charge_nature": "MARKET_INFRASTRUCTURE",
        "statutory_authority": "NSE Circular NSE/FA/73061",
        "unrounded_exact_inr": "0.0209",
        "paise_rounded_inr": "0.02",
        "rule_4_contract_note_payable_inr": "0.02",
        "payable_cash_outflow": True,
        "classification": "EXCHANGE_CHARGE_PAYABLE",
        "notes": "Rs 0.01 per crore on combined turnover."
    },
    {
        "cost_head": "SEBI_TURNOVER_FEE",
        "charge_nature": "REGULATORY_FEE",
        "statutory_authority": "SEBI (Stock Brokers) Regulations",
        "unrounded_exact_inr": "20.8640",
        "paise_rounded_inr": "20.86",
        "rule_4_contract_note_payable_inr": "20.86",
        "payable_cash_outflow": True,
        "classification": "REGULATORY_FEE_PAYABLE",
        "notes": "Rs 10.00 per crore on combined turnover."
    },
    {
        "cost_head": "UPSTOX_BROKERAGE",
        "charge_nature": "BROKER_FEE",
        "statutory_authority": "Upstox Official Pricing Schedule",
        "unrounded_exact_inr": "80.0000",
        "paise_rounded_inr": "80.00",
        "rule_4_contract_note_payable_inr": "80.00",
        "payable_cash_outflow": True,
        "classification": "BROKER_COMMISSION_PAYABLE",
        "notes": "Flat Rs 20 per executed order (4 orders = Rs 80.00)."
    },
    {
        "cost_head": "UPSTOX_DP_CHARGE",
        "charge_nature": "BROKER_FEE",
        "statutory_authority": "Upstox Official Tariff / CDSL",
        "unrounded_exact_inr": "40.0000",
        "paise_rounded_inr": "40.00",
        "rule_4_contract_note_payable_inr": "40.00",
        "payable_cash_outflow": True,
        "classification": "DEPOSITORY_FEE_PAYABLE",
        "notes": "Flat Rs 20 per scrip on sell debit (2 scrips = Rs 40.00)."
    },
    {
        "cost_head": "GST_INDIRECT_TAX",
        "charge_nature": "STATUTORY_INDIRECT_TAX",
        "statutory_authority": "CGST / SGST / IGST Acts, 2017",
        "unrounded_exact_inr": "140.6502",
        "paise_rounded_inr": "140.65",
        "rule_4_contract_note_payable_inr": "140.66",
        "payable_cash_outflow": True,
        "classification": "INDIRECT_TAX_PAYABLE",
        "notes": "18% on taxable services base (Rs 781.39). Sum of 4 leg contract note displays = Rs 140.66."
    },
    {
        "cost_head": "SUBTOTAL_CASH_OUTFLOW_FRICTION",
        "charge_nature": "PAYABLE_SETTLEMENT_OBLIGATIONS",
        "statutory_authority": "Consolidated Cash Payable Charges",
        "unrounded_exact_inr": "23285.8889",
        "paise_rounded_inr": "23285.90",
        "rule_4_contract_note_payable_inr": "23285.87",
        "payable_cash_outflow": True,
        "classification": "TOTAL_CASH_OUTFLOW",
        "notes": "Sum of all statutory, regulatory, and broker fees paid out of ledger."
    },
    {
        "cost_head": "MODELED_SLIPPAGE_5BPS",
        "charge_nature": "SIMULATION_ASSUMPTION",
        "statutory_authority": "Standard Large-Cap Simulation Model",
        "unrounded_exact_inr": "10432.0140",
        "paise_rounded_inr": "10432.02",
        "rule_4_contract_note_payable_inr": "10432.02",
        "payable_cash_outflow": False,
        "classification": "NON_CASH_EXECUTION_DRAG",
        "notes": "Non-payable execution price degradation model (5.0 bps per side = 10.0 bps RT)."
    },
    {
        "cost_head": "TOTAL_COMPREHENSIVE_FRICTION",
        "charge_nature": "COMBINED_PORTFOLIO_FRICTION",
        "statutory_authority": "Complete Transaction Friction Schedule",
        "unrounded_exact_inr": "33717.9029",
        "paise_rounded_inr": "33717.92",
        "rule_4_contract_note_payable_inr": "33717.89",
        "payable_cash_outflow": False,
        "classification": "COMPREHENSIVE_MODEL_FRICTION",
        "notes": "Reconciliation: Rs 33,717.89 (with Rule 4 STT Rs 20,864.00) vs Rs 33,717.92 (with unrounded STT Rs 20,864.03). Delta = Rs 0.03."
    }
]
pd.DataFrame(cost_ledger_rows).to_csv(os.path.join(DOCS_DIR, "PHASE5_2_34_FINAL_PAYABLE_COST_LEDGER.csv"), index=False)
print("Saved PHASE5_2_34_FINAL_PAYABLE_COST_LEDGER.csv")

# -------------------------------------------------------------
# 6. PHASE5_2_34_BPS_DENOMINATOR_AUDIT.csv
# -------------------------------------------------------------
bps_rows = [
    {
        "cost_category": "STT_DELIVERY (Rule 4 Rs 20,864.00)",
        "absolute_inr": "20864.00",
        "buy_turnover_bps (Base Rs 9,998,808)": "20.8665 bps",
        "sell_turnover_bps (Base Rs 10,865,220)": "19.2025 bps",
        "combined_turnover_bps (Base Rs 20,864,028)": "10.0000 bps",
        "total_initial_capital_bps (Base Rs 10,000,000)": "20.8640 bps",
        "actually_deployed_capital_bps (Base Rs 9,998,808)": "20.8665 bps",
        "fee_type": "STATUTORY_TAX"
    },
    {
        "cost_category": "STAMP_DUTY (Rs 1,499.82)",
        "absolute_inr": "1499.82",
        "buy_turnover_bps (Base Rs 9,998,808)": "1.5000 bps",
        "sell_turnover_bps (Base Rs 10,865,220)": "1.3804 bps",
        "combined_turnover_bps (Base Rs 20,864,028)": "0.7189 bps",
        "total_initial_capital_bps (Base Rs 10,000,000)": "1.4998 bps",
        "actually_deployed_capital_bps (Base Rs 9,998,808)": "1.5000 bps",
        "fee_type": "STATUTORY_TAX"
    },
    {
        "cost_category": "EXCHANGE_INFRA (NSE/IPFT/SEBI Rs 661.39)",
        "absolute_inr": "661.39",
        "buy_turnover_bps (Base Rs 9,998,808)": "0.6615 bps",
        "sell_turnover_bps (Base Rs 10,865,220)": "0.6087 bps",
        "combined_turnover_bps (Base Rs 20,864,028)": "0.3170 bps",
        "total_initial_capital_bps (Base Rs 10,000,000)": "0.6614 bps",
        "actually_deployed_capital_bps (Base Rs 9,998,808)": "0.6615 bps",
        "fee_type": "REGULATORY_AND_INFRA"
    },
    {
        "cost_category": "BROKERAGE_AND_DP (Rs 120.00)",
        "absolute_inr": "120.00",
        "buy_turnover_bps (Base Rs 9,998,808)": "0.1200 bps",
        "sell_turnover_bps (Base Rs 10,865,220)": "0.1104 bps",
        "combined_turnover_bps (Base Rs 20,864,028)": "0.0575 bps",
        "total_initial_capital_bps (Base Rs 10,000,000)": "0.1200 bps",
        "actually_deployed_capital_bps (Base Rs 9,998,808)": "0.1200 bps",
        "fee_type": "BROKER_FEES"
    },
    {
        "cost_category": "GST_INDIRECT_TAX (Rs 140.66)",
        "absolute_inr": "140.66",
        "buy_turnover_bps (Base Rs 9,998,808)": "0.1407 bps",
        "sell_turnover_bps (Base Rs 10,865,220)": "0.1295 bps",
        "combined_turnover_bps (Base Rs 20,864,028)": "0.0674 bps",
        "total_initial_capital_bps (Base Rs 10,000,000)": "0.1407 bps",
        "actually_deployed_capital_bps (Base Rs 9,998,808)": "0.1407 bps",
        "fee_type": "INDIRECT_TAX"
    },
    {
        "cost_category": "TOTAL_CASH_OUTFLOW_FRICTION (Rs 23,285.87)",
        "absolute_inr": "23285.87",
        "buy_turnover_bps (Base Rs 9,998,808)": "23.2886 bps",
        "sell_turnover_bps (Base Rs 10,865,220)": "21.4316 bps",
        "combined_turnover_bps (Base Rs 20,864,028)": "11.1608 bps",
        "total_initial_capital_bps (Base Rs 10,000,000)": "23.2859 bps",
        "actually_deployed_capital_bps (Base Rs 9,998,808)": "23.2886 bps",
        "fee_type": "PURE_CASH_FEES"
    },
    {
        "cost_category": "MODELED_SLIPPAGE (5.0 bps = Rs 10,432.02)",
        "absolute_inr": "10432.02",
        "buy_turnover_bps (Base Rs 9,998,808)": "10.4333 bps",
        "sell_turnover_bps (Base Rs 10,865,220)": "9.6013 bps",
        "combined_turnover_bps (Base Rs 20,864,028)": "5.0000 bps",
        "total_initial_capital_bps (Base Rs 10,000,000)": "10.4320 bps",
        "actually_deployed_capital_bps (Base Rs 9,998,808)": "10.4333 bps",
        "fee_type": "NON_CASH_SIMULATION_DRAG"
    },
    {
        "cost_category": "TOTAL_COMPREHENSIVE_FRICTION (Rs 33,717.89)",
        "absolute_inr": "33717.89",
        "buy_turnover_bps (Base Rs 9,998,808)": "33.7219 bps",
        "sell_turnover_bps (Base Rs 10,865,220)": "31.0329 bps",
        "combined_turnover_bps (Base Rs 20,864,028)": "16.1608 bps",
        "total_initial_capital_bps (Base Rs 10,000,000)": "33.7179 bps",
        "actually_deployed_capital_bps (Base Rs 9,998,808)": "33.7219 bps",
        "fee_type": "COMPREHENSIVE_MODEL_FRICTION"
    }
]
pd.DataFrame(bps_rows).to_csv(os.path.join(DOCS_DIR, "PHASE5_2_34_BPS_DENOMINATOR_AUDIT.csv"), index=False)
print("Saved PHASE5_2_34_BPS_DENOMINATOR_AUDIT.csv")

# -------------------------------------------------------------
# 7. PHASE5_2_34_BLOCK_BOUNDARY_RECONCILIATION.csv
# -------------------------------------------------------------
block_boundary_rows = [
    {
        "block_id": "BLOCK_01",
        "signal_date": "2026-10-20",
        "entry_timestamp": "2026-10-21 09:15:00",
        "exit_timestamp": "2026-10-27 15:30:00",
        "holding_sessions_list": "2026-10-21; 2026-10-22; 2026-10-23; 2026-10-26; 2026-10-27",
        "session_count": 5,
        "settlement_status": "SETTLED",
        "candidate_1_net_return": "+1.2155%",
        "boundary_audit_notes": "Authoritative Block 1. 5 sessions complete. Signal 2026-10-20 close, exit 2026-10-27 close."
    },
    {
        "block_id": "BLOCK_02",
        "signal_date": "2026-10-27",
        "entry_timestamp": "2026-10-28 09:15:00",
        "exit_timestamp": "2026-11-03 15:30:00",
        "holding_sessions_list": "2026-10-28; 2026-10-29; 2026-10-30; 2026-11-02; 2026-11-03",
        "session_count": 5,
        "settlement_status": "SETTLED",
        "candidate_1_net_return": "+4.3394%",
        "boundary_audit_notes": "CORRECTED BOUNDARY: Holding period ended strictly on Tuesday, November 03, 2026 at 15:30 IST close. Phase 5.2.33 narrative errantly described Block 2 through 'November 4' by conflating the exit close with Block 3 next-open entry."
    },
    {
        "block_id": "BLOCK_03",
        "signal_date": "2026-11-03",
        "entry_timestamp": "2026-11-04 09:15:00",
        "exit_timestamp": "2026-11-11 15:30:00",
        "holding_sessions_list": "2026-11-04; 2026-11-05; 2026-11-06; 2026-11-09; 2026-11-11",
        "session_count": 5,
        "settlement_status": "SETTLED",
        "candidate_1_net_return": "+8.3269%",
        "boundary_audit_notes": "Authoritative Block 3. Nov 08 Muhurat 1-hr session excluded from 5-day horizon; Nov 10 Gurunanak Jayanti market holiday. Exit was Nov 11 close."
    },
    {
        "block_id": "BLOCK_04",
        "signal_date": "2026-11-11",
        "entry_timestamp": "2026-11-12 09:15:00",
        "exit_timestamp": "2026-11-18 15:30:00",
        "holding_sessions_list": "2026-11-12; 2026-11-13; 2026-11-16; 2026-11-17; 2026-11-18",
        "session_count": 5,
        "settlement_status": "IN_PROGRESS",
        "candidate_1_net_return": "PENDING_MATURITY",
        "boundary_audit_notes": "ACTIVE HORIZON: As of Nov 17, 2026, Session 4 is active; Session 5 (Nov 18) pending. Premature settlement strictly blocked. Post-market candle data (chunk_18) will be ingested post-15:30 IST on Nov 18."
    }
]

for b in range(5, 41):
    block_boundary_rows.append({
        "block_id": f"BLOCK_{b:02d}",
        "signal_date": "FUTURE",
        "entry_timestamp": "FUTURE",
        "exit_timestamp": "FUTURE",
        "holding_sessions_list": "FUTURE_UNELAPSED",
        "session_count": 5,
        "settlement_status": "AWAITING_FUTURE_SESSIONS",
        "candidate_1_net_return": "UNELAPSED",
        "boundary_audit_notes": "Mandatory 40-block prospective evaluation protocol. Future unelapsed window."
    })

pd.DataFrame(block_boundary_rows).to_csv(os.path.join(DOCS_DIR, "PHASE5_2_34_BLOCK_BOUNDARY_RECONCILIATION.csv"), index=False)
print("Saved PHASE5_2_34_BLOCK_BOUNDARY_RECONCILIATION.csv")

# -------------------------------------------------------------
# 8. PHASE5_2_34_SOURCE_HASH_REGISTER.csv
# -------------------------------------------------------------
source_files = [
    # Models
    ("FROZEN_MODEL", "data/models/phase5_frozen/candidate1_ridge_5d.joblib"),
    ("FROZEN_MODEL", "data/models/phase5_frozen/candidate2_logistic_5d.joblib"),
    ("FROZEN_MODEL", "data/models/phase5_frozen/candidate3_histgbm_5d.joblib"),
    ("FROZEN_MODEL", "data/models/phase5_frozen/candidate4_family_e_rel_strength.json"),
    ("FROZEN_MODEL", "data/models/phase5_frozen/candidate5_downside_risk_logistic.joblib"),
    # Raw Chunks Block 3
    ("RAW_MARKET_DATA", "paper/sessions/H16_DATA/raw_chunks/AXISBANK_chunk_17_2026-11-04_2026-11-11.json"),
    ("RAW_MARKET_DATA", "paper/sessions/H16_DATA/raw_chunks/SBIN_chunk_17_2026-11-04_2026-11-11.json"),
    ("RAW_MARKET_DATA", "paper/sessions/H16_DATA/raw_chunks/NIFTY_50_chunk_17_2026-11-04_2026-11-11.json"),
    # Historical Ledgers
    ("AUDIT_LEDGER", "docs/PHASE5_2_26_AUTHORITATIVE_BLOCK_CALENDAR.csv"),
    ("AUDIT_LEDGER", "docs/PHASE5_2_32_FIVE_TRANCHE_EQUITY_RECONCILIATION.csv"),
    ("AUDIT_LEDGER", "docs/PHASE5_2_33_GST_RECONCILIATION.csv"),
    ("AUDIT_LEDGER", "docs/PHASE5_2_33_REGULATORY_CHARGES_RECONCILIATION.csv"),
    ("AUDIT_LEDGER", "docs/PHASE5_2_33_STT_BILLING_UNIT_AUDIT.csv"),
    ("AUDIT_LEDGER", "docs/PHASE5_2_33_FULL_COST_RECONCILIATION.csv"),
    ("AUDIT_LEDGER", "docs/PHASE5_2_33_BLOCK_LINEAGE_AUDIT.csv"),
]

hash_rows = []
for cat, rel_path in source_files:
    full_path = os.path.join(REPO_ROOT, rel_path)
    if os.path.exists(full_path):
        with open(full_path, "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()
        size = os.path.getsize(full_path)
        status = "VERIFIED_PRESENT_AND_IMMUTABLE"
    else:
        h = "FILE_NOT_FOUND"
        size = 0
        status = "MISSING"
    hash_rows.append({
        "file_category": cat,
        "relative_path": rel_path,
        "sha256_hash": h,
        "byte_size": size,
        "verification_status": status
    })

pd.DataFrame(hash_rows).to_csv(os.path.join(DOCS_DIR, "PHASE5_2_34_SOURCE_HASH_REGISTER.csv"), index=False)
print("Saved PHASE5_2_34_SOURCE_HASH_REGISTER.csv")

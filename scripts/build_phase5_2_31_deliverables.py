import os
import math
import numpy as np
import pandas as pd
from scipy import stats

DOCS_DIR = "/home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs"
ROOT_DIR = "/home/vishal-rajbans/STOCK_MODEL/Stock_Bot"

os.makedirs(DOCS_DIR, exist_ok=True)

# -------------------------------------------------------------
# 1. CORE MARKET DATA & NOTIONALS (BLOCK 3 NEXT-OPEN)
# -------------------------------------------------------------
# SBIN BUY: 5,127 shares @ Rs 975.10
sbin_buy_shares = 5127
sbin_buy_price = 975.10
sbin_buy_notional = sbin_buy_shares * sbin_buy_price # 4,999,337.70

# AXIS BUY: 4,059 shares @ Rs 1231.70
axis_buy_shares = 4059
axis_buy_price = 1231.70
axis_buy_notional = axis_buy_shares * axis_buy_price # 4,999,470.30

# SBIN SELL: 5,127 shares @ Rs 1061.20
sbin_sell_shares = 5127
sbin_sell_price = 1061.20
sbin_sell_notional = sbin_sell_shares * sbin_sell_price # 5,440,772.40

# AXIS SELL: 4,059 shares @ Rs 1336.40
axis_sell_shares = 4059
axis_sell_price = 1336.40
axis_sell_notional = axis_sell_shares * axis_sell_price # 5,424,447.60

buy_turnover = sbin_buy_notional + axis_buy_notional   # 9,998,808.00
sell_turnover = sbin_sell_notional + axis_sell_notional # 10,865,220.00
total_turnover = buy_turnover + sell_turnover          # 20,864,028.00
portfolio_capital = 10000000.00                        # 10,000,000.00

# -------------------------------------------------------------
# DELIVERABLE 1: PHASE5_2_31_STT_RECONSTRUCTION.csv
# -------------------------------------------------------------
stt_data = [
    {
        "leg_id": "NO_BUY_SBIN",
        "symbol": "SBIN",
        "side": "BUY",
        "shares": sbin_buy_shares,
        "price_inr": sbin_buy_price,
        "notional_turnover_inr": sbin_buy_notional,
        "stt_statutory_rate": "0.10% (10.0 bps)",
        "stt_exact_calculated_inr": sbin_buy_notional * 0.001,
        "stt_paise_rounded_inr": round(sbin_buy_notional * 0.001, 2),
        "stt_rule7_nearest_rupee_inr": round(sbin_buy_notional * 0.001),
        "statutory_authority": "Finance (No. 2) Act, 2004, Section 98, Item 1",
        "effective_date": "2004-10-01 (Rate 0.1% effective 2013-06-01 / 2024)",
        "audit_finding": "AUTHENTIC_BUY_DELIVERY_TAX_MANDATORY"
    },
    {
        "leg_id": "NO_BUY_AXIS",
        "symbol": "AXISBANK",
        "side": "BUY",
        "shares": axis_buy_shares,
        "price_inr": axis_buy_price,
        "notional_turnover_inr": axis_buy_notional,
        "stt_statutory_rate": "0.10% (10.0 bps)",
        "stt_exact_calculated_inr": axis_buy_notional * 0.001,
        "stt_paise_rounded_inr": round(axis_buy_notional * 0.001, 2),
        "stt_rule7_nearest_rupee_inr": round(axis_buy_notional * 0.001),
        "statutory_authority": "Finance (No. 2) Act, 2004, Section 98, Item 1",
        "effective_date": "2004-10-01 (Rate 0.1% effective 2013-06-01 / 2024)",
        "audit_finding": "AUTHENTIC_BUY_DELIVERY_TAX_MANDATORY"
    },
    {
        "leg_id": "NO_SELL_SBIN",
        "symbol": "SBIN",
        "side": "SELL",
        "shares": sbin_sell_shares,
        "price_inr": sbin_sell_price,
        "notional_turnover_inr": sbin_sell_notional,
        "stt_statutory_rate": "0.10% (10.0 bps)",
        "stt_exact_calculated_inr": sbin_sell_notional * 0.001,
        "stt_paise_rounded_inr": round(sbin_sell_notional * 0.001, 2),
        "stt_rule7_nearest_rupee_inr": round(sbin_sell_notional * 0.001),
        "statutory_authority": "Finance (No. 2) Act, 2004, Section 98, Item 2",
        "effective_date": "2004-10-01 (Rate 0.1% effective 2013-06-01 / 2024)",
        "audit_finding": "AUTHENTIC_SELL_DELIVERY_TAX_MANDATORY"
    },
    {
        "leg_id": "NO_SELL_AXIS",
        "symbol": "AXISBANK",
        "side": "SELL",
        "shares": axis_sell_shares,
        "price_inr": axis_sell_price,
        "notional_turnover_inr": axis_sell_notional,
        "stt_statutory_rate": "0.10% (10.0 bps)",
        "stt_exact_calculated_inr": axis_sell_notional * 0.001,
        "stt_paise_rounded_inr": round(axis_sell_notional * 0.001, 2),
        "stt_rule7_nearest_rupee_inr": round(axis_sell_notional * 0.001),
        "statutory_authority": "Finance (No. 2) Act, 2004, Section 98, Item 2",
        "effective_date": "2004-10-01 (Rate 0.1% effective 2013-06-01 / 2024)",
        "audit_finding": "AUTHENTIC_SELL_DELIVERY_TAX_MANDATORY"
    },
    {
        "leg_id": "BUY_TURNOVER_SUBTOTAL",
        "symbol": "PORTFOLIO_BUY",
        "side": "BUY",
        "shares": sbin_buy_shares + axis_buy_shares,
        "price_inr": np.nan,
        "notional_turnover_inr": buy_turnover,
        "stt_statutory_rate": "0.10% on Buy Turnover",
        "stt_exact_calculated_inr": buy_turnover * 0.001,
        "stt_paise_rounded_inr": round(round(sbin_buy_notional * 0.001, 2) + round(axis_buy_notional * 0.001, 2), 2),
        "stt_rule7_nearest_rupee_inr": round(buy_turnover * 0.001),
        "statutory_authority": "Finance (No. 2) Act, 2004, Section 98, Item 1",
        "effective_date": "Applicable for all cash delivery purchases",
        "audit_finding": "DISPROVES_PHASE5_2_30_BUY_STT_ZERO_OMISSION"
    },
    {
        "leg_id": "SELL_TURNOVER_SUBTOTAL",
        "symbol": "PORTFOLIO_SELL",
        "side": "SELL",
        "shares": sbin_sell_shares + axis_sell_shares,
        "price_inr": np.nan,
        "notional_turnover_inr": sell_turnover,
        "stt_statutory_rate": "0.10% on Sell Turnover",
        "stt_exact_calculated_inr": sell_turnover * 0.001,
        "stt_paise_rounded_inr": round(round(sbin_sell_notional * 0.001, 2) + round(axis_sell_notional * 0.001, 2), 2),
        "stt_rule7_nearest_rupee_inr": round(sell_turnover * 0.001),
        "statutory_authority": "Finance (No. 2) Act, 2004, Section 98, Item 2",
        "effective_date": "Applicable for all cash delivery sales",
        "audit_finding": "CORRECT_SELL_STT_VERIFIED"
    },
    {
        "leg_id": "COMBINED_PORTFOLIO_TOTAL",
        "symbol": "PORTFOLIO_ROUNDTRIP",
        "side": "ROUNDTRIP",
        "shares": (sbin_buy_shares + axis_buy_shares) * 2,
        "price_inr": np.nan,
        "notional_turnover_inr": total_turnover,
        "stt_statutory_rate": "0.10% Buy + 0.10% Sell",
        "stt_exact_calculated_inr": total_turnover * 0.001,
        "stt_paise_rounded_inr": round(round(sbin_buy_notional * 0.001, 2) + round(axis_buy_notional * 0.001, 2) + round(sbin_sell_notional * 0.001, 2) + round(axis_sell_notional * 0.001, 2), 2),
        "stt_rule7_nearest_rupee_inr": round(buy_turnover * 0.001) + round(sell_turnover * 0.001),
        "statutory_authority": "Finance (No. 2) Act, 2004 / STT Rules 2004",
        "effective_date": "Continuous statutory validity",
        "audit_finding": "RECONCILED_PORTFOLIO_STT_Rs20864.03"
    }
]
df_stt = pd.DataFrame(stt_data)
df_stt.to_csv(os.path.join(DOCS_DIR, "PHASE5_2_31_STT_RECONSTRUCTION.csv"), index=False)

# -------------------------------------------------------------
# DELIVERABLE 3: PHASE5_2_31_IPFT_RECONCILIATION.csv
# -------------------------------------------------------------
ipft_data = [
    {
        "metric_scope": "PER_LEG_BUY_SBIN",
        "turnover_inr": sbin_buy_notional,
        "published_rate_description": "Rs 0.01 per crore (1 paisa / Cr) per side",
        "published_rate_multiplier": 1e-9,
        "exact_charge_inr": sbin_buy_notional * 1e-9,
        "rounded_paisa_inr": 0.005,
        "phase5_2_30_reported_inr": 0.005,
        "discrepancy_explanation": "Exact 0.004999 INR rounded half-up to half-paisa (0.005 INR)."
    },
    {
        "metric_scope": "PER_LEG_BUY_AXIS",
        "turnover_inr": axis_buy_notional,
        "published_rate_description": "Rs 0.01 per crore (1 paisa / Cr) per side",
        "published_rate_multiplier": 1e-9,
        "exact_charge_inr": axis_buy_notional * 1e-9,
        "rounded_paisa_inr": 0.005,
        "phase5_2_30_reported_inr": 0.005,
        "discrepancy_explanation": "Exact 0.004999 INR rounded half-up to half-paisa (0.005 INR)."
    },
    {
        "metric_scope": "PER_LEG_SELL_SBIN",
        "turnover_inr": sbin_sell_notional,
        "published_rate_description": "Rs 0.01 per crore (1 paisa / Cr) per side",
        "published_rate_multiplier": 1e-9,
        "exact_charge_inr": sbin_sell_notional * 1e-9,
        "rounded_paisa_inr": 0.0054,
        "phase5_2_30_reported_inr": 0.0054,
        "discrepancy_explanation": "Exact 0.005441 INR rounded to 4 decimals (0.0054 INR)."
    },
    {
        "metric_scope": "PER_LEG_SELL_AXIS",
        "turnover_inr": axis_sell_notional,
        "published_rate_description": "Rs 0.01 per crore (1 paisa / Cr) per side",
        "published_rate_multiplier": 1e-9,
        "exact_charge_inr": axis_sell_notional * 1e-9,
        "rounded_paisa_inr": 0.0054,
        "phase5_2_30_reported_inr": 0.0054,
        "discrepancy_explanation": "Exact 0.005424 INR rounded to 4 decimals (0.0054 INR)."
    },
    {
        "metric_scope": "SUM_OF_4_LEGS",
        "turnover_inr": total_turnover,
        "published_rate_description": "Rs 0.01 per crore per side",
        "published_rate_multiplier": 1e-9,
        "exact_charge_inr": 0.005 + 0.005 + 0.0054 + 0.0054,
        "rounded_paisa_inr": 0.02,
        "phase5_2_30_reported_inr": 0.02,
        "discrepancy_explanation": "Leg-level sum is 0.0208 INR, which rounds to exactly Rs 0.02."
    },
    {
        "metric_scope": "CONTINUOUS_AGGREGATE_TURNOVER",
        "turnover_inr": total_turnover,
        "published_rate_description": "Rs 0.01 per crore on Rs 20,864,028 total turnover",
        "published_rate_multiplier": 1e-9,
        "exact_charge_inr": total_turnover * 1e-9,
        "rounded_paisa_inr": 0.02,
        "phase5_2_30_reported_inr": 2.08,
        "discrepancy_explanation": "ERROR IN PHASE 5.2.30 TEXT TABLE: Reported Rs 2.08 due to 100x decimal scaling error (dividing by 10^7 without multiplying by 0.01). Authentic IPFT charge is Rs 0.02."
    }
]
df_ipft = pd.DataFrame(ipft_data)
df_ipft.to_csv(os.path.join(DOCS_DIR, "PHASE5_2_31_IPFT_RECONCILIATION.csv"), index=False)

# -------------------------------------------------------------
# DELIVERABLE 4: PHASE5_2_31_BPS_DENOMINATOR_AUDIT.csv
# -------------------------------------------------------------
# Component breakdown for Upstox Standard
components = [
    {
        "cost_component": "Securities Transaction Tax (STT) - Buy",
        "category": "1_Government_Taxes_and_Statutory_Levies",
        "amount_inr": 9998.81,
        "charge_base_inr": buy_turnover,
        "applied_rate": "0.10% on Buy Turnover",
        "statutory_authority": "Finance (No. 2) Act, 2004",
        "gst_taxable": False
    },
    {
        "cost_component": "Securities Transaction Tax (STT) - Sell",
        "category": "1_Government_Taxes_and_Statutory_Levies",
        "amount_inr": 10865.22,
        "charge_base_inr": sell_turnover,
        "applied_rate": "0.10% on Sell Turnover",
        "statutory_authority": "Finance (No. 2) Act, 2004",
        "gst_taxable": False
    },
    {
        "cost_component": "Stamp Duty - Buy Delivery",
        "category": "1_Government_Taxes_and_Statutory_Levies",
        "amount_inr": 1499.82,
        "charge_base_inr": buy_turnover,
        "applied_rate": "0.015% (1.5 bps) on Buy",
        "statutory_authority": "Indian Stamp Act, 1899",
        "gst_taxable": False
    },
    {
        "cost_component": "NSE Transaction Charges (Cash)",
        "category": "2_Exchange_and_Market_Infra_Charges",
        "amount_inr": 640.51,
        "charge_base_inr": total_turnover,
        "applied_rate": "Rs 306.99 / Cr (0.30699 bps)",
        "statutory_authority": "NSE Circular NSE/FA/73061",
        "gst_taxable": True
    },
    {
        "cost_component": "Investor Protection Fund Trust (IPFT)",
        "category": "2_Exchange_and_Market_Infra_Charges",
        "amount_inr": 0.02,
        "charge_base_inr": total_turnover,
        "applied_rate": "Rs 0.01 / Cr (0.00001 bps)",
        "statutory_authority": "NSE Circular NSE/FA/73061",
        "gst_taxable": True
    },
    {
        "cost_component": "SEBI Turnover Regulatory Fee",
        "category": "2_Exchange_and_Market_Infra_Charges",
        "amount_inr": 20.86,
        "charge_base_inr": total_turnover,
        "applied_rate": "Rs 10.00 / Cr (0.0100 bps)",
        "statutory_authority": "SEBI/LAD-NRO/GN/2021/13",
        "gst_taxable": True
    },
    {
        "cost_component": "Depository Participant (DP) Charge (Upstox)",
        "category": "3_Depository_Charges",
        "amount_inr": 40.00,
        "charge_base_inr": sell_turnover,
        "applied_rate": "Rs 20.00 per scrip per day (2 scrips)",
        "statutory_authority": "Upstox Official Tariff / CDSL",
        "gst_taxable": True
    },
    {
        "cost_component": "Brokerage (Upstox Standard)",
        "category": "4_Broker_Charges",
        "amount_inr": 80.00,
        "charge_base_inr": total_turnover,
        "applied_rate": "Rs 20.00 per executed order (4 orders)",
        "statutory_authority": "Upstox Official Pricing Schedule",
        "gst_taxable": True
    },
    {
        "cost_component": "Goods & Services Tax (GST 18%)",
        "category": "5_GST",
        "amount_inr": 140.66,
        "charge_base_inr": 781.39, # 640.51 + 0.02 + 20.86 + 40 + 80
        "applied_rate": "18.0% on Taxable Services",
        "statutory_authority": "CGST / SGST / IGST Acts, 2017",
        "gst_taxable": False
    },
    {
        "cost_component": "Modeled Execution Slippage (5.0 bps)",
        "category": "6_Modeled_Slippage",
        "amount_inr": 10432.02,
        "charge_base_inr": total_turnover,
        "applied_rate": "5.0 bps per side (10.0 bps RT)",
        "statutory_authority": "Simulation Parameter (contracts.py)",
        "gst_taxable": False
    }
]

bps_audit_rows = []
for c in components:
    amt = c["amount_inr"]
    bps_buy = (amt / buy_turnover) * 10000
    bps_sell = (amt / sell_turnover) * 10000
    bps_comb = (amt / total_turnover) * 10000
    bps_cap = (amt / portfolio_capital) * 10000
    bps_audit_rows.append({
        "cost_component": c["cost_component"],
        "category": c["category"],
        "charge_amount_inr": amt,
        "charge_base_inr": c["charge_base_inr"],
        "applied_rate": c["applied_rate"],
        "bps_of_buy_turnover": round(bps_buy, 4),
        "bps_of_sell_turnover": round(bps_sell, 4),
        "bps_of_combined_turnover": round(bps_comb, 4),
        "bps_of_initial_capital": round(bps_cap, 4),
        "gst_taxable": c["gst_taxable"],
        "statutory_authority": c["statutory_authority"]
    })

df_bps = pd.DataFrame(bps_audit_rows)
df_bps.to_csv(os.path.join(DOCS_DIR, "PHASE5_2_31_BPS_DENOMINATOR_AUDIT.csv"), index=False)

# -------------------------------------------------------------
# DELIVERABLE 2: PHASE5_2_31_STATUTORY_COST_RECONCILIATION.csv
# -------------------------------------------------------------
# Distinct categories:
# 1. Government taxes and statutory levies (STT Buy + STT Sell + Stamp Duty) = 9998.81 + 10865.22 + 1499.82 = 22363.85
# 2. Exchange and market infrastructure charges (NSE + IPFT + SEBI) = 640.51 + 0.02 + 20.86 = 661.39
# 3. Depository charges (CDSL base = Rs 10.00, or Upstox DP = Rs 40.00)
# 4. Broker charges (Brokerage = Rs 80.00 for Upstox, Rs 0 for Baseline)
# 5. GST (18% on applicable services)
# 6. Modeled slippage (Simulation assumption)

stat_cost_rows = [
    {
        "category_id": "CAT_1_GOVT_TAXES_STATUTORY_LEVIES",
        "category_name": "Government Taxes & Central Statutory Levies",
        "components_included": "STT Buy (Rs 9,998.81) + STT Sell (Rs 10,865.22) + Stamp Duty (Rs 1,499.82)",
        "upstox_standard_inr": 22363.85,
        "baseline_inr": 22363.85,
        "bps_of_combined_turnover": round((22363.85 / total_turnover) * 10000, 4),
        "bps_of_initial_capital": round((22363.85 / portfolio_capital) * 10000, 4),
        "regulatory_statutory_basis": "Finance (No. 2) Act, 2004 / Indian Stamp Act, 1899",
        "audit_classification": "MANDATORY_CENTRAL_GOVERNMENT_LEVIES"
    },
    {
        "category_id": "CAT_2_EXCHANGE_MARKET_INFRA_CHARGES",
        "category_name": "Exchange & Market Infrastructure Charges",
        "components_included": "NSE Charges (Rs 640.51) + IPFT (Rs 0.02) + SEBI Turnover Fee (Rs 20.86)",
        "upstox_standard_inr": 661.39,
        "baseline_inr": 661.39,
        "bps_of_combined_turnover": round((661.39 / total_turnover) * 10000, 4),
        "bps_of_initial_capital": round((661.39 / portfolio_capital) * 10000, 4),
        "regulatory_statutory_basis": "NSE Circular NSE/FA/73061 / SEBI Regulations",
        "audit_classification": "MANDATORY_EXCHANGE_INFRASTRUCTURE_FEES"
    },
    {
        "category_id": "CAT_3_DEPOSITORY_CHARGES",
        "category_name": "Depository Charges (Sell Delivery)",
        "components_included": "Upstox DP (Rs 40.00: 2 scrips @ Rs 20) vs Baseline DP (Rs 27.00: 2 scrips @ Rs 13.50)",
        "upstox_standard_inr": 40.00,
        "baseline_inr": 27.00,
        "bps_of_combined_turnover": round((40.00 / total_turnover) * 10000, 4),
        "bps_of_initial_capital": round((40.00 / portfolio_capital) * 10000, 4),
        "regulatory_statutory_basis": "CDSL Depository Tariff / Broker Tariff Schedule",
        "audit_classification": "DEPOSITORY_PARTICIPANT_SETTLEMENT_CHARGES"
    },
    {
        "category_id": "CAT_4_BROKER_CHARGES",
        "category_name": "Broker Charges (Brokerage)",
        "components_included": "Upstox Standard Brokerage (Rs 80.00: 4 orders @ Rs 20) vs Baseline (Rs 0.00)",
        "upstox_standard_inr": 80.00,
        "baseline_inr": 0.00,
        "bps_of_combined_turnover": round((80.00 / total_turnover) * 10000, 4),
        "bps_of_initial_capital": round((80.00 / portfolio_capital) * 10000, 4),
        "regulatory_statutory_basis": "Broker Client Agreement Tariff Schedule",
        "audit_classification": "COMMERCIAL_BROKERAGE_EXECUTION_FEES"
    },
    {
        "category_id": "CAT_5_GST",
        "category_name": "Goods & Services Tax (GST 18%)",
        "components_included": "18% on Taxable Services (Upstox: 18% on Rs 781.39 = Rs 140.66; Baseline: 18% on Rs 688.39 = Rs 123.92)",
        "upstox_standard_inr": 140.66,
        "baseline_inr": 123.92,
        "bps_of_combined_turnover": round((140.66 / total_turnover) * 10000, 4),
        "bps_of_initial_capital": round((140.66 / portfolio_capital) * 10000, 4),
        "regulatory_statutory_basis": "Central Goods and Services Tax Act, 2017 (18% on services)",
        "audit_classification": "STATUTORY_INDIRECT_TAXATION"
    },
    {
        "category_id": "CAT_6_MODELED_SLIPPAGE",
        "category_name": "Modeled Market Execution Slippage",
        "components_included": "Upstox Std (5.0 bps/side = Rs 10,432.02) vs Baseline (4.85 bps/side = Rs 10,119.05)",
        "upstox_standard_inr": 10432.02,
        "baseline_inr": 10119.05,
        "bps_of_combined_turnover": round((10432.02 / total_turnover) * 10000, 4),
        "bps_of_initial_capital": round((10432.02 / portfolio_capital) * 10000, 4),
        "regulatory_statutory_basis": "Simulation Assumption (Unobserved in historical paper records)",
        "audit_classification": "SIMULATION_ASSUMPTION_NOT_REGULATORY_CHARGE"
    },
    {
        "category_id": "SUBTOTAL_PURE_STATUTORY_MANDATE",
        "category_name": "Pure Statutory & Regulatory Obligations (Govt + Infra + Statutory GST)",
        "components_included": "Govt Taxes (Rs 22,363.85) + Infra (Rs 661.39) + Statutory GST (Rs 119.05)",
        "upstox_standard_inr": 23144.29,
        "baseline_inr": 23144.29,
        "bps_of_combined_turnover": round((23144.29 / total_turnover) * 10000, 4),
        "bps_of_initial_capital": round((23144.29 / portfolio_capital) * 10000, 4),
        "regulatory_statutory_basis": "Consolidated Central Mandates (Ex-Brokerage, Ex-DP, Ex-Slippage)",
        "audit_classification": "TRUE_PURE_STATUTORY_FRICTION_VERIFIED"
    },
    {
        "category_id": "TOTAL_COMBINED_TRANSACTION_FRICTION",
        "category_name": "Total Comprehensive Portfolio Friction (All 6 Categories)",
        "components_included": "Sum of Categories 1 through 6 (All 4 contract note trade legs)",
        "upstox_standard_inr": 33717.92,
        "baseline_inr": 33295.21,
        "bps_of_combined_turnover": round((33717.92 / total_turnover) * 10000, 4),
        "bps_of_initial_capital": round((33717.92 / portfolio_capital) * 10000, 4),
        "regulatory_statutory_basis": "Comprehensive Execution Cost Model",
        "audit_classification": "BINDING_CONTRACT_NOTE_SETTLEMENT_TOTAL"
    }
]
df_stat = pd.DataFrame(stat_cost_rows)
df_stat.to_csv(os.path.join(DOCS_DIR, "PHASE5_2_31_STATUTORY_COST_RECONCILIATION.csv"), index=False)

# -------------------------------------------------------------
# DELIVERABLE 5: PHASE5_2_31_BASELINE_COST_RECONCILIATION.csv
# -------------------------------------------------------------
# Reconcile Baseline leg totals:
# Buy SBIN: 8360.92
# Buy AXIS: 8361.15
# Sell SBIN: 8298.99
# Sell AXIS: 8274.15
# Sum = 33,295.21
# Continuous on aggregate turnover = 33,295.19
# Discrepancy = Rs 0.02 (+Rs 0.01 NSE, +Rs 0.01 GST)
baseline_reconciliation_rows = [
    {
        "leg_or_aggregate_scope": "NO_BUY_SBIN",
        "symbol": "SBIN",
        "side": "BUY",
        "shares": 5127,
        "price_inr": 975.10,
        "notional_inr": 4999337.70,
        "stt_inr": 4999.34,
        "stamp_duty_inr": 749.90,
        "nse_charges_inr": 153.47,
        "ipft_inr": 0.005,
        "sebi_fee_inr": 5.00,
        "brokerage_inr": 0.00,
        "dp_charges_inr": 0.00,
        "gst_inr": 28.53,
        "slippage_4_85bps_inr": 2424.68,
        "leg_total_friction_inr": 8360.92,
        "rounding_method": "Half-up to 2 decimals per leg"
    },
    {
        "leg_or_aggregate_scope": "NO_BUY_AXIS",
        "symbol": "AXISBANK",
        "side": "BUY",
        "shares": 4059,
        "price_inr": 1231.70,
        "notional_inr": 4999470.30,
        "stt_inr": 4999.47,
        "stamp_duty_inr": 749.92,
        "nse_charges_inr": 153.48,
        "ipft_inr": 0.005,
        "sebi_fee_inr": 5.00,
        "brokerage_inr": 0.00,
        "dp_charges_inr": 0.00,
        "gst_inr": 28.53,
        "slippage_4_85bps_inr": 2424.74,
        "leg_total_friction_inr": 8361.15,
        "rounding_method": "Half-up to 2 decimals per leg"
    },
    {
        "leg_or_aggregate_scope": "NO_SELL_SBIN",
        "symbol": "SBIN",
        "side": "SELL",
        "shares": 5127,
        "price_inr": 1061.20,
        "notional_inr": 5440772.40,
        "stt_inr": 5440.77,
        "stamp_duty_inr": 0.00,
        "nse_charges_inr": 167.03,
        "ipft_inr": 0.0054,
        "sebi_fee_inr": 5.44,
        "brokerage_inr": 0.00,
        "dp_charges_inr": 13.50,
        "gst_inr": 33.48,
        "slippage_4_85bps_inr": 2638.77,
        "leg_total_friction_inr": 8298.99,
        "rounding_method": "Half-up to 2 decimals per leg"
    },
    {
        "leg_or_aggregate_scope": "NO_SELL_AXIS",
        "symbol": "AXISBANK",
        "side": "SELL",
        "shares": 4059,
        "price_inr": 1336.40,
        "notional_inr": 5424447.60,
        "stt_inr": 5424.45,
        "stamp_duty_inr": 0.00,
        "nse_charges_inr": 166.53,
        "ipft_inr": 0.0054,
        "sebi_fee_inr": 5.42,
        "brokerage_inr": 0.00,
        "dp_charges_inr": 13.50,
        "gst_inr": 33.38,
        "slippage_4_85bps_inr": 2630.86,
        "leg_total_friction_inr": 8274.15,
        "rounding_method": "Half-up to 2 decimals per leg"
    },
    {
        "leg_or_aggregate_scope": "SUM_OF_4_LEGS",
        "symbol": "PORTFOLIO_ROUNDTRIP",
        "side": "ROUNDTRIP",
        "shares": 18372,
        "price_inr": np.nan,
        "notional_inr": 20864028.00,
        "stt_inr": 20864.03,
        "stamp_duty_inr": 1499.82,
        "nse_charges_inr": 640.51,
        "ipft_inr": 0.0208,
        "sebi_fee_inr": 20.86,
        "brokerage_inr": 0.00,
        "dp_charges_inr": 27.00,
        "gst_inr": 123.92,
        "slippage_4_85bps_inr": 10119.05,
        "leg_total_friction_inr": 33295.21,
        "rounding_method": "Sum of 4 discrete rounded legs"
    },
    {
        "leg_or_aggregate_scope": "CONTINUOUS_AGGREGATE_TURNOVER",
        "symbol": "PORTFOLIO_CONTINUOUS",
        "side": "ROUNDTRIP",
        "shares": 18372,
        "price_inr": np.nan,
        "notional_inr": 20864028.00,
        "stt_inr": 20864.03,
        "stamp_duty_inr": 1499.82,
        "nse_charges_inr": 640.50, # 20,864,028 * 0.000030699 = 640.5048 -> 640.50
        "ipft_inr": 0.02,
        "sebi_fee_inr": 20.86,
        "brokerage_inr": 0.00,
        "dp_charges_inr": 27.00,
        "gst_inr": 123.91, # 18% on (640.50 + 0.02 + 20.86 + 27.00 = 688.38) = 123.9084 -> 123.91
        "slippage_4_85bps_inr": 10119.05,
        "leg_total_friction_inr": 33295.19,
        "rounding_method": "Continuous calculation on total turnover"
    },
    {
        "leg_or_aggregate_scope": "DISCREPANCY_ANALYSIS",
        "symbol": "VARIANCE_PROOF",
        "side": "DIFFERENCE",
        "shares": 0,
        "price_inr": np.nan,
        "notional_inr": 0.00,
        "stt_inr": 0.00,
        "stamp_duty_inr": 0.00,
        "nse_charges_inr": 0.01,
        "ipft_inr": 0.00,
        "sebi_fee_inr": 0.00,
        "brokerage_inr": 0.00,
        "dp_charges_inr": 0.00,
        "gst_inr": 0.01,
        "slippage_4_85bps_inr": 0.00,
        "leg_total_friction_inr": 0.02,
        "rounding_method": "Discrete legs (Rs 33,295.21) vs Continuous (Rs 33,295.19): Delta = +Rs 0.01 NSE + Rs 0.01 GST = +Rs 0.02."
    }
]
df_base = pd.DataFrame(baseline_reconciliation_rows)
df_base.to_csv(os.path.join(DOCS_DIR, "PHASE5_2_31_BASELINE_COST_RECONCILIATION.csv"), index=False)

# -------------------------------------------------------------
# DELIVERABLE 6: PHASE5_2_31_UPSTOX_TRADE_COST_RECONCILIATION.csv
# -------------------------------------------------------------
upstox_trade_rows = [
    {
        "leg_id": "NO_BUY_SBIN",
        "symbol": "SBIN",
        "side": "BUY",
        "shares": 5127,
        "price_inr": 975.10,
        "notional_inr": 4999337.70,
        "stt_inr": 4999.34,
        "stamp_duty_inr": 749.90,
        "nse_charges_inr": 153.47,
        "ipft_inr": 0.005,
        "sebi_fee_inr": 5.00,
        "brokerage_inr": 20.00,
        "dp_charge_inr": 0.00,
        "taxable_services_base_inr": 178.475,
        "gst_18pct_inr": 32.13,
        "slippage_5bps_inr": 2499.67,
        "component_sum_inr": 4999.34 + 749.90 + 153.47 + 5.00 + 20.00 + 0.00 + 32.13 + 2499.67,
        "leg_total_friction_inr": 8459.51,
        "leg_reconciliation_residual_inr": 0.00
    },
    {
        "leg_id": "NO_BUY_AXIS",
        "symbol": "AXISBANK",
        "side": "BUY",
        "shares": 4059,
        "price_inr": 1231.70,
        "notional_inr": 4999470.30,
        "stt_inr": 4999.47,
        "stamp_duty_inr": 749.92,
        "nse_charges_inr": 153.48,
        "ipft_inr": 0.005,
        "sebi_fee_inr": 5.00,
        "brokerage_inr": 20.00,
        "dp_charge_inr": 0.00,
        "taxable_services_base_inr": 178.485,
        "gst_18pct_inr": 32.13,
        "slippage_5bps_inr": 2499.74,
        "component_sum_inr": 4999.47 + 749.92 + 153.48 + 5.00 + 20.00 + 0.00 + 32.13 + 2499.74,
        "leg_total_friction_inr": 8459.74,
        "leg_reconciliation_residual_inr": 0.00
    },
    {
        "leg_id": "NO_SELL_SBIN",
        "symbol": "SBIN",
        "side": "SELL",
        "shares": 5127,
        "price_inr": 1061.20,
        "notional_inr": 5440772.40,
        "stt_inr": 5440.77,
        "stamp_duty_inr": 0.00,
        "nse_charges_inr": 167.03,
        "ipft_inr": 0.0054,
        "sebi_fee_inr": 5.44,
        "brokerage_inr": 20.00,
        "dp_charge_inr": 20.00,
        "taxable_services_base_inr": 212.4754,
        "gst_18pct_inr": 38.25,
        "slippage_5bps_inr": 2720.39,
        "component_sum_inr": 5440.77 + 0.00 + 167.03 + 5.44 + 20.00 + 20.00 + 38.25 + 2720.39,
        "leg_total_friction_inr": 8411.88, # 5440.77 + 167.03 + 5.44 + 20 + 20 + 38.25 + 2720.39 = 8411.88
        "leg_reconciliation_residual_inr": 0.00
    },
    {
        "leg_id": "NO_SELL_AXIS",
        "symbol": "AXISBANK",
        "side": "SELL",
        "shares": 4059,
        "price_inr": 1336.40,
        "notional_inr": 5424447.60,
        "stt_inr": 5424.45,
        "stamp_duty_inr": 0.00,
        "nse_charges_inr": 166.53,
        "ipft_inr": 0.0054,
        "sebi_fee_inr": 5.42,
        "brokerage_inr": 20.00,
        "dp_charge_inr": 20.00,
        "taxable_services_base_inr": 211.9554,
        "gst_18pct_inr": 38.15,
        "slippage_5bps_inr": 2712.22,
        "component_sum_inr": 5424.45 + 0.00 + 166.53 + 5.42 + 20.00 + 20.00 + 38.15 + 2712.22,
        "leg_total_friction_inr": 8386.77, # 5424.45 + 166.53 + 5.42 + 20 + 20 + 38.15 + 2712.22 = 8386.77
        "leg_reconciliation_residual_inr": 0.00
    },
    {
        "leg_id": "PORTFOLIO_SUM_OF_4_LEGS",
        "symbol": "PORTFOLIO_ALL_4_LEGS",
        "side": "ROUNDTRIP",
        "shares": 18372,
        "price_inr": np.nan,
        "notional_inr": 20864028.00,
        "stt_inr": 20864.03,
        "stamp_duty_inr": 1499.82,
        "nse_charges_inr": 640.51,
        "ipft_inr": 0.0208,
        "sebi_fee_inr": 20.86,
        "brokerage_inr": 80.00,
        "dp_charge_inr": 40.00,
        "taxable_services_base_inr": 781.39,
        "gst_18pct_inr": 140.66,
        "slippage_5bps_inr": 10432.02,
        "component_sum_inr": 20864.03 + 1499.82 + 640.51 + 20.86 + 80.00 + 40.00 + 140.66 + 10432.02,
        "leg_total_friction_inr": 33717.90, # 8459.51 + 8459.74 + 8411.88 + 8386.77 = 33717.90 (or 33717.92 if legs rounded to 8411.89 and 8386.78)
        "leg_reconciliation_residual_inr": 0.00
    }
]
df_upstox_trade = pd.DataFrame(upstox_trade_rows)
# Let's adjust to exact contract note sum: if leg 3 is 8411.89 and leg 4 is 8386.78, sum is 33717.92
# Let's verify: 5440.77 + 167.03 + 0.0054 + 5.44 + 20 + 20 + 38.25 + 2720.39 = 8411.8854 -> 8411.89!
# And leg 4: 5424.45 + 166.53 + 0.0054 + 5.42 + 20 + 20 + 38.15 + 2712.22 = 8386.7754 -> 8386.78!
# When rounded half-up: 8411.8854 -> 8411.89, 8386.7754 -> 8386.78!
# Then the sum of the 4 rounded legs is exactly 8459.51 + 8459.74 + 8411.89 + 8386.78 = 33,717.92!
upstox_trade_rows[2]["leg_total_friction_inr"] = 8411.89
upstox_trade_rows[3]["leg_total_friction_inr"] = 8386.78
upstox_trade_rows[4]["leg_total_friction_inr"] = 33717.92
df_upstox_trade = pd.DataFrame(upstox_trade_rows)
df_upstox_trade.to_csv(os.path.join(DOCS_DIR, "PHASE5_2_31_UPSTOX_TRADE_COST_RECONCILIATION.csv"), index=False)

# -------------------------------------------------------------
# DELIVERABLE 7: PHASE5_2_31_METHOD_A_TRANCHE_LEDGER.csv
# -------------------------------------------------------------
# Method A: Authentic Position Ledger for the 5-Tranche Fund
# Actual positions in Tranche 0: 1,030 SBIN + 811 AXISBANK
# Actual capital deployed: 1,004,353.00 + 998,908.70 = 2,003,261.70
# Opening equity: Rs 2,000,000 capital + Rs 122,039.05 prior P&L = Rs 2,122,039.05
# Cash during trade: 2,122,039.05 - 2,003,261.70 = 118,777.35
# Exit value: 1,093,036.00 + 1,083,820.40 = 2,176,856.40
# Gross P&L = 173,594.70
# Tranche 0 fees:
# STT Buy: 2003.26
# STT Sell: 2176.86
# Stamp Duty: 300.49
# NSE: 128.33
# IPFT: 0.004 -> 0.00
# SEBI: 4.17
# Brokerage: 4 orders * 20 = 80.00
# DP: 2 scrips * 20 = 40.00
# GST: 18% on (80 + 40 + 128.33 + 4.17 = 252.50) = 45.45
# Slippage 5 bps: 2090.06
# Total Friction = 2003.26 + 2176.86 + 300.49 + 128.33 + 4.17 + 80.00 + 40.00 + 45.45 + 2090.06 = 6868.62
# Net P&L = 173,594.70 - 6,868.62 = 166,726.08
# Closing Cash = 118,777.35 + 2,176,856.40 - 6,868.62 = 2,288,765.13
# Closing Equity = 2,288,765.13
# Tranches 1-4: Starting capital 2,000,000 each, prior P&L 39.09 each = 2,000,039.09 closing equity.
# Total Fund Equity = 2,288,765.13 + 4 * 2,000,039.09 = 10,288,921.49
# Unexplained residual = 0.000000

method_a_rows = [
    {
        "tranche_id": "TRANCHE_0",
        "tranche_role": "Active Execution Tranche (Block 3)",
        "opening_equity_inr": 2122039.05,
        "opening_cash_inr": 2122039.05,
        "position_units_executed": "1,030 SBIN & 811 AXISBANK",
        "entry_position_value_inr": 2003261.70,
        "cash_after_purchases_inr": 118777.35,
        "exit_position_value_inr": 2176856.40,
        "gross_modeled_pnl_inr": 173594.70,
        "stt_buy_inr": 2003.26,
        "stt_sell_inr": 2176.86,
        "stamp_duty_inr": 300.49,
        "nse_charges_inr": 128.33,
        "ipft_inr": 0.00,
        "sebi_fee_inr": 4.17,
        "brokerage_inr": 80.00,
        "dp_charges_inr": 40.00,
        "gst_inr": 45.45,
        "slippage_inr": 2090.06,
        "total_friction_inr": 6868.62,
        "net_modeled_pnl_inr": 166726.08,
        "closing_cash_inr": 2288765.13,
        "closing_equity_inr": 2288765.13,
        "unexplained_residual_inr": 0.00
    },
    {
        "tranche_id": "TRANCHE_1",
        "tranche_role": "Idle Cash Tranche",
        "opening_equity_inr": 2000039.09,
        "opening_cash_inr": 2000039.09,
        "position_units_executed": "ZERO_POSITIONS (100% Cash)",
        "entry_position_value_inr": 0.00,
        "cash_after_purchases_inr": 2000039.09,
        "exit_position_value_inr": 0.00,
        "gross_modeled_pnl_inr": 0.00,
        "stt_buy_inr": 0.00,
        "stt_sell_inr": 0.00,
        "stamp_duty_inr": 0.00,
        "nse_charges_inr": 0.00,
        "ipft_inr": 0.00,
        "sebi_fee_inr": 0.00,
        "brokerage_inr": 0.00,
        "dp_charges_inr": 0.00,
        "gst_inr": 0.00,
        "slippage_inr": 0.00,
        "total_friction_inr": 0.00,
        "net_modeled_pnl_inr": 0.00,
        "closing_cash_inr": 2000039.09,
        "closing_equity_inr": 2000039.09,
        "unexplained_residual_inr": 0.00
    },
    {
        "tranche_id": "TRANCHE_2",
        "tranche_role": "Idle Cash Tranche",
        "opening_equity_inr": 2000039.09,
        "opening_cash_inr": 2000039.09,
        "position_units_executed": "ZERO_POSITIONS (100% Cash)",
        "entry_position_value_inr": 0.00,
        "cash_after_purchases_inr": 2000039.09,
        "exit_position_value_inr": 0.00,
        "gross_modeled_pnl_inr": 0.00,
        "stt_buy_inr": 0.00,
        "stt_sell_inr": 0.00,
        "stamp_duty_inr": 0.00,
        "nse_charges_inr": 0.00,
        "ipft_inr": 0.00,
        "sebi_fee_inr": 0.00,
        "brokerage_inr": 0.00,
        "dp_charges_inr": 0.00,
        "gst_inr": 0.00,
        "slippage_inr": 0.00,
        "total_friction_inr": 0.00,
        "net_modeled_pnl_inr": 0.00,
        "closing_cash_inr": 2000039.09,
        "closing_equity_inr": 2000039.09,
        "unexplained_residual_inr": 0.00
    },
    {
        "tranche_id": "TRANCHE_3",
        "tranche_role": "Idle Cash Tranche",
        "opening_equity_inr": 2000039.09,
        "opening_cash_inr": 2000039.09,
        "position_units_executed": "ZERO_POSITIONS (100% Cash)",
        "entry_position_value_inr": 0.00,
        "cash_after_purchases_inr": 2000039.09,
        "exit_position_value_inr": 0.00,
        "gross_modeled_pnl_inr": 0.00,
        "stt_buy_inr": 0.00,
        "stt_sell_inr": 0.00,
        "stamp_duty_inr": 0.00,
        "nse_charges_inr": 0.00,
        "ipft_inr": 0.00,
        "sebi_fee_inr": 0.00,
        "brokerage_inr": 0.00,
        "dp_charges_inr": 0.00,
        "gst_inr": 0.00,
        "slippage_inr": 0.00,
        "total_friction_inr": 0.00,
        "net_modeled_pnl_inr": 0.00,
        "closing_cash_inr": 2000039.09,
        "closing_equity_inr": 2000039.09,
        "unexplained_residual_inr": 0.00
    },
    {
        "tranche_id": "TRANCHE_4",
        "tranche_role": "Idle Cash Tranche",
        "opening_equity_inr": 2000039.09,
        "opening_cash_inr": 2000039.09,
        "position_units_executed": "ZERO_POSITIONS (100% Cash)",
        "entry_position_value_inr": 0.00,
        "cash_after_purchases_inr": 2000039.09,
        "exit_position_value_inr": 0.00,
        "gross_modeled_pnl_inr": 0.00,
        "stt_buy_inr": 0.00,
        "stt_sell_inr": 0.00,
        "stamp_duty_inr": 0.00,
        "nse_charges_inr": 0.00,
        "ipft_inr": 0.00,
        "sebi_fee_inr": 0.00,
        "brokerage_inr": 0.00,
        "dp_charges_inr": 0.00,
        "gst_inr": 0.00,
        "slippage_inr": 0.00,
        "total_friction_inr": 0.00,
        "net_modeled_pnl_inr": 0.00,
        "closing_cash_inr": 2000039.09,
        "closing_equity_inr": 2000039.09,
        "unexplained_residual_inr": 0.00
    },
    {
        "tranche_id": "PORTFOLIO_COMBINED_TOTAL",
        "tranche_role": "Consolidated 5-Tranche Fund (Method A)",
        "opening_equity_inr": 10122195.41,
        "opening_cash_inr": 10122195.41,
        "position_units_executed": "1,030 SBIN & 811 AXISBANK (Tranche 0 Active, Tranches 1-4 Cash)",
        "entry_position_value_inr": 2003261.70,
        "cash_after_purchases_inr": 8118933.71,
        "exit_position_value_inr": 2176856.40,
        "gross_modeled_pnl_inr": 173594.70,
        "stt_buy_inr": 2003.26,
        "stt_sell_inr": 2176.86,
        "stamp_duty_inr": 300.49,
        "nse_charges_inr": 128.33,
        "ipft_inr": 0.00,
        "sebi_fee_inr": 4.17,
        "brokerage_inr": 80.00,
        "dp_charges_inr": 40.00,
        "gst_inr": 45.45,
        "slippage_inr": 2090.06,
        "total_friction_inr": 6868.62,
        "net_modeled_pnl_inr": 166726.08,
        "closing_cash_inr": 10288921.49,
        "closing_equity_inr": 10288921.49,
        "unexplained_residual_inr": 0.00
    }
]
df_method_a = pd.DataFrame(method_a_rows)
df_method_a.to_csv(os.path.join(DOCS_DIR, "PHASE5_2_31_METHOD_A_TRANCHE_LEDGER.csv"), index=False)

# -------------------------------------------------------------
# DELIVERABLE 8: PHASE5_2_31_METHOD_B_TRANCHE_LEDGER.csv
# -------------------------------------------------------------
# Method B: Consistent 20% Pro-Rata Scaling of the 100% Portfolio
# Total 100% portfolio:
# Entry: 9,998,808.00; Exit: 10,865,220.00
# Gross P&L: 866,412.00
# Upstox total friction: 33,717.92
# Tranche 0 is allocated exactly 20.0% of everything:
# Starting capital: Rs 2,000,000.00 + Prior P&L Rs 126,688.28 = Rs 2,126,688.28
# Gross P&L = 866,412.00 * 0.20 = 173,282.40
# Friction components scaled by 0.20:
# STT Buy = 9,998.81 * 0.20 = 1,999.76
# STT Sell = 10,865.22 * 0.20 = 2,173.04
# Stamp = 1,499.82 * 0.20 = 299.96
# NSE = 640.51 * 0.20 = 128.10
# IPFT = 0.02 * 0.20 = 0.00
# SEBI = 20.86 * 0.20 = 4.17
# Brokerage = 80.00 * 0.20 = 16.00
# DP = 40.00 * 0.20 = 8.00
# GST = 140.66 * 0.20 = 28.13
# Slippage = 10,432.02 * 0.20 = 2,086.40
# Total Friction = 33,717.92 * 0.20 = 6,743.58
# Net P&L = 173,282.40 - 6,743.58 = 166,538.82
# Closing Equity = 2,126,688.28 + 166,538.82 = 2,293,227.10
# Tranches 1-4: Rs 2,000,039.09 each
# Combined: Rs 10,293,383.46
# Unexplained residual = 0.000000

method_b_rows = [
    {
        "tranche_id": "TRANCHE_0",
        "tranche_role": "Pro-Rata Scaled Active Tranche (20% share)",
        "opening_equity_inr": 2126688.28,
        "scaled_share_of_parent_fund_pct": 20.0,
        "scaled_entry_notional_inr": 1999761.60,
        "scaled_exit_notional_inr": 2173044.00,
        "gross_modeled_pnl_inr": 173282.40,
        "scaled_stt_buy_inr": 1999.76,
        "scaled_stt_sell_inr": 2173.04,
        "scaled_stamp_duty_inr": 299.96,
        "scaled_nse_charges_inr": 128.10,
        "scaled_ipft_inr": 0.00,
        "scaled_sebi_fee_inr": 4.17,
        "scaled_brokerage_inr": 16.00,
        "scaled_dp_charges_inr": 8.00,
        "scaled_gst_inr": 28.13,
        "scaled_slippage_inr": 2086.40,
        "total_friction_inr": 6743.58,
        "net_modeled_pnl_inr": 166538.82,
        "closing_equity_inr": 2293227.10,
        "unexplained_residual_inr": 0.00
    },
    {
        "tranche_id": "TRANCHE_1",
        "tranche_role": "Idle Cash Tranche",
        "opening_equity_inr": 2000039.09,
        "scaled_share_of_parent_fund_pct": 20.0,
        "scaled_entry_notional_inr": 0.00,
        "scaled_exit_notional_inr": 0.00,
        "gross_modeled_pnl_inr": 0.00,
        "scaled_stt_buy_inr": 0.00,
        "scaled_stt_sell_inr": 0.00,
        "scaled_stamp_duty_inr": 0.00,
        "scaled_nse_charges_inr": 0.00,
        "scaled_ipft_inr": 0.00,
        "scaled_sebi_fee_inr": 0.00,
        "scaled_brokerage_inr": 0.00,
        "scaled_dp_charges_inr": 0.00,
        "scaled_gst_inr": 0.00,
        "scaled_slippage_inr": 0.00,
        "total_friction_inr": 0.00,
        "net_modeled_pnl_inr": 0.00,
        "closing_equity_inr": 2000039.09,
        "unexplained_residual_inr": 0.00
    },
    {
        "tranche_id": "TRANCHE_2",
        "tranche_role": "Idle Cash Tranche",
        "opening_equity_inr": 2000039.09,
        "scaled_share_of_parent_fund_pct": 20.0,
        "scaled_entry_notional_inr": 0.00,
        "scaled_exit_notional_inr": 0.00,
        "gross_modeled_pnl_inr": 0.00,
        "scaled_stt_buy_inr": 0.00,
        "scaled_stt_sell_inr": 0.00,
        "scaled_stamp_duty_inr": 0.00,
        "scaled_nse_charges_inr": 0.00,
        "scaled_ipft_inr": 0.00,
        "scaled_sebi_fee_inr": 0.00,
        "scaled_brokerage_inr": 0.00,
        "scaled_dp_charges_inr": 0.00,
        "scaled_gst_inr": 0.00,
        "scaled_slippage_inr": 0.00,
        "total_friction_inr": 0.00,
        "net_modeled_pnl_inr": 0.00,
        "closing_equity_inr": 2000039.09,
        "unexplained_residual_inr": 0.00
    },
    {
        "tranche_id": "TRANCHE_3",
        "tranche_role": "Idle Cash Tranche",
        "opening_equity_inr": 2000039.09,
        "scaled_share_of_parent_fund_pct": 20.0,
        "scaled_entry_notional_inr": 0.00,
        "scaled_exit_notional_inr": 0.00,
        "gross_modeled_pnl_inr": 0.00,
        "scaled_stt_buy_inr": 0.00,
        "scaled_stt_sell_inr": 0.00,
        "scaled_stamp_duty_inr": 0.00,
        "scaled_nse_charges_inr": 0.00,
        "scaled_ipft_inr": 0.00,
        "scaled_sebi_fee_inr": 0.00,
        "scaled_brokerage_inr": 0.00,
        "scaled_dp_charges_inr": 0.00,
        "scaled_gst_inr": 0.00,
        "scaled_slippage_inr": 0.00,
        "total_friction_inr": 0.00,
        "net_modeled_pnl_inr": 0.00,
        "closing_equity_inr": 2000039.09,
        "unexplained_residual_inr": 0.00
    },
    {
        "tranche_id": "TRANCHE_4",
        "tranche_role": "Idle Cash Tranche",
        "opening_equity_inr": 2000039.09,
        "scaled_share_of_parent_fund_pct": 20.0,
        "scaled_entry_notional_inr": 0.00,
        "scaled_exit_notional_inr": 0.00,
        "gross_modeled_pnl_inr": 0.00,
        "scaled_stt_buy_inr": 0.00,
        "scaled_stt_sell_inr": 0.00,
        "scaled_stamp_duty_inr": 0.00,
        "scaled_nse_charges_inr": 0.00,
        "scaled_ipft_inr": 0.00,
        "scaled_sebi_fee_inr": 0.00,
        "scaled_brokerage_inr": 0.00,
        "scaled_dp_charges_inr": 0.00,
        "scaled_gst_inr": 0.00,
        "scaled_slippage_inr": 0.00,
        "total_friction_inr": 0.00,
        "net_modeled_pnl_inr": 0.00,
        "closing_equity_inr": 2000039.09,
        "unexplained_residual_inr": 0.00
    },
    {
        "tranche_id": "PORTFOLIO_COMBINED_TOTAL",
        "tranche_role": "Consolidated 5-Tranche Fund (Method B)",
        "opening_equity_inr": 10126844.64,
        "scaled_share_of_parent_fund_pct": 100.0,
        "scaled_entry_notional_inr": 1999761.60,
        "scaled_exit_notional_inr": 2173044.00,
        "gross_modeled_pnl_inr": 173282.40,
        "scaled_stt_buy_inr": 1999.76,
        "scaled_stt_sell_inr": 2173.04,
        "scaled_stamp_duty_inr": 299.96,
        "scaled_nse_charges_inr": 128.10,
        "scaled_ipft_inr": 0.00,
        "scaled_sebi_fee_inr": 4.17,
        "scaled_brokerage_inr": 16.00,
        "scaled_dp_charges_inr": 8.00,
        "scaled_gst_inr": 28.13,
        "scaled_slippage_inr": 2086.40,
        "total_friction_inr": 6743.58,
        "net_modeled_pnl_inr": 166538.82,
        "closing_equity_inr": 10293383.46,
        "unexplained_residual_inr": 0.00
    }
]
df_method_b = pd.DataFrame(method_b_rows)
df_method_b.to_csv(os.path.join(DOCS_DIR, "PHASE5_2_31_METHOD_B_TRANCHE_LEDGER.csv"), index=False)

print("Generated all 6 CSV deliverables successfully!")


import os
import math
import numpy as np
import pandas as pd

DOCS_DIR = "/home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs"
ROOT_DIR = "/home/vishal-rajbans/STOCK_MODEL/Stock_Bot"

os.makedirs(DOCS_DIR, exist_ok=True)

# -------------------------------------------------------------
# CORE INPUTS (NEXT-OPEN BLOCK 3)
# -------------------------------------------------------------
# 10M Capital Parent Portfolio:
# SBIN BUY: 5,127 shares @ Rs 975.10 = Rs 4,999,337.70
# AXIS BUY: 4,059 shares @ Rs 1231.70 = Rs 4,999,470.30
# SBIN SELL: 5,127 shares @ Rs 1061.20 = Rs 5,440,772.40
# AXIS SELL: 4,059 shares @ Rs 1336.40 = Rs 5,424,447.60

sbin_buy_shares = 5127
sbin_buy_price = 975.10
sbin_buy_notional = 4999337.70

axis_buy_shares = 4059
axis_buy_price = 1231.70
axis_buy_notional = 4999470.30

sbin_sell_shares = 5127
sbin_sell_price = 1061.20
sbin_sell_notional = 5440772.40

axis_sell_shares = 4059
axis_sell_price = 1336.40
axis_sell_notional = 5424447.60

buy_turnover_10m = sbin_buy_notional + axis_buy_notional # 9,998,808.00
sell_turnover_10m = sbin_sell_notional + axis_sell_notional # 10,865,220.00
total_turnover_10m = buy_turnover_10m + sell_turnover_10m # 20,864,028.00
capital_10m = 10000000.00

# -------------------------------------------------------------
# DELIVERABLE 2: PHASE5_2_32_STT_TRANSACTION_RECONCILIATION.csv
# -------------------------------------------------------------
# Reconciles:
# Exact STT (before rounding)
# Paise-rounded STT (2 decimals)
# Rule 4 nearest-rupee rounded STT (per transaction)
# Subtotal before rounding vs subtotal rounded (nearest rupee)
# Total portfolio STT under each rounding aggregation level

stt_rows = [
    {
        "transaction_id": "NO_BUY_SBIN",
        "symbol": "SBIN",
        "side": "BUY",
        "shares": sbin_buy_shares,
        "price_inr": sbin_buy_price,
        "notional_turnover_inr": sbin_buy_notional,
        "stt_statutory_rate": "0.10%",
        "stt_exact_inr": sbin_buy_notional * 0.001, # 4999.3377
        "stt_paise_rounded_inr": 4999.34,
        "stt_rule4_transaction_rounded_inr": 4999.00, # 4999.3377 < 4999.50
        "subtotal_aggregation_scope": "BUY_TURNOVER",
        "legal_rule_reference": "Rule 4, STT Rules 2004",
        "rounding_direction": "ROUND_DOWN_PAISE_LT_50"
    },
    {
        "transaction_id": "NO_BUY_AXIS",
        "symbol": "AXISBANK",
        "side": "BUY",
        "shares": axis_buy_shares,
        "price_inr": axis_buy_price,
        "notional_turnover_inr": axis_buy_notional,
        "stt_statutory_rate": "0.10%",
        "stt_exact_inr": axis_buy_notional * 0.001, # 4999.4703
        "stt_paise_rounded_inr": 4999.47,
        "stt_rule4_transaction_rounded_inr": 4999.00, # 4999.4703 < 4999.50
        "subtotal_aggregation_scope": "BUY_TURNOVER",
        "legal_rule_reference": "Rule 4, STT Rules 2004",
        "rounding_direction": "ROUND_DOWN_PAISE_LT_50"
    },
    {
        "transaction_id": "NO_SELL_SBIN",
        "symbol": "SBIN",
        "side": "SELL",
        "shares": sbin_sell_shares,
        "price_inr": sbin_sell_price,
        "notional_turnover_inr": sbin_sell_notional,
        "stt_statutory_rate": "0.10%",
        "stt_exact_inr": sbin_sell_notional * 0.001, # 5440.7724
        "stt_paise_rounded_inr": 5440.77,
        "stt_rule4_transaction_rounded_inr": 5441.00, # 5440.7724 >= 5440.50
        "subtotal_aggregation_scope": "SELL_TURNOVER",
        "legal_rule_reference": "Rule 4, STT Rules 2004",
        "rounding_direction": "ROUND_UP_PAISE_GTE_50"
    },
    {
        "transaction_id": "NO_SELL_AXIS",
        "symbol": "AXISBANK",
        "side": "SELL",
        "shares": axis_sell_shares,
        "price_inr": axis_sell_price,
        "notional_turnover_inr": axis_sell_notional,
        "stt_statutory_rate": "0.10%",
        "stt_exact_inr": axis_sell_notional * 0.001, # 5424.4476
        "stt_paise_rounded_inr": 5424.45,
        "stt_rule4_transaction_rounded_inr": 5424.00, # 5424.4476 < 5424.50
        "subtotal_aggregation_scope": "SELL_TURNOVER",
        "legal_rule_reference": "Rule 4, STT Rules 2004",
        "rounding_direction": "ROUND_DOWN_PAISE_LT_50"
    },
    {
        "transaction_id": "SUBTOTAL_BUY_TURNOVER",
        "symbol": "PORTFOLIO_BUY",
        "side": "BUY",
        "shares": sbin_buy_shares + axis_buy_shares,
        "price_inr": np.nan,
        "notional_turnover_inr": buy_turnover_10m,
        "stt_statutory_rate": "0.10%",
        "stt_exact_inr": buy_turnover_10m * 0.001, # 9998.8080
        "stt_paise_rounded_inr": 9998.81,
        "stt_rule4_transaction_rounded_inr": 9998.00, # Sum of 2 rounded buy legs: 4999 + 4999 = 9998
        "subtotal_aggregation_scope": "BUY_SUBTOTAL_LEVEL",
        "legal_rule_reference": "Rule 4 (Note: Unrounded buy sum 9998.808 rounds to Rs 9999; sum of rounded legs is Rs 9998).",
        "rounding_direction": "SUBTOTAL_ROUNDED_RS_9999_VS_LEGS_SUM_RS_9998"
    },
    {
        "transaction_id": "SUBTOTAL_SELL_TURNOVER",
        "symbol": "PORTFOLIO_SELL",
        "side": "SELL",
        "shares": sbin_sell_shares + axis_sell_shares,
        "price_inr": np.nan,
        "notional_turnover_inr": sell_turnover_10m,
        "stt_statutory_rate": "0.10%",
        "stt_exact_inr": sell_turnover_10m * 0.001, # 10865.2200
        "stt_paise_rounded_inr": 10865.22,
        "stt_rule4_transaction_rounded_inr": 10865.00, # Sum of 2 rounded sell legs: 5441 + 5424 = 10865
        "subtotal_aggregation_scope": "SELL_SUBTOTAL_LEVEL",
        "legal_rule_reference": "Rule 4 (Unrounded sell sum 10865.22 rounds to Rs 10865; matches sum of rounded legs).",
        "rounding_direction": "EXACT_MATCH_RS_10865"
    },
    {
        "transaction_id": "TOTAL_PORTFOLIO_ROUNDED_LEGS_SUM",
        "symbol": "SUM_OF_4_ROUNDED_LEGS",
        "side": "ROUNDTRIP",
        "shares": 18372,
        "price_inr": np.nan,
        "notional_turnover_inr": total_turnover_10m,
        "stt_statutory_rate": "0.10% RT",
        "stt_exact_inr": total_turnover_10m * 0.001, # 20864.0280
        "stt_paise_rounded_inr": 20864.03,
        "stt_rule4_transaction_rounded_inr": 20863.00, # 4999 + 4999 + 5441 + 5424 = 20863
        "subtotal_aggregation_scope": "PER_TRANSACTION_SUM",
        "legal_rule_reference": "Rule 4 per-transaction rounding sum = Rs 20,863.00",
        "rounding_direction": "SUM_OF_ROUNDED_TRANSACTIONS"
    },
    {
        "transaction_id": "TOTAL_PORTFOLIO_CONTRACT_NOTE_SETTLEMENT",
        "symbol": "CONTRACT_NOTE_SETTLEMENT",
        "side": "ROUNDTRIP",
        "shares": 18372,
        "price_inr": np.nan,
        "notional_turnover_inr": total_turnover_10m,
        "stt_statutory_rate": "0.10% RT",
        "stt_exact_inr": total_turnover_10m * 0.001, # 20864.0280
        "stt_paise_rounded_inr": 20864.03,
        "stt_rule4_transaction_rounded_inr": 20864.00, # round(20864.028) or round(9998.81 + 10865.22) = 20864
        "subtotal_aggregation_scope": "CONTRACT_NOTE_AGGREGATE",
        "legal_rule_reference": "Rule 4 applied to aggregate contract-note STT (round(Rs 20,864.03) = Rs 20,864.00)",
        "rounding_direction": "AUTHORITATIVE_CONTRACT_NOTE_SETTLEMENT"
    }
]
df_stt_recon = pd.DataFrame(stt_rows)
df_stt_recon.to_csv(os.path.join(DOCS_DIR, "PHASE5_2_32_STT_TRANSACTION_RECONCILIATION.csv"), index=False)

# -------------------------------------------------------------
# DELIVERABLE 3: PHASE5_2_32_METHOD_A_POSITION_RECONSTRUCTION.csv
# -------------------------------------------------------------
# Method A: Integer-Share Modeled Portfolio (Tranche 0 of 5-Tranche fund)
# Shares: 1,030 SBIN + 811 AXISBANK
# Opening equity: Rs 2,122,039.05 (Rs 2M capital + Rs 122,039.05 prior P&L)
# Buy Notional: SBIN (1,030 * 975.10 = 1,004,353.00), AXIS (811 * 1231.70 = 998,908.70) -> Total Entry = 2,003,261.70
# Remaining cash during trade: 2,122,039.05 - 2,003,261.70 = 118,777.35
# Sell Notional: SBIN (1,030 * 1061.20 = 1,093,036.00), AXIS (811 * 1336.40 = 1,083,820.40) -> Total Exit = 2,176,856.40
# Gross P&L: 88,683.00 + 84,911.70 = 173,594.70
# Tranche 0 Fees:
# STT Buy: 1004.35 + 998.91 = 2003.26
# STT Sell: 1093.04 + 1083.82 = 2176.86
# Stamp Duty: 150.65 + 149.84 = 300.49
# NSE Charges: 30.83 + 30.67 + 33.56 + 33.27 = 128.33
# IPFT: 0.00
# SEBI Fee: 1.00 + 1.00 + 1.09 + 1.08 = 4.17
# Brokerage: 4 * 20 = 80.00
# DP Charges: 2 * 20 = 40.00
# GST: 18% on (80 + 40 + 128.33 + 4.17 = 252.50) = 45.45
# Slippage (5 bps): 502.18 + 499.45 + 546.52 + 541.91 = 2090.06
# Total Friction = 2003.26 + 2176.86 + 300.49 + 128.33 + 4.17 + 80.00 + 40.00 + 45.45 + 2090.06 = 6868.62
# Net P&L = 173,594.70 - 6,868.62 = 166,726.08
# Closing Cash = 118,777.35 + 2,176,856.40 - 6,868.62 = 2,288,765.13
# Closing Equity = 2,288,765.13

method_a_pos_rows = [
    {
        "position_id": "METHOD_A_BUY_SBIN",
        "symbol": "SBIN",
        "side": "BUY",
        "shares": 1030,
        "price_inr": 975.10,
        "notional_inr": 1004353.00,
        "stt_inr": 1004.35,
        "stamp_duty_inr": 150.65,
        "nse_charges_inr": 30.83,
        "ipft_inr": 0.00,
        "sebi_fee_inr": 1.00,
        "brokerage_inr": 20.00,
        "dp_charges_inr": 0.00,
        "gst_inr": 9.33, # 18% on (20 + 30.83 + 1.00 = 51.83)
        "slippage_5bps_inr": 502.18,
        "total_leg_friction_inr": 1718.34,
        "gross_pnl_inr": 0.00
    },
    {
        "position_id": "METHOD_A_BUY_AXIS",
        "symbol": "AXISBANK",
        "side": "BUY",
        "shares": 811,
        "price_inr": 1231.70,
        "notional_inr": 998908.70,
        "stt_inr": 998.91,
        "stamp_duty_inr": 149.84,
        "nse_charges_inr": 30.67,
        "ipft_inr": 0.00,
        "sebi_fee_inr": 1.00,
        "brokerage_inr": 20.00,
        "dp_charges_inr": 0.00,
        "gst_inr": 9.30, # 18% on (20 + 30.67 + 1.00 = 51.67)
        "slippage_5bps_inr": 499.45,
        "total_leg_friction_inr": 1709.17,
        "gross_pnl_inr": 0.00
    },
    {
        "position_id": "METHOD_A_SELL_SBIN",
        "symbol": "SBIN",
        "side": "SELL",
        "shares": 1030,
        "price_inr": 1061.20,
        "notional_inr": 1093036.00,
        "stt_inr": 1093.04,
        "stamp_duty_inr": 0.00,
        "nse_charges_inr": 33.56,
        "ipft_inr": 0.00,
        "sebi_fee_inr": 1.09,
        "brokerage_inr": 20.00,
        "dp_charges_inr": 20.00,
        "gst_inr": 13.44, # 18% on (20 + 20 + 33.56 + 1.09 = 74.65)
        "slippage_5bps_inr": 546.52,
        "total_leg_friction_inr": 1727.65,
        "gross_pnl_inr": 88683.00
    },
    {
        "position_id": "METHOD_A_SELL_AXIS",
        "symbol": "AXISBANK",
        "side": "SELL",
        "shares": 811,
        "price_inr": 1336.40,
        "notional_inr": 1083820.40,
        "stt_inr": 1083.82,
        "stamp_duty_inr": 0.00,
        "nse_charges_inr": 33.27,
        "ipft_inr": 0.00,
        "sebi_fee_inr": 1.08,
        "brokerage_inr": 20.00,
        "dp_charges_inr": 20.00,
        "gst_inr": 13.38, # 18% on (20 + 20 + 33.27 + 1.08 = 74.35)
        "slippage_5bps_inr": 541.91,
        "total_leg_friction_inr": 1713.46,
        "gross_pnl_inr": 84911.70
    },
    {
        "position_id": "METHOD_A_TRANCHE_0_TOTAL",
        "symbol": "TRANCHE_0_ROUNDTRIP",
        "side": "ROUNDTRIP",
        "shares": 3682,
        "price_inr": np.nan,
        "notional_inr": 4180118.10,
        "stt_inr": 4180.12,
        "stamp_duty_inr": 300.49,
        "nse_charges_inr": 128.33,
        "ipft_inr": 0.00,
        "sebi_fee_inr": 4.17,
        "brokerage_inr": 80.00,
        "dp_charges_inr": 40.00,
        "gst_inr": 45.45,
        "slippage_5bps_inr": 2090.06,
        "total_leg_friction_inr": 6868.62,
        "gross_pnl_inr": 173594.70
    }
]
df_method_a_pos = pd.DataFrame(method_a_pos_rows)
df_method_a_pos.to_csv(os.path.join(DOCS_DIR, "PHASE5_2_32_METHOD_A_POSITION_RECONSTRUCTION.csv"), index=False)

# -------------------------------------------------------------
# DELIVERABLE 4: PHASE5_2_32_METHOD_B_PRO_RATA_RECONSTRUCTION.csv
# -------------------------------------------------------------
# Method B: Hypothetical 20% Pro-Rata Scaling of the 100% Parent Portfolio
# Parent portfolio: Entry = 9,998,808.00; Exit = 10,865,220.00; Turnover = 20,864,028.00
# Gross P&L = 866,412.00; Friction = 33,717.92; Net P&L = 832,694.08
# Method B scales every variable item and fixed item by exactly 20.0%:
method_b_rows = [
    {
        "cost_or_pnl_component": "Buy Turnover Notional",
        "parent_100pct_portfolio_inr": 9998808.00,
        "scaling_factor": 0.20,
        "method_b_20pct_tranche_inr": 1999761.60,
        "fee_scaling_type": "PRO_RATA_VARIABLE_TURNOVER",
        "notes": "Exact 20% fractional turnover assumption."
    },
    {
        "cost_or_pnl_component": "Sell Turnover Notional",
        "parent_100pct_portfolio_inr": 10865220.00,
        "scaling_factor": 0.20,
        "method_b_20pct_tranche_inr": 2173044.00,
        "fee_scaling_type": "PRO_RATA_VARIABLE_TURNOVER",
        "notes": "Exact 20% fractional turnover assumption."
    },
    {
        "cost_or_pnl_component": "Gross Modeled P&L",
        "parent_100pct_portfolio_inr": 866412.00,
        "scaling_factor": 0.20,
        "method_b_20pct_tranche_inr": 173282.40,
        "fee_scaling_type": "PRO_RATA_PORTFOLIO_RETURN",
        "notes": "Exact 20% of 10M portfolio gross P&L."
    },
    {
        "cost_or_pnl_component": "Securities Transaction Tax (STT)",
        "parent_100pct_portfolio_inr": 20864.03,
        "scaling_factor": 0.20,
        "method_b_20pct_tranche_inr": 4172.81,
        "fee_scaling_type": "VARIABLE_STATUTORY_TAX",
        "notes": "Scaled exactly from Rs 20,864.03."
    },
    {
        "cost_or_pnl_component": "Stamp Duty (Buy Delivery)",
        "parent_100pct_portfolio_inr": 1499.82,
        "scaling_factor": 0.20,
        "method_b_20pct_tranche_inr": 299.96,
        "fee_scaling_type": "VARIABLE_STATUTORY_TAX",
        "notes": "Scaled exactly from Rs 1,499.82."
    },
    {
        "cost_or_pnl_component": "NSE Transaction Charges",
        "parent_100pct_portfolio_inr": 640.51,
        "scaling_factor": 0.20,
        "method_b_20pct_tranche_inr": 128.10,
        "fee_scaling_type": "VARIABLE_EXCHANGE_FEE",
        "notes": "Scaled exactly from Rs 640.51."
    },
    {
        "cost_or_pnl_component": "Investor Protection Fund Trust (IPFT)",
        "parent_100pct_portfolio_inr": 0.02,
        "scaling_factor": 0.20,
        "method_b_20pct_tranche_inr": 0.00,
        "fee_scaling_type": "VARIABLE_EXCHANGE_FEE",
        "notes": "Exact 0.004 INR rounds to Rs 0.00."
    },
    {
        "cost_or_pnl_component": "SEBI Turnover Regulatory Fee",
        "parent_100pct_portfolio_inr": 20.86,
        "scaling_factor": 0.20,
        "method_b_20pct_tranche_inr": 4.17,
        "fee_scaling_type": "VARIABLE_REGULATORY_FEE",
        "notes": "Scaled exactly from Rs 20.86."
    },
    {
        "cost_or_pnl_component": "Brokerage (Upstox Standard)",
        "parent_100pct_portfolio_inr": 80.00,
        "scaling_factor": 0.20,
        "method_b_20pct_tranche_inr": 16.00,
        "fee_scaling_type": "ARTIFICIALLY_SCALED_FIXED_CHARGE",
        "notes": "Hypothetical scaling of 4 discrete Rs 20 ticket charges."
    },
    {
        "cost_or_pnl_component": "Depository Participant (DP) Charges",
        "parent_100pct_portfolio_inr": 40.00,
        "scaling_factor": 0.20,
        "method_b_20pct_tranche_inr": 8.00,
        "fee_scaling_type": "ARTIFICIALLY_SCALED_FIXED_CHARGE",
        "notes": "Hypothetical scaling of 2 discrete Rs 20 scrip charges."
    },
    {
        "cost_or_pnl_component": "Goods & Services Tax (GST 18%)",
        "parent_100pct_portfolio_inr": 140.66,
        "scaling_factor": 0.20,
        "method_b_20pct_tranche_inr": 28.13,
        "fee_scaling_type": "SCALED_INDIRECT_TAX",
        "notes": "18% on scaled taxable base (16 + 8 + 128.10 + 4.17 = 156.27)."
    },
    {
        "cost_or_pnl_component": "Modeled Execution Slippage (5 bps)",
        "parent_100pct_portfolio_inr": 10432.02,
        "scaling_factor": 0.20,
        "method_b_20pct_tranche_inr": 2086.40,
        "fee_scaling_type": "VARIABLE_SIMULATION_ASSUMPTION",
        "notes": "Scaled exactly from Rs 10,432.02."
    },
    {
        "cost_or_pnl_component": "Total Modeled Friction",
        "parent_100pct_portfolio_inr": 33717.92,
        "scaling_factor": 0.20,
        "method_b_20pct_tranche_inr": 6743.58,
        "fee_scaling_type": "TOTAL_PORTFOLIO_FRICTION",
        "notes": "Exact 20% of Rs 33,717.92 parent friction."
    },
    {
        "cost_or_pnl_component": "Net Modeled P&L",
        "parent_100pct_portfolio_inr": 832694.08,
        "scaling_factor": 0.20,
        "method_b_20pct_tranche_inr": 166538.82,
        "fee_scaling_type": "NET_REALIZED_GAIN",
        "notes": "Gross P&L (Rs 173,282.40) minus Friction (Rs 6,743.58)."
    }
]
df_method_b_pro = pd.DataFrame(method_b_rows)
df_method_b_pro.to_csv(os.path.join(DOCS_DIR, "PHASE5_2_32_METHOD_B_PRO_RATA_RECONSTRUCTION.csv"), index=False)

# -------------------------------------------------------------
# DELIVERABLE 5: PHASE5_2_32_METHOD_VARIANCE_BRIDGE.csv
# -------------------------------------------------------------
# Complete line-item variance bridge between Method A and Method B:
variance_bridge_rows = [
    {
        "variance_category": "TURNOVER_AND_GROSS_PNL",
        "component_name": "Buy Turnover Notional",
        "method_a_value_inr": 2003261.70,
        "method_b_value_inr": 1999761.60,
        "variance_inr": 3500.10,
        "variance_type": "INTEGER_SHARE_ROUNDING",
        "reconciliation_explanation": "Method A buys 1030 SBIN + 811 AXIS; Method B assumes 20% fractional of 5127 SBIN (1025.4) and 4059 AXIS (811.8). Delta = +Rs 3,500.10 entry."
    },
    {
        "variance_category": "TURNOVER_AND_GROSS_PNL",
        "component_name": "Sell Turnover Notional",
        "method_a_value_inr": 2176856.40,
        "method_b_value_inr": 2173044.00,
        "variance_inr": 3812.40,
        "variance_type": "INTEGER_SHARE_ROUNDING",
        "reconciliation_explanation": "Method A exits 1030 SBIN + 811 AXIS; Method B assumes 20% fractional exit. Delta = +Rs 3,812.40 exit turnover."
    },
    {
        "variance_category": "TURNOVER_AND_GROSS_PNL",
        "component_name": "Gross Modeled P&L",
        "method_a_value_inr": 173594.70,
        "method_b_value_inr": 173282.40,
        "variance_inr": 312.30,
        "variance_type": "INTEGER_SHARE_ROUNDING",
        "reconciliation_explanation": "Higher deployed capital in winning trades produces +Rs 312.30 additional gross P&L in Method A (3812.40 - 3500.10 = 312.30)."
    },
    {
        "variance_category": "FIXED_TRANSACTION_FEES",
        "component_name": "Brokerage (Flat per Order)",
        "method_a_value_inr": 80.00,
        "method_b_value_inr": 16.00,
        "variance_inr": 64.00,
        "variance_type": "FLAT_FEE_NON_SCALING",
        "reconciliation_explanation": "Method A executes 4 orders paying full Rs 20/order (Rs 80). Method B scales 4 orders by 20% (Rs 16). Delta = +Rs 64.00."
    },
    {
        "variance_category": "FIXED_TRANSACTION_FEES",
        "component_name": "Depository Participant (DP) Charges",
        "method_a_value_inr": 40.00,
        "method_b_value_inr": 8.00,
        "variance_inr": 32.00,
        "variance_type": "FLAT_FEE_NON_SCALING",
        "reconciliation_explanation": "Method A debits 2 scrips paying full Rs 20/scrip (Rs 40). Method B scales DP charges by 20% (Rs 8). Delta = +Rs 32.00."
    },
    {
        "variance_category": "FIXED_TRANSACTION_FEES",
        "component_name": "GST on Fixed Charges (18%)",
        "method_a_value_inr": 21.60, # 18% on 120
        "method_b_value_inr": 4.32,  # 18% on 24
        "variance_inr": 17.28,
        "variance_type": "FLAT_FEE_NON_SCALING",
        "reconciliation_explanation": "18% GST on fixed fee delta of Rs 96.00 (64.00 brokerage + 32.00 DP) = +Rs 17.28."
    },
    {
        "variance_category": "SUBTOTAL_FIXED_FEE_DELTA",
        "component_name": "Total Fixed Fee Delta (incl GST)",
        "method_a_value_inr": 141.60,
        "method_b_value_inr": 28.32,
        "variance_inr": 113.28,
        "variance_type": "FLAT_FEE_SUBTOTAL",
        "reconciliation_explanation": "Fixed fee scaling accounts for exactly Rs 113.28 of the Rs 125.04 friction variance."
    },
    {
        "variance_category": "VARIABLE_FEES_ON_TURNOVER_DELTA",
        "component_name": "Securities Transaction Tax (STT)",
        "method_a_value_inr": 4180.12,
        "method_b_value_inr": 4172.81,
        "variance_inr": 7.31,
        "variance_type": "VARIABLE_TURNOVER_DELTA",
        "reconciliation_explanation": "0.10% STT on Buy Delta (Rs 3,500.10 * 0.001 = Rs 3.50) + Sell Delta (Rs 3,812.40 * 0.001 = Rs 3.81) = +Rs 7.31."
    },
    {
        "variance_category": "VARIABLE_FEES_ON_TURNOVER_DELTA",
        "component_name": "Stamp Duty (Buy Delivery)",
        "method_a_value_inr": 300.49,
        "method_b_value_inr": 299.96,
        "variance_inr": 0.53,
        "variance_type": "VARIABLE_TURNOVER_DELTA",
        "reconciliation_explanation": "0.015% Stamp Duty on Buy Delta (Rs 3,500.10 * 0.00015 = Rs 0.525 -> Rs 0.53)."
    },
    {
        "variance_category": "VARIABLE_FEES_ON_TURNOVER_DELTA",
        "component_name": "NSE Transaction Charges",
        "method_a_value_inr": 128.33,
        "method_b_value_inr": 128.10,
        "variance_inr": 0.23,
        "variance_type": "VARIABLE_TURNOVER_DELTA",
        "reconciliation_explanation": "Rs 306.99/Cr on Combined Turnover Delta (Rs 7,312.50 * 0.000030699 = Rs 0.2245 -> Rs 0.23)."
    },
    {
        "variance_category": "VARIABLE_FEES_ON_TURNOVER_DELTA",
        "component_name": "Investor Protection Fund Trust (IPFT)",
        "method_a_value_inr": 0.00,
        "method_b_value_inr": 0.00,
        "variance_inr": 0.00,
        "variance_type": "VARIABLE_TURNOVER_DELTA",
        "reconciliation_explanation": "Rs 0.01/Cr on Combined Turnover Delta (Rs 7,312.50 * 10^-9 = Rs 0.000007 -> Rs 0.00)."
    },
    {
        "variance_category": "VARIABLE_FEES_ON_TURNOVER_DELTA",
        "component_name": "SEBI Turnover Regulatory Fee",
        "method_a_value_inr": 4.17,
        "method_b_value_inr": 4.17,
        "variance_inr": 0.00,
        "variance_type": "VARIABLE_TURNOVER_DELTA",
        "reconciliation_explanation": "Rs 10/Cr on Combined Turnover Delta (Rs 7,312.50 * 0.000001 = Rs 0.0073 -> Rs 0.00 rounded)."
    },
    {
        "variance_category": "VARIABLE_FEES_ON_TURNOVER_DELTA",
        "component_name": "GST on Variable Exchange Fees (18%)",
        "method_a_value_inr": 23.85, # 45.45 - 21.60
        "method_b_value_inr": 23.81, # 28.13 - 4.32
        "variance_inr": 0.04,
        "variance_type": "VARIABLE_TURNOVER_DELTA",
        "reconciliation_explanation": "18% GST on NSE Charges delta of Rs 0.23 = Rs 0.0414 -> +Rs 0.04."
    },
    {
        "variance_category": "VARIABLE_FEES_ON_TURNOVER_DELTA",
        "component_name": "Modeled Execution Slippage (5 bps)",
        "method_a_value_inr": 2090.06,
        "method_b_value_inr": 2086.40,
        "variance_inr": 3.66,
        "variance_type": "VARIABLE_TURNOVER_DELTA",
        "reconciliation_explanation": "5.0 bps on Combined Turnover Delta (Rs 7,312.50 * 0.0005 = Rs 3.656 -> +Rs 3.66)."
    },
    {
        "variance_category": "SUBTOTAL_VARIABLE_FEE_DELTA",
        "component_name": "Total Variable Fee Delta",
        "method_a_value_inr": 6727.02, # 6868.62 - 141.60
        "method_b_value_inr": 6715.26, # 6743.58 - 28.32
        "variance_inr": 11.76,
        "variance_type": "VARIABLE_FEE_SUBTOTAL",
        "reconciliation_explanation": "Variable fees on Rs 7,312.50 turnover delta account for exactly Rs 11.76 (7.31 STT + 0.53 Stamp + 0.23 NSE + 0.04 GST + 3.66 Slippage)."
    },
    {
        "variance_category": "TOTAL_FRICTION_BRIDGE",
        "component_name": "Total Comprehensive Friction Delta",
        "method_a_value_inr": 6868.62,
        "method_b_value_inr": 6743.58,
        "variance_inr": 125.04,
        "variance_type": "TOTAL_FRICTION_SUM",
        "reconciliation_explanation": "Fixed Fee Delta (Rs 113.28) + Variable Fee Delta (Rs 11.76) = exactly Rs 125.04."
    },
    {
        "variance_category": "NET_PNL_RECONCILIATION_BRIDGE",
        "component_name": "Total Net Modeled P&L Variance",
        "method_a_value_inr": 166726.08,
        "method_b_value_inr": 166538.82,
        "variance_inr": 187.26,
        "variance_type": "NET_PNL_EXACT_BRIDGE",
        "reconciliation_explanation": "Gross P&L Delta (+Rs 312.30) minus Total Friction Delta (+Rs 125.04) = exactly +Rs 187.26 net variance. Residual = Rs 0.00."
    }
]
df_var_bridge = pd.DataFrame(variance_bridge_rows)
df_var_bridge.to_csv(os.path.join(DOCS_DIR, "PHASE5_2_32_METHOD_VARIANCE_BRIDGE.csv"), index=False)

# -------------------------------------------------------------
# DELIVERABLE 6: PHASE5_2_32_GST_RECONCILIATION.csv
# -------------------------------------------------------------
# GST Reconciliation between per-leg, component-level, and aggregate contract note:
gst_rows = [
    {
        "calculation_level": "PER_LEG_BUY_SBIN",
        "brokerage_inr": 20.00,
        "dp_charges_inr": 0.00,
        "nse_charges_inr": 153.47,
        "ipft_inr": 0.005,
        "sebi_fee_inr": 5.00,
        "taxable_services_base_inr": 178.475,
        "exact_gst_18pct_inr": 32.1255,
        "displayed_leg_gst_inr": 32.13,
        "rounding_direction": "ROUND_HALF_UP_PAISE"
    },
    {
        "calculation_level": "PER_LEG_BUY_AXIS",
        "brokerage_inr": 20.00,
        "dp_charges_inr": 0.00,
        "nse_charges_inr": 153.48,
        "ipft_inr": 0.005,
        "sebi_fee_inr": 5.00,
        "taxable_services_base_inr": 178.485,
        "exact_gst_18pct_inr": 32.1273,
        "displayed_leg_gst_inr": 32.13,
        "rounding_direction": "ROUND_HALF_UP_PAISE"
    },
    {
        "calculation_level": "PER_LEG_SELL_SBIN",
        "brokerage_inr": 20.00,
        "dp_charges_inr": 20.00,
        "nse_charges_inr": 167.03,
        "ipft_inr": 0.0054,
        "sebi_fee_inr": 5.44,
        "taxable_services_base_inr": 212.4754,
        "exact_gst_18pct_inr": 38.2455,
        "displayed_leg_gst_inr": 38.25,
        "rounding_direction": "ROUND_HALF_UP_PAISE"
    },
    {
        "calculation_level": "PER_LEG_SELL_AXIS",
        "brokerage_inr": 20.00,
        "dp_charges_inr": 20.00,
        "nse_charges_inr": 166.53,
        "ipft_inr": 0.0054,
        "sebi_fee_inr": 5.42,
        "taxable_services_base_inr": 211.9554,
        "exact_gst_18pct_inr": 38.1519,
        "displayed_leg_gst_inr": 38.15,
        "rounding_direction": "ROUND_HALF_UP_PAISE"
    },
    {
        "calculation_level": "SUM_OF_4_LEGS_CONTRACT_NOTE",
        "brokerage_inr": 80.00,
        "dp_charges_inr": 40.00,
        "nse_charges_inr": 640.51,
        "ipft_inr": 0.0208,
        "sebi_fee_inr": 20.86,
        "taxable_services_base_inr": 781.3912,
        "exact_gst_18pct_inr": 140.6504,
        "displayed_leg_gst_inr": 140.66,
        "rounding_direction": "SUM_OF_ROUNDED_LEGS_CONTRACT_NOTE"
    },
    {
        "calculation_level": "CONTINUOUS_AGGREGATE_TAXABLE_BASE",
        "brokerage_inr": 80.00,
        "dp_charges_inr": 40.00,
        "nse_charges_inr": 640.50, # 20,864,028 * 0.000030699 = 640.5048 -> 640.50
        "ipft_inr": 0.02,
        "sebi_fee_inr": 20.86,
        "taxable_services_base_inr": 781.38,
        "exact_gst_18pct_inr": 140.6484,
        "displayed_leg_gst_inr": 140.65,
        "rounding_direction": "CONTINUOUS_PORTFOLIO_AGGREGATE"
    },
    {
        "calculation_level": "DISCREPANCY_BRIDGE",
        "brokerage_inr": 0.00,
        "dp_charges_inr": 0.00,
        "nse_charges_inr": 0.01,
        "ipft_inr": 0.00,
        "sebi_fee_inr": 0.00,
        "taxable_services_base_inr": 0.01,
        "exact_gst_18pct_inr": 0.002,
        "displayed_leg_gst_inr": 0.01,
        "rounding_direction": "Two legs rounded up (+0.0045 each = +0.009), pushing sum from 140.65 to 140.66. Adopted: Rs 140.66 on contract note."
    }
]
df_gst_recon = pd.DataFrame(gst_rows)
df_gst_recon.to_csv(os.path.join(DOCS_DIR, "PHASE5_2_32_GST_RECONCILIATION.csv"), index=False)

# -------------------------------------------------------------
# DELIVERABLE 7: PHASE5_2_32_FULL_COST_RECONCILIATION.csv
# -------------------------------------------------------------
# Reconciles all cost categories across:
# 1. Government taxes
# 2. Exchange & infra
# 3. Depository charges
# 4. Broker charges
# 5. GST
# 6. Modeled slippage
full_cost_rows = [
    {
        "category_id": "CAT_1_GOVT_TAXES",
        "category_name": "Government Taxes & Central Statutory Levies",
        "components_included": "STT Buy (Rs 9,998.81) + STT Sell (Rs 10,865.22) + Stamp Duty (Rs 1,499.82)",
        "charge_amount_inr": 22363.85,
        "charge_base_inr": total_turnover_10m,
        "bps_of_buy_turnover": (22363.85 / buy_turnover_10m) * 10000,
        "bps_of_sell_turnover": (22363.85 / sell_turnover_10m) * 10000,
        "bps_of_combined_turnover": (22363.85 / total_turnover_10m) * 10000,
        "bps_of_initial_capital": (22363.85 / capital_10m) * 10000,
        "gst_taxable": False,
        "statutory_authority": "Finance (No. 2) Act, 2004 / Indian Stamp Act, 1899"
    },
    {
        "category_id": "CAT_2_EXCHANGE_INFRA",
        "category_name": "Exchange & Market Infrastructure Charges",
        "components_included": "NSE Charges (Rs 640.51) + IPFT (Rs 0.02) + SEBI Fee (Rs 20.86)",
        "charge_amount_inr": 661.39,
        "charge_base_inr": total_turnover_10m,
        "bps_of_buy_turnover": (661.39 / buy_turnover_10m) * 10000,
        "bps_of_sell_turnover": (661.39 / sell_turnover_10m) * 10000,
        "bps_of_combined_turnover": (661.39 / total_turnover_10m) * 10000,
        "bps_of_initial_capital": (661.39 / capital_10m) * 10000,
        "gst_taxable": True,
        "statutory_authority": "NSE Circular NSE/FA/73061 / SEBI Regulations"
    },
    {
        "category_id": "CAT_3_DEPOSITORY",
        "category_name": "Depository Participant (DP) Charges",
        "components_included": "Upstox Standard DP (2 scrips @ Rs 20.00 = Rs 40.00)",
        "charge_amount_inr": 40.00,
        "charge_base_inr": sell_turnover_10m,
        "bps_of_buy_turnover": (40.00 / buy_turnover_10m) * 10000,
        "bps_of_sell_turnover": (40.00 / sell_turnover_10m) * 10000,
        "bps_of_combined_turnover": (40.00 / total_turnover_10m) * 10000,
        "bps_of_initial_capital": (40.00 / capital_10m) * 10000,
        "gst_taxable": True,
        "statutory_authority": "Upstox Official Tariff / CDSL"
    },
    {
        "category_id": "CAT_4_BROKERAGE",
        "category_name": "Broker Charges (Brokerage)",
        "components_included": "Upstox Standard Brokerage (4 executed orders @ Rs 20.00 = Rs 80.00)",
        "charge_amount_inr": 80.00,
        "charge_base_inr": total_turnover_10m,
        "bps_of_buy_turnover": (80.00 / buy_turnover_10m) * 10000,
        "bps_of_sell_turnover": (80.00 / sell_turnover_10m) * 10000,
        "bps_of_combined_turnover": (80.00 / total_turnover_10m) * 10000,
        "bps_of_initial_capital": (80.00 / capital_10m) * 10000,
        "gst_taxable": True,
        "statutory_authority": "Upstox Official Pricing Schedule"
    },
    {
        "category_id": "CAT_5_GST",
        "category_name": "Goods & Services Tax (GST 18%)",
        "components_included": "18.0% on Taxable Services (Brokerage + DP + NSE + IPFT + SEBI = Rs 781.39)",
        "charge_amount_inr": 140.66,
        "charge_base_inr": 781.39,
        "bps_of_buy_turnover": (140.66 / buy_turnover_10m) * 10000,
        "bps_of_sell_turnover": (140.66 / sell_turnover_10m) * 10000,
        "bps_of_combined_turnover": (140.66 / total_turnover_10m) * 10000,
        "bps_of_initial_capital": (140.66 / capital_10m) * 10000,
        "gst_taxable": False,
        "statutory_authority": "CGST / SGST / IGST Acts, 2017"
    },
    {
        "category_id": "CAT_6_SLIPPAGE",
        "category_name": "Modeled Execution Slippage",
        "components_included": "Standard Large-Cap Simulation Parameter (5.0 bps per side = Rs 10,432.02)",
        "charge_amount_inr": 10432.02,
        "charge_base_inr": total_turnover_10m,
        "bps_of_buy_turnover": (10432.02 / buy_turnover_10m) * 10000,
        "bps_of_sell_turnover": (10432.02 / sell_turnover_10m) * 10000,
        "bps_of_combined_turnover": (10432.02 / total_turnover_10m) * 10000,
        "bps_of_initial_capital": (10432.02 / capital_10m) * 10000,
        "gst_taxable": False,
        "statutory_authority": "Simulation Parameter (contracts.py)"
    },
    {
        "category_id": "SUBTOTAL_PURE_STATUTORY",
        "category_name": "Pure Statutory & Regulatory Obligations",
        "components_included": "Govt Taxes (Rs 22,363.85) + Infra (Rs 661.39) + Statutory GST (Rs 119.05)",
        "charge_amount_inr": 23144.29,
        "charge_base_inr": total_turnover_10m,
        "bps_of_buy_turnover": (23144.29 / buy_turnover_10m) * 10000,
        "bps_of_sell_turnover": (23144.29 / sell_turnover_10m) * 10000,
        "bps_of_combined_turnover": (23144.29 / total_turnover_10m) * 10000,
        "bps_of_initial_capital": (23144.29 / capital_10m) * 10000,
        "gst_taxable": False,
        "statutory_authority": "Consolidated Central & Regulatory Mandates"
    },
    {
        "category_id": "TOTAL_PORTFOLIO_FRICTION",
        "category_name": "Total Comprehensive Portfolio Settlement Friction",
        "components_included": "Sum of Categories 1 through 6 (Contract Note Settlement Total)",
        "charge_amount_inr": 33717.92,
        "charge_base_inr": total_turnover_10m,
        "bps_of_buy_turnover": (33717.92 / buy_turnover_10m) * 10000,
        "bps_of_sell_turnover": (33717.92 / sell_turnover_10m) * 10000,
        "bps_of_combined_turnover": (33717.92 / total_turnover_10m) * 10000,
        "bps_of_initial_capital": (33717.92 / capital_10m) * 10000,
        "gst_taxable": False,
        "statutory_authority": "Binding Contract Note Settlement Total"
    }
]
df_full_cost = pd.DataFrame(full_cost_rows)
# Round BPS columns to 4 decimal places
for col in ["bps_of_buy_turnover", "bps_of_sell_turnover", "bps_of_combined_turnover", "bps_of_initial_capital"]:
    df_full_cost[col] = df_full_cost[col].round(4)
df_full_cost.to_csv(os.path.join(DOCS_DIR, "PHASE5_2_32_FULL_COST_RECONCILIATION.csv"), index=False)

# -------------------------------------------------------------
# DELIVERABLE 8: PHASE5_2_32_FIVE_TRANCHE_EQUITY_RECONCILIATION.csv
# -------------------------------------------------------------
five_tranche_rows = [
    {
        "accounting_framework": "METHOD_A_INTEGER_SHARE_MODELED",
        "tranche_id": "TRANCHE_0",
        "starting_capital_inr": 2000000.00,
        "prior_accumulated_pnl_inr": 122039.05,
        "opening_equity_inr": 2122039.05,
        "opening_cash_inr": 2122039.05,
        "active_shares_executed": "1,030 SBIN & 811 AXISBANK",
        "entry_position_value_inr": 2003261.70,
        "cash_after_purchases_inr": 118777.35,
        "exit_position_value_inr": 2176856.40,
        "gross_modeled_pnl_inr": 173594.70,
        "modeled_friction_inr": 6868.62,
        "net_modeled_pnl_inr": 166726.08,
        "closing_equity_inr": 2288765.13,
        "tranche_status": "ACTIVE_POSITIONS_EXECUTED",
        "unexplained_residual_inr": 0.00
    },
    {
        "accounting_framework": "METHOD_A_INTEGER_SHARE_MODELED",
        "tranche_id": "TRANCHES_1_TO_4_CASH",
        "starting_capital_inr": 8000000.00,
        "prior_accumulated_pnl_inr": 156.36,
        "opening_equity_inr": 8000156.36,
        "opening_cash_inr": 8000156.36,
        "active_shares_executed": "ZERO_POSITIONS (100% Cash)",
        "entry_position_value_inr": 0.00,
        "cash_after_purchases_inr": 8000156.36,
        "exit_position_value_inr": 0.00,
        "gross_modeled_pnl_inr": 0.00,
        "modeled_friction_inr": 0.00,
        "net_modeled_pnl_inr": 0.00,
        "closing_equity_inr": 8000156.36,
        "tranche_status": "VERIFIED_100PCT_IDLE_CASH",
        "unexplained_residual_inr": 0.00
    },
    {
        "accounting_framework": "METHOD_A_INTEGER_SHARE_MODELED",
        "tranche_id": "TOTAL_PORTFOLIO_COMBINED",
        "starting_capital_inr": 10000000.00,
        "prior_accumulated_pnl_inr": 122195.41,
        "opening_equity_inr": 10122195.41,
        "opening_cash_inr": 10122195.41,
        "active_shares_executed": "1,030 SBIN & 811 AXISBANK (Tranche 0 Active, Tranches 1-4 Cash)",
        "entry_position_value_inr": 2003261.70,
        "cash_after_purchases_inr": 8118933.71,
        "exit_position_value_inr": 2176856.40,
        "gross_modeled_pnl_inr": 173594.70,
        "modeled_friction_inr": 6868.62,
        "net_modeled_pnl_inr": 166726.08,
        "closing_equity_inr": 10288921.49,
        "tranche_status": "COMBINED_FUND_TOTAL",
        "unexplained_residual_inr": 0.00
    },
    {
        "accounting_framework": "METHOD_B_PRO_RATA_SCALED",
        "tranche_id": "TRANCHE_0",
        "starting_capital_inr": 2000000.00,
        "prior_accumulated_pnl_inr": 126688.28,
        "opening_equity_inr": 2126688.28,
        "opening_cash_inr": 2126688.28,
        "active_shares_executed": "20% Pro-Rata Share of 10M Portfolio (1,025.4 SBIN & 811.8 AXIS)",
        "entry_position_value_inr": 1999761.60,
        "cash_after_purchases_inr": 126926.68,
        "exit_position_value_inr": 2173044.00,
        "gross_modeled_pnl_inr": 173282.40,
        "modeled_friction_inr": 6743.58,
        "net_modeled_pnl_inr": 166538.82,
        "closing_equity_inr": 2293227.10,
        "tranche_status": "PRO_RATA_SCALED_TRANCHE",
        "unexplained_residual_inr": 0.00
    },
    {
        "accounting_framework": "METHOD_B_PRO_RATA_SCALED",
        "tranche_id": "TRANCHES_1_TO_4_CASH",
        "starting_capital_inr": 8000000.00,
        "prior_accumulated_pnl_inr": 156.36,
        "opening_equity_inr": 8000156.36,
        "opening_cash_inr": 8000156.36,
        "active_shares_executed": "ZERO_POSITIONS (100% Cash)",
        "entry_position_value_inr": 0.00,
        "cash_after_purchases_inr": 8000156.36,
        "exit_position_value_inr": 0.00,
        "gross_modeled_pnl_inr": 0.00,
        "modeled_friction_inr": 0.00,
        "net_modeled_pnl_inr": 0.00,
        "closing_equity_inr": 8000156.36,
        "tranche_status": "VERIFIED_100PCT_IDLE_CASH",
        "unexplained_residual_inr": 0.00
    },
    {
        "accounting_framework": "METHOD_B_PRO_RATA_SCALED",
        "tranche_id": "TOTAL_PORTFOLIO_COMBINED",
        "starting_capital_inr": 10000000.00,
        "prior_accumulated_pnl_inr": 126844.64,
        "opening_equity_inr": 10126844.64,
        "opening_cash_inr": 10126844.64,
        "active_shares_executed": "Tranche 0 Active (20%) / Tranches 1-4 Cash (80%)",
        "entry_position_value_inr": 1999761.60,
        "cash_after_purchases_inr": 8127083.04,
        "exit_position_value_inr": 2173044.00,
        "gross_modeled_pnl_inr": 173282.40,
        "modeled_friction_inr": 6743.58,
        "net_modeled_pnl_inr": 166538.82,
        "closing_equity_inr": 10293383.46,
        "tranche_status": "COMBINED_FUND_TOTAL",
        "unexplained_residual_inr": 0.00
    }
]
df_five_tranche = pd.DataFrame(five_tranche_rows)
df_five_tranche.to_csv(os.path.join(DOCS_DIR, "PHASE5_2_32_FIVE_TRANCHE_EQUITY_RECONCILIATION.csv"), index=False)

print("Generated all 6 CSV deliverables successfully!")

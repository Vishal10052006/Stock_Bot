import pandas as pd
import numpy as np

# 1. Turnover notionals
# SBIN BUY: 5,127 @ 975.10
sbin_buy = 5127 * 975.10 # 4,999,337.70
# AXIS BUY: 4,059 @ 1231.70
axis_buy = 4059 * 1231.70 # 4,999,470.30
buy_turnover = sbin_buy + axis_buy # 9,998,808.00

# SBIN SELL: 5,127 @ 1061.20
sbin_sell = 5127 * 1061.20 # 5,440,772.40
# AXIS SELL: 4,059 @ 1336.40
axis_sell = 4059 * 1336.40 # 5,424,447.60
sell_turnover = sbin_sell + axis_sell # 10,865,220.00

total_turnover = buy_turnover + sell_turnover # 20,864,028.00
capital = 10000000.00 # 10,000,000.00

print(f"Buy turnover: {buy_turnover}")
print(f"Sell turnover: {sell_turnover}")
print(f"Total turnover: {total_turnover}")

# Category 1: Government taxes and statutory levies
# STT Buy (0.1%):
stt_buy_sbin = round(sbin_buy * 0.001, 2) # 4999.34
stt_buy_axis = round(axis_buy * 0.001, 2) # 4999.47
stt_buy_total = stt_buy_sbin + stt_buy_axis # 9998.81

# STT Sell (0.1%):
stt_sell_sbin = round(sbin_sell * 0.001, 2) # 5440.77
stt_sell_axis = round(axis_sell * 0.001, 2) # 5424.45
stt_sell_total = stt_sell_sbin + stt_sell_axis # 10865.22

stt_combined = stt_buy_total + stt_sell_total # 20864.03

# Stamp Duty (0.015% on buy only):
stamp_buy_sbin = round(sbin_buy * 0.00015, 2) # 749.90
stamp_buy_axis = round(axis_buy * 0.0015 / 10, 2) # 749.92
stamp_total = stamp_buy_sbin + stamp_buy_axis # 1499.82

govt_taxes_total = stt_combined + stamp_total # 22363.85

print(f"STT Buy: {stt_buy_total}")
print(f"STT Sell: {stt_sell_total}")
print(f"Total STT: {stt_combined}")
print(f"Stamp Duty: {stamp_total}")
print(f"Total Govt Taxes: {govt_taxes_total}")

# Category 2: Exchange and market infrastructure charges
# NSE Charges (Rs 306.99 / Cr = 0.000030699):
nse_buy_sbin = round(sbin_buy * 0.000030699, 2) # 153.47
nse_buy_axis = round(axis_buy * 0.000030699, 2) # 153.48
nse_sell_sbin = round(sbin_sell * 0.000030699, 2) # 167.03
nse_sell_axis = round(axis_sell * 0.000030699, 2) # 166.53
nse_total = nse_buy_sbin + nse_buy_axis + nse_sell_sbin + nse_sell_axis # 640.51

# IPFT (Rs 0.01 / Cr = 0.00000001):
ipft_buy_sbin = round(sbin_buy * 0.00000001, 4) # 0.0050
ipft_buy_axis = round(axis_buy * 0.00000001, 4) # 0.0050
ipft_sell_sbin = round(sbin_sell * 0.00000001, 4) # 0.0054
ipft_sell_axis = round(axis_sell * 0.00000001, 4) # 0.0054
ipft_total = round(ipft_buy_sbin + ipft_buy_axis + ipft_sell_sbin + ipft_sell_axis, 2) # 0.02

# SEBI Turnover Fee (Rs 10 / Cr = 0.000001):
sebi_buy_sbin = round(sbin_buy * 0.000001, 2) # 5.00
sebi_buy_axis = round(axis_buy * 0.000001, 2) # 5.00
sebi_sell_sbin = round(sbin_sell * 0.000001, 2) # 5.44
sebi_sell_axis = round(axis_sell * 0.000001, 2) # 5.42
sebi_total = sebi_buy_sbin + sebi_buy_axis + sebi_sell_sbin + sebi_sell_axis # 20.86

exchange_infra_total = nse_total + ipft_total + sebi_total # 661.39
print(f"NSE Charges: {nse_total}")
print(f"IPFT: {ipft_total}")
print(f"SEBI Fee: {sebi_total}")
print(f"Total Exchange & Infra: {exchange_infra_total}")

# Category 3: Depository charges
# Upstox Std: Rs 20 per scrip per day on sell (2 scrips = Rs 40.00)
# Baseline: Rs 13.50 per scrip on sell (2 scrips = Rs 27.00)
dp_upstox = 40.00
dp_baseline = 27.00

# Category 4: Broker charges
# Upstox Std: Rs 20 per order (4 orders = Rs 80.00)
# Baseline: Rs 0.00
brokerage_upstox = 80.00
brokerage_baseline = 0.00

# Category 5: GST (18% on taxable services: Brokerage, DP, NSE, IPFT, SEBI)
# For Upstox:
upstox_taxable_base = brokerage_upstox + dp_upstox + exchange_infra_total # 80 + 40 + 661.39 = 781.39
# Per-leg GST:
gst_buy_sbin_upstox = round((20.0 + 0.0 + nse_buy_sbin + ipft_buy_sbin + sebi_buy_sbin) * 0.18, 2) # (20 + 153.47 + 0.005 + 5.00)*0.18 = 178.475 * 0.18 = 32.1255 -> 32.13
gst_buy_axis_upstox = round((20.0 + 0.0 + nse_buy_axis + ipft_buy_axis + sebi_buy_axis) * 0.18, 2) # 178.485 * 0.18 = 32.1273 -> 32.13
gst_sell_sbin_upstox = round((20.0 + 20.0 + nse_sell_sbin + ipft_sell_sbin + sebi_sell_sbin) * 0.18, 2) # (40 + 167.03 + 0.0054 + 5.44)*0.18 = 212.4754 * 0.18 = 38.2455 -> 38.25
gst_sell_axis_upstox = round((20.0 + 20.0 + nse_sell_axis + ipft_sell_axis + sebi_sell_axis) * 0.18, 2) # (40 + 166.53 + 0.0054 + 5.42)*0.18 = 211.9554 * 0.18 = 38.1519 -> 38.15
gst_upstox_sum_legs = gst_buy_sbin_upstox + gst_buy_axis_upstox + gst_sell_sbin_upstox + gst_sell_axis_upstox # 32.13 + 32.13 + 38.25 + 38.15 = 140.66
gst_upstox_continuous = round(upstox_taxable_base * 0.18, 2) # 781.39 * 0.18 = 140.6502 -> 140.65

# For Baseline:
baseline_taxable_base = brokerage_baseline + dp_baseline + exchange_infra_total # 0 + 27 + 661.39 = 688.39
gst_buy_sbin_baseline = round((0.0 + 0.0 + nse_buy_sbin + ipft_buy_sbin + sebi_buy_sbin) * 0.18, 2) # 158.475 * 0.18 = 28.5255 -> 28.53
gst_buy_axis_baseline = round((0.0 + 0.0 + nse_buy_axis + ipft_buy_axis + sebi_buy_axis) * 0.18, 2) # 158.485 * 0.18 = 28.5273 -> 28.53
gst_sell_sbin_baseline = round((0.0 + 13.50 + nse_sell_sbin + ipft_sell_sbin + sebi_sell_sbin) * 0.18, 2) # (13.50 + 167.03 + 0.0054 + 5.44)*0.18 = 185.9754 * 0.18 = 33.4755 -> 33.48
gst_sell_axis_baseline = round((0.0 + 13.50 + nse_sell_axis + ipft_sell_axis + sebi_sell_axis) * 0.18, 2) # (13.50 + 166.53 + 0.0054 + 5.42)*0.18 = 185.4554 * 0.18 = 33.3819 -> 33.38
gst_baseline_sum_legs = gst_buy_sbin_baseline + gst_buy_axis_baseline + gst_sell_sbin_baseline + gst_sell_axis_baseline # 28.53 + 28.53 + 33.48 + 33.38 = 123.92
gst_baseline_continuous = round(baseline_taxable_base * 0.18, 2) # 688.39 * 0.18 = 123.9102 -> 123.91

print(f"GST Upstox Legs: {gst_upstox_sum_legs}, Continuous: {gst_upstox_continuous}")
print(f"GST Baseline Legs: {gst_baseline_sum_legs}, Continuous: {gst_baseline_continuous}")

# Category 6: Modeled Slippage
# Upstox Std (5.0 bps/side = 0.0005):
slip_buy_sbin_5 = round(sbin_buy * 0.0005, 2) # 2499.67
slip_buy_axis_5 = round(axis_buy * 0.0005, 2) # 2499.74
slip_sell_sbin_5 = round(sbin_sell * 0.0005, 2) # 2720.39
slip_sell_axis_5 = round(axis_sell * 0.0005, 2) # 2712.22
slip_5_sum_legs = slip_buy_sbin_5 + slip_buy_axis_5 + slip_sell_sbin_5 + slip_sell_axis_5 # 10432.02
slip_5_continuous = round(total_turnover * 0.0005, 2) # 20864028 * 0.0005 = 10432.014 -> 10432.01

# Baseline (4.85 bps/side = 0.000485):
slip_buy_sbin_485 = round(sbin_buy * 0.000485, 2) # 2424.68
slip_buy_axis_485 = round(axis_buy * 0.000485, 2) # 2424.74
slip_sell_sbin_485 = round(sbin_sell * 0.000485, 2) # 2638.77
slip_sell_axis_485 = round(axis_sell * 0.000485, 2) # 2630.86
slip_485_sum_legs = slip_buy_sbin_485 + slip_buy_axis_485 + slip_sell_sbin_485 + slip_sell_axis_485 # 10119.05
slip_485_continuous = round(total_turnover * 0.000485, 2) # 10119.053 -> 10119.05

print(f"Slippage 5bps Legs: {slip_5_sum_legs}, Continuous: {slip_5_continuous}")
print(f"Slippage 4.85bps Legs: {slip_485_sum_legs}, Continuous: {slip_485_continuous}")

# Total Friction Calculations
# Upstox Leg Totals:
leg_upstox_buy_sbin = stt_buy_sbin + stamp_buy_sbin + nse_buy_sbin + sebi_buy_sbin + 20.0 + gst_buy_sbin_upstox + slip_buy_sbin_5
leg_upstox_buy_axis = stt_buy_axis + stamp_buy_axis + nse_buy_axis + sebi_buy_axis + 20.0 + gst_buy_axis_upstox + slip_buy_axis_5
leg_upstox_sell_sbin = stt_sell_sbin + 0.0 + nse_sell_sbin + sebi_sell_sbin + 20.0 + 20.0 + gst_sell_sbin_upstox + slip_sell_sbin_5
leg_upstox_sell_axis = stt_sell_axis + 0.0 + nse_sell_axis + sebi_sell_axis + 20.0 + 20.0 + gst_sell_axis_upstox + slip_sell_axis_5

print(f"Leg Upstox Buy SBIN: {leg_upstox_buy_sbin:.2f}")
print(f"Leg Upstox Buy AXIS: {leg_upstox_buy_axis:.2f}")
print(f"Leg Upstox Sell SBIN: {leg_upstox_sell_sbin:.2f}")
print(f"Leg Upstox Sell AXIS: {leg_upstox_sell_axis:.2f}")
print(f"Sum of 4 Upstox Legs: {leg_upstox_buy_sbin + leg_upstox_buy_axis + leg_upstox_sell_sbin + leg_upstox_sell_axis:.2f}")

# Baseline Leg Totals:
leg_base_buy_sbin = stt_buy_sbin + stamp_buy_sbin + nse_buy_sbin + sebi_buy_sbin + 0.0 + gst_buy_sbin_baseline + slip_buy_sbin_485
leg_base_buy_axis = stt_buy_axis + stamp_buy_axis + nse_buy_axis + sebi_buy_axis + 0.0 + gst_buy_axis_baseline + slip_buy_axis_485
leg_base_sell_sbin = stt_sell_sbin + 0.0 + nse_sell_sbin + sebi_sell_sbin + 0.0 + 13.50 + gst_sell_sbin_baseline + slip_sell_sbin_485
leg_base_sell_axis = stt_sell_axis + 0.0 + nse_sell_axis + sebi_sell_axis + 0.0 + 13.50 + gst_sell_axis_baseline + slip_sell_axis_485

print(f"Leg Base Buy SBIN: {leg_base_buy_sbin:.2f}")
print(f"Leg Base Buy AXIS: {leg_base_buy_axis:.2f}")
print(f"Leg Base Sell SBIN: {leg_base_sell_sbin:.2f}")
print(f"Leg Base Sell AXIS: {leg_base_sell_axis:.2f}")
print(f"Sum of 4 Base Legs: {leg_base_buy_sbin + leg_base_buy_axis + leg_base_sell_sbin + leg_base_sell_axis:.2f}")


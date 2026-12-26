import pandas as pd

# Method A values
stt_a = 2003.26 + 2176.86 # 4180.12
stamp_a = 300.49
nse_a = 128.33
ipft_a = 0.00418 # 0.00
sebi_a = 4.17
brokerage_a = 80.00
dp_a = 40.00
gst_a = 45.45 # 18% on (80 + 40 + 128.33 + 4.17 = 252.50)
slip_a = 2090.06
tot_friction_a = 6868.62

# Method B values (20% of 10M portfolio)
stt_b = 4172.81 # 1999.76 + 2173.04
stamp_b = 299.96
nse_b = 128.10
ipft_b = 0.00417 # 0.00
sebi_b = 4.17
brokerage_b = 16.00
dp_b = 8.00
gst_b = 28.13 # 18% on (16 + 8 + 128.10 + 4.17 = 156.27)
slip_b = 2086.40
tot_friction_b = 6743.58

delta_stt = stt_a - stt_b
delta_stamp = stamp_a - stamp_b
delta_nse = nse_a - nse_b
delta_ipft = 0.00
delta_sebi = sebi_a - sebi_b
delta_brokerage = brokerage_a - brokerage_b
delta_dp = dp_a - dp_b
delta_gst = gst_a - gst_b
delta_slip = slip_a - slip_b
total_delta = tot_friction_a - tot_friction_b

print(f"STT Delta: {delta_stt:.2f}")
print(f"Stamp Duty Delta: {delta_stamp:.2f}")
print(f"NSE Delta: {delta_nse:.2f}")
print(f"IPFT Delta: {delta_ipft:.2f}")
print(f"SEBI Delta: {delta_sebi:.2f}")
print(f"Brokerage Delta: {delta_brokerage:.2f}")
print(f"DP Delta: {delta_dp:.2f}")
print(f"GST Delta: {delta_gst:.2f}")
print(f"Slippage Delta: {delta_slip:.2f}")
print(f"Sum of Component Deltas: {delta_stt + delta_stamp + delta_nse + delta_ipft + delta_sebi + delta_brokerage + delta_dp + delta_gst + delta_slip:.2f}")
print(f"Total Friction Delta: {total_delta:.2f}")

# Variable component sum:
var_sum = delta_stt + delta_stamp + delta_nse + delta_ipft + delta_sebi + (delta_gst - 17.28) + delta_slip
print(f"\nFixed Fee Delta (80-16 + 40-8 + 18%*(64+32)): 64 + 32 + 17.28 = 113.28")
print(f"Variable Fee Delta: {var_sum:.2f}")
print(f"Fixed (113.28) + Variable ({var_sum:.2f}) = {113.28 + var_sum:.2f}")

# Turnover comparison
buy_turn_a = 1030 * 975.10 + 811 * 1231.70 # 2003261.70
sell_turn_a = 1030 * 1061.20 + 811 * 1336.40 # 2176856.40
gross_pnl_a = sell_turn_a - buy_turn_a # 173594.70

buy_turn_b = 9998808.00 * 0.20 # 1999761.60
sell_turn_b = 10865220.00 * 0.20 # 2173044.00
gross_pnl_b = sell_turn_b - buy_turn_b # 173282.40

gross_delta = gross_pnl_a - gross_pnl_b
print(f"\nGross P&L A: {gross_pnl_a:.2f}")
print(f"Gross P&L B: {gross_pnl_b:.2f}")
print(f"Gross P&L Delta: {gross_delta:.2f}")

net_pnl_a = gross_pnl_a - tot_friction_a
net_pnl_b = gross_pnl_b - tot_friction_b
net_delta = net_pnl_a - net_pnl_b
print(f"\nNet P&L A: {net_pnl_a:.2f}")
print(f"Net P&L B: {net_pnl_b:.2f}")
print(f"Net P&L Delta: {net_delta:.2f}")
print(f"Gross Delta ({gross_delta:.2f}) - Friction Delta ({total_delta:.2f}) = {gross_delta - total_delta:.2f}")


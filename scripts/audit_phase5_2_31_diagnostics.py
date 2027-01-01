import math
import numpy as np
import pandas as pd

# 1. Raw Execution Parameters for Block 3 (Next-Open)
# Entry prices: SBIN 975.10, AXISBANK 1231.70 (2026-11-04 09:15)
# Exit prices: SBIN 1061.20, AXISBANK 1336.40 (2026-11-11 15:30 / 10:00)
# Shares: SBIN 5,127, AXISBANK 4,059 (10M capital, 50% target each)

buy_sbin_shares = 5127
buy_sbin_price = 975.10
buy_sbin_notional = buy_sbin_shares * buy_sbin_price # 4,999,337.70

buy_axis_shares = 4059
buy_axis_price = 1231.70
buy_axis_notional = buy_axis_shares * buy_axis_price # 4,999,470.30

sell_sbin_shares = 5127
sell_sbin_price = 1061.20
sell_sbin_notional = sell_sbin_shares * sell_sbin_price # 5,440,772.40

sell_axis_shares = 4059
sell_axis_price = 1336.40
sell_axis_notional = sell_axis_shares * sell_axis_price # 5,424,447.60

buy_turnover = buy_sbin_notional + buy_axis_notional # 9,998,808.00
sell_turnover = sell_sbin_notional + sell_axis_notional # 10,865,220.00
total_turnover = buy_turnover + sell_turnover # 20,864,028.00
initial_capital = 10000000.00

print(f"Buy Turnover: {buy_turnover:,.2f}")
print(f"Sell Turnover: {sell_turnover:,.2f}")
print(f"Total Turnover: {total_turnover:,.2f}")

# Rates
# STT: 0.1% on buy, 0.1% on sell (Securities Contracts / Finance Act)
# Stamp Duty: 0.015% on buy delivery only
# NSE Cash charges: Rs 306.99 per crore (0.000030699)
# IPFT: Rs 0.01 per crore (0.00000001)
# SEBI fee: Rs 10 per crore (0.000001)
# GST: 18% on (Brokerage + DP + NSE + IPFT + SEBI)
# Upstox Brokerage: Rs 20 per executed order (4 orders = Rs 80)
# Upstox DP: Rs 20 per scrip per day on sell (2 scrips = Rs 40)
# Baseline Brokerage: Rs 0
# Baseline DP: Rs 13.50 per scrip (2 scrips = Rs 27.00) or Rs 0? Let's check what baseline DP was!
# Slippage: 5.0 bps per side (0.0005) or 4.85 bps per side (0.000485)


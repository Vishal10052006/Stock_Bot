# STOCK_BOT — Offline Replay Harness Report (SB-PAPER-01.3.9)
**Run ID:** `ab52529cebbdf8d56d3d4f525c7a4bc80f92edee81bc4db319967ad4d11e4709`  
**Dataset:** `strategy_ready_20260803_20260915_v2.parquet` (22,850 rows)  
**Allow Resize:** `True`  

## 1. Funnel & Execution Summary

| Funnel Stage | Count | Ratio / Notes |
|---|---|---|
| Total Input Rows | 22,850 | 100.0% |
| Strategy Signals | 144 | 0.63% |
| Orders Authorized | 27 | 18.75% of signals |
| Orders Filled | 27 | 100.0% of authorized |
| Completed Trades | 27 | Settlements captured |
| Open Positions at End | 0 | Final session close |

## 2. Performance & Accounting Reconciliation

| Metric | Value |
|---|---|
| Starting Equity | ₹100,000.00 |
| Ending Equity | ₹100,189.28 |
| Gross P&L | ₹1,824.61 |
| Total Fees | ₹654.13 |
| Total Slippage | ₹981.20 |
| Net P&L | ₹189.28 |
| Win Count / Loss Count | 16 / 11 (0 scratch) |
| Win Rate | 59.26% |
| Profit Factor | 2.09 |
| Max Drawdown | ₹1,044.36 (1.04%) |
| Avg Holding Time | 47.4 mins |

## 3. Exit Reasons Breakdown

| Exit Reason | Count | Share |
|---|---|---|
| TARGET | 14 | 51.9% |
| STOP_LOSS | 10 | 37.0% |
| SESSION_CLOSE | 3 | 11.1% |

## 4. Completed Trade Settlements

| Symbol | Dir | Entry Time (UTC) | Exit Time (UTC) | Entry ₹ | Exit ₹ | Qty | Net P&L ₹ | Reason |
|---|---|---|---|---|---|---|---|---|
| HDFCBANK | SHORT | 2026-08-04 04:40 | 2026-08-04 05:10 | 746.13 | 743.98 | 100 | +184.47 | TARGET |
| AXISBANK | SHORT | 2026-08-04 06:35 | 2026-08-04 06:45 | 1247.33 | 1251.41 | 60 | -274.95 | STOP_LOSS |
| AXISBANK | SHORT | 2026-08-04 07:05 | 2026-08-04 07:40 | 1249.62 | 1245.92 | 59 | +189.16 | TARGET |
| HDFCBANK | SHORT | 2026-08-04 07:05 | 2026-08-04 09:45 | 739.73 | 739.22 | 1 | +0.21 | SESSION_CLOSE |
| LT | LONG | 2026-08-05 04:35 | 2026-08-05 04:45 | 4074.02 | 4054.55 | 18 | -379.72 | STOP_LOSS |
| ICICIBANK | SHORT | 2026-08-05 06:25 | 2026-08-05 07:05 | 1443.57 | 1438.55 | 51 | +226.28 | TARGET |
| AXISBANK | LONG | 2026-08-06 03:45 | 2026-08-06 04:00 | 1258.18 | 1254.61 | 59 | -240.22 | STOP_LOSS |
| INFY | SHORT | 2026-08-12 04:40 | 2026-08-12 05:25 | 1178.15 | 1173.35 | 63 | +272.36 | TARGET |
| AXISBANK | SHORT | 2026-08-12 05:30 | 2026-08-12 07:10 | 1224.63 | 1220.66 | 61 | +212.62 | TARGET |
| AXISBANK | LONG | 2026-08-13 06:30 | 2026-08-13 07:55 | 1221.47 | 1218.40 | 61 | -216.99 | STOP_LOSS |
| INFY | SHORT | 2026-08-17 05:10 | 2026-08-17 05:40 | 1144.66 | 1139.54 | 65 | +302.79 | TARGET |
| AXISBANK | LONG | 2026-08-17 07:15 | 2026-08-17 07:40 | 1223.87 | 1227.71 | 61 | +204.23 | TARGET |
| ICICIBANK | LONG | 2026-08-25 09:10 | 2026-08-25 09:45 | 1421.53 | 1422.27 | 53 | +9.44 | SESSION_CLOSE |
| ITC | LONG | 2026-08-26 03:50 | 2026-08-26 04:00 | 272.53 | 271.58 | 1 | -1.06 | STOP_LOSS |
| ITC | LONG | 2026-08-26 04:10 | 2026-08-26 04:45 | 273.13 | 272.07 | 1 | -1.17 | STOP_LOSS |
| ICICIBANK | LONG | 2026-08-26 03:45 | 2026-08-26 04:50 | 1442.43 | 1436.82 | 52 | -321.96 | STOP_LOSS |
| ICICIBANK | SHORT | 2026-08-28 06:25 | 2026-08-28 07:55 | 1424.17 | 1420.60 | 52 | +156.30 | TARGET |
| AXISBANK | LONG | 2026-08-31 06:20 | 2026-08-31 07:00 | 1264.08 | 1260.82 | 59 | -222.36 | STOP_LOSS |
| SBIN | SHORT | 2026-09-01 07:40 | 2026-09-01 07:55 | 1037.49 | 1035.06 | 2 | +4.03 | TARGET |
| LT | SHORT | 2026-09-01 07:40 | 2026-09-01 08:05 | 4018.79 | 4010.01 | 18 | +129.14 | TARGET |
| SBIN | SHORT | 2026-09-01 08:05 | 2026-09-01 08:35 | 1032.29 | 1029.65 | 70 | +155.96 | TARGET |
| AXISBANK | SHORT | 2026-09-01 08:05 | 2026-09-01 08:45 | 1263.32 | 1259.60 | 2 | +6.42 | TARGET |
| SBIN | SHORT | 2026-09-01 08:35 | 2026-09-01 08:45 | 1027.99 | 1031.20 | 70 | -253.08 | STOP_LOSS |
| AXISBANK | LONG | 2026-09-02 04:50 | 2026-09-02 05:20 | 1264.88 | 1259.44 | 59 | -350.89 | STOP_LOSS |
| LT | SHORT | 2026-09-09 09:30 | 2026-09-09 09:45 | 3933.92 | 3936.18 | 19 | -72.87 | SESSION_CLOSE |
| SBIN | SHORT | 2026-09-15 04:55 | 2026-09-15 08:35 | 980.51 | 977.19 | 76 | +222.01 | TARGET |
| AXISBANK | SHORT | 2026-09-15 08:40 | 2026-09-15 09:15 | 1227.03 | 1222.46 | 61 | +249.13 | TARGET |

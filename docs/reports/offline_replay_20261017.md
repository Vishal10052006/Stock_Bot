# STOCK_BOT — Offline Replay Harness Report (SB-PAPER-01.3.9)
**Run ID:** `fca92ee603175cbc8e2c22ec1acbd08b761ef1092996f5930591fed1d8586359`  
**Dataset:** `strategy_ready_20260803_20260915_v2.parquet` (22,850 rows)  
**Allow Resize:** `False`  

## 1. Funnel & Execution Summary

| Funnel Stage | Count | Ratio / Notes |
|---|---|---|
| Total Input Rows | 22,850 | 100.0% |
| Strategy Signals | 144 | 0.63% |
| Orders Authorized | 1 | 0.69% of signals |
| Orders Filled | 1 | 100.0% of authorized |
| Completed Trades | 1 | Settlements captured |
| Open Positions at End | 0 | Final session close |

## 2. Performance & Accounting Reconciliation

| Metric | Value |
|---|---|
| Starting Equity | ₹100,000.00 |
| Ending Equity | ₹99,441.95 |
| Gross P&L | ₹-487.88 |
| Total Fees | ₹28.07 |
| Total Slippage | ₹42.10 |
| Net P&L | ₹-558.05 |
| Win Count / Loss Count | 0 / 1 (0 scratch) |
| Win Rate | 0.00% |
| Profit Factor | 0.00 |
| Max Drawdown | ₹558.05 (0.56%) |
| Avg Holding Time | 5.0 mins |

## 3. Exit Reasons Breakdown

| Exit Reason | Count | Share |
|---|---|---|
| STOP_LOSS | 1 | 100.0% |

## 4. Completed Trade Settlements

| Symbol | Dir | Entry Time (UTC) | Exit Time (UTC) | Entry ₹ | Exit ₹ | Qty | Net P&L ₹ | Reason |
|---|---|---|---|---|---|---|---|---|
| TCS | SHORT | 2026-08-12 05:30 | 2026-08-12 05:35 | 2330.20 | 2347.87 | 30 | -558.05 | STOP_LOSS |

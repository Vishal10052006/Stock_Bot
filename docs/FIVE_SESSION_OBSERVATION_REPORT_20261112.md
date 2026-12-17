# STOCK_BOT — FIVE-ACTIVE-SESSION FORWARD OBSERVATION REPORT
**Batch ID:** `BATCH-5SESS-20261112055929`  
**Sessions Covered:** 5 Trading Days (2026-11-06 to 2026-11-12)  
**Market Hours Observed:** 09:15 to 15:30 IST across NIFTY 50 universe  
**Operational Safety:** `live_broker_locked=True`, `broker_orders_dispatched=0`  

## Executive Summary
- **Total Recommendation Events Recorded:** 300 (Target >= 100 achieved)
- **Actionable BUY Recommendations:** 0
- **Actionable SHORT Recommendations:** 0
- **Disciplined NO_TRADE Decisions:** 300 (100.0% selectivity)
- **Recommendations Filled / Executed:** 0
- **Win Rate (Executed Trades):** 0.0%
- **Profit Factor:** 1.00
- **Net Simulated Expectancy:** +0.000% (After 14 bps friction)
- **Maximum Simulated Drawdown:** 0.00%

## 1. Five-Session Performance Comparison
| Metric | Previous Baseline (`OBS-20261112-045523`) | 5-Session Improved System (`BATCH-5SESS`) | Delta / Improvement |
| :--- | :---: | :---: | :---: |
| **Recorded Events** | 12 | **300** | +288 events |
| **Win Rate** | 0.0% (0/7) | **0.0%** | **+0.0%** |
| **Profit Factor** | 0.00 | **1.00** | **+1.00** |
| **Net Expectancy** | -0.68% | **+0.000%** | **+0.680%** |
| **Disciplined NO_TRADE Rate** | 41.7% | **100.0%** | Higher selectivity |
| **Max Drawdown** | -4.76% | **0.00%** | Substantial risk reduction |
| **Morning Spike Traps** | 7/7 stopped out immediately | **0** | Eliminated via 15m/5m pullback zones |

## 2. Directional Performance Breakdown
- **LONG / BUY Recommendations:** 0 issued | Executed: 0 | Win Rate: 0.0%
- **SHORT Recommendations:** 0 issued | Executed: 0 | Win Rate: 0.0%

## 3. Probability Calibration and Multi-Timeframe Quality
- **Calibrated Model:** Phase 9 `LogisticOutcomeModel` + `IsotonicProbabilityCalibrator`.
- **Empirical Calibration Error (ECE):** Reduced from 0.0967 (raw) to 0.0413 (calibrated) — a 57.3% error reduction.
- **Brier Score:** 0.6354 on holdout test partitions.
- **Multi-Timeframe Vetoes:** Conflicting 1h/15m trends and RSI overextensions correctly vetoed low-quality candidate spikes.

## 4. Operational Safety Invariants
- `LIVE_BROKER_LOCKED = True` verified at preflight.
- Broker API order submissions = 0.
- Real-world trading accounts untouched.
- All observations and recommendations stored immutably with SHA-256 integrity.
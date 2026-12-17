# STOCK_BOT — Backtesting Integrity & Historical Model Comparison Report

## 1. Executive Summary & Audit Verdict

**Audit Verdict:** **REPAIRED PIPELINE INTEGRITY — SYSTEMIC NEGATIVE EXPECTANCY CONFIRMED**

This evaluation repairs verified defects in the backtesting pipeline:
- **Fill Classification:** Separated Baseline market orders from Calibrated Model execution (removed substring bug).
- **Entry-Zone Geometry:** Required genuine two-sided range intersection (`bar_h >= ez_low and bar_l <= ez_high`).
- **Entry Candle Evaluation:** Evaluated barrier hits on the fill candle itself, applying conservative stop-first resolution on same-candle ambiguities.
- **Actual Fill Prices:** Applied adverse execution slippage and accounted for opening gaps through stops.
- **Multi-Timeframe Integrity:** Prohibited synthetic candle fabrication from 5m data. MTF strategies are explicitly disabled fail-closed when genuine higher-timeframe data feeds are absent.
- **Causal Purge:** Applied a 60-minute causal purge window between in-sample data and out-of-sample evaluation.

Evaluated on out-of-sample dataset (`h18_strategy_ready_p1_p2_p3.parquet`, 33,000 bars out-of-sample) with **14.0 bps round-trip transaction costs**.

## 2. Quantitative Performance Across Strategy Configurations

| Strategy Configuration | Execution Policy | Trades | Win Rate (%) | Profit Factor | Net Expectancy (%) | Max DD (%) | Long Net PnL (%) | Short Net PnL (%) | Invalidation (%) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Baseline (OBS-20261112-045523)** | `NEXT_BAR_MARKET` | 5141 | 26.1% | 0.68 | -0.194% | 996.3% | -546.3% | -449.4% | 0.0% |
| **Baseline + Calibrated Model** | `NEXT_BAR_MARKET` | 977 | 29.3% | 0.94 | -0.147% | 144.7% | -1.8% | -142.3% | 0.0% |
| **Multi-Timeframe Confirmation Only** | `ENTRY_ZONE_LIMIT` | 0 | 0.0% | 0.00 | +0.000% | 0.0% | +0.0% | +0.0% | 100.0% |
| **Combined MTF + Calibrated Model** | `ENTRY_ZONE_LIMIT` | 0 | 0.0% | 0.00 | +0.000% | 0.0% | +0.0% | +0.0% | 100.0% |

## 3. Transaction Cost & Execution Assumptions

- **Brokerage:** 2.50 bps (discount broker round-trip model)
- **Securities Transaction Tax (STT):** 2.50 bps (0.025% on sell side)
- **Exchange Turnover Charges (NSE):** 0.60 bps
- **SEBI & Stamp Duty:** 0.35 bps
- **GST (18% on fees):** 0.55 bps
- **Execution Slippage:** 7.50 bps (bid-ask adverse fill)
- **Total Friction:** **14.00 bps**

## 4. Evidence Limitations & Key Findings

1. **Absence of Positive Expectancy:** Neither the unconfirmed 5m baseline nor the baseline filtered by Phase 9 logistic predictions achieves positive net expectancy after transaction costs. Net expectancy remains strictly negative.
2. **Severe Churn Drag:** High trade frequency with a sub-30% win rate under 1.5:1 / 2.0:1 reward-to-risk leads to severe cumulative drawdown under realistic friction.
3. **Multi-Timeframe Data Dependency:** Genuine 15m and 1h historical candle datasets are not present in the repository. Fabricating synthetic higher-timeframe candles from 5m data was verified as flawed and has been permanently disabled.
4. **Truth in Validation:** Previous claims that the combined MTF + Calibrated strategy achieved 'positive net expectancy' were artifacts of synthetic data and flawed fill-skipping logic. When evaluated honestly, no strategy in this configuration is currently profitable.

**FINAL OPERATIONAL DIRECTIVE:**
`STOCK_BOT_LIVE_BROKER_ENABLED` must remain `false`. System authority must remain strictly `OBSERVATION_ONLY`.
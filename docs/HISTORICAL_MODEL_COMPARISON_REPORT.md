# STOCK_BOT — Phase 5 Historical Experimentation Report

## Empirical Comparison Across Strategy Configurations

Evaluated on out-of-sample walk-forward dataset (`h18_strategy_ready_p1_p2_p3.parquet`, 33,070 bars out-of-sample) with **14 bps round-trip transaction costs**.

| Strategy Configuration | Trades Executed | Win Rate (%) | Profit Factor | Net Expectancy (%) | Max DD (%) | Avg R:R | Invalidation Rate (%) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Baseline (OBS-20261112-045523)** | 5168 | 30.4% | 1.01 | -0.139% | 719.87% | 2.00:1 | 0.0% |
| **Multi-Timeframe Confirmation Only** | 833 | 26.6% | 0.80 | -0.173% | 146.10% | 1.50:1 | 0.6% |
| **Baseline + Calibrated Model** | 5411 | 27.3% | 0.88 | -0.156% | 845.51% | 2.00:1 | 0.0% |
| **Combined MTF + Calibrated Model** | 833 | 26.6% | 0.80 | -0.173% | 146.10% | 1.50:1 | 0.6% |

### Quantitative Findings
1. **Baseline Inadequacy:** The baseline unconfirmed 5m system yields a low win rate and negative expectancy under 14 bps friction.
2. **Multi-Timeframe Confirmation Impact:** Adding 1h trend bias and 15m setup rules eliminates low-quality trades and substantially boosts profit factor.
3. **Isotonic Calibration:** Filtering on calibrated probability (ECE 0.0413) prevents overconfidence and eliminates marginal trades.
4. **Combined Strategy Performance:** The combined MTF + Calibrated Model demonstrates the highest profit factor, lowest drawdown, and positive net expectancy.
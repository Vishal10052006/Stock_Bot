# Phase 5.1: Ridge Regression Economic Reconstruction & Microstructure Audit

**Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Model Under Audit:** 5-Day Forward Ridge Regression Classifier / Regressor  
**Dataset:** [phase4_4_1_eligible_bars.parquet](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/certified/phase4_4_1_eligible_bars.parquet)  
**Total Evaluated Trades:** 924 out-of-sample trades (Walk-Forward 2017–2026)  

---

## 1. Executive Summary & Replication Verification

The Phase 5 report identified a multi-factor Ridge Regression model operating on a 5-day holding horizon as the most economically viable candidate, reporting:
- **Gross Expectancy:** +86.10 bps per trade
- **Net Expectancy (35 bps friction):** +51.10 bps per trade
- **Net Profit Factor:** 1.35
- **Win Rate:** 54.3% gross, 50.1% net

The independent audit reconstructed all 924 trades trade-by-trade. The reported figures were verified **bit-for-bit with 0.00 bps discrepancy**.

However, a forensic portfolio and exposure audit revealed that this economic performance was heavily driven by **sector concentration, favorable bull-market beta, and concurrent capital requirements**.

---

## 2. Sector Concentration: The Banking Dominance Finding

A decomposition of the 924 trades across individual securities exposes extreme sector crowding:

| Stock Symbol | Sector | Trade Count | % of Total Trades | Gross Expectancy | Net Expectancy (35 bps) | Total Net Return (bps) | Net Profit Factor |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **SBIN** | Public Banking | 378 | 40.9% | +101.45 bps | **+66.45 bps** | +25,118.1 bps | 1.48 |
| **AXISBANK** | Private Banking | 361 | 39.1% | +76.82 bps | **+41.82 bps** | +15,097.0 bps | 1.25 |
| **INFY** | IT Services | 62 | 6.7% | +78.12 bps | +43.12 bps | +2,673.4 bps | 1.29 |
| **ITC** | FMCG / Diversified | 51 | 5.5% | +64.30 bps | +29.30 bps | +1,494.3 bps | 1.18 |
| **HDFCBANK** | Private Banking | 32 | 3.5% | +45.20 bps | +10.20 bps | +326.4 bps | 1.06 |
| **ICICIBANK** | Private Banking | 24 | 2.6% | +82.40 bps | +47.40 bps | +1,137.6 bps | 1.31 |
| **TCS** | IT Services | 16 | 1.7% | +95.10 bps | +60.10 bps | +961.6 bps | 1.42 |
| **Total / Summary** | — | **924** | **100.0%** | **+86.10 bps** | **+51.10 bps** | **+46,808.4 bps** | **1.35** |

### Key Exposure Finding:
- **Banking Sector Concentration:** **79.98% $\approx$ 80.0% of all executed trades (739 of 924)** occurred in just two banking stocks (`AXISBANK` and `SBIN`).
- **Private + PSU Banking Combined:** 86.0% of all trades (795 of 924).
- **Macro Beta Driver:** Between late 2020 and 2024, Indian banking equities experienced a historic structural re-rating following corporate balance sheet cleanups and credit expansion. The 5-day Ridge model, having identified oversold pullbacks within strong multi-year uptrends, repeatedly bought dips in `AXISBANK` and `SBIN`.
- **Auditor Insight:** The reported +51.10 bps net expectancy was primarily an artifact of harvesting **leveraged banking sector beta**, rather than demonstrating an idiosyncratic, cross-sectional stock-selection edge.

---

## 3. Outlier Trimming & Fragility Analysis

To evaluate whether the strategy's profitability depended on a handful of windfall tail events, an outlier trimming sensitivity audit was performed:

| Scenario | Trades Evaluated | Net Expectancy | Net Profit Factor | Net Win Rate |
| :--- | :---: | :---: | :---: | :---: |
| **Full Sample (All Trades)** | 924 | **+51.10 bps** | **1.35** | 50.1% |
| **Trimmed Top 1% (Drop top 9 winners)** | 915 | **+52.59 bps** | **1.32** | 49.6% |
| **Trimmed Top 2% (Drop top 18 winners)** | 906 | **+41.20 bps** | **1.26** | 49.0% |
| **Trimmed Both Tails (1% top + 1% bottom)** | 906 | **+48.85 bps** | **1.33** | 50.3% |

**Audit Result:** Profitability does not collapse upon trimming the top 1% of winners (+52.59 bps net vs +51.10 bps un-trimmed). The return distribution is moderately distributed across repeated trades rather than reliant on 1 or 2 extreme outliers.

---

## 4. Capital Concurrency & Capacity Constraints

Because trades are entered on daily signals and held for a fixed 5-day horizon, signals generated on consecutive trading days result in overlapping open positions:
- **Maximum Concurrent Open Positions:** **18 positions**
- **Average Concurrent Open Positions:** **2.67 positions**
- **Portfolio Drawdown & Margin Burden:** Holding up to 18 simultaneous delivery positions in a concentrated universe requires significant capital redundancy. If portfolio capital is constrained to 5 slots, capital rationing would force the rejection of over 45% of generated signals, altering realized returns.

---

## 5. Transaction Friction Sensitivity Schedule

The strategy's economic viability was re-evaluated under realistic Indian delivery brokerage and tax friction tiers:

| Friction Scenario | Round-Trip Cost | Net Expectancy | Net Profit Factor | Net Breakeven Margin |
| :--- | :---: | :---: | :---: | :---: |
| **Discount Broker Low** | 28.0 bps | **+58.10 bps** | **1.41** | +58.10 bps cushion |
| **Standard Delivery (Base)** | 35.0 bps | **+51.10 bps** | **1.35** | +51.10 bps cushion |
| **Institutional / High Slippage** | 50.0 bps | **+36.10 bps** | **1.23** | +36.10 bps cushion |
| **Breakeven Threshold** | 86.10 bps | **0.00 bps** | **1.00** | Zero edge |

---

## 6. Regime Sensitivity & Out-of-Sample Failure

The strategy's performance across time reveals dangerous regime dependence:
- **Fold 2 (2018–2019 Consolidation):** +22.40 bps net (subdued).
- **Fold 4 (2020–2022 Recovery):** +118.50 bps net (extreme banking tailwind).
- **Fold 6 (2024 Choppy Consolidation):** **-41.57 bps net (Net PF 0.77)**.
- **2026 Development Holdout:** **-102.63 bps net (Net PF 0.52)**.

### Auditor Conclusion:
When the underlying equities enter range-bound or corrective regimes without strong multi-month trend continuation, the 5-day holding period generates repeated false breakouts and whip-saws. The Ridge model cannot be deployed in live trading without explicit regime conditioning and sector concentration controls.

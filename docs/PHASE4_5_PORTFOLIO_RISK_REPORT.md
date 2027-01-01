# STOCK_BOT — Phase 4.5: Portfolio Risk, Friction Sensitivity & Capital Allocation Report

**Document ID:** `DOC-PHASE4-5-RISK-001`  
**Date:** 2026-11-15  
**Auditor:** Principal Quantitative Risk Architect, Portfolio Manager, Financial Statistician  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Target Strategy:** Frozen RSI(14) < 35 Mean-Reversion Strategy  
**Dataset:** Phase 4.4.1 Certified Research Partition (`phase4_4_1_eligible_bars.parquet`)  

---

## 1. Executive Summary

This report evaluates the execution friction sensitivity, tail risk, position concurrency, and capital allocation constraints of the frozen RSI mean-reversion strategy on the Phase 4.4.1 certified expanded dataset.

Key risk findings include:
1. **Cost Fragility:** The strategy is economically unviable at all realistic friction levels under Policy A (Overlapping Entries). Even in an ultra-low 28 bps fee scenario, net expectancy remains negative (**-3.93 bps**). Under Policy B (Discrete Lockout), an adverse 50 bps fee scenario drives net expectancy to **-13.16 bps** (PF 0.92).
2. **Extreme Concurrency Crowding:** In Policy A, multi-day dip clustering causes up to **29 concurrent open positions**, creating massive capital allocation bottlenecks and extreme leverage.
3. **Severe Tail Risk:** One-trade 95% Value-at-Risk (VaR) reaches **-6.58%**, and 95% Expected Shortfall (CVaR) reaches **-11.81%**. Across 1,503 sequential trades, the compounded maximum drawdown reaches **-99.89%**.
4. **Sector Concentration Risk:** In the post-2019 era, 100% of active trades were concentrated in Indian banking shares (`AXISBANK` and `SBIN`), exposing the portfolio to unhedged financial-sector systemic shocks.

---

## 2. Friction Sensitivity Matrix

We evaluated three realistic transaction cost scenarios across both execution policies without double-counting statutory or exchange fees:

| Execution Policy | Friction Scenario | Total Cost (bps) | Net Expectancy (bps) | Net Profit Factor | Net Win Rate | Economic Viability |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **Policy A (Overlapping)** | Low (Discount Broker) | **28.0** | **-3.93** | 0.98 | 49.1% | **Unviable** |
| **Policy A (Overlapping)** | Base Institutional | **35.0** | **-10.93** | 0.93 | 48.0% | **Unviable** |
| **Policy A (Overlapping)** | Adverse (Full Service) | **50.0** | **-25.93** | 0.85 | 46.3% | **Unviable** |
| **Policy B (Discrete Lockout)** | Low (Discount Broker) | **28.0** | **+8.84** | 1.06 | 51.8% | Marginal ($p > 0.30$) |
| **Policy B (Discrete Lockout)** | Base Institutional | **35.0** | **+1.84** | 1.01 | 51.3% | **Zero Edge** ($p = 0.5100$) |
| **Policy B (Discrete Lockout)** | Adverse (Full Service) | **50.0** | **-13.16** | 0.92 | 48.7% | **Unviable** |

### Breakeven Friction Analysis
- For Policy A (Overlapping Entries), the breakeven friction where net expectancy equals zero is **24.07 bps** (exactly the gross expectancy). Because delivery STT (10 bps each side = 20 bps round-trip), exchange fees, GST, stamp duty, and execution slippage sum to at least 28 bps, **Policy A cannot achieve profitability under any realistic Indian cash equity market structure**.
- For Policy B (Discrete Lockout), the breakeven friction is **36.84 bps**. At the base institutional assumption of 35 bps, net edge is +1.84 bps, leaving virtually zero buffer for execution slippage or adverse market impact.

---

## 3. Position Concurrency & Capital Allocation Bottlenecks

### 3.1 Concurrency Distribution (Policy A: Overlapping)
When the strategy permits multiple overlapping entries across stocks:
- **Maximum Concurrent Positions:** **29 positions**
- **Average Concurrent Positions:** **2.87 positions**
- **75th Percentile Concurrent:** **5.0 positions**
- **95th Percentile Concurrent:** **11.0 positions**

```mermaid
flowchart TD
    A["Systemic Market Shock (e.g. March 2020)"] --> B["All 7 Stocks Drop Below RSI 35 Simultaneously"]
    B --> C["Overlapping Entries Fired on Day t, t+1, t+2, t+3"]
    C --> D["Portfolio Holds 20+ Open Positions Concurrently"]
    D --> E["Capital Depletion / Margin Call / Massive Compounded Drawdown"]
```

### 3.2 Capital Allocation Dilemma
1. **Unconstrained Position Sizing:** If each signal receives a fixed 20% capital allocation, holding 29 concurrent positions requires **580% gross portfolio exposure (5.8x leverage)**, creating catastrophic liquidation risk during market panics.
2. **Constrained Position Sizing:** If portfolio leverage is constrained to 100% (cash equity delivery rule), each trade receives only $100\% / 29 \approx 3.4\%$ capital, drastically diluting returns while transaction costs remain fixed in basis points.
3. **Discrete Lockout Solution:** Policy B successfully caps concurrent positions to at most 1 position per stock ($7 \times 1 = 7$ maximum positions across the universe), but eliminates the multi-day cluster trades that produced the apparent gross alpha in the pilot.

---

## 4. Tail Risk & Loss Distribution

The empirical distribution of 5-day net trade returns ($r_{\text{net}} = R_{t, t+5} - 0.0035$) reveals severe negative skewness and fat left tails:

| Tail Risk Metric | Value (Basis Points) | Value (Percentage) | Risk Interpretation |
| :--- | :---: | :---: | :--- |
| **Sample Minimum Return** | -3,874 bps | -38.74% | Worst single 5-day trade loss (`SBIN` in March 2020) |
| **1-Trade 95% Value-at-Risk (VaR)** | -658 bps | -6.58% | In 5% of trades, loss exceeds 6.58% in 5 days |
| **1-Trade 95% Expected Shortfall (CVaR)** | -1,181 bps | -11.81% | Average loss of trades beyond 95% VaR is -11.81% |
| **Compounded Maximum Drawdown** | — | **-99.89%** | Severe decay over 1,503 sequential trades |
| **Skewness** | — | **-0.64** | Pronounced left tail (crash vulnerability) |
| **Excess Kurtosis** | — | **+4.82** | Leptokurtic (fat tails relative to normal distribution) |

### Overnight Gap-Through Vulnerability
Because the frozen strategy holds delivery equity overnight for 5 sessions without an intraday stop-loss, positions are completely exposed to overnight news, corporate earnings announcements, and global market shocks. In multiple instances during 2020 and 2022, stocks gapped down 5% to 15% at market open, making loss mitigation impossible.

---

## 5. Sector Concentration Risk in Certified Dataset

A critical architectural finding of Phase 4.5 is the structural distortion caused by corporate action quarantines post-2019:
- **Pre-2020 Universe:** Diversified across IT Services (28.6%), FMCG (14.3%), and Banking (57.1%).
- **Post-2019 Universe:** **100.0% concentrated in Banking (`AXISBANK`, `SBIN`)**.

Because banking stocks are highly levered institutions sensitive to macroeconomic credit cycles and systemic interest rate risk, the post-2019 dataset subjected the strategy to extreme sector-specific beta rather than idiosyncratic mean-reversion alpha.

---

## 6. Portfolio Risk Architecture Recommendations

To design a defensible trading strategy in subsequent phases, the following risk controls are strictly required:
1. **Regime Filter:** Forbid mean-reversion entries when the stock is below its 50-day moving average ($P \le \text{SMA}_{50}$).
2. **Dynamic Volatility Stops:** Implement ATR-based trailing stops or hard percentage stops (e.g. exit immediately if loss exceeds $2.5 \times \text{ATR}_{14}$) rather than holding blind for 5 days.
3. **Sector Concentration Caps:** Enforce a maximum allocation of 30% of total portfolio equity to any single GICS sector.
4. **Position Concurrency Limits:** Enforce discrete lockout (at most 1 active position per stock) with a maximum portfolio limit of 5 concurrent positions.

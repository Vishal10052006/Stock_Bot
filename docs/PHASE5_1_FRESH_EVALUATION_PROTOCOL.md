# Phase 5.1: Frozen Forward-Evaluation Protocol Specification

**Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Effective Date:** 2026-11-15  
**Evaluation Target:** Unobserved Prospective Indian Equity Market Data  

---

## 1. Protocol Rationale & Holdout Depletion Governance

In Phases 4.5, 5, and 5.1, the historical dataset spanning **2016-01-01 through 2026-10-15** was extensively inspected, trained upon, and analyzed.
- **2026 Data Status:** The period from 2026-01-01 to 2026-10-15 has been fully consumed as development history.
- **Non-Negotiable Rule:** **No part of the 2016–2026 dataset may ever be treated as a pristine, untouched out-of-sample holdout.** Any backtest, re-fitting, or threshold optimization conducted on this data constitutes in-sample data snooping.

To evaluate whether the statistical signals identified in Phase 5 contain genuine predictive edge capable of surviving live trading friction, STOCK_BOT must establish a **frozen, pre-registered prospective evaluation protocol** on newly arriving market data.

---

## 2. Frozen Candidate Models & Specifications

Only two pre-registered algorithmic models are approved for prospective forward evaluation:

### Candidate Model 1: Multi-Factor Ridge Pullback-in-Trend
- **Architecture:** L2-regularized linear ridge regression ($\alpha = 1.0$) with standardized features.
- **Feature Set (Frozen):**
  1. `price_to_sma50`: Intermediate moving average ratio.
  2. `sma20_sma50_ratio`: Medium-term trend structure.
  3. `rsi_14`: Short-term oscillator oversold level.
  4. `vol_ratio_20_50`: Relative volume contraction/expansion.
  5. `stock_rel_strength_20d`: Trailing cross-sectional relative strength.
- **Target:** 5-trading-day forward price return ($h = 5\text{d}$).
- **Entry Logic:** Buy when predicted 5-day return $\hat{y} > +0.75\%$ and underlying stock trades within an intermediate uptrend ($P > \text{SMA}_{200}$ or $\text{SMA}_{50} > \text{SMA}_{200}$).
- **Holding Horizon:** Exactly 5 trading days; exit at close on day $t+5$.

### Candidate Model 2: Cross-Sectional Relative Strength (Breadth-Constrained)
- **Architecture:** Rank-based cross-sectional momentum.
- **Metric:** Trailing 20-day return relative to equal-weighted universe benchmark.
- **Selection:** Top decile (top 10%) of universe, rebalanced weekly.
- **Minimum Universe Constraint:** **$N \ge 25$ equities across at least 4 distinct sectors**. (Strictly barred from running on $< 10$ stocks or single-sector panels).
- **Holding Horizon:** 5 to 10 trading days.

---

## 3. Portfolio & Microstructure Constraints (Frozen)

1. **Transaction Cost Schedule:**
   - Standard Delivery Brokerage & Taxes: **35.0 bps round-trip** (minimum).
   - Conservative Stress Scenario: **50.0 bps round-trip**.
2. **Maximum Single-Sector Exposure:**
   - No single industry sector (e.g., Banking, IT) may constitute more than **35.0%** of total portfolio risk or trade allocation.
3. **Maximum Capital Concurrency:**
   - Portfolio slots capped at **5 concurrent positions** (maximum $20\%$ capital per position).
   - If $> 5$ candidates qualify, rank by model score and reject excess candidates to prevent capital rationing distortions.
4. **Macro Market Regime Gate:**
   - No new swing long positions may be opened unless **Nifty 50 trades above its 50-day moving average** and universe breadth (percentage of stocks above 50-day SMA) exceeds **50%**.

---

## 4. Prospective Forward Paper-Trading Gate

Before any model may be considered for shadow deployment or capital allocation review, it must successfully pass the following prospective performance hurdle:

| Evaluation Metric | Minimum Requirement |
| :--- | :---: |
| **Observation Environment** | Shadow / Paper Observation Only (`LIVE_BROKER=false`) |
| **Minimum Evaluated Trades** | $\ge 100$ discrete trades on newly observed live calendar dates |
| **Minimum Realized Net Expectancy** | **$\ge +20.0$ bps per trade** (after 35 bps delivery friction) |
| **Minimum Realized Net Profit Factor** | **$\ge 1.25$** |
| **Maximum Realized Drawdown** | $\le 15.0\%$ peak-to-trough |
| **Regime Diversity** | Must span at least two distinct calendar quarters |

Any failure to satisfy these criteria mandates immediate strategy quarantine and return to fundamental quantitative research.

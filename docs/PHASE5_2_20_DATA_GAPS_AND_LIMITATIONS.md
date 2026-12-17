# PHASE 5.2.20 — DATA GAPS, METHODOLOGICAL LIMITATIONS & GOVERNANCE GATES

## 1. Executive Summary
This document registers the remaining empirical data gaps, architectural assumptions, and statistical limitations identified during the Phase 5.2.20 broker tariff reconciliation and microstructure audit.

---

## 2. Identified Data Gaps & Microstructure Limitations

### 2.1 Official VWAP Closing Price vs Continuous Last Traded Price (LTP)
- **Market Context**: In the NSE equity cash segment, the official closing price published by the exchange is computed as the volume-weighted average price (VWAP) of all trades executed between **15:00:00 and 15:30:00 IST**.
- **Data Gap**: Historical daily bars in the repository reflect official NSE closing prices ($P_{\text{close}}$) rather than continuous tick-by-tick prices at precisely 15:15:00 or 15:29:59.
- **Risk Assessment**: For large-cap equities (RELIANCE, TCS, INFY, HDFCBANK, ICICIBANK), the difference between the 15:00-15:30 VWAP and the 15:29:59 LTP is typically less than 2 to 5 bps. This variance is fully absorbed by the conservative 9.7 bps slippage buffer.

### 2.2 Unarchived 2026-11-04 Opening Prices
- **Observation**: The prospective evaluation window spans six clean cohorts from **2026-10-19 to 2026-11-03**.
- **Data Gap**: The market dataset terminates on 2026-11-03. Consequently, the actual opening prices for **2026-11-04** (the next-open exit for Cohort 6, entry 2026-10-27) are not present in the local parquet archives.
- **Audit Treatment**: In accordance with the Phase 5.2.19 protocol, Cohort 6 exits are settled at the verified 2026-11-03 close ($P_{\text{close}}$), matching the standard maturity settlement. This introduces zero lookahead bias and preserves identical terminal equity across ledgers.

### 2.3 Absence of Level 2 / Level 3 Order Book Depth
- **Limitation**: While pre-open auction prices ($P_{\text{open}}$) represent verified multilateral clearing prices printed on the NSE ticker, historical Level 2 (5-depth) and Level 3 (20-depth / full tick) order book data are not archived.
- **Audit Treatment**: All simulated executions at $P_{\text{open}}$ are strictly designated as **`PRICE_REFERENCE_ONLY`** rather than guaranteed fills.

---

## 3. Sample Size Limitations & Statistical Confidence

### 3.1 Temporal Coverage
- **Total Prospective Cohorts**: 6 cohorts.
- **Total Calendar Span**: 16 calendar days (12 trading sessions: 2026-10-19 to 2026-11-03).
- **Total Validated Model Predictions**: 300 prospective predictions (6 cohorts $\times$ 50 universe stocks).
- **Completed Strategy Round-Trips**: 12 round-trip delivery positions.

### 3.2 Statistical Insufficiency for Promotion
A sample of 6 cohorts over a 12-session window is statistically insufficient to infer long-term alpha persistence, regime robustness, or tail-risk resilience:
- The standard error of the Sharpe ratio with $N=12$ daily observations exceeds $\pm 0.85$.
- Performance over this window was heavily influenced by a broader market rally (NIFTY 50 up +1.93% gross / +1.55% net).
- Candidate 1 Ridge Top-2 (+1.12% net) lagged the passive NIFTY 50 index by **-42.2 bps**, demonstrating zero evidence of positive market outperformance.

---

## 4. The 40 Non-Overlapping Temporal-Block Governance Gate

Under the authoritative STOCK_BOT governance framework established in Phase 5.2.18:
1. **Mandatory Block Count**: A minimum of **40 non-overlapping 5-session temporal blocks** ($T \ge 40$, equivalent to **200 trading sessions** / ~10 months of continuous prospective observation) is required before any model can be considered for capital allocation or production promotion.
2. **Current Progress**:
   - Current Non-Overlapping Blocks Evaluated: **2 blocks** (Block 1: 2026-10-19 to 2026-10-26; Block 2: 2026-10-27 to 2026-11-03).
   - Remaining Blocks Required: **38 blocks** (190 trading sessions).
3. **Current Promotion Eligibility**: **0.0% — NOT ELIGIBLE FOR PROMOTION**.

---

## 5. Governance Enforcement
- Operational authority remains strictly **`OBSERVATION_ONLY`**.
- Broker connectivity parameter `STOCK_BOT_LIVE_BROKER_ENABLED=false` remains locked.
- Live capital allocation is strictly prohibited.

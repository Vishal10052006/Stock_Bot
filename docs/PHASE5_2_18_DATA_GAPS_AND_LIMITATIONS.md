# PHASE 5.2.18: MARKET DATA GAPS, MICROSTRUCTURE ASSUMPTIONS & STATISTICAL LIMITATIONS

**Operational Authority:** `OBSERVATION_ONLY`  
**Execution Broker Status:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Temporal Boundary:** Post-cutoff clean market data (`2026-10-19` to `2026-11-03`).

---

## 1. Executive Summary

This document independently assesses the microstructural data boundaries, liquidity assumptions, and statistical limitations governing the Phase 5.2.18 evaluation. The objective is to ensure that simulated results are not mistaken for live execution guarantees.

---

## 2. Microstructural & Execution Boundary Gaps

### 2.1 Continuous Market Close vs. NSE Closing Price (VWAP)
* **The Gap:** The simulation uses the final 5-minute candle close (`15:25:00` to `15:30:00`) as the closing transaction price.
* **Microstructure Reality:** On the National Stock Exchange of India (NSE), the official daily closing price is determined by the **volume-weighted average price (VWAP) of all trades executed between 15:00:00 and 15:30:00**, supplemented by the Closing Auction session (`15:30` to `15:40`).
* **Execution Impact:** While continuous candle close prices reflect traded prices at 15:29:59, an institutional order attempting to execute at the "Official Close" would transact at the 30-minute VWAP, introducing a potential basis discrepancy of $\pm 5\text{ to }15\text{ bps}$.

### 2.2 Boundary Truncation on `2026-11-04` (Cohort 6 Next-Open Exit)
* **The Gap:** For Cohorts 1 through 5, Next-Session Open prices are archived and verified for both entry and exit.
* **Microstructure Reality:** For **Cohort 6 (`2026-10-27` to `2026-11-03`)**, the 5-session holding period matures on `2026-11-03` close. The subsequent morning session (`2026-11-04` 09:15:00 Open) is **unarchived** in `paper/sessions/H16_DATA/raw_chunks/`.
* **Governance Enforcement:** To prevent synthetic price fabrication, Cohort 6 exit was evaluated at the authentic `2026-11-03` Close price. An Open-to-Open exit simulation for Cohort 6 is strictly barred until authentic `2026-11-04` chunk data is officially ingested.

### 2.3 Absence of Historical SLBM Borrow Data (Long/Short Barred)
* **The Gap:** In Indian equity markets, short positions held across overnight delivery sessions require borrowing securities through the **Securities Lending and Borrowing Mechanism (SLBM)**.
* **Microstructure Reality:** SLBM borrow fees are determined by monthly clearing auctions and fluctuate widely (typically 3% to 15% annualized, plus exchange/clearing margins).
* **Governance Enforcement:** Historical SLBM borrow rates, lending fees, and recall probabilities are unarchived in the repository. All Long/Short strategies remain strictly **THEORETICAL AND BARRED FROM PRODUCTION EVALUATION**.

---

## 3. Statistical Power & Sample Limitations

### 3.1 Small Overlapping Cohort Window
* **Sample Size:** The evaluation window covers 11 trading days (`2026-10-19` to `2026-11-03`) across 6 overlapping cohorts.
* **Effective Degrees of Freedom:** With a 5-day holding period, overlapping cohorts share 4 out of 5 market sessions. The effective number of independent observations is:
  $$N_{\text{eff}} \approx \frac{11\text{ trading days}}{5\text{ days per cohort}} \approx 2.2\text{ independent observations}$$
* **Statistical Risk:** A sample size of $N_{\text{eff}} \approx 2.2$ has zero statistical power to reject the null hypothesis of pure randomness or to establish genuine algorithmic edge.

### 3.2 Non-Negotiable Sample Gate
* **Governance Rule:** No model promotion, production readiness certification, or real capital allocation can be considered until the strategy demonstrates robust, cost-adjusted alpha across **at least 40 non-overlapping temporal blocks** ($T \ge 40$).
* **Current Status:** 6 overlapping cohorts $\ll 40$ non-overlapping blocks. Promotion is strictly prohibited.

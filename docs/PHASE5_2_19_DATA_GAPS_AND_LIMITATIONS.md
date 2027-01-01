# PHASE 5.2.19: DATA GAPS, MICROSTRUCTURE UNCERTAINTIES & STATISTICAL LIMITATIONS

**Operational Authority:** `OBSERVATION_ONLY`  
**Execution Broker Status:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Strict Sandbox Lock)  
**Dataset Standard:** Post-cutoff clean market data (`2026-10-19` to `2026-11-03`).

---

## 1. Executive Summary

This independent assessment documents the microstructural boundaries, execution data limitations, and statistical degrees of freedom governing Phase 5.2.19. The purpose is to maintain institutional transparency regarding what the archived data can and cannot prove.

---

## 2. Execution & Microstructural Data Gaps

### 2.1 Absence of Tick-Level Order Book (L2/L3) Data
* **The Gap:** The repository archives 5-minute OHLCV candles, but lacks tick-by-tick order book depth (bid/ask quotes, queue sizes, trade prints, and market-by-price snapshots).
* **Implication:** The 09:15 opening price is an equilibrium auction clearing reference price (`PRICE_REFERENCE_ONLY`). While it confirms that trades occurred at that price, it does not prove that an order submitted by the bot would have received a full fill without price impact.
* **Mitigation:** Modeled slippage scenarios across 5, 10, 15, and 25 bps round-trip provide conservative bounds for execution friction.

### 2.2 Continuous Close vs. Official 30-Minute VWAP Close
* **The Gap:** The simulation evaluates exit prices at the final 5-minute candle close (`15:25:00` to `15:30:00`).
* **Implication:** On the National Stock Exchange of India (NSE), the official daily closing price used for fund NAV and settlement is the **volume-weighted average price (VWAP) of all trades between 15:00:00 and 15:30:00**. Continuous candle closes deviate from the official closing price by typically $\pm 5\text{ to }15\text{ bps}$.

### 2.3 Temporal Boundary Truncation on `2026-11-04`
* **The Gap:** Cohort 6 (`2026-10-27` to `2026-11-03`) holding period matures on `2026-11-03` close. The subsequent morning session (`2026-11-04` 09:15:00 Open) is **unarchived** in `paper/sessions/H16_DATA/raw_chunks/`.
* **Implication:** An Open-to-Open exit simulation for Cohort 6 cannot be performed without inventing market prices. The simulation strictly evaluates Cohort 6 exit at the authentic `2026-11-03` Close.

### 2.4 Lack of Securities Lending and Borrowing (SLBM) Data
* **The Gap:** Short positions held across overnight delivery sessions require borrowing securities via SLBM. SLBM borrow rates, lending fees, and recall probabilities are unarchived.
* **Implication:** All Long/Short strategies remain strictly **THEORETICAL AND BARRED FROM PRODUCTION**.

---

## 3. Statistical Power & Sample Limitations

### 3.1 Overlapping Cohort Dependence & Effective Sample Size
* **Evaluation Window:** 11 trading days (`2026-10-19` to `2026-11-03`) across 6 overlapping cohorts.
* **Effective Sample Size ($N_{\text{eff}}$):** Because cohorts have a 5-day holding period, consecutive cohorts share 80% of their market observations. The effective independent degrees of freedom is:
  $$N_{\text{eff}} \approx \frac{11\text{ trading days}}{5\text{ days per cohort}} \approx 2.2\text{ independent observations}$$
* **Statistical Power:** A sample size of $N_{\text{eff}} \approx 2.2$ is mathematically insufficient to reject the null hypothesis of pure randomness or to establish statistical significance ($p < 0.05$).

### 3.2 Non-Negotiable Sample Gate
* Under the strict governance roadmap, **at least 40 non-overlapping temporal blocks** ($T \ge 40$) are required before any model promotion or real capital allocation can be considered.
* With only 6 overlapping cohorts evaluated, the strategy is far below the minimum promotion threshold.

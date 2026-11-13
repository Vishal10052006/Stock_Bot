# STOCK_BOT — POINT-IN-TIME NIFTY 50 REGIME CLASSIFICATION AUDIT
## Comparison of Point-in-Time Intraday Classification vs End-of-Day Aggregation

**Document ID:** `DOC-AUD-2026-PIT-REGIME-V1`  
**Classification:** Quantitative Trading Systems Methodology & Leakage Prevention Audit  
**Author:** Principal Quantitative Researcher, CTO & Senior Algorithmic Trading Systems Engineer  
**Data Fingerprint (SHA-256):** `11c759550b73c4f74dbe6021ee53b0e36ec26ef5a8c1da9c9fc380e22ea1f618`  
**NIFTY Benchmark Dataset:** `data/research_archive/nifty50_5min_20260803_20260915.parquet`  
**Classifier Module:** [trading/market_structure/regime_classifier.py](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/trading/market_structure/regime_classifier.py)  
**Verification Status:** Verified & Unit-Tested (Leakage & Historical Replay Invariant Confirmed)  

---

## 1. OBJECTIVE & METHODOLOGICAL MOTIVATION

In earlier strategy benchmarking and empirical paper tracking reports, candidate trades were classified by their session-level market regime based on full-day (09:15 to 15:30 IST) NIFTY 50 index statistics. While this provided broad macro categorization, **using full-day close data to characterize an intraday trade entered at 10:20 IST or 11:45 IST introduces hindsight lookahead bias**.

An intraday algorithmic trader operating at 10:30 IST cannot observe:
1. The 15:30 IST session closing price.
2. Afternoon index rallies or selloffs.
3. Total full-day range expansion.

The objective of this audit is to implement and validate the dedicated `PointInTimeRegimeClassifier`, evaluate every historical trade order strictly at the point of decision, and audit the differences between End-of-Day (EOD) reported regimes and Point-in-Time (PIT) regimes.

---

## 2. POINT-IN-TIME CLASSIFIER SPECIFICATION

The classifier operates under mathematical and causal constraints:
- **Completed Candle Enforcement:** Only 5-minute candles strictly closed before or at `decision_timestamp` are ingested.
- **Timezone Awareness:** All timestamps are normalized to `Asia/Kolkata` (IST) to ensure exact session open (09:15 IST) alignment.
- **Session Boundary Isolation:** Ingests only candles belonging to the current trading session; no forward-filling across overnight sessions.
- **Data Health Sentinel:** If fewer than 6 completed session candles (30 minutes) are available, or if the latest candle is older than 15 minutes (`max_stale_seconds=900`), the classifier strictly returns `UNKNOWN`. It **never** silently defaults to a neutral or trend regime.

### 2.1 Formal Feature Equations (at timestamp $t$):

$$\text{Session Return } R_t = \frac{\text{Close}_t - \text{Open}_{\text{09:15}}}{\text{Open}_{\text{09:15}}} \times 100\%$$

$$\text{Session Range } \text{Rng}_t = \frac{\max_{i \le t}(\text{High}_i) - \min_{i \le t}(\text{Low}_i)}{\text{Open}_{\text{09:15}}} \times 100\%$$

$$\text{Range Position } P_t = \frac{\text{Close}_t - \min_{i \le t}(\text{Low}_i)}{\max_{i \le t}(\text{High}_i) - \min_{i \le t}(\text{Low}_i)}$$

$$\text{MA Spread } S_t = \frac{\text{EMA9}_t - \text{EMA20}_t}{\text{EMA20}_t} \times 100\%$$

### 2.2 Decision Rules Hierarchy:
1. **`BULL_TREND`**: $R_t \ge +0.25\%$ and $S_t \ge -0.05\%$.
2. **`BEAR_TREND`**: $R_t \le -0.25\%$ and $S_t \le +0.05\%$.
3. **`VOLATILE_CHOP`**: $|R_t| < 0.25\%$ and $\text{Rng}_t \ge 0.60\%$.
4. **`COMPRESSED_RANGE`**: $|R_t| < 0.25\%$ and $\text{Rng}_t < 0.60\%$.
5. **`UNKNOWN`**: Session bars $< 6$, or data lag $> 15$ mins, or corrupt prices.

---

## 3. AUDIT FINDINGS: EOD REPORTED vs POINT-IN-TIME REGIMES

Auditing all 62 trades from the frozen Candidate C5 forward ledger revealed significant divergences:

### 3.1 Aggregate Frequency Comparison

| Regime Label | Previous End-of-Day (EOD) Methodology | New Point-in-Time (PIT) Methodology | Net Change |
| :--- | :---: | :---: | :---: |
| **COMPRESSED_RANGE** | 37 (59.7%) | **34 (54.8%)** | -3 |
| **BEAR_TREND** | 16 (25.8%) | **21 (33.9%)** | **+5 (+31.2%)** |
| **BULL_TREND** | 6 (9.7%) | **7 (11.3%)** | +1 |
| **VOLATILE_CHOP** | 3 (4.8%) | **0 (0.0%)** | -3 |
| **TOTAL** | **62 (100%)** | **62 (100%)** | 0 |

### 3.2 Contingency Matrix (Cross-Tabulation of 62 Trades)

| Previous EOD Regime $\backslash$ New PIT Regime | BEAR_TREND | BULL_TREND | COMPRESSED_RANGE | Total EOD |
| :--- | :---: | :---: | :---: | :---: |
| **BEAR_TREND** | **12** | 0 | 4 | 16 |
| **BULL_TREND** | 0 | **5** | 1 | 6 |
| **COMPRESSED_RANGE** | 6 | 2 | **29** | 37 |
| **VOLATILE_CHOP** | 3 | 0 | 0 | 3 |
| **Total PIT** | **21** | **7** | **34** | **62** |

---

## 4. DEEP-DIVE CAUSAL ANALYSIS OF DISCREPANCIES

### 4.1 Case 1: Intraday Bear Trend Masked by Afternoon Mean-Reversion
- **Empirical Reality:** 6 trades classified under EOD as `COMPRESSED_RANGE` were actually taken while NIFTY was down $\le -0.25\%$ intraday.
- **Mechanism:** In sessions where the market opened with a sharp morning selloff and subsequently stabilized into a sideways consolidation in the afternoon, the end-of-day return was flat. However, morning and midday trade entries occurred directly during active downward index momentum.
- **Impact on C5:** These 6 trades generated **4 losses and only 2 wins**, with a net P&L of $-1.73R$. By using EOD categorization, these losses were erroneously attributed to "range compression", whereas the true market driver was intraday index breakdown.

### 4.2 Case 2: Early Consolidations Preceding Trend Days
- **Empirical Reality:** 4 trades taken on days that ended as `BEAR_TREND` were taken between 10:00 and 10:45 IST when NIFTY was still hovering within $\pm 0.10\%$ of session open (`COMPRESSED_RANGE`).
- **Mechanism:** At 10:20 IST, the trader could not foresee the 13:30 IST market breakdown. Classifying those early morning trades as "bear trend" in hindsight was factually incorrect.

### 4.3 Case 3: Volatile Chop vs Directional Intraday Trend
- **Empirical Reality:** All 3 trades previously labeled as `VOLATILE_CHOP` occurred on 2026-08-04.
- **Mechanism:** While NIFTY's total daily range on 2026-08-04 was $1.117\%$ (qualifying as EOD chop), at the exact times of entry (10:20, 10:25, 10:30 IST), NIFTY was already down $-0.36\%$ with a directional trend. Under PIT rules, these trades were correctly classified as `BEAR_TREND`.

---

## 5. REPLAY & LEAKAGE VERIFICATION TEST RESULTS

The `PointInTimeRegimeClassifier` was subjected to strict unit, leakage, and replay tests in [tests/trading/test_point_in_time_regime_classifier.py](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/trading/test_point_in_time_regime_classifier.py):

```
============================== test session starts ==============================
tests/trading/test_point_in_time_regime_classifier.py::test_classifier_zero_lookahead_replay PASSED [ 14%]
tests/trading/test_point_in_time_regime_classifier.py::test_insufficient_candles_returns_unknown PASSED [ 28%]
tests/trading/test_point_in_time_regime_classifier.py::test_stale_data_returns_unknown PASSED [ 42%]
tests/trading/test_point_in_time_regime_classifier.py::test_empty_or_missing_data_returns_unknown PASSED [ 57%]
tests/trading/test_point_in_time_regime_classifier.py::test_bear_trend_classification PASSED [ 71%]
tests/trading/test_point_in_time_regime_classifier.py::test_compressed_range_classification PASSED [ 85%]
tests/trading/test_point_in_time_regime_classifier.py::test_volatile_chop_classification PASSED [100%]
============================== 7 passed in 0.33s ===============================
```

### Invariant Verification:
1. **Lookahead Invariant:** When 60 future bars were appended to the dataframe, the classification at bar 15 remained **100% identical** in regime label, confidence, features, and reason codes.
2. **Missing/Stale Data Invariant:** Empty datasets or feeds lagging by $> 15$ minutes returned `UNKNOWN` with zero confidence.
3. **Session Boundary Invariant:** Prior session candles never bled into current day calculations.

---

## 6. CONCLUSION & RECOMMENDATIONS FOR PHASE 4

1. **Adopt PIT Classifier Exclusively:** All subsequent research experiments (C6 through C9) must use the point-in-time regime classifier exclusively to guarantee leakage-free entry evaluation.
2. **Key Research Finding:** Point-in-time `BEAR_TREND` accounts for 21 trades with a net return of $-3.51R$ (42.9% win rate). Restricting entries during PIT `BEAR_TREND` represents a scientifically grounded hypothesis for Candidate C6.

---
*Audit Completed and Certified by Principal Quantitative Researcher & CTO, STOCK_BOT.*

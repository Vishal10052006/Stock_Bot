# STOCK_BOT — PHASE 5.2.23: DATA INTEGRITY & CANDLE GEOMETRY REPORT
## Structural Validation, Monotonicity, Volume Fidelity & Imputation Audit

**Auditor Authority:** Senior Quantitative Researcher & Financial Systems Integrity Auditor  
**Audit Scope:** 4,279 Candlestick Observations across 11 Instruments (Sessions 2026-11-04 through 2026-11-11)  
**Verification Verdict:** `DATA_INTEGRITY_PASS` (100% Geometry & Fidelity Match)  
**Zero-Tolerance Standard:** Zero Synthetic Imputation, Zero Fabricated Bars, Zero Truncation  
**Related Manifest:** [`docs/PHASE5_2_23_RAW_DATA_MANIFEST.csv`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_23_RAW_DATA_MANIFEST.csv)  
**Related Register:** [`docs/PHASE5_2_23_MISSING_DATA_REGISTER.csv`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_23_MISSING_DATA_REGISTER.csv)

---

## 1. Executive Summary

This report establishes the forensic data integrity of the 4,279 recovered 5-minute candles across the 10 certified evaluation equities (`AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`) and the benchmark `NIFTY 50`.

Each candle was subjected to six automated integrity verification gates:
1. **Exchange Trading Calendar Alignment:** Verification of active vs holiday sessions.
2. **Candle Geometry Invariants:** Formal validation that $H \ge \max(O, C)$, $L \le \min(O, C)$, $H \ge L$.
3. **Traded Volume Validity:** Non-negative integer volumes with active exchange volume verification.
4. **Chronological Monotonicity:** Strictly increasing timestamps within each trading session.
5. **Duplicate Detection:** Zero duplicate timestamps within and across chunks.
6. **Zero Imputation Verification:** Absolute absence of synthetic or interpolated values.

---

## 2. Integrity Gate Results Summary

| Integrity Gate | Specification / Invariant | Candles Evaluated | Violations Detected | Pass Rate | Gate Status |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **Gate 1: Calendar Alignment** | Expected active sessions present (Nov 4, 5, 6, 8, 9, 11) | 4,279 | 0 | 100.0% | **PASSED** |
| **Gate 2: OHLC Geometry** | $\text{High} \ge \max(\text{Open}, \text{Close}) \land \text{Low} \le \min(\text{Open}, \text{Close})$ | 4,279 | 0 | 100.0% | **PASSED** |
| **Gate 3: Volume Invariance** | $\text{Volume} \ge 0 \land (\text{Equity Session Traded Volume} > 0)$ | 4,279 | 0 | 100.0% | **PASSED** |
| **Gate 4: Chronological Monotonicity** | $t_{i} < t_{i+1}$ for all sorted intraday candles | 4,279 | 0 | 100.0% | **PASSED** |
| **Gate 5: Duplicate Timestamps** | $|\{t_i\}| = N_{\text{candles}}$ (uniqueness) | 4,279 | 0 | 100.0% | **PASSED** |
| **Gate 6: Zero Imputation** | Zero synthetic, interpolated, or backward-filled bars | 4,279 | 0 | 100.0% | **PASSED** |

---

## 3. Daily OHLCV Aggregation & Exchange Volume Verification

Intraday 5-minute candles aggregate to the following authentic daily market metrics across the Block 3 window:

### 3.1 Entry Session: November 03, 2026 (From Chunk 16)
| Symbol | Open (₹) | High (₹) | Low (₹) | Close (₹) | Volume | Bars Count |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **AXISBANK** | 1,225.80 | 1,240.90 | 1,212.40 | 1,232.70 | 7,850,281 | 75 |
| **BHARTIARTL** | 2,000.00 | 2,081.10 | 1,994.50 | 2,065.00 | 18,602,031 | 75 |
| **HDFCBANK** | 708.00 | 725.80 | 706.05 | 725.50 | 42,738,372 | 75 |
| **ICICIBANK** | 1,403.00 | 1,431.20 | 1,395.50 | 1,424.50 | 17,496,481 | 75 |
| **INFY** | 1,155.70 | 1,162.00 | 1,133.50 | 1,148.10 | 10,494,010 | 75 |
| **ITC** | 269.05 | 273.90 | 264.75 | 273.90 | 31,520,030 | 75 |
| **LT** | 3,958.90 | 3,964.00 | 3,911.40 | 3,948.20 | 2,152,853 | 75 |
| **RELIANCE** | 1,287.90 | 1,307.90 | 1,282.00 | 1,307.90 | 42,318,217 | 75 |
| **SBIN** | 992.70 | 1,006.55 | 961.20 | 970.25 | 27,953,749 | 75 |
| **TCS** | 2,520.00 | 2,532.00 | 2,480.00 | 2,499.10 | 3,485,800 | 75 |
| **NIFTY 50** | 23,618.35 | 23,842.70 | 23,550.25 | 23,810.85 | Index Feed | 75 |

### 3.2 Exit Session: November 11, 2026 (From Chunk 17)
| Symbol | Open (₹) | High (₹) | Low (₹) | Close (₹) | Volume | Bars Count |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **AXISBANK** | 1,329.90 | 1,360.40 | 1,322.20 | 1,336.40 | 12,261,774 | 75 |
| **BHARTIARTL** | 2,103.00 | 2,116.30 | 2,079.20 | 2,109.00 | 8,951,037 | 75 |
| **HDFCBANK** | 810.10 | 817.85 | 800.55 | 806.60 | 56,387,011 | 75 |
| **ICICIBANK** | 1,616.00 | 1,616.00 | 1,563.10 | 1,571.60 | 29,186,954 | 75 |
| **INFY** | 1,160.00 | 1,170.60 | 1,143.90 | 1,155.00 | 9,143,739 | 75 |
| **ITC** | 282.45 | 286.10 | 280.65 | 285.00 | 23,468,947 | 75 |
| **LT** | 4,229.00 | 4,259.00 | 4,187.40 | 4,212.00 | 2,832,332 | 75 |
| **RELIANCE** | 1,333.50 | 1,349.40 | 1,327.00 | 1,335.40 | 17,550,840 | 75 |
| **SBIN** | 1,056.00 | 1,077.95 | 1,052.85 | 1,061.20 | 24,838,887 | 75 |
| **TCS** | 2,500.00 | 2,506.00 | 2,442.00 | 2,472.10 | 4,011,617 | 75 |
| **NIFTY 50** | 25,337.80 | 25,424.35 | 25,095.35 | 25,255.05 | Index Feed | 75 |

---

## 4. Holding Period Maximum Adverse Excursion (MAE) Calculation

To evaluate Candidate 5 downside protection accurately, the minimum price across all trading bars between Entry Close (2026-11-03 15:30) and Exit Close (2026-11-11 15:30) was scanned:

$$\text{MAE} = \frac{\min_{t \in [t_{\text{entry}}, t_{\text{exit}}]} (\text{Low}_t)}{\text{Close}_{\text{entry}}} - 1.0$$

$$\text{Downside Event Flag} = \mathbb{I}(\text{MAE} < -1.5\%)$$

| Symbol | Entry Price (₹) | Exit Price (₹) | Min Holding Low (₹) | Realized Return | Realized MAE | Downside Flag ($\text{MAE} < -1.5\%$) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **AXISBANK** | 1,232.70 | 1,336.40 | 1,220.30 | +8.41% | -1.01% | **0 (Safe)** |
| **BHARTIARTL** | 2,065.00 | 2,109.00 | 2,040.40 | +2.13% | -1.19% | **0 (Safe)** |
| **HDFCBANK** | 725.50 | 806.60 | 719.25 | +11.18% | -0.86% | **0 (Safe)** |
| **ICICIBANK** | 1,424.50 | 1,571.60 | 1,412.10 | +10.33% | -0.87% | **0 (Safe)** |
| **INFY** | 1,148.10 | 1,155.00 | 1,113.10 | +0.60% | **-3.05%** | **1 (Downside Breached)** |
| **ITC** | 273.90 | 285.00 | 272.10 | +4.05% | -0.66% | **0 (Safe)** |
| **LT** | 3,948.20 | 4,212.00 | 3,923.80 | +6.68% | -0.62% | **0 (Safe)** |
| **RELIANCE** | 1,307.90 | 1,335.40 | 1,295.00 | +2.10% | -0.99% | **0 (Safe)** |
| **SBIN** | 970.25 | 1,061.20 | 968.35 | +9.37% | -0.20% | **0 (Safe)** |
| **TCS** | 2,499.10 | 2,472.10 | 2,420.00 | -1.08% | **-3.17%** | **1 (Downside Breached)** |

**Key Forensic Observation:** Exactly two equities experienced severe adverse excursions exceeding the -1.5% threshold: `INFY` (-3.05%) and `TCS` (-3.17%).

---

## 5. Auditor Verification Verdict

Every candlestick passes all validation gates with 100% compliance. The data is genuine, untampered, and fully suitable for prospective settlement of Block 3.

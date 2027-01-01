# STOCK_BOT — BLOCK 4 DATA QUALITY & INTEGRITY REPORT

**Auditor:** Financial Systems Reliability Engineer & Quantitative Auditor  
**Dataset Under Audit:** Prospective Evaluation Block 4 (`chunk_18`, 2026-11-12 to 2026-11-18)  
**Total Records Audited:** 4,125 5-minute candles across 11 instruments  
**Integrity Standard:** Zero synthetic data, zero forward-fill, strict OHLC geometry, exchange-aligned timestamps  
**Audit Status:** **100% PASSED — AUDIT CERTIFIED**  

---

## 1. Daily Bar Completeness Audit

Under official NSE trading hours (09:15 to 15:30 IST), each 5-minute interval generates exactly 75 bars per day.

| Session Date | Trading Day | NIFTY 50 | AXISBANK | BHARTIARTL | HDFCBANK | ICICIBANK | INFY | ITC | LT | RELIANCE | SBIN | TCS | Expected | Audit Verdict |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `2026-11-12` | Thursday | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | **VALIDATED** |
| `2026-11-13` | Friday | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | **VALIDATED** |
| `2026-11-16` | Monday | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | **VALIDATED** |
| `2026-11-17` | Tuesday | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | **VALIDATED** |
| `2026-11-18` | Wednesday | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | 75 | **VALIDATED** |

**Summary:** Every instrument has exactly **75 bars per session** $\times 5 = \mathbf{375\text{ bars}}$. Zero missing bars. Zero extra bars.

---

## 2. OHLC Geometry & Monotonicity Verification

Every single candle bar was verified against standard geometric constraints:
- $High \ge Low$
- $High \ge Open$
- $High \ge Close$
- $Low \le Open$
- $Low \le Close$
- $Traded\ Volume \ge 0$

| Instrument | Geometric Violations | Negative Volume Bars | Timestamp Monotonicity | Duplicate Timestamps | Quality Verdict |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **NIFTY 50** | 0 | 0 | Strict Descending | 0 | **PASSED** |
| **AXISBANK** | 0 | 0 | Strict Descending | 0 | **PASSED** |
| **BHARTIARTL** | 0 | 0 | Strict Descending | 0 | **PASSED** |
| **HDFCBANK** | 0 | 0 | Strict Descending | 0 | **PASSED** |
| **ICICIBANK** | 0 | 0 | Strict Descending | 0 | **PASSED** |
| **INFY** | 0 | 0 | Strict Descending | 0 | **PASSED** |
| **ITC** | 0 | 0 | Strict Descending | 0 | **PASSED** |
| **LT** | 0 | 0 | Strict Descending | 0 | **PASSED** |
| **RELIANCE** | 0 | 0 | Strict Descending | 0 | **PASSED** |
| **SBIN** | 0 | 0 | Strict Descending | 0 | **PASSED** |
| **TCS** | 0 | 0 | Strict Descending | 0 | **PASSED** |

---

## 3. Boundary & Discontinuity Audit (Chunk 17 Exit to Chunk 18 Entry)

To verify that recovered `chunk_18` seamlessly connects with historical `chunk_17` without price discontinuities or incorrect adjustments, the overnight gap between November 11 Close (`chunk_17`) and November 12 Open (`chunk_18`) was audited:

| Symbol | Chunk 17 Exit (Nov 11 Close) | Chunk 18 Entry (Nov 12 Open) | Overnight Gap | Price Discontinuity Status |
| :--- | :---: | :---: | :---: | :--- |
| **NIFTY 50** | ₹25255.05 | ₹25213.50 | -0.16% | **CONTINUOUS (NORMAL GAP)** |
| **AXISBANK** | ₹1336.40 | ₹1338.50 | +0.16% | **CONTINUOUS (NORMAL GAP)** |
| **BHARTIARTL** | ₹2109.00 | ₹2094.00 | -0.71% | **CONTINUOUS (NORMAL GAP)** |
| **HDFCBANK** | ₹806.60 | ₹803.00 | -0.45% | **CONTINUOUS (NORMAL GAP)** |
| **ICICIBANK** | ₹1571.60 | ₹1577.10 | +0.35% | **CONTINUOUS (NORMAL GAP)** |
| **INFY** | ₹1155.00 | ₹1145.00 | -0.87% | **CONTINUOUS (NORMAL GAP)** |
| **ITC** | ₹285.00 | ₹287.40 | +0.84% | **CONTINUOUS (NORMAL GAP)** |
| **LT** | ₹4212.00 | ₹4210.00 | -0.05% | **CONTINUOUS (NORMAL GAP)** |
| **RELIANCE** | ₹1335.40 | ₹1335.40 | +0.00% | **CONTINUOUS (NORMAL GAP)** |
| **SBIN** | ₹1061.20 | ₹1062.00 | +0.08% | **CONTINUOUS (NORMAL GAP)** |
| **TCS** | ₹2472.10 | ₹2442.00 | -1.22% | **CONTINUOUS (NORMAL GAP)** |

**Finding:** All overnight gaps fall within normal market auction boundaries (-1.22% to +0.84%). There are zero corporate actions (splits, bonuses, dividends) requiring back-adjustment during this interval.

---

## 4. Fail-Closed Integrity Confirmation

- **Synthetic Interpolation:** None.
- **Forward-Filling:** None.
- **Imputation Applied:** None.
- **Audit Verdict:** The data in `paper/sessions/H16_DATA/raw_chunks/*_chunk_18_2026-11-12_2026-11-18.json` is 100% authentic, complete, and mathematically validated for settlement calculation.

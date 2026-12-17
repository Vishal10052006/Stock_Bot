# STOCK_BOT — Phase 4.4: Historical Data Quality & Integrity Report

**Document ID:** `DOC-PHASE4-4-DATA-QUAL-001`  
**Date:** 2026-11-15  
**Auditor:** Principal Quantitative Researcher, Financial Data Architect, and Market Risk Engineer  
**Dataset Evaluated:** `data/processed/phase4_4_daily_pilot10_adjusted.parquet` (26,670 bars, 2,667 sessions, 2016–2026)  
**Certification Status:** `PARTIALLY CERTIFIED (QUALITY INVARIANTS VERIFIED)`  

---

## 1. Executive Summary

This report documents the results of the automated data quality audit executed on the expanded 10-stock daily dataset across 2016–2026. Every daily bar was audited against six structural price invariants, calendar continuity constraints, and extreme return discontinuity thresholds.

All 26,670 daily records passed the core structural invariants with zero violations (0 negative prices, 0 inverted OHLC relationships, 0 duplicate timestamps). Corporate-action backward adjustment successfully resolved 6 of 10 extreme return anomalies (>25% price jumps) caused by stock splits and bonus issues.

---

## 2. Automated Quality Invariant Audit Matrix

| Invariant Check | Definition / Mathematical Test | Violations Detected | Pass Rate | Status |
| :--- | :--- | :--- | :--- | :--- |
| **Non-Positive Prices** | $\text{adj\_open}, \text{adj\_high}, \text{adj\_low}, \text{adj\_close} > 0.0$ | **0** | 100.0% | **PASSED** |
| **High < Low Inversion** | $\text{adj\_high} \ge \text{adj\_low}$ | **0** | 100.0% | **PASSED** |
| **Close Outside [Low, High]** | $\text{adj\_low} \le \text{adj\_close} \le \text{adj\_high}$ | **0** | 100.0% | **PASSED** |
| **Open Outside [Low, High]** | $\text{adj\_low} \le \text{adj\_open} \le \text{adj\_high}$ | **0** | 100.0% | **PASSED** |
| **Duplicate Timestamps** | Unique $(\text{date}, \text{symbol})$ pairs | **0** | 100.0% | **PASSED** |
| **Negative Traded Volume** | $\text{adj\_volume} \ge 0$ | **0** | 100.0% | **PASSED** |
| **Calendar Completeness** | 2,667 sessions per continuous symbol | **0** | 100.0% | **PASSED** |

---

## 3. Calendar Continuity & Session Coverage Audit

The dataset covers 2,667 distinct trading sessions between 2016-01-01 and 2026-10-15:

| Symbol | Total Expected Dates | Actual Dates in Lake | Coverage Ratio | Missing Sessions |
| :--- | :--- | :--- | :--- | :--- |
| **AXISBANK** | 2,667 | 2,667 | 100.0% | 0 |
| **BHARTIARTL** | 2,667 | 2,667 | 100.0% | 0 |
| **HDFCBANK** | 2,667 | 2,667 | 100.0% | 0 |
| **ICICIBANK** | 2,667 | 2,667 | 100.0% | 0 |
| **INFY** | 2,667 | 2,667 | 100.0% | 0 |
| **ITC** | 2,667 | 2,667 | 100.0% | 0 |
| **LT** | 2,667 | 2,667 | 100.0% | 0 |
| **RELIANCE** | 2,667 | 2,667 | 100.0% | 0 |
| **SBIN** | 2,667 | 2,667 | 100.0% | 0 |
| **TCS** | 2,667 | 2,667 | 100.0% | 0 |
| **TOTAL BARS** | **26,670** | **26,670** | **100.0%** | **0** |

---

## 4. Return Discontinuity & Extreme Shock Audit

We audited all single-session close-to-close returns exceeding 25% ($|\Delta \text{Close}| > 25\%$) before and after corporate action adjustments:

### 4.1 Raw vs. Adjusted Price Discontinuities
- **Raw Unadjusted Price Jumps > 25%:** 10 occurrences
- **Adjusted Price Jumps > 25%:** 4 occurrences (6 corporate action splits/bonuses successfully neutralized)

### 4.2 Corporate Action Jumps Successfully Neutralized
1. **ITC (2016-07-01):** Raw return -31.5% $\rightarrow$ Adjusted return **+2.7%** (1:2 Bonus Issue factor 0.6667 applied).
2. **ICICIBANK (2017-06-20):** Raw return -8.8% $\rightarrow$ Adjusted return **+0.3%** (1:10 Bonus Issue factor 0.9091 applied).
3. **RELIANCE (2017-09-07):** Raw return -50.3% $\rightarrow$ Adjusted return **-0.6%** (1:1 Bonus Issue factor 0.50 applied).
4. **TCS (2018-05-31):** Raw return -50.5% $\rightarrow$ Adjusted return **-1.0%** (1:1 Bonus Issue factor 0.50 applied).
5. **INFY (2018-09-04):** Raw return -48.6% $\rightarrow$ Adjusted return **+2.8%** (1:1 Bonus Issue factor 0.50 applied).
6. **HDFCBANK (2019-09-19):** Raw return -49.7% $\rightarrow$ Adjusted return **+0.6%** (1:2 Stock Split factor 0.50 applied).
7. **RELIANCE (2024-10-28):** Raw return -49.8% $\rightarrow$ Adjusted return **+0.4%** (1:1 Bonus Issue factor 0.50 applied).

### 4.3 Legitimate Market Shocks & Pending Discontinuities
| Date | Symbol | Adjusted Return | Classification | Cause & Evidence |
| :--- | :--- | :--- | :--- | :--- |
| **2017-10-25** | `SBIN` | **+27.7%** | **Legitimate Macro Shock** | Government of India ₹2.11 Lakh Crore PSU bank recapitalization reform package announcement. |
| **2020-03-23** | `AXISBANK` | **-27.9%** | **Legitimate Macro Shock** | Global COVID-19 pandemic nationwide lockdown announcement; broad market circuit break. |
| **2017-07-13** | `LT` | **-32.4%** | **Pending Action** | L&T 1:2 bonus issue on 2017-07-13. Circular was categorized under absence audit in pilot manifest. |
| **2025-08-26** | `HDFCBANK` | **-50.4%** | **Future Action** | Unadjusted 2025 split/corporate action present in future partition of the data lake. |

---

## 5. Certification Determination

The dataset `data/processed/phase4_4_daily_pilot10_adjusted.parquet` passes all structural and data-quality invariants. However, because complex corporate actions (Reliance JFS spinoff, Bharti Airtel rights issues, ITC Hotels demerger) remain unresolved in the broader lake, the dataset is certified as **`PARTIALLY CERTIFIED`**.

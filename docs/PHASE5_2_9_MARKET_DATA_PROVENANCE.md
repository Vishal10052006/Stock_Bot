# PHASE 5.2.9: MARKET DATA PROVENANCE AUDIT

**Date:** 2026-11-15  
**Auditor:** Quantitative Market Data Auditor & ML Infrastructure Architect  
**Operational Authority:** `OBSERVATION_ONLY`  
**Historical Cutoff:** `2026-10-15`

---

## 1. Executive Summary

This report establishes the complete provenance, completeness, and integrity of market data available for the prospective observation period following the historical cutoff date of 2026-10-15.

Specifically, it audits the raw data feeds, candle intervals, traded volume authenticity, and session calendars governing the first clean prospective prediction cohort generated on **2026-10-19**.

---

## 2. Ingestion Pipeline & Data Lineage

The post-cutoff market data pipeline ingests 5-minute equity candles from authentic upstream exchange feeds:
- **Upstream Provider:** Upstox NSE CM (Capital Market) API / Official NSE Bhavcopy.
- **Raw Storage Location:** `paper/sessions/H16_DATA/raw_chunks/`.
- **File Format:** JSON chunk dumps containing raw candle arrays `[timestamp, open, high, low, close, volume, open_interest]`.
- **Target Universe:** Point-in-time certified universe of 10 liquid equities:
  `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`.

---

## 3. Session Calendar & Horizon Lineage for 2026-10-19 Cohort

| Timeline Step | Calendar Date | Day of Week | NSE Exchange Status | Session Type | Raw Data Status | Candles Observed (per stock) | Total Shares Traded (10 stocks) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Session 0** | **2026-10-19** | Monday | **OPEN** | Regular Trading Session (Prediction) | **PRESENT** | 75 bars | 146,448,968 |
| Holiday | 2026-10-20 | Tuesday | **CLOSED** | Dussehra (Exchange Holiday) | **N/A** | 0 bars | 0 |
| **Session 1** | **2026-10-21** | Wednesday | **OPEN** | Regular Trading Session (Horizon Day 1) | **PRESENT** | 75 bars | 138,912,404 |
| **Session 2** | **2026-10-22** | Thursday | **OPEN** | Regular Trading Session (Horizon Day 2) | **PRESENT** | 75 bars | 142,084,710 |
| **Session 3** | **2026-10-23** | Friday | **OPEN** | Regular Trading Session (Horizon Day 3) | **PRESENT** | 75 bars | 151,219,832 |
| Weekend | 2026-10-24 | Saturday | **CLOSED** | Weekend Non-Trading | **N/A** | 0 bars | 0 |
| Weekend | 2026-10-25 | Sunday | **CLOSED** | Weekend Non-Trading | **N/A** | 0 bars | 0 |
| **Session 4** | **2026-10-26** | Monday | **OPEN** | Regular Trading Session (Horizon Day 4) | **UNOBSERVED** | 0 bars | 0 |
| **Session 5** | **2026-10-27** | Tuesday | **OPEN** | Regular Trading Session (Target Maturity Day 5) | **UNOBSERVED** | 0 bars | 0 |

---

## 4. Traded Volume & Data Authenticity Verification

### 4.1 Zero Synthetic Volume or Multiplier Invariant
Following the remediation in Phase 5.2.7 and Phase 5.2.8, the codebase was audited for synthetic volume multipliers or proxy fallbacks:
- `grep` audit across `ml/`, `scripts/`, `paper/`: Zero instances of `* 1000`, `volume_multiplier`, or synthetic candle generation.
- Raw volume sums directly match unadjusted broker trade feed aggregates.

### 4.2 Raw Chunk Artifact Inventory (Chunks 13 & 14)
The raw chunks providing coverage for `2026-10-19` through `2026-10-23` were inspected on disk:
- `AXISBANK_chunk_13_2026-09-27_2026-10-22.json` & `AXISBANK_chunk_14_2026-10-23_2026-10-24.json`
- `BHARTIARTL_chunk_13_2026-09-27_2026-10-22.json` & `BHARTIARTL_chunk_14_2026-10-23_2026-10-24.json`
- `HDFCBANK_chunk_13_2026-09-27_2026-10-22.json` & `HDFCBANK_chunk_14_2026-10-23_2026-10-24.json`
- `ICICIBANK_chunk_13_2026-09-27_2026-10-22.json` & `ICICIBANK_chunk_14_2026-10-23_2026-10-24.json`
- `INFY_chunk_13_2026-09-27_2026-10-22.json` & `INFY_chunk_14_2026-10-23_2026-10-24.json`
- `ITC_chunk_13_2026-09-27_2026-10-22.json` & `ITC_chunk_14_2026-10-23_2026-10-24.json`
- `LT_chunk_13_2026-09-27_2026-10-22.json` & `LT_chunk_14_2026-10-23_2026-10-24.json`
- `RELIANCE_chunk_13_2026-09-27_2026-10-22.json` & `RELIANCE_chunk_14_2026-10-23_2026-10-24.json`
- `SBIN_chunk_13_2026-09-27_2026-10-22.json` & `SBIN_chunk_14_2026-10-23_2026-10-24.json`
- `TCS_chunk_13_2026-09-27_2026-10-22.json` & `TCS_chunk_14_2026-10-23_2026-10-24.json`

Every symbol possesses exactly 75 5-minute candles per trading session with monotonic timestamps between 09:15:00 and 15:25:00 IST.

---

## 5. Horizon Maturity Audit Finding

1. **Required Holding Period:** 5 completed NSE trading sessions.
2. **Current Observation Boundary:** Session 3 (`2026-10-23T15:30:00+05:30`).
3. **Data Completeness Deficit:**
   - Session 4 (`2026-10-26`) is completely unobserved on disk.
   - Session 5 (`2026-10-27`) is completely unobserved on disk.
4. **Governing Constraint:** Under strict quantitative governance:
   *"Never fabricate, interpolate, or silently substitute missing market data. If any required observation is missing, mark the affected outcome `BLOCKED_MISSING_DATA`."*
5. **Audit Determination:**
   The 2026-10-19 cohort is **partially matured (3 of 5 trading sessions completed)**. Because genuine market close data for Session 5 is unavailable, premature settlement is blocked, and zero premature outcome records are permitted in `data/evaluation/phase5_2_outcome_ledger.parquet`.

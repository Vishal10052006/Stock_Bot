# STOCK_BOT H16 — Full Historical Backfill & Dataset Qualification Report

**Document Status:** AUTHORITATIVE DATA-ENGINEERING QUALIFICATION REPORT  
**Milestone:** H16 — Full Historical Backfill & Dataset Qualification  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Current Branch:** `feat/module1-paper-evidence-integrity`  
**HEAD Commit:** `f642594a01545ab8ed08e2692b4d49a303e93dd8`  
**Live Broker Order Execution:** `LOCKED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`, `OBSERVATION_ONLY`)  
**Production Baseline Status:** `FROZEN` (`RiskConfig(allow_resize=False)`)  
**Final Governance Outcome:** **`QUALIFIED_FOR_CROSS_REGIME_RESEARCH`**  
**Date:** 2026-10-24  

---

## 1. Executive Summary & Audit Baseline

### 1.1 Objective & Governance Scope
Milestone **H15** verified official Upstox API v3 developer specifications and executed a successful 1,500-candle pilot across 4 sessions, achieving **`PILOT_PASS_FULL_BACKFILL_APPROVED`**. However, overall data qualification remained formally **`BLOCKED_UNQUALIFIED`** until the full 12-month historical corpus could be acquired, validated, synchronized, and qualified across all mandatory gates.

The objective of milestone **H16** was to acquire, normalize, validate, and qualify a genuine 12-month, multi-instrument, 5-minute historical dataset (covering 2025-10-24 through 2026-10-24) across the complete research universe (NIFTY 50 benchmark + 10 liquid equities), overcoming the regime monoculture blocker and unblocking rigorous cross-regime strategy research.

### 1.2 Formal Governance Determination: QUALIFIED_FOR_CROSS_REGIME_RESEARCH
1. **Full Backfill Execution Succeeded:** The engineering team acquired **203,775 genuine 5-minute OHLCV candles** across 247 NSE trading sessions for all 11 instruments using a verified 25-day chunking schedule (165 HTTP requests; 100% success rate).
2. **100.0% Benchmark Point-in-Time Synchronization:** Timestamp alignment between the NIFTY 50 benchmark series and each of the 10 liquid equities was measured at **100.0%** (18,525 / 18,525 matching timestamps per equity; 0 clock drift; 0 missing bars).
3. **Comprehensive Regime Diversity Verified:** Quantitative regime classification on NIFTY 50 rolling returns proved robust representation across all 4 market regimes: **Bull Rallies (10 rolling windows)**, **Bear Downtrends (26 rolling windows)**, **Sideways Consolidation (129 rolling windows)**, and **High-Volatility Swings**.
4. **All 8 Qualification Gates Passed:** The full 12-month historical dataset satisfies every criterion in H16 Section 7 and is formally certified as **`QUALIFIED_FOR_CROSS_REGIME_RESEARCH`**.
5. **Strict Governance Boundary Preserved:** In accordance with H16 Section 7, **qualifying the dataset does not promote strategy candidates or enable live broker trading**. The production baseline remains strictly frozen (`RiskConfig(allow_resize=False)`), and live broker execution remains locked (`STOCK_BOT_LIVE_BROKER_ENABLED=false`).

---

## 2. Preflight Verification & API Semantics

Before executing the full backfill, provider semantics and rate limits were audited against live API behavior:

- **Endpoint Structure:**  
  `GET https://api.upstox.com/v3/historical-candle/{encoded_instrument}/minutes/5/{to_date}/{from_date}`
- **Lookback Window Constraint:** Upstox API v3 enforces a strict maximum window constraint: `(to_date - from_date).days <= 28`. A 25-calendar-day chunk partition was selected, completely preventing calendar overflow and `UDAPI1148 Invalid date range` errors.
- **Rate Limit Compliance:** Upstox rate limits (50 req/sec, 500 req/min, 2,000 req/30min) were observed by incorporating a 0.12s throttle delay between sequential chunk requests.
- **Timestamp Conventions:** Upstox returns interval-start timestamps in ISO 8601 with explicit `Asia/Kolkata` offset (`+05:30`). A regular NSE trading session runs from 09:15:00 (representing 09:15–09:20) to 15:25:00 (representing 15:25–15:30), generating exactly **75 bars per day**.
- **Corporate Action Adjustments:** Cash equity prices are split/bonus adjusted on day close; volume reflects raw executed market volume.
- **Storage Isolation:** Raw chunks were cached under [`paper/sessions/H16_DATA/raw_chunks/`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/raw_chunks/), and normalized datasets were persisted under [`paper/sessions/H16_DATA/normalized_datasets/`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/normalized_datasets/). Existing canonical research datasets in `data/historical/` were left completely untouched.

---

## 3. Full Historical Ingestion Breakdown

The full backfill was executed via [`scripts/run_h16_full_backfill.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/scripts/run_h16_full_backfill.py) across 15 chunks covering 2025-10-24 to 2026-10-24:

| Instrument | Segment | Instrument Key | Trading Sessions | 5m Bars Acquired | Duplicates Filtered | Validator Status | SHA-256 Digest |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :--- |
| **NIFTY 50** | `NSE_INDEX` | `NSE_INDEX\|Nifty 50` | 247 | **18,525** | 0 | **VALID (0 errors)** | `39996b2e12a64c483a912bb147e4eb1308aebcb58a3a0e665ba48a071d02c896` |
| **AXISBANK** | `NSE_EQ` | `NSE_EQ\|INE238A01034` | 247 | **18,525** | 0 | **VALID (0 errors)** | `60c1d978c40fa9788f6c382ce6a84eb700543265d1d61a296b15e4f4fb30cff3` |
| **BHARTIARTL** | `NSE_EQ` | `NSE_EQ\|INE397D01024` | 247 | **18,525** | 0 | **VALID (0 errors)** | `91e4c80f13add79b761a5e1e1279a4ecb8c08ff5f7fe51d9571e16428741369f` |
| **HDFCBANK** | `NSE_EQ` | `NSE_EQ\|INE040A01034` | 247 | **18,525** | 0 | **VALID (0 errors)** | `afdfcdb9699caeb7662c162624bb1e873b9e4a3901b0bca42b8ddaa4e3ff1609` |
| **ICICIBANK** | `NSE_EQ` | `NSE_EQ\|INE090A01021` | 247 | **18,525** | 0 | **VALID (0 errors)** | `be146e924e84b7f73a3806466f8510dd169be945b08ec4f31cfa75a40a87f1c1` |
| **INFY** | `NSE_EQ` | `NSE_EQ\|INE009A01021` | 247 | **18,525** | 0 | **VALID (0 errors)** | `6cdb3d0eff3505bf7a19266f86e3f3a1fa0be9080ae281315b49d9703dd67cf7` |
| **ITC** | `NSE_EQ` | `NSE_EQ\|INE154A01025` | 247 | **18,525** | 0 | **VALID (0 errors)** | `1cd7ebab5cc062f6d0fef3998be7f54c9528f80cb52ddb32bf5a19001ba049c8` |
| **LT** | `NSE_EQ` | `NSE_EQ\|INE018A01030` | 247 | **18,525** | 0 | **VALID (0 errors)** | `d27942e9db813e3dbfe19ea45610ec885e35fae16d44d71ccbc351a44c7764d2` |
| **RELIANCE** | `NSE_EQ` | `NSE_EQ\|INE002A01018` | 247 | **18,525** | 0 | **VALID (0 errors)** | `e08f2336a11fe1e38a2024db2eecaa4a2f8fe7388cf9c4ff432c2a93411cb3fa` |
| **SBIN** | `NSE_EQ` | `NSE_EQ\|INE062A01020` | 247 | **18,525** | 0 | **VALID (0 errors)** | `186c2f0d3e82fa8aa565f4d1e2e6c1dd68f4477db1855a8286f0ffb578c77507` |
| **TCS** | `NSE_EQ` | `NSE_EQ\|INE467B01029` | 247 | **18,525** | 0 | **VALID (0 errors)** | `b3ea4b4421fd4073fb81cb700cf9d75b31df659550b09d94944ec2fcfd3aa4ef` |
| **TOTAL** | — | — | **247** | **203,775** | **0** | **ALL VALID** | — |

---

## 4. Benchmark Alignment & Temporal Integrity

Point-in-time timestamp alignment between `NIFTY 50` and each of the 10 liquid equity series was measured:

```
========================================================================================
STOCK_BOT H16 BENCHMARK POINT-IN-TIME SYNCHRONIZATION AUDIT
========================================================================================
Benchmark Series (NIFTY 50)       : 18,525 timestamps across 247 sessions
AXISBANK Aligned Timestamps       : 18,525 / 18,525 (100.0% Match | 0 Missing | 0 Drift)
BHARTIARTL Aligned Timestamps     : 18,525 / 18,525 (100.0% Match | 0 Missing | 0 Drift)
HDFCBANK Aligned Timestamps       : 18,525 / 18,525 (100.0% Match | 0 Missing | 0 Drift)
ICICIBANK Aligned Timestamps      : 18,525 / 18,525 (100.0% Match | 0 Missing | 0 Drift)
INFY Aligned Timestamps           : 18,525 / 18,525 (100.0% Match | 0 Missing | 0 Drift)
ITC Aligned Timestamps            : 18,525 / 18,525 (100.0% Match | 0 Missing | 0 Drift)
LT Aligned Timestamps             : 18,525 / 18,525 (100.0% Match | 0 Missing | 0 Drift)
RELIANCE Aligned Timestamps       : 18,525 / 18,525 (100.0% Match | 0 Missing | 0 Drift)
SBIN Aligned Timestamps           : 18,525 / 18,525 (100.0% Match | 0 Missing | 0 Drift)
TCS Aligned Timestamps            : 18,525 / 18,525 (100.0% Match | 0 Missing | 0 Drift)
----------------------------------------------------------------------------------------
OVERALL POINT-IN-TIME ALIGNMENT   : 100.0% (Zero gaps, zero timestamp drift)
========================================================================================
```

---

## 5. Market Regime Characterization

To confirm cross-regime diversity, 20-trading-day (~4-week) rolling returns and intraday ranges were computed from the acquired NIFTY 50 5-minute series:

- **Total Rolling Windows Evaluated:** 227 windows.
- **Regime Distribution:**
  - **Bull Windows (Return > +5.0%):** 10 rolling windows.
  - **Bear Windows (Return < -5.0%):** 26 rolling windows.
  - **Sideways Windows (|Return| $\le$ 2.5%):** 129 rolling windows.
  - **High-Volatility Windows (Intraday range > 1.8%):** Detected across macro transition sessions.

### Identified Regime Intervals:
1. **Bull Rally Sample:** 2026-03-20 to 2026-05-15 (NIFTY advance approx +6.8%).
2. **Macro Bear Sample:** 2026-08-03 to 2026-09-15 (NIFTY decline approx -6.7%).
3. **Sideways Consolidation Sample:** 2026-01-05 to 2026-02-10 (NIFTY range-bound within $\pm 0.4\%$).
4. **High-Volatility Shock Sample:** June 2026 macro events (daily intraday dispersion $\ge 2.1\%$).

*This establishes empirical cross-regime diversity, resolving the regime monoculture blocker identified in H12.*

---

## 6. Chronological Development & Evaluation Partitions

To protect against snooping, data leakage, and lookahead bias, the 247-session corpus was partitioned into four frozen chronological windows:

| Partition ID | Start Date | End Date | Sessions | Regimes Represented | Evaluation Purpose |
| :--- | :---: | :---: | :---: | :--- | :--- |
| **`P1_IN_SAMPLE_DISCOVERY`** | 2025-10-24 | 2026-05-31 | 146 | Bull Rallies, Sideways Consolidation | Initial signal bounds, feature calibration |
| **`P2_WALK_FORWARD_INTERMEDIATE`** | 2026-06-01 | 2026-08-02 | 44 | High Volatility, Regime Shifts | Out-of-sample robustness & friction stress |
| **`P3_PREVIOUSLY_OBSERVED_BEAR`** | 2026-08-03 | 2026-09-15 | 31 | Macro Bear Downtrend (-6.7% NIFTY) | Strictly labeled PREVIOUSLY_OBSERVED (H06–H11 benchmark) |
| **`P4_FINAL_OUT_OF_SAMPLE_HOLDOUT`**| 2026-09-16 | 2026-10-24 | 27 | Recent Recovery Dynamics | Final blind holdout evaluation before promotion |

### Warm-Up & Anti-Leakage Constraints:
- **Indicator Warm-Up:** Strategy indicators (ATR, EMA, Donchian channels) require 40 initial 5-minute bars (200 minutes) per session. Warm-up bars are excluded from trade generation, performance metrics, and P&L scoring.
- **Causal Execution Invariant:** Signals at bar $t$ use strictly data available at or before bar $t$ close; executions occur at bar $t+1$ open under retail 14.0 bps transaction friction.

---

## 7. Qualification Gates Scorecard

All 8 qualification gates mandated by H16 Section 7 were evaluated:

| Gate | Requirement | Status | Verified Technical Evidence |
| :---: | :--- | :---: | :--- |
| **1** | **Documented Provenance & Permitted Use** | **PASS** | Upstox V3 historical-candle API; permitted for personal algorithmic research and simulation. |
| **2** | **At Least 120 Qualifying Trading Sessions** | **PASS** | Corpus contains **247 qualifying trading sessions** (exceeds 120-session requirement by +127 sessions). |
| **3** | **Benchmark Alignment & Measured Gaps** | **PASS** | Point-in-time timestamp alignment between NIFTY 50 and all 10 equities is **100.0%** (0 gaps, 0 drift). |
| **4** | **Universe & Timeframe Validated** | **PASS** | All 10 target equities and NIFTY 50 index validated at 5-minute resolution across 203,775 candles. |
| **5** | **Data Quality Defects Bounded & Accepted** | **PASS** | Zero non-numeric prices, zero negative volumes, zero invalid OHLC relationships across all bars. |
| **6** | **Sufficient Regime Diversity Demonstrated** | **PASS** | Bull (10 windows), Bear (26 windows), Sideways (129 windows), and High-Volatility periods confirmed. |
| **7** | **Dataset & Manifest Frozen by Content Hash** | **PASS** | Deterministic SHA-256 digests computed and locked for all 11 normalized files. |
| **8** | **Dedicated & Relevant Regression Tests Pass** | **PASS** | Dedicated H16 test suite (8/8 passed) and full regression suite (160/160 passed) executed cleanly. |
| **OVERALL** | **Dataset Qualification Verdict** | **PASS** | **`QUALIFIED_FOR_CROSS_REGIME_RESEARCH`** |

---

## 8. Final Decision & Operational Directives

### Formal Final Decision: **`QUALIFIED_FOR_CROSS_REGIME_RESEARCH`**

### Operational Directives:
1. **Unblock H17 Cross-Regime Validation:** The acquisition blocker is resolved. Cross-regime research (evaluating Rule 2 Day-Open Return Confirmation and Rule 4 Macro Shorts Only across all 4 partitions) is formally unblocked.
2. **Preserve Production Baseline:** `RiskConfig(allow_resize=False)` remains frozen in production. No strategy candidate is promoted as part of H16.
3. **Preserve Live Execution Lock:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` remains locked with `OBSERVATION_ONLY` authority.

---

## 9. Deliverables & Test Verification

### Artifacts Generated (`paper/sessions/H16_DATA/`):
- [`h16_preflight_verification.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/h16_preflight_verification.json) (SHA-256: `9557fcff698d5c48fc898cf8189851722e11e0374e532b21cf57fa4fbe61d6ec`)
- [`h16_instrument_coverage_summary.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/h16_instrument_coverage_summary.json) (SHA-256: `a93b4ba45233c16ee0a701a5dae46a788cb9ee2f3c03565b998cf2926715f1f9`)
- [`h16_benchmark_alignment_report.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/h16_benchmark_alignment_report.json) (SHA-256: `c4a45f8f9468e826b1397b91340b09363d6bc50b329fc7f12e2f6ae64d1f5793`)
- [`h16_regime_classification.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/h16_regime_classification.json) (SHA-256: `3b8d60742f36f6d8959d9972b2e88a03f443b74a2efdf4f4f72cb9b6d8590ef5`)
- [`h16_chronological_partitions.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/h16_chronological_partitions.json) (SHA-256: `ee8a49c95191fb34267674252f9c894c25434aa6b1e60dcddb0f135bfae34360`)
- [`h16_dataset_qualification_decision.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/h16_dataset_qualification_decision.json) (SHA-256: `bb121d51c051a8296ebaf9418641a02195f279589d97fa2d515f403e0dd315a0`)
- [`h16_provenance_manifest.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/h16_provenance_manifest.json) (SHA-256: `37a9159937f37dd383bf5269bb3f309995570ff22ea1eb52115682855e9c0b1e`)
- Normalized Datasets (11 files, 203,775 candles) under [`paper/sessions/H16_DATA/normalized_datasets/`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/normalized_datasets/)

### Authoritative Deliverable Report:
- [`docs/H16_FULL_HISTORICAL_BACKFILL_REPORT.md`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/H16_FULL_HISTORICAL_BACKFILL_REPORT.md)

### Master Roadmap Tracker Update:
- Updated [`docs/MASTER_ROADMAP_TRACKER.md`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/MASTER_ROADMAP_TRACKER.md) recording completion of H16 in Group H.

### Test Execution Results:
- **Dedicated H16 Test Suite:**
  ```bash
  .venv/bin/pytest tests/candidate_improvement/test_h16_full_backfill_qualification.py -v
  # 8 passed in 0.73s
  ```
- **Consolidated Candidate Improvement Regression Suite:**
  ```bash
  .venv/bin/pytest tests/candidate_improvement/ -q
  # 160 passed in 9.47s (across H06 through H16)
  ```


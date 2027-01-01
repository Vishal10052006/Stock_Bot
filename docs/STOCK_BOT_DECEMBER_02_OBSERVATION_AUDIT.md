# STOCK_BOT — DECEMBER 2 OBSERVATION AUDIT REPORT (`INCOMPLETE` — LATE BOOT)
**Session ID:** `SESSION-20261202-STAGE-B`  
**Date:** Wednesday, December 2, 2026  
**Audit Timestamp:** `2026-12-02T17:22:00+05:30` (Post-Market Reconciliation Complete)  
**Governance Standard:** Zero-Fabrication, Strict Seven-Gate Independent Evidence Verification  
**Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Executive Summary & Final Reconciliation

### **Final Session Classification: `INCOMPLETE` (`0` C6/C9 Credit Awarded)**
* **Root Cause (`27`-Minute Post-Open Boot):** Host booted after market open; `stock-bot-scheduler.service` (PID `2340`) initialized `SESSION-20261202-STAGE-B` at `09:42:24 IST`, missing the opening `09:15–09:40 IST` intervals (`5` bars $\times$ `11` symbols = `55` bars). Once connected, it streamed continuously until `15:30:00 IST` (`last_tick_timestamp: 15:29:59.927219 IST`, `last_transport_heartbeat: 15:30:00.041231 IST`) with only one `31.81s` startup gap (`09:43:13`–`09:43:44 IST`).
* **Canonical Universe Coverage (`11 / 11` Instruments = `100.0%`):** `NIFTY 50`, `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`.
* **Completed 5-Minute Candles:** **749 / 825 bars (`90.79%` $< 95.0\%$ qualification threshold)**
  * `NIFTY 50`: **69 / 75 bars**
  * Each of the 10 Equities: **68 / 75 bars**
* **Tick Stream Accounting:**
  * **Accepted Ticks:** **319,444** (`0` out-of-order, `0` malformed, `0` non-finite, `0` unsubscribed, `0` REST substitutions)
  * **Duplicate Ticks Rejected:** **117,071** (`REJECTED_DUPLICATE`)
* **Empirical Latency Distribution (`N = 319,444`):**
  * Min: `51.96 ms` | P50 (Median): `419.06 ms` | P90: `995.92 ms` | P95: `1,097.34 ms` | P99: `2,135.67 ms` | Max: `32,542.65 ms`
  * `> 500 ms`: `41.82%` | Delayed (`> 1000 ms`): `28,707` (`8.99%`) | Stale (`> 3000 ms`): `2,082`
* **Live Phase 4.22 + `phase9_logistic_v1` ML Inference Audit:**
  * `749 / 749` parity records verified (`100% parity_verified`).
  * **680 / 749** equity bars evaluated live `phase9_logistic_v1` inference.
  * Observed probability ranges: `p_long: [0.1275, 0.3330]`, `p_short: [0.2277, 0.4462]`, `p_no_edge: [0.3340, 0.5735]`.
  * All `749` decisions strictly failed closed to `NO_TRADE` (`0` actionable trades, `0` live orders).
* **Prospective Governance Counters (Unchanged — Strict Zero Unearned Credit):**
  * **Candidate C6:** **4 / 30** qualifying full prospective sessions (`Nov 26`, `Nov 27`, `Nov 30`, `Dec 1`)
  * **Candidate C9:** **0 / 50** prospective trades (`0` actionable trades triggered)
  * **Candidate C5:** 31 historical sessions preserved & frozen
  * **Production Champion:** `v2.5-prod-champion` locked & immutable

---

## 2. Seven-Gate Reconciliation & Cryptographic Artifact Hashes

| Gate | Description | Session Result | Verdict |
|:---|:---|:---|:---:|
| **G1** | **Feed Continuity** | Missed `09:15–09:42 IST` due to late boot (`90.79% < 95.0%`) | **FAIL** |
| **G2** | **Candle Completeness** | `749 / 825` bars (`90.79% < 95.0%`) across all 11 instruments | **FAIL** |
| **G3** | **Timestamp Monotonicity** | `319,444` ticks & `749` bars strictly monotonic (`0` out-of-order) | **PASS** |
| **G4** | **Candidate Parity** | `749 / 749` parity records `parity_verified == True` | **PASS** |
| **G5** | **Prediction Geometry** | All `749` decisions valid fail-closed `NO_TRADE` (`680` ML-evaluated) | **PASS** |
| **G6** | **Broker Safety** | `STOCK_BOT_LIVE_BROKER_ENABLED=false`; `0` live orders | **PASS** |
| **G7** | **Ledger Idempotency** | Auto-sealed at `15:30:00.325 IST` (`2026-12-02T10:00:00.325536+00:00`) as `INCOMPLETE` | **PASS** |

| Persisted Evidence Artifact | Line Count | Verified SHA-256 Digest |
|:---|:---:|:---|
| `observation_ticks.jsonl` | 319,444 | `b8914dde07daba58a46b83425a11ea725111043ab798b6f780ccd235419716ed` |
| `rejected_ticks.jsonl` | 117,071 | `e0c04b5b329cbe48821285a2264e02e858321abeeae5079edef3b235030d83c3` |
| `observation_candles.jsonl` | 749 | `93dd6500114963cf3915950d6f2088682265f4fdfa21170dbad5f999b6ca9621` |
| `candidate_parity_records.jsonl` | 749 | `1bb343d0ed3becac7ae966b66d485ca8917d59434009772ab512e2c8dff83519` |

# STOCK_BOT — DECEMBER 1 OBSERVATION AUDIT REPORT (FOURTH QUALIFYING FULL SESSION)
**Session ID:** `SESSION-20261201-STAGE-B`  
**Date:** Tuesday, December 1, 2026  
**Audit Timestamp:** `2026-12-02T09:50:00+05:30` (Post-Market Reconciliation Verified)  
**Governance Standard:** Zero-Fabrication, Strict Seven-Gate Independent Evidence Verification  
**Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Executive Summary & Final Reconciliation

### **Final Session Classification: `QUALIFIED` (Fourth Consecutive Full Qualifying Session)**
* **Scheduler & Uptime:** `stock-bot-scheduler.service` (PID `2340`) verified `[READY]` pre-market at `09:10:39 IST`, streamed continuously through `15:30:00 IST` with **zero service restarts** and **zero receipt gaps $> 30\text{s}$**.
* **Canonical Universe Coverage (`11 / 11` Instruments = `100.0%`):** `NIFTY 50`, `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`.
* **Completed 5-Minute Candles:** **804 / 825 bars (`97.45%` $\ge 95.0\%$ qualification threshold)**
  * `NIFTY 50`: **74 / 75 bars** (`09:15–15:20`; `15:25` remained open at `15:30:00` market close).
  * Each of the 10 Equities: **73 / 75 bars** (`15:15` and `15:25` not closed before shutdown/close).
* **Tick Stream Accounting:**
  * **Accepted Ticks:** **379,730** (`0` out-of-order, `0` malformed, `0` non-finite, `0` unsubscribed, `0` REST substitutions)
  * **Duplicate Ticks Rejected:** **117,514** (`REJECTED_DUPLICATE`)
* **Empirical Latency Distribution (`N = 379,730`):**
  * Min: `59.05 ms` | P50 (Median): `374.06 ms` | P90: `954.60 ms` | P95: `1,055.12 ms` | P99: `1,476.36 ms` | Max: `15,957.38 ms`
  * `> 500 ms`: `37.54%` | Delayed (`> 1000 ms`): `24,142` (`6.36%`) | Stale (`> 3000 ms`): `946`
* **Live Phase 4.22 + `phase9_logistic_v1` ML Inference Audit:**
  * `804 / 804` parity records verified (`100% parity_verified`).
  * **730 / 804** equity bar evaluations executed live causal `phase9_logistic_v1` inference.
  * Observed live probability ranges: `p_long: [0.0861, 0.3330]`, `p_short: [0.1900, 0.8806]`, `p_no_edge: [0.0000, 0.5515]`.
  * Decision distribution: **792 `NO_TRADE`** and **12 `BLOCKED` (`SHORT` signals)** with **`0` actionable trades**:
    * `ENTRY_BLOCKED_BY_OBSTACLE` (`6` signals): `TCS` (`14:30`, `14:45`, `14:50`, `15:00 IST`) and `INFY` (`14:50`, `15:05 IST`, peak `p_short = 0.8545`).
    * `ENTRY_BLOCKED_BY_SUPPORT` (`6` signals): `TCS` (`14:20 IST`), `INFY` (`14:55`, `15:00`, `15:10`, `15:20 IST`, peak `p_short = 0.8806`), `BHARTIARTL` (`15:20 IST`, `p_short = 0.6471`).
  * All `12` high-conviction ML `SHORT` signals were cleanly vetoed by Market Structure & Obstacle safety gates (`is_actionable: false`).
* **Prospective Governance Counters:**
  * **Candidate C6:** **4 / 30** qualifying full prospective sessions (`SESSION-20261126-STAGE-B`, `SESSION-20261127-STAGE-B`, `SESSION-20261130-STAGE-B`, `SESSION-20261201-STAGE-B`).
  * **Candidate C9:** **0 / 50** prospective trades (`0` actionable trades triggered).
  * **Candidate C5:** 31 historical sessions preserved & frozen.
  * **Production Champion:** `v2.5-prod-champion` locked & immutable.
  * **Broker Safety:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (`0` live orders).

---

## 2. Seven-Gate Reconciliation & Cryptographic Artifact Hashes

| Gate | Description | Session Result | Verdict |
|:---|:---|:---|:---:|
| **G1** | **Feed Continuity** | Continuous `09:15–15:30 IST`, zero gaps $> 30\text{s}$ (`97.45% >= 95.0%`) | **PASS** |
| **G2** | **Candle Completeness** | `804 / 825` bars (`97.45% >= 95.0%`) across all 11 instruments | **PASS** |
| **G3** | **Timestamp Monotonicity** | `379,730` ticks & `804` bars strictly monotonic (`0` out-of-order) | **PASS** |
| **G4** | **Candidate Parity** | `804 / 804` parity records `parity_verified == True` | **PASS** |
| **G5** | **Prediction Geometry** | `792` `NO_TRADE` + `12` gated `BLOCKED` (`730` equity ML-evaluated, `0` actionable) | **PASS** |
| **G6** | **Broker Safety** | `STOCK_BOT_LIVE_BROKER_ENABLED=false`; `0` live orders | **PASS** |
| **G7** | **Ledger Idempotency** | Auto-sealed at `15:30:01.371 IST` (`2026-12-01T10:00:01.371884+00:00`) with SHA-256 | **PASS** |

| Persisted Evidence Artifact | Line Count | Verified SHA-256 Digest |
|:---|:---:|:---|
| `observation_ticks.jsonl` | 379,730 | `bf2bc8914f8bd5895d2485c959bd1821befc385989128f4c506b1eed68169f76` |
| `rejected_ticks.jsonl` | 117,514 | `532bbded6cd4a6e45f6a7f70eb9e6e961b39291e2f36df8c2fb64b87b88c9882` |
| `observation_candles.jsonl` | 804 | `443030af5cb9dceb6771c6f9e1cd24e9d85d361a69362d1992f3c90d29442da6` |
| `candidate_parity_records.jsonl` | 804 | `f994798c5f21e229b2b67431c6a3fdde2ac4c66101f8b40275d0529df80e8d2b` |

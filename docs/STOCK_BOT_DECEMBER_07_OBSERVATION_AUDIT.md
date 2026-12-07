# STOCK_BOT — DECEMBER 7 OBSERVATION AUDIT REPORT (SIXTH QUALIFYING FULL SESSION)
**Session ID:** `SESSION-20261207-STAGE-B`  
**Date:** Monday, December 7, 2026  
**Audit Timestamp:** `2026-12-07T15:57:00+05:30` (Post-Market Reconciliation Complete)  
**Governance Standard:** Zero-Fabrication, Strict Seven-Gate Independent Evidence Verification  
**Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Executive Summary & Final Reconciliation

### **Final Session Classification: `QUALIFIED` (Sixth Full Qualifying Session — Best Coverage To Date)**
* **Scheduler & Uptime:** `stock-bot-scheduler.service` (PID `2372`) started cleanly at `08:53:00 IST`, streamed continuously from `09:15:00 IST` to `15:30:00 IST` (`last_tick_timestamp: 15:29:59.960847 IST`, `last_transport_heartbeat: 15:30:00.086252 IST`, `25,374.4s` daemon uptime at `15:55:56 IST`) with **zero service restarts**, **zero receipt gaps $> 30\text{s}$**, and `stalled_loop_detected: false` post-market.
* **Canonical Universe Coverage (`11 / 11` Instruments = `100.0%`):** `NIFTY 50`, `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`.
* **Completed 5-Minute Candles:** **814 / 825 bars (`98.67%` $\ge 95.0\%$ qualification threshold)**
  * **Every single one of all 11 instruments achieved `74 / 75` bars (`98.67%`)** (`09:15–15:20 IST`, with only the final `15:25` closing-buffer bar open at `15:30:00`).
* **Tick Stream Accounting:**
  * **Accepted Ticks:** **382,551** (`0` malformed, `0` non-finite, `0` unsubscribed, `0` REST substitutions)
  * **Rejected Ticks:** `120,285` `REJECTED_DUPLICATE`, `1` `REJECTED_OUT_OF_ORDER`
* **Empirical Latency Distribution (`N = 382,551`, `24,042.9s` window):**
  * Min: `44.73 ms` | P50 (Median): `359.98 ms` | P90: `932.41 ms` | P95: `1,033.72 ms` | P99: `1,436.33 ms` | Max: `8,212.11 ms`
  * `> 500 ms`: `37.61%` | Delayed (`> 1000 ms`): `26,780` (`7.00%`) | Stale (`> 3000 ms`): `450`
* **Candidate Strategy-B Parity (C5/C6/C9):**
  * `814 / 814` parity records verified (`100% parity_verified`).
  * `C5`: `0` | `C6`: `0` | `C9`: `0` eligible signals on `HDFCBANK` / `BHARTIARTL`.
* **Live Phase 4.22 + `phase9_logistic_v1` ML Inference Audit:**
  * **740 / 814** equity bar evaluations executed live causal `phase9_logistic_v1` inference (`p_long: [0.0945, 0.3330]`, `p_short: [0.1872, 0.7877]`, `p_no_edge: [0.1178, 0.5730]`).
  * **812 `NO_TRADE`** + **2 `BLOCKED`** (`LT` `SHORT` at `15:00` & `15:05 IST`, peak `p_short = 0.7877`, both blocked by `ENTRY_BLOCKED_BY_SUPPORT` inside `[4099.09 – 4134.61]`; `0` actionable trades, `0` live orders).
* **Prospective Governance Counters:**
  * **Candidate C6:** **6 / 30** qualifying full prospective sessions (`Nov 26`, `Nov 27`, `Nov 30`, `Dec 1`, `Dec 4`, `Dec 7`).
  * **Candidate C9:** **3 / 50** qualifying prospective trades (`Dec 4` `BHARTIARTL` x3).
  * **Candidate C5:** 31 historical sessions preserved & frozen.
  * **Production Champion:** `v2.5-prod-champion` locked & immutable.

---

## 2. Seven-Gate Reconciliation & Cryptographic Artifact Hashes

| Gate | Description | Session Result | Verdict |
|:---|:---|:---|:---:|
| **G1** | **Feed Continuity** | Continuous `09:15–15:30 IST`, zero gaps $> 30\text{s}$ (`98.67% >= 95.0%`) | **PASS** |
| **G2** | **Candle Completeness** | `814 / 825` bars (`74 / 75` per symbol across all 11 instruments) | **PASS** |
| **G3** | **Timestamp Monotonicity** | `382,551` accepted ticks & `814` bars strictly monotonic (`1` OOO rejected) | **PASS** |
| **G4** | **Candidate Parity** | `814 / 814` parity records `parity_verified == True` | **PASS** |
| **G5** | **Prediction Geometry** | `812` `NO_TRADE` + `2` gated `BLOCKED` (`740` ML-evaluated, `0` actionable) | **PASS** |
| **G6** | **Broker Safety** | `STOCK_BOT_LIVE_BROKER_ENABLED=false`; `0` live orders | **PASS** |
| **G7** | **Ledger Idempotency** | Auto-sealed at `15:30:00.526 IST` (`2026-12-07T10:00:00.526890+00:00`) + shadow synced | **PASS** |

| Persisted Evidence Artifact | Line Count | Verified SHA-256 Digest |
|:---|:---:|:---|
| `observation_ticks.jsonl` | 382,551 | `3275dabaaa3340bd2541afbfe85ac5b4c147a900a7b5b5a13449f6475be7ac3c` |
| `rejected_ticks.jsonl` | 120,286 | `f9bfb141479c27bc4109ad281e571b147080913f617e21487d44d375757736a6` |
| `observation_candles.jsonl` | 814 | `1b1333ff22bda499111633a418eab942e72ef2be705eaebc429217622a6a0e5e` |
| `candidate_parity_records.jsonl` | 814 | `9e26efd25f0f6eaec38a60a96dec960cf8ef9094d9e323b71d0b4533c174da40` |

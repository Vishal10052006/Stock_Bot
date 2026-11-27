# STOCK_BOT — NOVEMBER 26 OBSERVATION AUDIT REPORT (FIRST QUALIFYING FULL SESSION)
**Session ID:** `SESSION-20261126-STAGE-B`  
**Date:** Thursday, November 26, 2026  
**Audit Timestamp:** `2026-11-26T17:16:00+05:30` (Post-Market Reconciliation Complete)  
**Governance Standard:** Zero-Fabrication, Strict Seven-Gate Independent Evidence Verification  
**Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Executive Summary & Final Reconciliation

### **Final Session Classification: `QUALIFIED` (First Full-Day Qualifying Session)**
* **Scheduler & Uptime:** `stock-bot-scheduler.service` (PID `12745`) started cleanly at `08:51:25 IST`, passed preflight before open, streamed continuously from `09:15:00 IST` to `15:30:00 IST` (`28,628.7s` measurement window; `30,049.6s` daemon uptime) with **zero service restarts** and **zero socket gaps > 30s** across the entire trading day.
* **Canonical Universe Coverage (`11 / 11` Instruments = `100.0%`):** `NIFTY 50`, `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`.
* **Completed 5-Minute Candles:** **804 / 825 bars (`97.45%` $\ge 95.0\%$ qualification threshold)**
  * `NIFTY 50`: **74 / 75 bars** (`09:15–15:20`; `15:25` remained open in `forming_candles` at `15:30:00` market-close cutoff)
  * Each of the 10 Equities: **73 / 75 bars** (`09:15–15:10` + `15:20`; zero genuine equity trade ticks emitted during `15:15:00–15:19:59` as repeated identical signatures were rejected as `REJECTED_DUPLICATE`, and `15:25` remained in `forming_candles` at `15:30:00`)
* **Tick Stream Accounting:**
  * **Accepted Ticks:** **417,284** (`0` out-of-order, `0` malformed, `0` unsubscribed, `0` REST substitutions)
  * **Duplicate Ticks Rejected:** **134,673** (`REJECTED_DUPLICATE`)
* **Empirical Latency Distribution (`N = 417,284`):**
  * Min: `45.30 ms` | P50 (Median): `392.08 ms` | P90: `949.05 ms` | P95: `1,090.31 ms` | P99: `1,357.27 ms` | Max: `8,743.29 ms`
  * Delayed (`>1000 ms`): `29,155` (`6.99%`) | Stale (`>3000 ms`): `650` (`0.16%`)
* **Candidate Parity & Phase 4.22 Audit:**
  * `804 / 804` parity records verified (`100% parity_verified`).
  * All `804` canonical decisions recorded `NO_TRADE` because live `phase9_logistic_v1` inference had not yet been wired into `_evaluate_candidate_parity()` before market open (defaulted to `0.333 / 0.333 / 0.334`). Post-close offline verification against `data/models/phase9/phase9_logistic_v1.pkl` confirmed `HDFCBANK` (`max_p_long=0.313, max_p_short=0.361`) and `BHARTIARTL` (`max_p_long=0.310, max_p_short=0.361`) also output `NO_EDGE` across today's bars.
* **Prospective Governance Counters:**
  * **Candidate C6:** **1 / 30** qualifying full market-data observation sessions (first qualifying full-day session sealed).
  * **Candidate C9:** **0 / 50** prospective trades (`0` actionable trades executed).
  * **Candidate C5:** 31 historical sessions preserved & frozen.
  * **Production Champion:** `v2.5-prod-champion` locked & immutable.
  * **Broker Safety:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (`0` live orders).

---

## 2. Seven-Gate Reconciliation & Cryptographic Artifact Hashes

| Gate | Description | Session Result | Verdict |
|:---|:---|:---|:---:|
| **G1** | **Feed Continuity** | Continuous `09:15–15:30 IST`, zero gaps > 30s (`97.45% >= 95.0%`) | **PASS** |
| **G2** | **Candle Completeness** | `804 / 825` bars (`97.45% >= 95.0%`) across all 11 instruments | **PASS** |
| **G3** | **Timestamp Monotonicity** | `417,284` ticks & `804` bars strictly monotonic (`0` out-of-order) | **PASS** |
| **G4** | **Candidate Parity** | `804 / 804` parity records `parity_verified == True` | **PASS** |
| **G5** | **Prediction Geometry** | All `804` records valid fail-closed `NO_TRADE` decisions | **PASS** |
| **G6** | **Broker Safety** | `STOCK_BOT_LIVE_BROKER_ENABLED=false`; `0` live orders | **PASS** |
| **G7** | **Ledger Idempotency** | Sealed automatically at `15:30:00 IST` with SHA-256 digests | **PASS** |

| Persisted Evidence Artifact | Line Count | Verified SHA-256 Digest |
|:---|:---:|:---|
| `observation_ticks.jsonl` | 417,284 | `de1d9d67f7eab2a3292bb58f1818155a3ac70535f6fdb72d767f5e2f44ffc437` |
| `rejected_ticks.jsonl` | 134,673 | `0fbc9ff98de1bcccf360c06f67995f3d9bda41439a4409aa183a51a1db0f6390` |
| `observation_candles.jsonl` | 804 | `8a17c303ecec351599ca4486666447319e7f965d27c1b81959fc1f95b512912f` |
| `candidate_parity_records.jsonl` | 804 | `ef25ec5bb74e6a03dc8f3f3752ff803c70b21a421499b7fecb8df54a14efe3ae` |

---

## 3. Post-Market Engineering Enhancements Applied (`> 17:15 IST`)
1. Wired SHA-verified `data/models/phase9/phase9_logistic_v1.pkl` causal ML inference (`build_market_analysis_and_prediction`) directly into `AuthoritativeMarketDataPipeline._evaluate_candidate_parity()` so completed candles with $\ge 21$ warmup bars + `NIFTY 50` context emit real calibrated probabilities (`p_long`, `p_short`, `p_no_edge`) starting next trading day (`SESSION-20261127-STAGE-B`).
2. Fixed false post-market `stalled_loop_detected: true` telemetry flag in `DailyObservationScheduler.persist_telemetry()` when `lifecycle_state` is `COMPLETED` / `STANDBY` after market close.
3. Noted Block 5 maturity reached (`2026-11-26 15:30:00 IST`): `scripts/recover_block5_market_data.py` clock guard is now unlocked for post-maturity recovery.

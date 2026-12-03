# STOCK_BOT — NOVEMBER 30 OBSERVATION AUDIT REPORT (THIRD QUALIFYING FULL SESSION)
**Session ID:** `SESSION-20261130-STAGE-B`  
**Date:** Monday, November 30, 2026  
**Audit Timestamp:** `2026-11-30T17:28:40+05:30` (Post-Market Reconciliation Complete)  
**Governance Standard:** Zero-Fabrication, Strict Seven-Gate Independent Evidence Verification  
**Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Executive Summary & Final Reconciliation

### **Final Session Classification: `QUALIFIED` (Third Consecutive Full Qualifying Session)**
* **Scheduler & Uptime:** `stock-bot-scheduler.service` (PID `6669`) verified `[READY]` pre-market at `08:59:19 IST`, streamed continuously from `09:15:00 IST` to `15:30:00 IST` (`last_tick_timestamp: 15:29:59.929291 IST`, `last_transport_heartbeat: 15:30:00.032329 IST`, `30,781.1s` daemon uptime at `17:28:07 IST`) with **zero service restarts**, **zero receipt gaps $> 30\text{s}$**, and `stalled_loop_detected: false` post-market.
* **Canonical Universe Coverage (`11 / 11` Instruments = `100.0%`):** `NIFTY 50`, `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`.
* **Completed 5-Minute Candles:** **804 / 825 bars (`97.45%` $\ge 95.0\%$ qualification threshold)**
  * `NIFTY 50`: **74 / 75 bars** (`15:25` remained in closing buffer at `15:30:00` market close).
  * Each of the 10 Equities: **73 / 75 bars** (`15:15` had zero equity bar closures recorded, and `15:25` remained open at `15:30:00` close).
* **Tick Stream Accounting:**
  * **Accepted Ticks:** **355,354** (`0` out-of-order, `0` malformed, `0` non-finite, `0` unsubscribed, `0` REST substitutions)
  * **Duplicate Ticks Rejected:** **119,544** (`REJECTED_DUPLICATE`)
* **Empirical Latency Distribution (`N = 355,354`):**
  * Min: `14.74 ms` | P50 (Median): `376.69 ms` | P90: `905.58 ms` | P95: `1,012.58 ms` | P99: `1,556.26 ms` | Max: `17,615.41 ms`
  * `> 500 ms`: `37.2%` | Delayed (`> 1000 ms`): `26,757` (`7.53%`) | Stale (`> 3000 ms`): `830`
* **Live Phase 4.22 + `phase9_logistic_v1` ML Inference Audit:**
  * `804 / 804` parity records verified (`100% parity_verified`).
  * **530 / 804** post-warmup equity bars executed live causal `phase9_logistic_v1` inference.
  * Observed live probability ranges: `p_long: [0.0000, 0.3099]`, `p_short: [0.1890, 0.8029]`, `p_no_edge: [0.0883, 0.5730]`.
  * Decision distribution: **791 `NO_TRADE`** and **13 `BLOCKED` (`SHORT` signals)** with **`0` actionable trades**:
    * `ENTRY_BLOCKED_BY_OBSTACLE` (`2` signals): `TCS` at `11:40` & `11:45 IST` (`p_short = 0.5114`, obstacle clearance below `1.50R`).
    * `ENTRY_BLOCKED_BY_SUPPORT` (`11` signals): `AXISBANK` (`6` signals, `12:20–13:20 IST`, peak `p_short = 0.8029`), `LT` (`3` signals, `13:30–14:05 IST`, peak `p_short = 0.7958`), `BHARTIARTL` (`2` signals, `13:35–13:40 IST`, peak `p_short = 0.7355`).
  * All `13` high-conviction ML `SHORT` predictions were cleanly caught by deterministic Market Structure & Support/Obstacle safety gates (`is_actionable: false`).
* **Prospective Governance Counters:**
  * **Candidate C6:** **3 / 30** qualifying full prospective sessions (`SESSION-20261126-STAGE-B`, `SESSION-20261127-STAGE-B`, `SESSION-20261130-STAGE-B`).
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
| **G3** | **Timestamp Monotonicity** | `355,354` ticks & `804` bars strictly monotonic (`0` out-of-order) | **PASS** |
| **G4** | **Candidate Parity** | `804 / 804` parity records `parity_verified == True` | **PASS** |
| **G5** | **Prediction Geometry** | `791` `NO_TRADE` + `13` gated `BLOCKED` (`530` ML-evaluated, `0` actionable) | **PASS** |
| **G6** | **Broker Safety** | `STOCK_BOT_LIVE_BROKER_ENABLED=false`; `0` live orders | **PASS** |
| **G7** | **Ledger Idempotency** | Auto-sealed at `15:30:00.402 IST` (`2026-11-30T10:00:00.402307+00:00`) with SHA-256 | **PASS** |

| Persisted Evidence Artifact | Line Count | Verified SHA-256 Digest |
|:---|:---:|:---|
| `observation_ticks.jsonl` | 355,354 | `8f66ec60a238df4ecf842debf388da156bf421a8a0fcda20d258883978ecfe42` |
| `rejected_ticks.jsonl` | 119,544 | `0dc1d23540f6c6f925cba2aca0e41d743310376898ec8bc23ed3e50bd8066a83` |
| `observation_candles.jsonl` | 804 | `fa69c3971246f56dbcfa992e4eaaa1dd8b193dfa86b574a5ffcaa6734850be83` |
| `candidate_parity_records.jsonl` | 804 | `179cf211a86527057be1327d888b8680ff5ab3ec7e2b7f9b99f7845594674801` |

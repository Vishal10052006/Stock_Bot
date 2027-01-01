# STOCK_BOT — DECEMBER 4 OBSERVATION AUDIT REPORT (FIFTH QUALIFYING SESSION & FIRST C9 TRADES)
**Session ID:** `SESSION-20261204-STAGE-B`  
**Date:** Friday, December 4, 2026  
**Audit Timestamp:** `2026-12-04T17:01:00+05:30` (Post-Market Reconciliation Complete)  
**Governance Standard:** Zero-Fabrication, Strict Seven-Gate Independent Evidence Verification  
**Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Executive Summary & Final Reconciliation

### **Final Session Classification: `QUALIFIED` (Fifth Full Qualifying Session; First 3 Live C9 Trades)**
* **Scheduler & Uptime:** `stock-bot-scheduler.service` (PID `9180`) started cleanly pre-market at `09:08:35 IST`, streamed continuously from `09:15:00 IST` to `15:30:00 IST` (`last_tick_timestamp: 15:29:59.944559 IST`, `last_transport_heartbeat: 15:30:00.051827 IST`, `28,278.6s` uptime at `16:59:56 IST`) with **zero service restarts**, **zero receipt gaps $> 30\text{s}$**, and `stalled_loop_detected: false` post-market.
* **Canonical Universe Coverage (`11 / 11` Instruments = `100.0%`):** `NIFTY 50`, `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`.
* **Completed 5-Minute Candles:** **804 / 825 bars (`97.45%` $\ge 95.0\%$ qualification threshold)**
  * `NIFTY 50`: **74 / 75 bars** (`15:25` open in closing buffer at `15:30:00` market close).
  * Each of the 10 Equities: **73 / 75 bars**.
* **Tick Stream Accounting:**
  * **Accepted Ticks:** **374,661** (`0` out-of-order, `0` malformed, `0` non-finite, `0` unsubscribed, `0` REST substitutions)
  * **Duplicate Ticks Rejected:** **117,681** (`REJECTED_DUPLICATE`)
* **Empirical Latency Distribution (`N = 374,661`, `27,888.2s` window):**
  * Min: `17.77 ms` | P50 (Median): `325.33 ms` | P90: `920.47 ms` | P95: `1,021.83 ms` | P99: `1,802.77 ms` | Max: `21,090.55 ms`
  * `> 500 ms`: `35.7%` | Delayed (`> 1000 ms`): `26,527` (`7.08%`) | Stale (`> 3000 ms`): `1,237`
* **Candidate Strategy-B Parity (C5/C6/C9) & Auto-Synced Ledgers:**
  * `804 / 804` parity records verified (`100% parity_verified`).
  * **Candidate C5 (`4` signals):** `BHARTIARTL` `11:45 SHORT` (`2046.0`), `11:50 SHORT` (`2046.7`), `12:35 LONG` (`2059.2`), `14:25 SHORT` (`2046.0`).
  * **Candidate C6 (`4` signals):** All `4` cleared regime filter (`0` `C6_BEAR_TREND_VETO`).
  * **Candidate C9 (`3` qualifying paper trades):**
    1. `2026-12-04T11:45:00+05:30` `BHARTIARTL` `SHORT` (Entry `2046.0`, SL `2058.16`, TP `2021.68`, `2.0R`)
    2. `2026-12-04T11:50:00+05:30` `BHARTIARTL` `SHORT` (Entry `2046.7`, SL `2058.16`, TP `2023.78`, `2.0R`)
    3. `2026-12-04T12:35:00+05:30` `BHARTIARTL` `LONG` (Entry `2059.2`, SL `2044.9`, TP `2087.8`, `2.0R`)
    * *(The `14:25 SHORT` signal was cleanly filtered by `C9_TIMING_VETO` $\ge 13:00$ IST.)*
  * `session_evidence_ledger.jsonl` recorded `risk_approvals_count: 3`, `paper_lifecycle_events_count: 11`, and [c9_shadow_ledger.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/shadow/c9_shadow_ledger.json) + `shadow_observation_registry.json` synchronized cleanly (`prospective_trade_count: 3`).
* **Live Phase 4.22 + `phase9_logistic_v1` ML Inference Audit (All Equities):**
  * **730 / 804** equity bar evaluations executed live causal `phase9_logistic_v1` inference (`p_long: [0.0000, 0.4013]`, `p_short: [0.0000, 0.4469]`, `p_no_edge: [0.3340, 0.7817]`). All `804` canonical evaluations remained fail-closed `NO_TRADE` (`0` live orders).
* **Prospective Governance Counters:**
  * **Candidate C6:** **5 / 30** qualifying full prospective sessions (`Nov 26`, `Nov 27`, `Nov 30`, `Dec 1`, `Dec 4`).
  * **Candidate C9:** **3 / 50** qualifying prospective trades (`SESSION-20261204-STAGE-B` `BHARTIARTL` x3).
  * **Candidate C5:** 31 historical sessions preserved & frozen.
  * **Production Champion:** `v2.5-prod-champion` locked & immutable.
  * **Broker Safety:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (`0` live orders).

---

## 2. Seven-Gate Reconciliation & Cryptographic Artifact Hashes

| Gate | Description | Session Result | Verdict |
|:---|:---|:---|:---:|
| **G1** | **Feed Continuity** | Continuous `09:15–15:30 IST`, zero gaps $> 30\text{s}$ (`97.45% >= 95.0%`) | **PASS** |
| **G2** | **Candle Completeness** | `804 / 825` bars (`97.45% >= 95.0%`) across all 11 instruments | **PASS** |
| **G3** | **Timestamp Monotonicity** | `374,661` ticks & `804` bars strictly monotonic (`0` out-of-order) | **PASS** |
| **G4** | **Candidate Parity** | `804 / 804` parity records `parity_verified == True` (`4` C5, `4` C6, `3` C9) | **PASS** |
| **G5** | **Prediction Geometry** | `804` canonical `NO_TRADE` + `3` valid `2.0R` C9 setups (`0` live orders) | **PASS** |
| **G6** | **Broker Safety** | `STOCK_BOT_LIVE_BROKER_ENABLED=false`; `0` live orders | **PASS** |
| **G7** | **Ledger Idempotency** | Auto-sealed at `15:30:00.424 IST` (`2026-12-04T10:00:00.424560+00:00`) + shadow synced | **PASS** |

| Persisted Evidence Artifact | Line Count | Verified SHA-256 Digest |
|:---|:---:|:---|
| `observation_ticks.jsonl` | 374,661 | `1ff478326298c23900ae713957ec96e35a4852e9a7c73400ee2d3380fa57fdf6` |
| `rejected_ticks.jsonl` | 117,681 | `906ce8ca1c92b8108c1d91a234f4bda451033e020a54e6a7c0cdbb5491467ed5` |
| `observation_candles.jsonl` | 804 | `d9205e274840d36345e0d1a39db2cf2cccd1a21c293aa117958219391f97c3d5` |
| `candidate_parity_records.jsonl` | 804 | `164a5282c3b6649b07eca9355cd284d900b0507a58c360c2e51d48d69508a171` |

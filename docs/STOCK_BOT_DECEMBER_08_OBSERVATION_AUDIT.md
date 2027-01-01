# STOCK_BOT — DECEMBER 8 OBSERVATION AUDIT REPORT (SEVENTH QUALIFYING SESSION & FOURTH C9 TRADE)
**Session ID:** `SESSION-20261208-STAGE-B`  
**Date:** Tuesday, December 8, 2026  
**Audit Timestamp:** `2026-12-08T15:32:00+05:30` (Post-Market Reconciliation Complete)  
**Governance Standard:** Zero-Fabrication, Strict Seven-Gate Independent Evidence Verification  
**Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Executive Summary & Final Reconciliation

### **Final Session Classification: `QUALIFIED` (Seventh Full Qualifying Session; Fourth C9 Trade)**
* **Scheduler & Uptime:** `stock-bot-scheduler.service` (PID `2401`) started cleanly at `08:44:26 IST`, streamed continuously from `09:15:00 IST` to `15:30:00 IST` (`last_tick_timestamp: 15:29:59.971073 IST`, `last_transport_heartbeat: 15:30:00.069996 IST`, `24,401.0s` uptime at `15:31:10 IST`) with **zero service restarts**, one brief `32.90s` quiet-period gap (`11:32:41–11:33:14 IST`, zero missed candles), and `stalled_loop_detected: false` post-market.
* **Canonical Universe Coverage (`11 / 11` Instruments = `100.0%`):** `NIFTY 50`, `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`.
* **Completed 5-Minute Candles:** **814 / 825 bars (`98.67%` $\ge 95.0\%$ qualification threshold)**
  * **Every single one of all 11 instruments achieved `74 / 75` bars (`98.67%`)** (`09:15–15:20 IST`, with only the final `15:25` closing-buffer bar open at `15:30:00`).
* **Tick Stream Accounting:**
  * **Accepted Ticks:** **406,851** (`0` out-of-order, `0` malformed, `0` non-finite, `0` unsubscribed, `0` REST substitutions)
  * **Duplicate Ticks Rejected:** **120,448** (`REJECTED_DUPLICATE`)
* **Empirical Latency Distribution (`N = 406,851`, `22,569.7s` window):**
  * Min: `13.78 ms` | P50 (Median): `337.22 ms` | P90: `870.55 ms` | P95: `1,004.01 ms` | P99: `1,363.22 ms` | Max: `33,381.95 ms`
  * `> 500 ms`: `33.13%` | Delayed (`> 1000 ms`): `20,467` (`5.03%`) | Stale (`> 3000 ms`): `665`
* **Candidate Strategy-B Parity (C5/C6/C9) & Auto-Synced Ledgers:**
  * `814 / 814` parity records verified (`100% parity_verified`).
  * **Candidate C5 / C6 / C9 (`1` qualifying paper trade):**
    * `2026-12-08T11:30:00+05:30` `BHARTIARTL` `LONG` (Entry `₹2,067.70`, SL `₹2,052.36`, TP `₹2,098.38`, `2.0R`, unconstrained clearance).
  * `session_evidence_ledger.jsonl` auto-recorded `risk_approvals_count: 1`, `risk_rejections_count: 6`, `paper_lifecycle_events_count: 3`, and [c9_shadow_ledger.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/shadow/c9_shadow_ledger.json) updated to `prospective_trade_count: 4`.
* **Live Phase 4.22 + `phase9_logistic_v1` ML Inference Audit (All Equities):**
  * **740 / 814** equity bar evaluations executed live causal `phase9_logistic_v1` inference (`p_long: [0.0000, 0.3330]`, `p_short: [0.1703, 0.6563]`, `p_no_edge: [0.3340, 0.6681]`).
  * **808 `NO_TRADE`** + **6 `BLOCKED`** (`TCS` x4 & `INFY` x2 `SHORT` signals `10:55–11:20 IST`, peak `p_short = 0.6563`, caught by `ENTRY_BLOCKED_BY_OBSTACLE` / `ENTRY_BLOCKED_BY_SUPPORT`; `0` actionable ML trades, `0` live orders).
* **Prospective Governance Counters:**
  * **Candidate C6:** **7 / 30** qualifying full prospective sessions (`Nov 26`, `Nov 27`, `Nov 30`, `Dec 1`, `Dec 4`, `Dec 7`, `Dec 8`).
  * **Candidate C9:** **4 / 50** qualifying prospective trades (`Dec 4` `BHARTIARTL` x3, `Dec 8` `BHARTIARTL` x1).
  * **Candidate C5:** 31 historical sessions preserved & frozen.
  * **Production Champion:** `v2.5-prod-champion` locked & immutable.

---

## 2. Seven-Gate Reconciliation & Cryptographic Artifact Hashes

| Gate | Description | Session Result | Verdict |
|:---|:---|:---|:---:|
| **G1** | **Feed Continuity** | Continuous `09:15–15:30 IST`, zero interruptions (`98.67% >= 95.0%`) | **PASS** |
| **G2** | **Candle Completeness** | `814 / 825` bars (`74 / 75` per symbol across all 11 instruments) | **PASS** |
| **G3** | **Timestamp Monotonicity** | `406,851` ticks & `814` bars strictly monotonic (`0` out-of-order) | **PASS** |
| **G4** | **Candidate Parity** | `814 / 814` parity records `parity_verified == True` (`1` C5, `1` C6, `1` C9) | **PASS** |
| **G5** | **Prediction Geometry** | `808` `NO_TRADE` + `6` gated `BLOCKED` + `1` valid `2.0R` C9 setup (`0` live orders) | **PASS** |
| **G6** | **Broker Safety** | `STOCK_BOT_LIVE_BROKER_ENABLED=false`; `0` live orders | **PASS** |
| **G7** | **Ledger Idempotency** | Auto-sealed at `15:30:00.503 IST` (`2026-12-08T10:00:00.503684+00:00`) + shadow synced | **PASS** |

| Persisted Evidence Artifact | Line Count | Verified SHA-256 Digest |
|:---|:---:|:---|
| `observation_ticks.jsonl` | 406,851 | `23e5483c707c08db5d4bd53ed777e522d023f59cb9e4ce07ca8fd5a615038842` |
| `rejected_ticks.jsonl` | 120,448 | `9e3cacb8d62ac032b21a8740cbf01c3a5e7804d11b6b627fcd0088a0d5651fa5` |
| `observation_candles.jsonl` | 814 | `a9a1826a3f8a13f9d337758c4a0e5fd2c729dfa6f94df07eae7ac76e53bc4d79` |
| `candidate_parity_records.jsonl` | 814 | `0eaad1cf1ed278d03c8b84257d2dbf0796c5c81f3888593608e70dbfa1c41539` |

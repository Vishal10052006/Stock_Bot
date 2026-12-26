# STOCK_BOT — DECEMBER 9 OBSERVATION AUDIT REPORT (EIGHTH QUALIFYING SESSION & 7/50 C9 TRADES)
**Session ID:** `SESSION-20261209-STAGE-B`  
**Date:** Wednesday, December 9, 2026  
**Audit Timestamp:** `2026-12-09T16:55:00+05:30` (Post-Market Reconciliation Complete)  
**Governance Standard:** Zero-Fabrication, Strict Seven-Gate Independent Evidence Verification  
**Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Executive Summary & Final Reconciliation

### **Final Session Classification: `QUALIFIED` (Eighth Full Qualifying Session; +3 C9 Trades)**
* **Scheduler & Uptime:** `stock-bot-scheduler.service` (PID `2329`) started cleanly at `08:44:15 IST`, streamed continuously from `09:15:00 IST` to `15:30:00 IST` (`last_tick_timestamp: 15:29:59.990130 IST`, `last_transport_heartbeat: 15:30:00.090397 IST`, `29,397.8s` uptime at `16:54:15 IST`) with **zero service restarts**, one borderline `30.04s` gap (`10:52:38–10:53:08 IST`, zero missed candles), and `stalled_loop_detected: false` post-market.
* **Canonical Universe Coverage (`11 / 11` Instruments = `100.0%`):** `NIFTY 50`, `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`.
* **Completed 5-Minute Candles:** **814 / 825 bars (`98.67%` $\ge 95.0\%$ qualification threshold)**
  * **Every single one of all 11 instruments achieved `74 / 75` bars (`98.67%`)** (`09:15–15:20 IST`).
* **Tick Stream Accounting:**
  * **Accepted Ticks:** **384,963** (`0` malformed, `0` non-finite, `0` unsubscribed, `0` REST substitutions)
  * **Rejected Ticks:** `127,258` `REJECTED_DUPLICATE`, `2` `REJECTED_OUT_OF_ORDER`
* **Empirical Latency Distribution (`N = 384,963`, `27,546.7s` window):**
  * Min: `17.93 ms` | P50 (Median): `389.82 ms` | P90: `967.35 ms` | P95: `1,069.58 ms` | P99: `1,809.21 ms` | Max: `31,175.89 ms`
  * `> 500 ms`: `39.32%` | Delayed (`> 1000 ms`): `32,052` (`8.33%`) | Stale (`> 3000 ms`): `1,330`
* **Candidate Strategy-B Parity (C5/C6/C9) & Auto-Synced Ledgers:**
  * `814 / 814` parity records verified (`100% parity_verified`).
  * **Candidate C5 (`7` signals):** `BHARTIARTL` (`10:55`, `12:45`, `13:00`, `13:35`, `13:45 IST`) & `HDFCBANK` (`12:40`, `12:50 IST`).
  * **Candidate C6 (`4` eligible; `3` vetoed):** Filtered `3` trades via `C6_BEAR_TREND_VETO` (`10:55` @ NIFTY `-0.28%`, `13:35` @ `-0.44%`, `13:45` @ `-0.39%`).
  * **Candidate C9 (`3` qualifying paper trades):** Filtered `13:00` via `C9_TIMING_VETO` and logged:
    1. `2026-12-09T12:40:00+05:30` `HDFCBANK` `LONG` (Entry `₹866.00`, SL `₹861.47`, TP `₹875.06`, `2.0R`)
    2. `2026-12-09T12:45:00+05:30` `BHARTIARTL` `SHORT` (Entry `₹2,019.00`, SL `₹2,036.37`, TP `₹1,984.26`, `2.0R`)
    3. `2026-12-09T12:50:00+05:30` `HDFCBANK` `LONG` (Entry `₹866.25`, SL `₹861.47`, TP `₹875.81`, `2.0R`)
  * `session_evidence_ledger.jsonl` recorded `risk_approvals_count: 3`, `risk_rejections_count: 1`, `paper_lifecycle_events_count: 14`, and [c9_shadow_ledger.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/shadow/c9_shadow_ledger.json) updated to `prospective_trade_count: 7`.
* **Live Phase 4.22 + `phase9_logistic_v1` ML Inference Audit (All Equities):**
  * **740 / 814** equity bars evaluated (`p_long: [0.1154, 0.3653]`, `p_short: [0.1839, 0.6347]`, `p_no_edge: [0.0000, 0.5912]`).
  * **813 `NO_TRADE`** + **1 `BLOCKED`** (`TCS` `13:20 IST` `SHORT`, `p_short = 0.6347`, caught by `ENTRY_BLOCKED_BY_OBSTACLE`; `0` live orders).
* **Prospective Governance Counters:**
  * **Candidate C6:** **8 / 30** qualifying full prospective sessions (`Nov 26`, `Nov 27`, `Nov 30`, `Dec 1`, `Dec 4`, `Dec 7`, `Dec 8`, `Dec 9`).
  * **Candidate C9:** **7 / 50** qualifying prospective trades (`Dec 4` x3, `Dec 8` x1, `Dec 9` x3).
  * **Candidate C5:** 31 historical sessions preserved & frozen.
  * **Production Champion:** `v2.5-prod-champion` locked & immutable.

---

## 2. Seven-Gate Reconciliation & Cryptographic Artifact Hashes

| Gate | Description | Session Result | Verdict |
|:---|:---|:---|:---:|
| **G1** | **Feed Continuity** | Continuous `09:15–15:30 IST` (`98.67% >= 95.0%`) | **PASS** |
| **G2** | **Candle Completeness** | `814 / 825` bars (`74 / 75` per symbol across all 11 instruments) | **PASS** |
| **G3** | **Timestamp Monotonicity** | `384,963` ticks & `814` bars monotonic (`2` OOO rejected) | **PASS** |
| **G4** | **Candidate Parity** | `814 / 814` parity records `parity_verified == True` (`7` C5, `4` C6, `3` C9) | **PASS** |
| **G5** | **Prediction Geometry** | `813` `NO_TRADE` + `1` `BLOCKED` + `3` valid `2.0R` C9 setups (`0` live orders) | **PASS** |
| **G6** | **Broker Safety** | `STOCK_BOT_LIVE_BROKER_ENABLED=false`; `0` live orders | **PASS** |
| **G7** | **Ledger Idempotency** | Auto-sealed at `15:30:00.556 IST` (`2026-12-09T10:00:00.556617+00:00`) + shadow synced | **PASS** |

| Persisted Evidence Artifact | Line Count | Verified SHA-256 Digest |
|:---|:---:|:---|
| `observation_ticks.jsonl` | 384,963 | `0a06585ce710c649d73113cfe3ac12a2a2f1a962e81ac33c5426547bb504faed` |
| `rejected_ticks.jsonl` | 127,260 | `f4ba6d7eb605c2c7f1a62d75bfb31c4ca4dcd3e74ebf626bff850118eac753bc` |
| `observation_candles.jsonl` | 814 | `7e3311c0acf421e46c7c5badb082b4eaa8b4f7aa528347c6eb7c164c0f09a7f3` |
| `candidate_parity_records.jsonl` | 814 | `cde9b31c9d8d08dbbdf1ecb1eeb486867b82b0f3fbb665dfb5c7bf9fbc395570` |

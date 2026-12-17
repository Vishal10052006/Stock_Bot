# STOCK_BOT — DECEMBER 10 OBSERVATION AUDIT REPORT (`INCOMPLETE` — LATE BOOT)
**Session ID:** `SESSION-20261210-STAGE-B`  
**Date:** Thursday, December 10, 2026  
**Audit Timestamp:** `2026-12-11T09:07:00+05:30` (Post-Market Reconciliation Verified)  
**Governance Standard:** Zero-Fabrication, Strict Seven-Gate Independent Evidence Verification  
**Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Executive Summary & Final Reconciliation

### **Final Session Classification: `INCOMPLETE` (`0` C6/C9 Credit Awarded)**
* **Root Cause (`38`-Minute Post-Open Boot):** Host booted at `09:53:55 IST`, missing the opening `09:15–09:50 IST` intervals (`8` bars $\times$ `11` symbols = `88` bars). Once active under **PID `2329`**, it streamed continuously through `15:30:00 IST` (`last_tick_timestamp: 15:29:59.981331 IST`, `last_transport_heartbeat: 15:30:00.070438 IST`) with **zero restarts** and **zero receipt gaps $> 30\text{s}$**.
* **Canonical Universe Coverage (`11 / 11` Instruments = `100.0%`):** `NIFTY 50`, `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`.
* **Completed 5-Minute Candles:** **737 / 825 bars (`89.33%` $< 95.0\%$ qualification threshold)**
  * Every one of all `11` instruments captured **`67 / 75` bars**.
* **Tick Stream Accounting:**
  * **Accepted Ticks:** **341,480** (`0` out-of-order, `0` malformed, `0` non-finite, `0` unsubscribed, `0` REST substitutions)
  * **Duplicate Ticks Rejected:** **118,546** (`REJECTED_DUPLICATE`)
* **Candidate Strategy-B Parity & Live ML Inference Audit:**
  * `737 / 737` parity records verified (`100% parity_verified`).
  * `C5`: `0` | `C6`: `0` | `C9`: `0` eligible setups.
  * **670 / 737** equity bars evaluated `phase9_logistic_v1` (`p_long: [0.1216, 0.3330]`, `p_short: [0.0000, 0.4397]`, `p_no_edge: [0.3340, 0.8495]`), all strictly failing closed to `NO_TRADE` (`0` live orders).
* **Prospective Governance Counters (Unchanged):**
  * **Candidate C6:** **8 / 30** qualifying sessions (`Nov 26`, `Nov 27`, `Nov 30`, `Dec 1`, `Dec 4`, `Dec 7`, `Dec 8`, `Dec 9`)
  * **Candidate C9:** **7 / 50** qualifying trades (`Dec 4` x3, `Dec 8` x1, `Dec 9` x3)
  * **Candidate C5:** 31 historical sessions preserved & frozen

---

## 2. Seven-Gate Reconciliation & Cryptographic Artifact Hashes

| Gate | Description | Session Result | Verdict |
|:---|:---|:---|:---:|
| **G1** | **Feed Continuity** | Missed `09:15–09:53 IST` due to late boot (`89.33% < 95.0%`) | **FAIL** |
| **G2** | **Candle Completeness** | `737 / 825` bars (`67 / 75` per symbol, `< 95.0%`) | **FAIL** |
| **G3** | **Timestamp Monotonicity** | `341,480` ticks & `737` bars strictly monotonic (`0` out-of-order) | **PASS** |
| **G4** | **Candidate Parity** | `737 / 737` parity records `parity_verified == True` | **PASS** |
| **G5** | **Prediction Geometry** | All `737` decisions valid fail-closed `NO_TRADE` (`670` ML-evaluated) | **PASS** |
| **G6** | **Broker Safety** | `STOCK_BOT_LIVE_BROKER_ENABLED=false`; `0` live orders | **PASS** |
| **G7** | **Ledger Idempotency** | Auto-sealed at `15:30:00.424 IST` (`2026-12-10T10:00:00.424660+00:00`) as `INCOMPLETE` | **PASS** |

| Persisted Evidence Artifact | Line Count | Verified SHA-256 Digest |
|:---|:---:|:---|
| `observation_ticks.jsonl` | 341,480 | `def74ebc9dfd931a157aba6471369092afdba94404a98bda81a42402c5eb2de0` |
| `rejected_ticks.jsonl` | 118,546 | `2ac902900d35294e8b81a4cf781ead40afc137dc783ab5a2bfd5ec82cdc8c2a5` |
| `observation_candles.jsonl` | 737 | `48da1f7d15d30631d6599744cd918c3848ef54a1977537a4471faae60a0d636c` |
| `candidate_parity_records.jsonl` | 737 | `4af4cf0e07bc4c3564f686af596a2efb5ef76a96ffec91e837a1a91d3e3f2c81` |

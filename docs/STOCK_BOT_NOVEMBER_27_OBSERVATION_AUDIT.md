# STOCK_BOT — NOVEMBER 27 OBSERVATION AUDIT REPORT (SECOND QUALIFYING FULL SESSION)
**Session ID:** `SESSION-20261127-STAGE-B`  
**Date:** Friday, November 27, 2026  
**Audit Timestamp:** `2026-11-27T17:08:30+05:30` (Post-Market Reconciliation Complete)  
**Governance Standard:** Zero-Fabrication, Strict Seven-Gate Independent Evidence Verification  
**Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Executive Summary & Final Reconciliation

### **Final Session Classification: `QUALIFIED` (Second Consecutive Full Qualifying Session)**
* **Scheduler & Uptime:** `stock-bot-scheduler.service` (PID `12098`) started at `08:56:14 IST`, streamed continuously from `09:15:00 IST` to `15:30:00 IST` (`28,328.9s` measurement window; `29,459.8s` daemon uptime) with **zero service restarts**, **zero receipt gaps $> 30\text{s}$**, and `stalled_loop_detected: false` post-market.
* **Canonical Universe Coverage (`11 / 11` Instruments = `100.0%`):** `NIFTY 50`, `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`.
* **Completed 5-Minute Candles:** **804 / 825 bars (`97.45%` $\ge 95.0\%$ qualification threshold)**
  * `NIFTY 50`: **74 / 75 bars** (`09:15–15:20`; `15:25` remained open in `forming_candles` at `15:30:00` market close).
  * Each of the 10 Equities: **73 / 75 bars** (`09:15–15:10` + `15:20`; `15:15` had zero genuine equity trades, and `15:25` remained in `forming_candles` at `15:30:00` close).
* **Tick Stream Accounting:**
  * **Accepted Ticks:** **377,235** (`0` out-of-order, `0` malformed, `0` unsubscribed, `0` REST substitutions)
  * **Duplicate Ticks Rejected:** **128,065** (`REJECTED_DUPLICATE`)
* **Empirical Latency Distribution (`N = 377,235`):**
  * Min: `15.60 ms` | P50 (Median): `401.30 ms` | P90: `968.54 ms` | P95: `1,108.93 ms` | P99: `1,395.37 ms` | Max: `9,463.74 ms`
  * Delayed (`>1000 ms`): `36,914` (`9.79%`) | Stale (`>3000 ms`): `480` (`0.13%`)
* **Live Phase 4.22 + `phase9_logistic_v1` ML Inference Audit:**
  * `804 / 804` parity records verified (`100% parity_verified`).
  * **529 / 804** equity bars after 21-bar warmup executed live causal `phase9_logistic_v1` inference (`LogisticOutcomeModel` + `FeaturePreprocessor` + `IsotonicProbabilityCalibrator`).
  * Observed live probability ranges: `p_long: [0.1262, 0.3303]`, `p_short: [0.0000, 0.4469]`, `p_no_edge: [0.3775, 0.6697]`.
  * Because all probabilities remained below the `0.50` directional conviction threshold, the decision engine strictly failed closed to `NO_TRADE` across all `804` evaluations.
* **Prospective Governance Counters:**
  * **Candidate C6:** **2 / 30** qualifying full prospective sessions (`SESSION-20261126-STAGE-B`, `SESSION-20261127-STAGE-B`).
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
| **G3** | **Timestamp Monotonicity** | `377,235` ticks & `804` bars strictly monotonic (`0` out-of-order) | **PASS** |
| **G4** | **Candidate Parity** | `804 / 804` parity records `parity_verified == True` | **PASS** |
| **G5** | **Prediction Geometry** | All `804` decisions valid fail-closed `NO_TRADE` (`529` ML-evaluated) | **PASS** |
| **G6** | **Broker Safety** | `STOCK_BOT_LIVE_BROKER_ENABLED=false`; `0` live orders | **PASS** |
| **G7** | **Ledger Idempotency** | Auto-sealed at `15:30:00.386 IST` with verified SHA-256 digests | **PASS** |

| Persisted Evidence Artifact | Line Count | Verified SHA-256 Digest |
|:---|:---:|:---|
| `observation_ticks.jsonl` | 377,235 | `dacafa6ebe7414053fe4ad4ee93c14706a16956cc5dcc2068ac9e4b19ae74430` |
| `rejected_ticks.jsonl` | 128,065 | `1ec8948dd8104d2cfc330c6101eeb2e59dafe538d9771cf9958c470c646bf48b` |
| `observation_candles.jsonl` | 804 | `8f8c1c11790fd8bc86ee574f6d80b019b0f10e42aeaa95513d2ab8831759d540` |
| `candidate_parity_records.jsonl` | 804 | `ef609290c23946c649ccca0e0588b494e8413b6fe3ae7395a4cdcc73e91ab9bb` |

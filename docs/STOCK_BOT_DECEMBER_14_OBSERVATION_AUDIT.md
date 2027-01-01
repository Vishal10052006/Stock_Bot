# STOCK_BOT — December 14, 2026 Prospective Observation Audit

**Session ID:** `SESSION-20261214-STAGE-B`  
**Date:** Monday, December 14, 2026  
**Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`, `live_broker_locked: true`, 0 live orders)  
**Qualification Status:** **`QUALIFIED`** (All 7 Gates Pass, `G1–G7`)

---

## 1. Executive Summary

- **Pre-Market & Continuity:** `stock-bot-scheduler.service` ran uninterrupted under **PID `2351`** from `09:15:01 IST` cleanly through post-market sealing at `15:30:00.890617 IST` (`PRE_MARKET_IMMEDIATE` check at `09:11:25 IST` passed `[READY]` with outbound IP `49.36.187.7`; PID `2351` later released flock cleanly at `16:22:11 IST`).
- **Universe & Bar Completeness:** Captured **803 / 825** five-minute OHLCV candles (**97.33%**) across **11 / 11** approved instruments (`100.0%` universe coverage; exact **73 completed bars per symbol**, `09:15` through `15:15 IST`, for `NIFTY 50`, `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, and `TCS`).
- **Tick Stream Integrity & Late-Session Gap Note:** Accepted **273,178** ticks (`64,272` `REJECTED_DUPLICATE`, `0` out-of-order/malformed/non-finite/unsubscribed/REST substitution; first tick `03:45:03.103418 UTC` / `09:15:03 IST`, last tick `09:59:59.917451 UTC` / `15:29:59 IST`). There was one **510.84s** (~8.5-minute) tick receipt gap from `15:18:32 IST` (`09:48:32.687586+00:00`) to `15:27:03 IST` (`09:57:03.526248+00:00`), skipping the `15:20:00 IST` candle (`73` vs `74` bars per symbol) before ticks resumed inside the `15:25:00 IST` forming bucket; overall completeness (**97.33%**) remained comfortably above the `95.0%` gate threshold.
- **Candidate & Governance Progress:** Generated **+1 qualifying session** for **Candidate C6** (**10 / 30**) and **+0 new prospective trades** for **Candidate C9** (**11 / 50**, as all `4` C5 signals were filtered by `C6_BEAR_TREND_VETO`).

---

## 2. Qualification Gate Assessment (`G1–G7`)

| Gate | Requirement | Observed Result | Status |
| :--- | :--- | :--- | :--- |
| **G1** | Pre-Market Readiness & Boot Timing | `check_premarket_readiness.py` passed `[READY]` (`PRE_MARKET_IMMEDIATE`, `09:11:25 IST`) | **PASS** |
| **G2** | Uninterrupted Continuous Stream | Single daemon **PID 2351** active start-to-close; `last_tick` `15:29:59.917451 IST` | **PASS** |
| **G3** | Complete Universe OHLCV Continuity | **803 / 825** bars (**97.33%**), **73** bars across all **11 / 11** symbols | **PASS** |
| **G4** | Strict Execution Lock & Safety | `STOCK_BOT_LIVE_BROKER_ENABLED=false`, `live_broker_locked=true`, `0` live orders | **PASS** |
| **G5** | Shadow Parity & Signal Accounting | **803 / 803** parity records (`parity_verified=True`); C5: 4, C6: 0, C9: 0 | **PASS** |
| **G6** | Post-Market Auto-Seal & Ledger Rollup | Sealed at `15:30:00.890617 IST`; ledger + `data/shadow/` synced | **PASS** |
| **G7** | Clean Runtime & Post-Market Release | Clean session completion and lock release at `16:22:11 IST` | **PASS** |

---

## 3. Tick Ingestion & Latency Telemetry

- **Accepted Ticks:** `273,178`
- **Rejected Ticks:** `64,272` (`REJECTED_DUPLICATE: 64,272`)
- **Latency Distribution (`273,178` tick samples):**
  - `min`: `33.7 ms`
  - `median`: `578.55 ms`
  - `p90`: `1,081.0 ms`
  - `p95`: `1,286.11 ms`
  - `p99`: `2,390.99 ms`
  - `max`: `16,674.43 ms`
  - Exceeding `500 ms`: `53.01%` | Exceeding `1000 ms`: `12.17%` (`33,240` ticks)
- **Forming `15:25:00` Candle Check:** Preserved in `recovery_state.json` across all 11 symbols as of `09:59:47.293686 UTC` (`accepted_ticks_count: 273,000` checkpoint).

---

## 4. Candidate Signal Accounting & Production ML Summary

### 4.1 Strategy-B Candidate Parity (`803 / 803` verified)
- **Candidate C5:** `4` eligible signals (`799` rejected) — vetoed by `C6_BEAR_TREND_VETO` in C6 and C9:
  - `2026-12-14T12:00:00+05:30` | `HDFCBANK` | `SHORT` | Entry `866.15` | SL `871.13` | TP `856.19` | `nifty_return_pct: -0.63` (`C6_BEAR_TREND_VETO`)
  - `2026-12-14T12:05:00+05:30` | `BHARTIARTL` | `SHORT` | Entry `1995.9` | SL `2009.42` | TP `1968.86` | `nifty_return_pct: -0.69` (`C6_BEAR_TREND_VETO`)
  - `2026-12-14T13:45:00+05:30` | `BHARTIARTL` | `LONG` | Entry `2007.5` | SL `1996.77` | TP `2028.96` | `nifty_return_pct: -0.52` (`C6_BEAR_TREND_VETO`)
  - `2026-12-14T13:50:00+05:30` | `BHARTIARTL` | `LONG` | Entry `2009.3` | SL `1996.77` | TP `2034.36` | `nifty_return_pct: -0.55` (`C6_BEAR_TREND_VETO`)
- **Candidate C6:** `0` eligible signals (`803` non-eligible).
- **Candidate C9:** `0` eligible signals (`803` non-eligible).

### 4.2 Production Champion & ML Evaluations
- **Decision Breakdown (`803` total):** `803 NO_TRADE`, `0` actionable (`is_actionable: False` across all 803).
- **ML Probability Envelope (`803` evaluations):** `p_long: 0.1305 .. 0.333`, `p_short: 0.19 .. 0.4397`, `p_no_edge: 0.334 .. 0.5813`.

---

## 5. Evidence Sealing & Artifact Digests

- **Ledger Qualification (`paper/sessions/session_evidence_ledger.jsonl`):**
  - `qualification_status`: `QUALIFIED` (`"QUALIFIED: Full observation reconciled (803/825 bars, 97.3%); zero live broker orders."`)
  - `evaluated_at`: `2026-12-14T10:00:00.890617+00:00` (`15:30:00.890617 IST`)
  - `risk_approvals_count`: `0` | `risk_rejections_count`: `0` | `paper_lifecycle_events_count`: `4`
- **Shadow Sync:**
  - `data/shadow/c9_shadow_ledger.json`: `updated_at: "2026-12-14T15:30:00.077931+05:30"`, `prospective_session_count: 6`, `prospective_trade_count: 11`
  - `data/shadow/shadow_observation_registry.json`: synced `SESSION-20261214-STAGE-B` as `HEALTHY_OHLCV_VERIFIED`, `trade_counts: {"C5": 4, "C6": 0, "C9": 0}`
- **SHA-256 Digests (`.stock_bot_runtime/production_observation/SESSION-20261214-STAGE-B/`):**
  - `observation_ticks.jsonl`: `1526df23e3d5c5344cefa9e44473400368d7311d5c6f2d81bb327694f9feb57d`
  - `rejected_ticks.jsonl`: `de89811a1c2d10477c67ef7c45b1a34831a92b5ee84db56570a5ef45d6aa86e1`
  - `observation_candles.jsonl`: `48273231f3514adbd13394856d35c37478fc9a4c764eba46f4daaaf4144377b3`
  - `candidate_parity_records.jsonl`: `365746cc03657af93fbfba1a2d7b550bbd977e7fbbf2d9756e08b9d24eb06104`
  - `canonical_decisions.jsonl`: `874a9334fbc9c58232c45e5d6930b668eb1e428a7cf9613eb033728630fb5cd8`
  - `recovery_state.json`: `66c976c39042193198f6f6d74878b3671866d1b3239b21d507a1f4de5414b48d`

---

## 6. Updated Prospective Governance Counters

- **Candidate C6 Challenger Progress:** **10 / 30 prospective sessions**
- **Candidate C9 Experimental Progress:** **11 / 50 prospective trades**
- **Next Scheduled Trading Session:** **Tuesday, December 15, 2026 (`SESSION-20261215-STAGE-B`, `09:15 IST`)** — scheduler currently active in `PRE_MARKET` `STANDBY` under **PID `2323`**.

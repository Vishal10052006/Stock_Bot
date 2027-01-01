# STOCK_BOT — December 16, 2026 Prospective Observation Audit

**Session ID:** `SESSION-20261216-STAGE-B`  
**Date:** Wednesday, December 16, 2026  
**Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`, `live_broker_locked: true`, 0 live orders)  
**Qualification Status:** **`QUALIFIED`** (All 7 Gates Pass, `G1–G7`)

---

## 1. Executive Summary

- **Pre-Market & Continuity:** `stock-bot-scheduler.service` ran uninterrupted under **PID `2338`** from `09:05:32 IST` through clean post-market auto-sealing at `15:30:00.456761 IST` and clean lock release at `16:17:51 IST`.
- **Universe & Bar Completeness:** Captured **814 / 825** five-minute OHLCV candles (**98.67%**) across **11 / 11** approved instruments (`100.0%` universe coverage; exact **74 completed bars per symbol**, `09:15:00` through `15:20:00 IST`, for `NIFTY 50`, `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, and `TCS`).
- **Tick Stream Integrity:** Accepted **377,060** ticks (`03:45:07.793286 UTC` / `09:15:07 IST` through `10:00:00.014333 UTC` / `15:30:00 IST`) with one minor `30.45s` pause (`14:03:55–14:04:26 IST`, `0` missed candles). Rejected `133,052` duplicate ticks (`REJECTED_DUPLICATE: 133,052`, `0` out-of-order/malformed/non-finite/unsubscribed/REST substitution). Latency improved back to healthy baseline (`median: 319.98 ms`, `p95: 1,008.4 ms`).
- **Candidate & Governance Progress:** Generated **+1 qualifying session** for **Candidate C6** (**12 / 30**) and **+0 new prospective trades** for **Candidate C9** (**11 / 50**; quiet signal day with `0` Strategy-B candidate triggers across C5/C6/C9 and `0` blocked/actionable ML signals).

---

## 2. Qualification Gate Assessment (`G1–G7`)

| Gate | Requirement | Observed Result | Status |
| :--- | :--- | :--- | :--- |
| **G1** | Pre-Market Readiness & Boot Timing | Daemon **PID 2338** acquired lock cleanly at `09:05:32 IST` before `09:15` open | **PASS** |
| **G2** | Uninterrupted Continuous Stream | Single daemon **PID 2338** active start-to-close; 1 minor `30.45s` pause, `last_tick` `15:30:00 IST` | **PASS** |
| **G3** | Complete Universe OHLCV Continuity | **814 / 825** bars (**98.67%**), **74** bars across all **11 / 11** symbols | **PASS** |
| **G4** | Strict Execution Lock & Safety | `STOCK_BOT_LIVE_BROKER_ENABLED=false`, `live_broker_locked=true`, `0` live orders | **PASS** |
| **G5** | Shadow Parity & Signal Accounting | **814 / 814** parity records (`parity_verified=True`); C5: 0, C6: 0, C9: 0 | **PASS** |
| **G6** | Post-Market Auto-Seal & Ledger Rollup | Sealed at `15:30:00.456761 IST`; ledger + `data/shadow/` synced | **PASS** |
| **G7** | Clean Runtime & Post-Market Release | Clean lock release at `16:17:51 IST` | **PASS** |

---

## 3. Tick Ingestion & Latency Telemetry

- **Accepted Ticks:** `377,060`
- **Rejected Ticks:** `133,052` (`REJECTED_DUPLICATE: 133,052`)
- **Latency Distribution (`377,060` tick samples):**
  - `min`: `17.74 ms`
  - `median`: `319.98 ms`
  - `p90`: `905.61 ms`
  - `p95`: `1,008.4 ms`
  - `p99`: `1,442.23 ms`
  - `max`: `30,550.78 ms`
  - Exceeding `500 ms`: `34.77%` | Exceeding `1000 ms`: `6.59%` (`24,850` ticks)

---

## 4. Candidate Signal Accounting & Production ML Summary

### 4.1 Strategy-B Candidate Parity (`814 / 814` verified)
- **Candidate C5 / C6 / C9:** `0` eligible signals generated across the session (`814` non-eligible across each candidate).

### 4.2 Production Champion & ML Evaluations
- **Decision Breakdown (`814` total):** `814 NO_TRADE`, `0` blocked, `0` actionable (`is_actionable: False` across all 814).
- **ML Probability Envelope (`814` evaluations):** `p_long: 0.1185 .. 0.333`, `p_short: 0.1757 .. 0.4469`, `p_no_edge: 0.334 .. 0.6792`.

---

## 5. Evidence Sealing & Artifact Digests

- **Ledger Qualification (`paper/sessions/session_evidence_ledger.jsonl`):**
  - `qualification_status`: `QUALIFIED` (`"QUALIFIED: Full observation reconciled (814/825 bars, 98.7%); zero live broker orders."`)
  - `evaluated_at`: `2026-12-16T10:00:00.456761+00:00` (`15:30:00.456761 IST`)
  - `risk_approvals_count`: `0` | `risk_rejections_count`: `0` | `paper_lifecycle_events_count`: `0`
- **Shadow Sync:**
  - `data/shadow/c9_shadow_ledger.json`: `updated_at: "2026-12-16T15:30:00.068588+05:30"`, `prospective_session_count: 8`, `prospective_trade_count: 11`
  - `data/shadow/shadow_observation_registry.json`: synced `SESSION-20261216-STAGE-B` as `HEALTHY_OHLCV_VERIFIED`, `trade_counts: {"C5": 0, "C6": 0, "C9": 0}`
- **SHA-256 Digests (`.stock_bot_runtime/production_observation/SESSION-20261216-STAGE-B/`):**
  - `observation_ticks.jsonl`: `b49b1a79a6c17a5f26fec8a10234891b324bf7bafe9252427c4599bdae215ecc`
  - `rejected_ticks.jsonl`: `63002765d34f783c8a6067a6840285df03b7557cf5880209530024816458ab5a`
  - `observation_candles.jsonl`: `57470b7020e75cf7a594f3c8518bacda4c5d65ba1ace4f2d599c8401456390fa`
  - `candidate_parity_records.jsonl`: `ebb5e0f50ec44b15d5bb1859594f6c7f992f4f4afaf17dc70b8ba596d317ab12`
  - `canonical_decisions.jsonl`: `e2d2ba3ae8440851140b037284908de1d32a19e24518118385f4032443eeeaf9`
  - `recovery_state.json`: `d695ea86096c7b3140cce162319f1bd89de85dfa81cacdf6c8607f2915ccecf9`

---

## 6. Updated Prospective Governance Counters

- **Candidate C6 Challenger Progress:** **12 / 30 prospective sessions**
- **Candidate C9 Experimental Progress:** **11 / 50 prospective trades**
- **Next Scheduled Trading Session:** **Thursday, December 17, 2026 (`SESSION-20261217-STAGE-B`, `09:15 IST`)** — scheduler currently active under **PID `2137`**.

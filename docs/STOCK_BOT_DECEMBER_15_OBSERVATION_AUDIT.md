# STOCK_BOT — December 15, 2026 Prospective Observation Audit

**Session ID:** `SESSION-20261215-STAGE-B`  
**Date:** Tuesday, December 15, 2026  
**Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`, `live_broker_locked: true`, 0 live orders)  
**Qualification Status:** **`QUALIFIED`** (All 7 Gates Pass, `G1–G7`)

---

## 1. Executive Summary

- **Pre-Market & Continuity:** `stock-bot-scheduler.service` ran uninterrupted under **PID `2323`** from `08:34:14 IST` (`check_premarket_readiness.py` at `09:14:19 IST` passed `[READY]` with outbound IP `49.36.187.7`) through clean post-market auto-sealing at `15:30:00.550929 IST` and lock release at `17:30:38 IST`.
- **Universe & Bar Completeness:** Captured **814 / 825** five-minute OHLCV candles (**98.67%**) across **11 / 11** approved instruments (`100.0%` universe coverage; exact **74 completed bars per symbol**, `09:15:00` through `15:20:00 IST`, for `NIFTY 50`, `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, and `TCS`).
- **Tick Stream Integrity:** Accepted **347,347** ticks (`03:45:06.839361 UTC` / `09:15:06 IST` through `10:00:00.003931 UTC` / `15:30:00 IST`) with **zero gaps > 30s**. Rejected `89,823` ticks (`89,817` `REJECTED_DUPLICATE`, `6` `REJECTED_OUT_OF_ORDER`, `0` malformed/non-finite/unsubscribed/REST substitution).
- **Candidate & Governance Progress:** Generated **+1 qualifying session** for **Candidate C6** (**11 / 30**) and **+0 new prospective trades** for **Candidate C9** (**11 / 50**; quiet signal day with `0` Strategy-B candidate triggers across C5/C6/C9).

---

## 2. Qualification Gate Assessment (`G1–G7`)

| Gate | Requirement | Observed Result | Status |
| :--- | :--- | :--- | :--- |
| **G1** | Pre-Market Readiness & Boot Timing | `check_premarket_readiness.py` passed `[READY]` (`PRE_MARKET_IMMEDIATE`, `09:14:19 IST`) | **PASS** |
| **G2** | Uninterrupted Continuous Stream | Single daemon **PID 2323** active start-to-close; `0` gaps >30s; `last_tick` `15:30:00 IST` | **PASS** |
| **G3** | Complete Universe OHLCV Continuity | **814 / 825** bars (**98.67%**), **74** bars across all **11 / 11** symbols | **PASS** |
| **G4** | Strict Execution Lock & Safety | `STOCK_BOT_LIVE_BROKER_ENABLED=false`, `live_broker_locked=true`, `0` live orders | **PASS** |
| **G5** | Shadow Parity & Signal Accounting | **814 / 814** parity records (`parity_verified=True`); C5: 0, C6: 0, C9: 0 | **PASS** |
| **G6** | Post-Market Auto-Seal & Ledger Rollup | Sealed at `15:30:00.550929 IST`; ledger + `data/shadow/` synced | **PASS** |
| **G7** | Clean Runtime & Post-Market Release | Clean lock release at `17:30:38 IST` | **PASS** |

---

## 3. Tick Ingestion & Latency Telemetry

- **Accepted Ticks:** `347,347`
- **Rejected Ticks:** `89,823` (`REJECTED_DUPLICATE: 89,817`, `REJECTED_OUT_OF_ORDER: 6`)
- **Latency Distribution (`347,347` tick samples):**
  - `min`: `30.36 ms`
  - `median`: `519.49 ms`
  - `p90`: `1,090.65 ms`
  - `p95`: `1,139.41 ms`
  - `p99`: `2,004.5 ms`
  - `max`: `8,602.52 ms`
  - Exceeding `500 ms`: `54.02%` | Exceeding `1000 ms`: `15.19%` (`52,768` ticks)

---

## 4. Candidate Signal Accounting & Production ML Summary

### 4.1 Strategy-B Candidate Parity (`814 / 814` verified)
- **Candidate C5 / C6 / C9:** `0` eligible signals generated across the session (`814` non-eligible across each candidate).

### 4.2 Production Champion & ML Evaluations
- **Decision Breakdown (`814` total):** `811 NO_TRADE`, `3 BLOCKED` (`SHORT`), `0` actionable (`is_actionable: False` across all 814).
- **ML Probability Envelope (`814` evaluations):** `p_long: 0.1046 .. 0.3535`, `p_short: 0.1703 .. 0.7308`, `p_no_edge: 0.0945 .. 0.6096`.
- **3 Blocked `SHORT` Signals (`LT`):**
  - `2026-12-15T13:10:00+05:30` | `LT` | `SHORT` | `p_short=0.5466` | Blocked: obstacle clearance `0.42R` < `1.50R` threshold
  - `2026-12-15T13:20:00+05:30` | `LT` | `SHORT` | `p_short=0.7308` | Blocked: obstacle clearance `0.53R` < `1.50R` threshold
  - `2026-12-15T15:15:00+05:30` | `LT` | `SHORT` | `p_short=0.5520` | Blocked: price testing support zone `[4236.51 – 4262.19]`

---

## 5. Evidence Sealing & Artifact Digests

- **Ledger Qualification (`paper/sessions/session_evidence_ledger.jsonl`):**
  - `qualification_status`: `QUALIFIED` (`"QUALIFIED: Full observation reconciled (814/825 bars, 98.7%); zero live broker orders."`)
  - `evaluated_at`: `2026-12-15T10:00:00.550929+00:00` (`15:30:00.550929 IST`)
  - `risk_approvals_count`: `0` | `risk_rejections_count`: `3` | `paper_lifecycle_events_count`: `0`
- **Shadow Sync:**
  - `data/shadow/c9_shadow_ledger.json`: `updated_at: "2026-12-15T15:30:00.054746+05:30"`, `prospective_session_count: 7`, `prospective_trade_count: 11`
  - `data/shadow/shadow_observation_registry.json`: synced `SESSION-20261215-STAGE-B` as `HEALTHY_OHLCV_VERIFIED`, `trade_counts: {"C5": 0, "C6": 0, "C9": 0}`
- **SHA-256 Digests (`.stock_bot_runtime/production_observation/SESSION-20261215-STAGE-B/`):**
  - `observation_ticks.jsonl`: `88882e4bba940a032c4ab1c81a9b38fa23e87eb16aeb6475a4b0df60f05b6f30`
  - `rejected_ticks.jsonl`: `de89b2ec63fae3ebd45d2bf452f4a316ffa4dbb84bd6dc22d92005bb9194b92c`
  - `observation_candles.jsonl`: `7238ea24bd8ef39aebbd82fe9b928b8a68292e66b2f03e1c4ef5db13d10091b3`
  - `candidate_parity_records.jsonl`: `f194e66a83184c5b50304594381661609fbe8f9714882340f71abc970b3111f4`
  - `canonical_decisions.jsonl`: `29b0d95d3a6203fff9f4123c9e2959e2c229868cdbdd980132947e79f74e976d`
  - `recovery_state.json`: `f1a6c068ad85c2a929273e6f8af0d7b4dcb3c5b4f235f0eb012502421ca799b8`

---

## 6. Updated Prospective Governance Counters

- **Candidate C6 Challenger Progress:** **11 / 30 prospective sessions**
- **Candidate C9 Experimental Progress:** **11 / 50 prospective trades**
- **Next Scheduled Trading Session:** **Wednesday, December 16, 2026 (`SESSION-20261216-STAGE-B`, `09:15 IST`)** — scheduler currently active under **PID `2338`**.

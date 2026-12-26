# STOCK_BOT — December 17, 2026 Prospective Observation Audit

**Session ID:** `SESSION-20261217-STAGE-B`  
**Date:** Thursday, December 17, 2026  
**Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`, `live_broker_locked: true`, 0 live orders)  
**Qualification Status:** **`QUALIFIED`** (All 7 Gates Pass, `G1–G7`)

---

## 1. Executive Summary

- **Pre-Market & Continuity:** `stock-bot-scheduler.service` ran uninterrupted under **PID `2137`** from `09:11:42 IST` (`check_premarket_readiness.py` passed `[READY]` at `09:15:22 IST` with outbound IP `49.36.187.7`) through post-market auto-sealing at `15:30:00.728659 IST` and clean lock release at `16:38:09 IST`.
- **Universe & Bar Completeness:** Captured **803 / 825** five-minute OHLCV candles (**97.33%**) across **11 / 11** approved instruments (`100.0%` universe coverage; exact **73 completed bars per symbol**, `09:15:00` through `15:20:00 IST`, for `NIFTY 50`, `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, and `TCS`).
- **Tick Stream Integrity & Afternoon Gap Note:** Accepted **363,986** ticks (`03:45:07.732328 UTC` / `09:15:07 IST` through `10:00:00.066428 UTC` / `15:30:00 IST`). Rejected `135,396` duplicate ticks (`REJECTED_DUPLICATE: 135,396`, `0` out-of-order/malformed/non-finite/unsubscribed/REST substitution). Two tick receipt gaps >30s occurred (`14:45:12–14:46:16 IST` = `64.08s`; `14:46:29–14:55:50 IST` = `560.8s`), skipping the `14:50:00 IST` candle (`73` vs `74` bars per symbol) while preserving **97.33%** completeness above the `95.0%` gate threshold.
- **Candidate & Governance Progress:** Generated **+1 qualifying session** for **Candidate C6** (**13 / 30**) and **+1 new prospective trade** (`BHARTIARTL LONG` at `12:00 IST`) for **Candidate C9** (**12 / 50**).

---

## 2. Qualification Gate Assessment (`G1–G7`)

| Gate | Requirement | Observed Result | Status |
| :--- | :--- | :--- | :--- |
| **G1** | Pre-Market Readiness & Boot Timing | Daemon **PID 2137** active at `09:11:42 IST`; `check_premarket_readiness.py` passed `[READY]` | **PASS** |
| **G2** | Uninterrupted Continuous Stream | Single daemon **PID 2137** active start-to-close; `last_tick` `15:30:00.066428 IST` | **PASS** |
| **G3** | Complete Universe OHLCV Continuity | **803 / 825** bars (**97.33%**), **73** bars across all **11 / 11** symbols | **PASS** |
| **G4** | Strict Execution Lock & Safety | `STOCK_BOT_LIVE_BROKER_ENABLED=false`, `live_broker_locked=true`, `0` live orders | **PASS** |
| **G5** | Shadow Parity & Signal Accounting | **803 / 803** parity records (`parity_verified=True`); C5: 1, C6: 1, C9: 1 | **PASS** |
| **G6** | Post-Market Auto-Seal & Ledger Rollup | Sealed at `15:30:00.728659 IST`; ledger + `data/shadow/` synced | **PASS** |
| **G7** | Clean Runtime & Post-Market Release | Clean lock release at `16:38:09 IST` | **PASS** |

---

## 3. Tick Ingestion & Latency Telemetry

- **Accepted Ticks:** `363,986`
- **Rejected Ticks:** `135,396` (`REJECTED_DUPLICATE: 135,396`)
- **Latency Distribution (`363,986` tick samples):**
  - `min`: `27.38 ms`
  - `median`: `371.06 ms`
  - `p90`: `924.54 ms`
  - `p95`: `1,025.05 ms`
  - `p99`: `1,566.09 ms`
  - `max`: `15,676.94 ms`
  - Exceeding `500 ms`: `38.22%` | Exceeding `1000 ms`: `6.77%` (`24,629` ticks)

---

## 4. Candidate Signal Accounting & Production ML Summary

### 4.1 Strategy-B Candidate Parity (`803 / 803` verified)
- **Candidate C5 / C6 / C9:** **1** eligible signal triggered identically across all three candidates and recorded in `data/shadow/c9_shadow_ledger.json`:

| Timestamp (IST) | Symbol | Direction | Entry | Stop Loss | Target | `risk_reward` | `obstacle_clearance_r` |
| :--- | :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| `2026-12-17T12:00:00+05:30` | `BHARTIARTL` | `LONG` | `2032.3` | `2021.09` | `2054.72` | `2.0` | `None` |

### 4.2 Production Champion & ML Evaluations
- **Decision Breakdown (`803` total):** `802 NO_TRADE`, `1 BLOCKED` (`SHORT`), `0` actionable (`is_actionable: False` across all 803).
- **ML Probability Envelope (`803` evaluations):** `p_long: 0.1262 .. 0.333`, `p_short: 0.0 .. 0.8027`, `p_no_edge: 0.0 .. 0.8495`.
- **1 Blocked `SHORT` Signal:** `2026-12-17T14:35:00+05:30` | `ITC` | `SHORT` | `p_short=0.8027`, `p_long=0.1973` | Blocked: available obstacle clearance `0.72R` < `1.50R` threshold.

---

## 5. Evidence Sealing & Artifact Digests

- **Ledger Qualification (`paper/sessions/session_evidence_ledger.jsonl`):**
  - `qualification_status`: `QUALIFIED` (`"QUALIFIED: Full observation reconciled (803/825 bars, 97.3%); zero live broker orders."`)
  - `evaluated_at`: `2026-12-17T10:00:00.728659+00:00` (`15:30:00.728659 IST`)
  - `risk_approvals_count`: `1` | `risk_rejections_count`: `1` | `paper_lifecycle_events_count`: `3`
- **Shadow Sync:**
  - `data/shadow/c9_shadow_ledger.json`: `updated_at: "2026-12-17T15:30:00.131792+05:30"`, `prospective_session_count: 9`, `prospective_trade_count: 12`
  - `data/shadow/shadow_observation_registry.json`: synced `SESSION-20261217-STAGE-B` as `HEALTHY_OHLCV_VERIFIED`, `trade_counts: {"C5": 1, "C6": 1, "C9": 1}`
- **SHA-256 Digests (`.stock_bot_runtime/production_observation/SESSION-20261217-STAGE-B/`):**
  - `observation_ticks.jsonl`: `a9406e81b4b8f2591aa6d5164e7e8c05c6b24695bee959b5df77c2ad0db8ed16`
  - `rejected_ticks.jsonl`: `a9b5c740f3376cd816a75d78d4c0fada411449cedd5f73b258752380b47c3129`
  - `observation_candles.jsonl`: `19a001c965c45d7a0fbee30701ac50b9d842cb5405380b2c1db2e6d9fceb8dc4`
  - `candidate_parity_records.jsonl`: `e7c0484b195cf94ee33cbe9f6c00699698e71c8dfce3b71ed2f56b98f29b0f95`
  - `canonical_decisions.jsonl`: `2c818da2a4ea61442ecc6b8c5a7cf58543037d397ee7407160917e17538917ea`
  - `recovery_state.json`: `4a6c4fefc0b012c572f0b04c2904d222455a001f501b3d5c66c5077c3026d2b3`

---

## 6. Updated Prospective Governance Counters

- **Candidate C6 Challenger Progress:** **13 / 30 prospective sessions**
- **Candidate C9 Experimental Progress:** **12 / 50 prospective trades**
- **Next Scheduled Trading Session:** **Friday, December 18, 2026 (`SESSION-20261218-STAGE-B`, `09:15 IST`)** — scheduler currently active in `PRE_MARKET` `STANDBY` under **PID `2159`**.

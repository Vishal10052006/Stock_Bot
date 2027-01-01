# STOCK_BOT — December 11, 2026 Prospective Observation Audit

**Session ID:** `SESSION-20261211-STAGE-B`  
**Date:** Friday, December 11, 2026  
**Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`, `live_broker_locked: true`, 0 live orders)  
**Qualification Status:** **`QUALIFIED`** (All 7 Gates Pass, `G1–G7`)

---

## 1. Executive Summary

- **Pre-Market & Continuity:** `stock-bot-scheduler.service` ran uninterrupted under **PID `2329`** through the entire Friday session (`PRE_MARKET_IMMEDIATE` check at `09:07:25 IST` passed `[READY]` with outbound IP `49.36.187.7`), sealing cleanly at `15:30:00.688035 IST` (`uptime_seconds: 81,104.6` as of `17:05:17 IST`, `memory_rss_mb: 79.09`, `stalled_loop_detected: false`).
- **Universe & Bar Completeness:** Captured **814 / 825** five-minute OHLCV candles (**98.67%**) across **11 / 11** approved instruments (`100.0%` universe coverage; exact **74 bars per symbol** for `NIFTY 50`, `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, and `TCS`).
- **Tick Stream Integrity & Latency Note:** Accepted **396,459** ticks (`133,472` `REJECTED_DUPLICATE`, `0` out-of-order, `0` malformed, `0` non-finite, `0` unsubscribed, `0` REST substitution; `last_tick_timestamp: 2026-12-11T15:29:59.958608+05:30`). Two brief tick receipt gaps exceeded 30s (`09:46:03–09:47:07 IST` = `63.77s`, `11:54:26–11:54:56 IST` = `30.34s`) with **zero missed candles**. Tail latency was elevated compared to prior sessions (`p90: 1,483.73 ms`, `p95: 3,528.18 ms`, `p99: 11,621.33 ms`, `max: 31,183.42 ms`; `delayed_ticks_count: 68,278` / `17.22% > 1000ms`), without impacting `COMMITTED_OK` persistence or bar completeness.
- **Candidate & Governance Progress:** Generated **+1 qualifying session** for **Candidate C6** (**9 / 30**) and **+4 new prospective trades** (`BHARTIARTL LONG`) for **Candidate C9** (**11 / 50**).

---

## 2. Qualification Gate Assessment (`G1–G7`)

| Gate | Requirement | Observed Result | Status |
| :--- | :--- | :--- | :--- |
| **G1** | Pre-Market Readiness & Boot Timing | `check_premarket_readiness.py` passed `[READY]` (`PRE_MARKET_IMMEDIATE`, `09:07:25 IST`) | **PASS** |
| **G2** | Uninterrupted Continuous Stream | Single daemon **PID 2329** active start-to-close; `last_tick` `15:29:59.958608 IST` | **PASS** |
| **G3** | Complete Universe OHLCV Continuity | **814 / 825** bars (**98.67%**), **74** bars across all **11 / 11** symbols | **PASS** |
| **G4** | Strict Execution Lock & Safety | `STOCK_BOT_LIVE_BROKER_ENABLED=false`, `live_broker_locked=true`, `0` live orders | **PASS** |
| **G5** | Shadow Parity & Signal Accounting | **814 / 814** parity records (`parity_verified=True`); C5: 7, C6: 7, C9: 4 | **PASS** |
| **G6** | Post-Market Auto-Seal & Ledger Rollup | Sealed at `15:30:00.688035 IST`; ledger + `data/shadow/` synced (`COMMITTED_OK`) | **PASS** |
| **G7** | Clean Runtime & Next-Day Standby | Transitioned to `COMPLETED` / `STANDBY`; queued for `SESSION-20261214-STAGE-B` | **PASS** |

---

## 3. Tick Ingestion, Latency & Runtime Telemetry

- **Accepted Ticks:** `396,459` (`raw_accepted_tick_count: 396,459`)
- **Rejected Ticks:** `133,472` (`REJECTED_DUPLICATE: 133,472`; all other rejection counters `0`)
- **Latency Distribution (`numpy.percentile`, `sample_size: 396,459`, `measurement_window_seconds: 28,213.4`, `missing_timestamp_count: 0`):**
  - `min`: `20.08 ms`
  - `median`: `429.46 ms`
  - `p90`: `1,483.73 ms`
  - `p95`: `3,528.18 ms`
  - `p99`: `11,621.33 ms`
  - `max`: `31,183.42 ms`
  - Exceeding `500 ms`: `45.3%` | Exceeding `1000 ms`: `17.22%` (`delayed_ticks_count: 68,278`, `stale_ticks_count: 22,864`)
- **Runtime Health:** `database_status: COMMITTED_OK`, `stalled_loop_detected: false`, `stalled_seconds: 0.0`, `memory_rss_mb: 79.09`.

---

## 4. Candidate Signal Accounting & Production ML Summary

### 4.1 Strategy-B Candidate Parity (`814 / 814` verified)
- **Candidate C5:** `7` eligible signals (`807` rejected) — all `BHARTIARTL LONG` (`12:25`, `12:30`, `12:35`, `12:45`, `14:00`, `14:05`, `14:10 IST`).
- **Candidate C6:** `7` eligible signals (`807` rejected) — all `7` signals passed the NIFTY regime gate.
- **Candidate C9:** `4` eligible signals (`810` rejected) — `14:00`, `14:05`, `14:10 IST` filtered by `C9_TIMING_VETO`. The **4 qualifying C9 trades** recorded in `data/shadow/c9_shadow_ledger.json` are:

| Timestamp (IST) | Symbol | Direction | Entry | Stop Loss | Target | `obstacle_clearance_r` |
| :--- | :--- | :--- | ---: | ---: | ---: | :--- |
| `2026-12-11T12:25:00+05:30` | `BHARTIARTL` | `LONG` | `2006.0` | `1992.38` | `2033.24` | `None` |
| `2026-12-11T12:30:00+05:30` | `BHARTIARTL` | `LONG` | `2007.5` | `1992.38` | `2037.74` | `None` |
| `2026-12-11T12:35:00+05:30` | `BHARTIARTL` | `LONG` | `2010.7` | `1992.95` | `2046.2` | `None` |
| `2026-12-11T12:45:00+05:30` | `BHARTIARTL` | `LONG` | `2016.0` | `1993.7` | `2060.6` | `None` |

### 4.2 Production Champion & ML Evaluations
- **Decision Breakdown (`814` total):** `802 NO_TRADE`, `12 BLOCKED` (`SHORT`), `0` actionable (`ml_decision_accounting: actionable_count=0, blocked_count=0`).
- **ML Probability Envelope (`740` evaluations):** `p_long: 0.0 .. 0.333`, `p_short: 0.1788 .. 0.7216`, `p_no_edge: 0.1758 .. 0.627`.
- **12 Blocked `SHORT` Signals:** `HDFCBANK` (`12:45`, `13:05`), `ICICIBANK` (`12:45`, `12:50`, `13:00`, `14:15`), `AXISBANK` (`12:50`, `13:00`), `ITC` (`13:00`), `BHARTIARTL` (`13:10`), `LT` (`13:10`, `13:25`, peak `p_short=0.7216`) — blocked by `ENTRY_BLOCKED_BY_OBSTACLE` or `ENTRY_BLOCKED_BY_SUPPORT`.

---

## 5. Evidence Sealing & Artifact Digests

- **Ledger Qualification (`paper/sessions/session_evidence_ledger.jsonl`):**
  - `qualification_status`: `QUALIFIED` (`"QUALIFIED: Full observation reconciled (814/825 bars, 98.7%); zero live broker orders."`)
  - `evaluated_at`: `2026-12-11T10:00:00.688035+00:00` (`15:30:00.688035 IST`)
  - `risk_approvals_count`: `4` | `risk_rejections_count`: `12` | `paper_lifecycle_events_count`: `18`
- **Shadow Sync:**
  - `data/shadow/c9_shadow_ledger.json`: `updated_at: "2026-12-11T15:30:00.194847+05:30"`, `prospective_session_count: 5`, `prospective_trade_count: 11`
  - `data/shadow/shadow_observation_registry.json`: synced as `PROSPECTIVE_VALID_SESSION`, `HEALTHY_OHLCV_VERIFIED`, `trade_counts: {"C5": 7, "C6": 7, "C9": 4}`
- **SHA-256 Digests (`.stock_bot_runtime/production_observation/SESSION-20261211-STAGE-B/`):**
  - `observation_ticks.jsonl`: `fc1345562d3b3734c426ca523c28f9e057289d66c8d9971c8e0b7b5ef96be505`
  - `rejected_ticks.jsonl`: `6551957b5fb5082da74f095c28c9b992d65539edadf5aac3c1cbab58f0c1e67b`
  - `observation_candles.jsonl`: `1f0f712b32cd7474de05403e9d96e4fc3aea2459cd1f565e9e5e88cbfba2c27a`
  - `candidate_parity_records.jsonl`: `8b39945ec155e7e501a0952f31edf5c088d3a84d884aa00c6dfcfbd6383b5ed1`

---

## 6. Updated Prospective Governance Counters

- **Candidate C6 Challenger Progress:** **9 / 30 prospective sessions**
- **Candidate C9 Experimental Progress:** **11 / 50 prospective trades**
- **Next Scheduled Trading Session:** **Monday, December 14, 2026 (`SESSION-20261214-STAGE-B`, `09:15 IST`)** — weekend follows (`Dec 12–13`). Mature **Block 6 (`2026-11-27` to `2026-12-04`)** remains available for settlement when desired.

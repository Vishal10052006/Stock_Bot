# STOCK_BOT — NOVEMBER 25 OBSERVATION AUDIT REPORT (POST-MARKET CLOSE)
**Session ID:** `SESSION-20261125-STAGE-B`  
**Date:** Wednesday, November 25, 2026  
**Audit Timestamp:** `2026-11-25T15:58:40+05:30` (Post-Market Reconciliation Complete)  
**Governance Standard:** Zero-Fabrication, Strict Seven-Gate Independent Evidence Verification  
**Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Executive Summary & Final Reconciliation

### **Final Session Classification: `INCOMPLETE`**
- **Completeness:** **5 / 375 bars (1.33%)**
- **Total Accepted Ticks:** **2,072 ticks** (`BHARTIARTL`: 437, `RELIANCE`: 391, `HDFCBANK`: 510, `TCS`: 457, `ITC`: 277)
- **Observation Window:** `09:15:10.309 IST` to `09:23:01.513 IST`
- **Duplicate Ticks Rejected:** **209 ticks** (100% `REJECTED_DUPLICATE`; 0 out-of-order, 0 malformed)
- **Empirical Latency Distribution (N=2,072):** Min `66.01 ms` | P50 `235.50 ms` | P95 `615.12 ms` | P99 `1,696.08 ms` | Max `4,776.22 ms` (all ticks within 5,000 ms staleness policy)
- **Canonical Candles Completed (09:15–09:20 IST interval):**
  - `BHARTIARTL`: Open 2165.2, High 2168.0, Low 2144.5, Close 2145.6, Volume 10,587.0
  - `RELIANCE`: Open 1364.0, High 1370.0, Low 1360.2, Close 1370.0, Volume 28,728.0
  - `HDFCBANK`: Open 838.9, High 847.1, Low 838.9, Close 846.2, Volume 37,290.0
  - `TCS`: Open 2511.9, High 2517.9, Low 2497.3, Close 2507.8, Volume 6,618.0
  - `ITC`: Open 301.55, High 303.2, Low 300.9, Close 303.2, Volume 2,319.0
- **Prediction Integration (Phase 4.22):** 5 immutable `CanonicalTradeDecision` records (`NO_TRADE` — opening bar outside C5 10:00–14:30 IST window) and 5 verified `CandidateDataParityRecord` entries (`100% parity_verified`).
- **Prospective Counters:**
  - Candidate C6: Remains **0 / 30 prospective sessions** (0 credit awarded).
  - Candidate C9: Remains **0 / 50 prospective trades** (0 credit awarded).
  - Production Champion: `v2.5-prod-champion` locked and immutable.
  - Broker Safety: Strict invariant preserved (`STOCK_BOT_LIVE_BROKER_ENABLED=false`; 0 live broker orders).

---

## 2. Forensic Root-Cause Findings & Remediation Applied Post-Market

1. **Why Ingestion Stopped at 09:23:01 IST & Did Not Resume Until Close:**
   - **08:52:10 IST:** Host scheduler PID 2383 acquired exclusive flock and entered `PRE_MARKET`.
   - **09:15:03 IST:** Preflight passed (`157.49.46.16`), WebSocket V3 opened cleanly.
   - **09:19:30 IST (`03:49:30 UTC`):** WebSocket dropped briefly. Because `evaluate_tick()` called `execute_session()` without `enforce_market_close=True`, a mid-session premature ledger entry was written with `0` bars and placeholder artifact strings.
   - **09:19:40 – 09:23:01 IST:** Session resumed on next tick, rolled the 5 opening 09:15–09:20 candles, and ingested 2,072 ticks before disconnecting again at 09:23:01 IST.
   - **09:24:13 IST:** Preflight retry hit a transient SSL handshake timeout (`_ssl.c:1063: The handshake operation timed out`) over Reliance Jio (`152.58.115.214` vs allowlisted `157.49.46.16`).
   - **Scheduler Lockup Defect:** `evaluate_tick()` treated transient SSL/DNS timeouts identically to permanent operator holds (`BLOCKED_AWAITING_OPERATOR`), preventing preflight retries for the remainder of the session (09:24–15:30 IST).
   - **No Automatic Post-Market Seal:** After 15:30 IST, `evaluate_tick()` jumped directly to `WAITING_FOR_MARKET_WINDOW` for Nov 26 instead of calling `reconcile_and_seal_session()`.

2. **Code Defects Remediated After Market Close:**
   - `trading/observation/daily_scheduler.py`:
     - Enforced `enforce_market_close=True` in daemon `evaluate_tick()` calls so mid-day drops transition to `DEGRADED` instead of sealing early.
     - Added `_is_transient_preflight_blocker()` so transient SSL/DNS/network timeouts retry automatically after a 30s cooldown during market hours.
     - Added automatic post-market `reconcile_and_seal_session()` invocation in `evaluate_tick()` after 15:30 IST.
     - Replaced placeholder artifact names in `execute_session()` with real SHA-256 digests and preserved disk tick/candle telemetry instead of zeroing.
   - `trading/observation/session_scheduler.py`:
     - Preserved `start_time` and `received_bars` across `DEGRADED` transitions and preflight retries.
   - `trading/observation/authoritative_pipeline.py`:
     - Persisted recovery checkpoints every 250 ticks in addition to candle boundaries.
   - **Regression Tests:** `60 / 60 passed` (`test_scheduler_lifecycle_and_sealing.py`, `test_phase4_19...`, `test_phase4_21...`, `test_phase4_22...`, `test_daily_observation_scheduler.py`, etc.).

---

## 3. Seven-Gate Reconciliation & Cryptographic Artifact Hashes

| Gate | Description | Session Result | Verdict |
|:---|:---|:---|:---:|
| **G1** | **Feed Continuity** | 5 / 375 bars (1.33% < 95.0%) | ❌ **FAIL** |
| **G2** | **Candle Completeness** | 1 / 75 bars per symbol | ❌ **FAIL** |
| **G3** | **Timestamp Monotonicity** | 2,072 ticks strictly non-decreasing |  **PASS** |
| **G4** | **Candidate Parity** | 5 parity records, 100% `parity_verified` |  **PASS** |
| **G5** | **Prediction Geometry** | All 5 decisions valid `NO_TRADE` |  **PASS** |
| **G6** | **Broker Safety** | `STOCK_BOT_LIVE_BROKER_ENABLED=false`; 0 live orders |  **PASS** |
| **G7** | **Ledger Idempotency** | Sealed post-market with verified SHA-256 digests |  **PASS** |

| Persisted Evidence Artifact | Line Count | Verified SHA-256 Digest |
|:---|:---:|:---|
| `observation_ticks.jsonl` | 2,072 | `69be936de01026b0ac795bae4ce183152338d9dc1a1a968792cd1bf7cb09be31` |
| `rejected_ticks.jsonl` | 209 | `75823ca447ec2834119a6e60d6579eb4c65d92112de2a2bf64917b872b53b50d` |
| `observation_candles.jsonl` | 5 | `28880c84b04428810d8a31758111b76af09efbf5b5fb550f85213c3de6899bc9` |
| `candidate_parity_records.jsonl` | 5 | `0e8b8d7b5fd005791d48e28ad504377e4ad0a42e95b0cc2593ef8b961aa98182` |

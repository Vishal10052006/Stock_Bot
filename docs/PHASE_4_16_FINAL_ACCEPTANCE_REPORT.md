# STOCK_BOT — PHASE 4.16: FINAL EVIDENCE AUDIT & ACCEPTANCE REPORT

**Document ID:** `DOC-PHASE-4.16-FINAL-ACCEPTANCE-20261117`  
**Execution Timestamp:** `2026-11-17T12:22:00+05:30` (IST / Asia/Kolkata)  
**Host Environment:** Linux (Ubuntu 24.04 LTS x86_64, Kernel 6.8.0-49-generic)  
**Session Identifier:** `SESSION-20261117-STAGE-B`  
**Governing Standard:** Antigravity Production Reliability & Quantitative Audit Protocol  
**Production Champion Model:** `v2.5-prod-champion` — LOCKED  
**Broker Execution Authority:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Strictly Enforced)  
**Prospective Milestone Counters:** Candidate C6: `0 / 30` Valid Sessions | Candidate C9: `0 / 50` Qualifying Trades  
**Final Authoritative Decision:** **`INCOMPLETE_SESSION`**  

---

## 1. PRE-AUDIT VERIFICATION & EXCHANGE OPERATING WINDOW

### 1.1 Temporal Context & Pre-Reconciliation Safety Check
- **Host Audit Timestamp:** `2026-11-17T12:22:00+05:30` (`06:52:00 UTC`).
- **Official NSE Cash Market Window:** `09:15:00 IST` to `15:30:00 IST` ($22,500\,\text{seconds} = 375\,\text{minutes}$).
- **Evaluation Status:** The audit is executed mid-day at `12:22:00 IST`, approximately $188\,\text{minutes}$ prior to the configured market close.
- **Safety Invariant 8 Enforcement:** *"No premature session sealing."* The system strictly blocks final qualification or ledger sealing before `15:30:00 IST`. Any programmatic sealing call at this timestamp raises `PrematureSessionSealingError`.

---

## 2. TEN INDEPENDENT EVIDENCE VERIFICATIONS

### 2.1 Scheduler PID and Process Uptime
- **Telemetry File:** `.stock_bot_runtime/daily_observation_telemetry.json`
- **Status File:** `.stock_bot_runtime/daily_observation_status.json`
- **Scheduler State:** `paper/sessions/scheduler_state.json`
- **Audited PID:** `null` (No background scheduler daemon was actively attached to the OS process lock).
- **Process Lock Status:** `.stock_bot_runtime/daily_observation_scheduler.lock` is empty ($0\,\text{bytes}$); lock is `unlocked`.
- **Reported Telemetry Uptime:** `0.0 seconds`.
- **Finding:** While `paper/sessions/scheduler_state.json` initialized state to `RUNNING` at $11:06:27\,\text{IST}$, no continuous scheduler daemon process sustained execution. Wall-clock elapsed time was not used to fabricate uptime.

### 2.2 WebSocket Connection and Disconnection Intervals
- **Continuity Ledger:** `FeedContinuityTracker` in `trading/observation/feed_continuity.py`.
- **Production Session (`SESSION-20261117-STAGE-B`):** Zero sustained streaming connection intervals logged in the production scheduler telemetry (`uptime_seconds: 0.0`, `received_bars: 0`).
- **Live Host Probe (`SESSION-VERIFY-20261117063438`):**
  - Connected: `2026-11-17T06:34:44.107252+00:00` (`12:04:44 IST`).
  - Disconnected: `2026-11-17T06:34:47.500000+00:00` (`12:04:47 IST`) after target frame quota.
  - Duration: $3.39\,\text{seconds}$, $0$ unrecovered interruptions.

### 2.3 Genuine Raw Protobuf Event Count and Payload Hashes
- **Source File:** `.stock_bot_runtime/test_live_observation/observation_ticks.jsonl`
- **Binary Frames Ingested:** $20$ raw Protobuf frames decoded via `MarketDataFeedV3_pb2.FeedResponse`.
- **Accepted Live Ticks:** Exactly $30$ ticks across the 5 approved symbols.
- **Cryptographic Provenance:** Every accepted tick is immutably linked to the SHA-256 hash of its originating binary frame. Sample payload hashes:
  - `6c6c88229668d9d540a34e0cabc867a9aa7d22f1c2c758a92859ff230c87d244` (Frame 1)
  - `490a6a03daaabe95362765285a2e226d2afb24505353d0bb6422e4a34ea12006` (Frame 5)
  - `cd5c4c6a3d967394cf47911ff11c3e1cc2c2a8f8611a4d02939d1faf192e2c25` (Frame 17)
- **Production Session Ledger:** $0$ raw Protobuf ticks persisted for `SESSION-20261117-STAGE-B`.

### 2.4 Accepted and Rejected Tick Counts
| Channel / Run | Accepted Ticks | Rejected Duplicates | Rejected Out-of-Order | Rejected Malformed | Total Processed |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Live Probe (`SESSION-VERIFY...`)** | $30$ | $9$ (`REJECTED_DUPLICATE`) | $0$ | $0$ | $39$ |
| **Scheduler (`SESSION-20261117-STAGE-B`)** | $0$ | $0$ | $0$ | $0$ | $0$ |
| **Total Evidence on Disk** | **30** | **9** | **0** | **0** | **39** |

- **Rejection Log:** `.stock_bot_runtime/test_live_observation/rejected_ticks.jsonl` preserves all 9 duplicate tick records with reason `REJECTED_DUPLICATE` and exact tick signatures.

### 2.5 Actual Persisted Completed Candle Counts by Symbol
- **Canonical Timeframe:** 5-minute half-open intervals $[T_{\text{start}}, T_{\text{end}})$.
- **Expected Bars per Symbol (Full Day):** $75$ completed bars.
- **Minimum Qualifying Threshold ($95\%$):** $71$ completed bars.

| Instrument Symbol | Canonical Upstox Instrument Key | Expected Bars | Persisted Completed Bars | Completeness % | Status |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **HDFCBANK** | `NSE_EQ\|INE040A01034` | 75 | **0** | 0.0% | INCOMPLETE |
| **BHARTIARTL** | `NSE_EQ\|INE397D01024` | 75 | **0** | 0.0% | INCOMPLETE |
| **ITC** | `NSE_EQ\|INE154A01025` | 75 | **0** | 0.0% | INCOMPLETE |
| **RELIANCE** | `NSE_EQ\|INE002A01018` | 75 | **0** | 0.0% | INCOMPLETE |
| **TCS** | `NSE_EQ\|INE467B01029` | 75 | **0** | 0.0% | INCOMPLETE |
| **TOTAL** | — | **375** | **0** | **0.0%** | **INCOMPLETE** |

*Note: In accordance with critical restrictions, REST candles from desktop review snapshots and forming in-memory intervals are strictly excluded.*

### 2.6 Missing Candle Intervals
- **Elapsed Intervals (09:15 to 12:20 IST):** $37$ discrete 5-minute intervals.
- **Unelapsed Intervals (12:20 to 15:30 IST):** $38$ discrete 5-minute intervals.
- **Total Missing Intervals in Production Ledger:** $75$ intervals per symbol ($375$ total missing intervals across all 5 instruments).
- **Interpolation Rule:** Zero synthetic candles were fabricated to fill gaps.

### 2.7 Candidate Input Parity Records and Hashes
- **Parity Storage:** `candidate_parity_records.jsonl`.
- **Persisted Parity Records for Session:** $0$ records (no 5-minute bars formed in the production scheduler).
- **Candidate Signal Accounting:**
  - Candidate C5: Status = `NO_SIGNAL_GENERATED`, Signals Evaluated = $0$, Approved = $0$, Qualifying Trades = $0$, Rejection Reason = `null`.
  - Candidate C6: Status = `NO_SIGNAL_GENERATED`, Signals Evaluated = $0$, Approved = $0$, Qualifying Trades = $0$, Rejection Reason = `null`.
  - Candidate C9: Status = `NO_SIGNAL_GENERATED`, Signals Evaluated = $0$, Approved = $0$, Qualifying Trades = $0$, Rejection Reason = `null`.
- **Rejection Reason Invariant:** Verified. No candidate reports a non-empty rejection reason when zero signals were generated.

### 2.8 Latency Sample Size, Calculation Window and Percentile Methodology
- **Source Ledger:** `.stock_bot_runtime/test_live_observation/observation_ticks.jsonl`.
- **Sample Size ($N$):** Exactly $30$ verified timestamp pairs $(t_{\text{exchange}}, t_{\text{receipt}})$.
- **Calculation Method:** `numpy.percentile` with linear interpolation.
- **Missing Timestamps:** $0$ ($0.0\%$).
- **Stale Events:** $0$ ($0.0\%$).
- **Empirical Percentile Distribution:**
  - **Min:** $114.69\,\text{ms}$
  - **Median (P50):** $294.54\,\text{ms}$
  - **P90:** $889.95\,\text{ms}$
  - **P95:** $1,313.35\,\text{ms}$
  - **P99:** $1,863.68\,\text{ms}$
  - **Max:** $2,018.25\,\text{ms}$
  - **Percentage $> 500\,\text{ms}$:** $33.33\%$ ($10 / 30$).
- **Integrity Verified:** Zero synthetic latency samples; legacy $N=4,210$ distribution completely eliminated.

### 2.9 Session Record Ledgering & Idempotency
- **Storage Path:** `paper/sessions/session_evidence_ledger.jsonl`.
- **Records for `SESSION-20261117-STAGE-B`:** Exactly **0** records committed.
- **Audit:** The session has not been sealed into `session_evidence_ledger.jsonl`. Premature sealing prior to $15:30\,\text{IST}$ is strictly prevented. No duplicate or conflicting ledger records exist.

### 2.10 Broker Safety & Execution Lock Verification
- `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly enforced in the environment.
- Code path verification: `assert_live_broker_locked()` raises `LiveTradingLockedError` unconditionally if live execution is attempted.
- Live broker orders placed: **0**.
- Live broker orders modified: **0**.
- Live broker orders cancelled: **0**.
- Live broker fills: **0**.

---

## 3. SEVEN RECONCILIATION GATES EVALUATION

| Gate # | Reconciliation Gate | Pass Threshold | Observed Session Metric | Gate Evaluation |
| :---: | :--- | :--- | :--- | :---: |
| **Gate 1** | **Preflight & Authorization** | Valid Upstox token, dual-tier separation, host egress verified | Read-only auth valid; dual-tier separation enforced; egress verified | **PASS** |
| **Gate 2** | **Session Calendar & Timing** | Official market close elapsed ($t \ge 15:30\,\text{IST}$); full 375m duration | Audited at $12:22\,\text{IST}$ ($< 15:30\,\text{IST}$); session ongoing | **FAIL** (Incomplete) |
| **Gate 3** | **Feed Continuity** | Feed continuity $\ge 95.0\%$; total downtime $< 1,125\,\text{s}$ | Scheduler uptime $0.0\,\text{s}$; continuity $0.0\%$ | **FAIL** (Incomplete) |
| **Gate 4** | **Candle Completeness** | $\ge 71$ completed 5m bars/symbol ($\ge 95\%$) across 5 symbols | $0 / 75$ completed bars per symbol ($0.0\%$) | **FAIL** (Incomplete) |
| **Gate 5** | **Data Provenance & Geometry** | 100% genuine Protobuf ticks, raw payload SHA-256 hashes, clean OHLCV | Test probe verified; $0$ bars in production scheduler ledger | **FAIL** (Incomplete) |
| **Gate 6** | **Candidate Signal & Parity** | 100% input parity across C5, C6, C9; zero unearned signals | Zero signals generated; rejection reasons strictly `null` | **PASS** (Zero Signals) |
| **Gate 7** | **Live Broker Safety Invariant** | Physical lock verified; zero broker orders | `LIVE_BROKER_ENABLED=false`; zero orders | **PASS** |

---

## 4. GOVERNANCE MILESTONE COUNTERS

In accordance with quantitative trading governance, prospective validation credit is awarded **only** when all seven reconciliation gates achieve a `PASS` status on a completed, sealed post-market session.

| Candidate Identifier | Requirement | Pre-Audit Count | Credit Awarded | Final Post-Audit Count | Compliance Status |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **Candidate C6** | 30 Valid Prospective Sessions | `0 / 30` | `0` | **`0 / 30`** | **UNMODIFIED** |
| **Candidate C9** | 50 Qualifying Prospective Trades | `0 / 50` | `0` | **`0 / 50`** | **UNMODIFIED** |
| **Candidate C5 Benchmark** | 31 Historical Sessions | 31 Sessions | `0` | 31 Sessions | Quarantined & Intact |
| **Production Champion** | `v2.5-prod-champion` | LOCKED | N/A | LOCKED | Intact & Unmodified |

---

## 5. FINAL AUTHORITATIVE CLASSIFICATION

$$\mathbf{FINAL\ DECISION:\ INCOMPLETE\_SESSION}$$

### Authoritative Determination Basis:
1. **Timing Prerequisite:** The audit was conducted at `12:22:00 IST` on Tuesday, 17 November 2026. The regular NSE trading session does not conclude until `15:30:00 IST`. Under Safety Invariant 8, no session may be sealed prior to the official market close.
2. **Candle Coverage Deficit:** The production observation ledger has persisted $0$ completed 5-minute bars per symbol out of the $75$ expected bars ($0.0\%$ completeness), failing Gate 4.
3. **Continuous Feed Deficit:** The production observation scheduler did not sustain a background daemon process (`pid: null`, `uptime_seconds: 0.0`), failing Gate 3.
4. **Safety & Baseline Preservation:** Zero live broker orders were placed. The production champion `v2.5-prod-champion` remains locked and intact. Milestone counters remain strictly at `0 / 30` (C6) and `0 / 50` (C9).
5. **Phase Transition Boundary:** In accordance with instructions, Phase 4.17 will not begin.

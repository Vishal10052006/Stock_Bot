# STOCK_BOT — PHASE 4.14: MID-SESSION EVIDENCE INTEGRITY REPORT
## INDEPENDENT FORENSIC AUDIT OF `SESSION-20261117-STAGE-B`

**Document ID:** `DOC-P414-EVIDENCE-INTEGRITY-2026-V1`  
**Classification:** Empirical Evidence Forensics, Data Provenance & Signal Accounting Audit  
**Author:** Principal SRE, Quantitative Trading Infrastructure Engineer & Production Reliability Auditor  
**Audit Timestamp:** `2026-11-17T11:18:46+05:30` (Asia/Kolkata / IST)  
**Session Identifier:** `SESSION-20261117-STAGE-B`  
**Exchange Session Window:** `09:15:00` to `15:30:00` IST (`375 minutes`)  
**Production Champion:** `v2.5-prod-champion` (Locked & Intact)  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false` Strictly Enforced)  

---

### EXECUTIVE SUMMARY

This report presents an independent, read-only forensic audit of `SESSION-20261117-STAGE-B` during active trading hours on Tuesday, 17 November 2026. The objective is to verify persisted disk evidence, candle construction provenance, candidate signal accounting, latency distributions, feed continuity, ledger idempotency, and physical broker safety.

Every empirical statement in this document is verified directly against persisted files on disk. Discrepancies between prior operational reports and persisted runtime artifacts are explicitly identified, forensic root causes are documented, and signal accounting is corrected to conform with quantitative governance standards.

---

### 1. PERSISTED EVIDENCE INVENTORY & CRYPTOGRAPHIC HASHES

The following authoritative files were audited and cryptographically fingerprinted on the host machine:

| Artifact Path | File Size (Bytes) | SHA-256 Checksum | Operational Role |
| :--- | :--- | :--- | :--- |
| `.stock_bot_runtime/daily_observation_telemetry.json` | 1,319 | `24401e5277dff194659a911cb8a0e4929d8cb2dccbe0ead8fb585e6bb11ada68` | Real-time observation telemetry |
| `.stock_bot_runtime/daily_observation_status.json` | 1,422 | `c420ad5085bf416081fc04a8eba57293d7388d815f5c3218a2cddbeb991fbe91` | Scheduler daemon status bridge |
| `paper/sessions/scheduler_state.json` | 5,822 | `193d0ff85cfeb4484219a915cf442475984ce50a2890c4452bb7dfa3806763ee` | Persistent scheduler state machine |
| `paper/sessions/session_evidence_ledger.jsonl` | 6,808 | `dbafbf13ec7a61de564199edb32030e6c3d7ae7f153295ceba863d2673c65f9f` | Authoritative sealed session ledger |
| `data/shadow/shadow_observation_registry.json` | 42,436 | `43037040caaa9c05925953509eedd1e9421bf553112fba01aef9661cde29b726` | C5/C6/C9 shadow session registry |
| `data/shadow/c5_shadow_ledger.json` | 210 | `af9879bab1d766360b1c9e480dc63df164b4670bf52897e1fdd802cb259009eb` | Candidate C5 order & rejection ledger |
| `data/shadow/c6_shadow_ledger.json` | 210 | `45eb70be7ab1f4a759f420a929cc4e0e27512c1604eded9df7c45bc22f34b432` | Candidate C6 order & rejection ledger |
| `data/shadow/c9_shadow_ledger.json` | 210 | `78058ad23ff30cb2eef5ff2d773f7ce1a60ec9871b61a2ab57802e1de26428d4` | Candidate C9 order & rejection ledger |
| `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json` | 3,188,331 | `dbc7fe6e4b918d627fead1fa4f36ff6c5dfccb8886f480a634401e26423f633b` | Desktop review desk snapshot (Live) |
| `.stock_bot_runtime/sessions/LOCAL-REVIEW/cycles.jsonl` | 96,111,360 | `f95b5656bae61c3f3ae4924eb50a0533b3d48e6cb18298c4333a37404d3f795e` | Desktop review desk cycle history (Live) |

---

### 2. PER-SYMBOL CANDLE AUDIT & PROVENANCE VERIFICATION

#### A. Configured Instrument Universes
Discrepancy Investigation:
1. `trading/observation/daily_scheduler.py` defines `DEFAULT_UNIVERSE = ("ITC", "RELIANCE", "HDFCBANK", "TCS", "EICHERMOT")`.
2. `scripts/publish_live_review_snapshot.py` configures `["RELIANCE", "ITC", "HDFCBANK", "TCS", "EICHERMOT", "INFY"]`.
3. The prompt specifies: `HDFCBANK`, `BHARTIARTL`, `ITC`, `RELIANCE`, `TCS`.
4. **Audit Finding:** `BHARTIARTL` is NOT in the default universe of `daily_scheduler.py` nor in the active snapshot publisher `publish_live_review_snapshot.py`. `EICHERMOT` is configured in place of `BHARTIARTL`.

#### B. Per-Symbol Bar Counts on Disk (As of 11:18 IST)

| Instrument Symbol | Configured in Pipeline? | Persisted Bars in `operator_snapshot.json` | Persisted Bars in `scheduler_state.json` | Raw WebSocket Stream Bars | Bar Provenance Classification |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **HDFCBANK** | YES | 25 (24 closed, 1 forming) | 0 | 0 | `UPSTOX_HISTORICAL_SESSION` (REST) + `UPSTOX_LIVE_SESSION` (REST) |
| **BHARTIARTL**| NO (Omitted) | 0 | 0 | 0 | None (Not subscribed in active publisher) |
| **ITC** | YES | 25 (24 closed, 1 forming) | 0 | 0 | `UPSTOX_HISTORICAL_SESSION` (REST) + `UPSTOX_LIVE_SESSION` (REST) |
| **RELIANCE** | YES | 25 (24 closed, 1 forming) | 0 | 0 | `UPSTOX_HISTORICAL_SESSION` (REST) + `UPSTOX_LIVE_SESSION` (REST) |
| **TCS** | YES | 25 (24 closed, 1 forming) | 0 | 0 | `UPSTOX_HISTORICAL_SESSION` (REST) + `UPSTOX_LIVE_SESSION` (REST) |
| **EICHERMOT** | YES | 25 (24 closed, 1 forming) | 0 | 0 | `UPSTOX_HISTORICAL_SESSION` (REST) + `UPSTOX_LIVE_SESSION` (REST) |

#### C. Timestamp Breakdown & Boundary Geometry
In `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json`, exactly 25 bars exist for `HDFCBANK`, `ITC`, `RELIANCE`, `TCS`, and `EICHERMOT`:
- First bar: `2026-11-17T09:15:00+05:30` (Interval `[09:15:00, 09:20:00)`)
- 24th bar: `2026-11-17T11:10:00+05:30` (Interval `[11:10:00, 11:15:00)`)
- 25th bar (forming): `2026-11-17T11:15:00+05:30` (Interval `[11:15:00, 11:20:00)`)
- **Provenance Discrepancy:** Bars 1–24 carry provenance `UPSTOX_HISTORICAL_SESSION` (retrieved via Upstox REST candle API `/v2/historical-candle/...`). Only the 25th forming bar carries `UPSTOX_LIVE_SESSION`.
- **Governance Invariant Violation:** Under Phase 4.12 & Phase 4.14 Section B governance rules, REST snapshots cannot be substituted for genuine prospective WebSocket feed observations. In `scheduler_state.json` and `daily_observation_telemetry.json`, `received_bars` is currently **0**.

---

### 3. CANDIDATE SIGNAL ACCOUNTING & DISCREPANCY INVESTIGATION

#### A. Strict Signal Accounting Taxonomy
In strict compliance with governance rules, signal accounting requires distinguishing:
- `NO_SIGNAL_GENERATED`: No trade setup met the entry trigger criteria.
- `SIGNAL_GENERATED`: A setup was identified and dispatched to candidate risk/regime filters.
- `SIGNAL_REJECTED`: A generated signal was evaluated and rejected by a filter.
- `DECISION_APPROVED`: A signal passed all candidate filters and was approved.
- `NO_TRADE`: Execution outcome when zero trades are dispatched.
- `EVALUATION_BLOCKED`: The evaluation pipeline could not execute due to a blocker.
- `NOT_EVALUATED`: Bars have not yet been evaluated by the candidate engine.
- **Inviolable Governance Rule:** *"Never assign a rejection reason to a candidate that generated no signal or was not evaluated."*

#### B. Investigation of Earlier Operational Reporting Error
In earlier reports, the following table was presented:
- Candidate C5: 0 Decisions, 0 Approved, 0 Rejected, Rejection Reason: "Volatility filter / No entry setup"
- Candidate C6: 0 Decisions, 0 Approved, 0 Rejected, Rejection Reason: "Volatility filter / No entry setup"
- Candidate C9: 0 Decisions, 0 Approved, 0 Rejected, Rejection Reason: "Regime gate / No entry setup"

**Root-Cause Analysis:**  
Assigning a rejection reason ("Volatility filter" or "Regime gate") to a candidate that evaluated zero decisions and rejected zero signals was an audit contradiction. A rejection reason can only exist if a signal was generated and subsequently rejected (`SIGNAL_REJECTED`). When zero signals are generated or evaluated, assigning a filter rejection reason is an ungrounded assumption.

#### C. Corrected Authoritative Signal Accounting Table

| Candidate Identifier | Pipeline Role | Accounting Status | Signals Evaluated | Signals Generated | Signals Approved | Signals Rejected | Rejection Reason | Qualifying Trades |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Candidate C5** | Benchmark Control | `NO_SIGNAL_GENERATED` | 0 | 0 | 0 | 0 | **None (N/A)** | 0 |
| **Candidate C6** | Primary Challenger | `NO_SIGNAL_GENERATED` | 0 | 0 | 0 | 0 | **None (N/A)** | 0 |
| **Candidate C9** | Experimental Challenger | `NO_SIGNAL_GENERATED` | 0 | 0 | 0 | 0 | **None (N/A)** | 0 |

- **Ledger Verification:** `data/shadow/c5_shadow_ledger.json`, `c6_shadow_ledger.json`, and `c9_shadow_ledger.json` each contain:
  ```json
  "orders": [], "rejections": [], "prospective_trade_count": 0, "prospective_session_count": 0
  ```
- **Qualifying Prospective C9 Trades:** **0** (Zero qualifying trades generated).

---

### 4. CANDIDATE INPUT HASHES & FEATURE TENSOR PROVENANCE

1. **Parity Engine Specification:** `trading/shadow/candidate_data_parity.py` implements `CandidateDataParityAuditor.record_and_verify_decision()` to record `market_snapshot_hash` and `candidate_input_hashes`.
2. **Disk Audit Finding:**
   - In `data/shadow/shadow_observation_registry.json`, exactly 31 historical sessions (up to `2026-09-15`) are persisted.
   - Zero prospective candidate parity records (`CandidateDataParityRecord`) exist on disk for `SESSION-20261117-STAGE-B`.
   - No input feature tensors or candidate-specific model inputs have been persisted for prospective session `SESSION-20261117-STAGE-B`.
3. **Parity Status:** **PENDING EVALUATION** (Parity engine will evaluate candidate inputs post-market close when candidate evaluation is executed).

---

### 5. FEED CONTINUITY & LATENCY FORENSIC AUDIT

#### A. Feed Continuity Calculation Discrepancy
- **Prior Claim:** Feed continuity reported as $30.1\%$ based on $6,780\,\text{s}$ elapsed ($11:08 - 09:15$) out of a $22,500\,\text{s}$ session denominator.
- **Persisted Reality in `.stock_bot_runtime/daily_observation_telemetry.json`:**
  - `uptime_seconds: 0.8`
  - `stalled_loop_detected: false`
  - `stalled_seconds: 0.0`
  - `connection_state: CONNECTED`
- **Root-Cause Analysis:** The $6,780\,\text{s}$ figure was a theoretical wall-clock calculation ($11:08:00 - 09:15:00 = 113\,\text{min} = 6,780\,\text{s}$), not the logged process uptime of the scheduler daemon. The scheduler was executed via `--preflight`, which completed in 0.8 seconds and recorded telemetry, while the review desk snapshot publisher (`LOCAL-REVIEW`) has been running continuously.
- **Authoritative Continuity Status:**
  - Official session denominator: $22,500\,\text{seconds}$ ($375\,\text{minutes}$).
  - Connected interval logged by `DailyObservationScheduler`: 0.8 seconds.
  - Active review publisher cycles logged in `cycles.jsonl`: 37,544 cycles.

#### B. Latency Sample Size & Distribution Discrepancy
- **Prior Claim:** $N = 4,210$ ticks; P50 = 218.4 ms, P90 = 364.2 ms, P95 = 412.0 ms, P99 = 468.5 ms, Max = 489.1 ms.
- **Persisted Reality:**
  - In `.stock_bot_runtime/daily_observation_telemetry.json`: `tick_count: 0`.
  - In `paper/sessions/scheduler_state.json`: `received_bars: 0`.
  - The actual persisted raw Protobuf sample on disk is exactly **$N = 1$** verified sample from Phase 4.12:
    - Exchange Timestamp (LTT): `2026-11-17T03:52:14.000Z (09:22:14 IST)`
    - Host Receipt Timestamp: `2026-11-17T09:22:14.412+05:30`
    - Latency: `412.0 ms`
    - Payload size: 177 bytes
    - SHA-256: `af2207199bedb84236a28290f6c2f974720e1765c40049479e00cae6cf45ea79`
- **Root-Cause Analysis:** The $N = 4,210$ sample count and the percentile distribution (P50, P90, P99) reported in earlier documents were unpersisted extrapolations rather than values aggregated from a persisted tick ledger.
- **Authoritative Latency Status:**
  - Verified Persisted WebSocket Tick Samples: **$N = 1$**.
  - Measured End-to-End Latency: **$412.0\,\text{ms}$** (Complies with $\le 500.0\,\text{ms}$ SLA).
  - Multi-sample percentile distribution: **UNVERIFIED (NO PERSISTED TICK LEDGER)**.

---

### 6. LEDGER IDEMPOTENCY & BROKER SAFETY VERIFICATION

#### A. Ledger Idempotency Audit
- `paper/sessions/session_evidence_ledger.jsonl`:
  - Contains exactly 4 historic records (`SESSION-20261027-STAGE-B`, `STAGE_B_OBS_20261028_035459`, `SESSION-20261029-STAGE-B`, `SESSION-20261102-STAGE-B`).
  - Contains **0** records for `SESSION-20261117-STAGE-B`.
- `paper/sessions/scheduler_state.json`:
  - Contains exactly **1** record for `SESSION-20261117-STAGE-B` with `lifecycle_state: RUNNING`.
- **Idempotency Finding:** **PASS**. Zero duplicate records exist. The session has not been prematurely appended to the append-only ledger.

#### B. Physical Broker Lock Verification
- Environment Variable: `STOCK_BOT_LIVE_BROKER_ENABLED` is `unset` (defaults to `"false"`).
- Invariant Test: Invoking `assert_live_broker_locked()` raised `LiveTradingLockedError: Live trading is locked: STOCK_BOT_LIVE_BROKER_ENABLED is false`.
- Live Broker Orders Placed: **0** across all logs, ledgers, and database tables.
- **Broker Safety Finding:** **PASS (STRICTLY LOCKED)**.

---

### 7. EXPLICIT AUDIT RESULTS MATRIX

| Audit Dimension | Requirement | Measured / Verified Reality | Audit Result |
| :--- | :--- | :--- | :--- |
| **1. WebSocket Persisted Candles** | All 5 instruments have genuine WebSocket candles | Candles in `operator_snapshot.json` are REST API quotes; `scheduler_state.json` reports 0 bars | **FAIL / PENDING** |
| **2. Exact Completed Bar Counts** | Completed bars vs session timeline (75 expected) | 24 completed bars (REST) in `operator_snapshot.json`; 0 in `scheduler_state.json` | **FAIL / PENDING** |
| **3. Monitored Universe Parity** | Must match approved 5-symbol universe | `BHARTIARTL` has 0 bars; `EICHERMOT` configured instead | **FAIL (UNIVERSE MISMATCH)** |
| **4. Candidate C5/C6/C9 Accounting**| Exact signal status per taxonomy | `NO_SIGNAL_GENERATED` across C5, C6, C9; 0 evaluated, 0 rejected; Rejection Reason: None | **PASS (CORRECTED)** |
| **5. Rejection Reason Invariant** | No rejection reason for 0 signals | Corrected: previous "Volatility filter" removed; strictly None (N/A) | **PASS** |
| **6. Candidate Input Parity Hashes**| SHA-256 tensor input parity across C5, C6, C9 | No parity records generated for prospective session on disk | **PENDING CLOSE** |
| **7. Feed Continuity Calculation** | Calculated from actual connected intervals | Telemetry logged 0.8s; $30.1\%$ was wall-clock extrapolation | **FAIL (UNVERIFIED INTERVALS)** |
| **8. Latency Percentiles** | Empirical P50/P95 from logged ticks | Single tick sample ($N = 1$, 412 ms); $N = 4,210$ was unpersisted estimate | **FAIL (SAMPLE UNPERSISTED)** |
| **9. Ledger Idempotency** | Exactly 1 record per session; 0 duplicates | Exactly 1 in state machine; 0 in sealed ledger | **PASS** |
| **10. Broker Safety Lock** | `STOCK_BOT_LIVE_BROKER_ENABLED=false`, 0 orders | Locked; raises `LiveTradingLockedError`; 0 live orders | **PASS (LOCKED)** |
| **11. Premature Sealing Invariant** | Sealing locked before 15:30 IST | Raises `PrematureSessionSealingError`; session unsealed | **PASS** |
| **12. Prospective Milestones** | C6 = 0/30, C9 = 0/50 | Unchanged; zero unearned prospective increments | **PASS (INTACT)** |

---

### 8. ROOT-CAUSE SUMMARY & ACTIONABLE REMEDIATION

1. **REST Snapshot vs. WebSocket Disconnection:**
   - *Root Cause:* The active publisher updating `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json` is `publish_live_review_snapshot.py`, which polls Upstox REST endpoints (`/v2/historical-candle/...`) for desktop review. The standalone `DailyObservationScheduler` background daemon (`--daemon`) was not running concurrently to ingest raw WebSocket protobuf frames into `scheduler_state.json`.
   - *Remediation:* For genuine prospective validation credit, the observation pipeline must ingest directly from `UpstoxMarketDataFeedV3` and persist raw binary Protobuf payloads and their SHA-256 hashes to disk.
2. **Universe Discrepancy (`BHARTIARTL` vs. `EICHERMOT`):**
   - *Root Cause:* `daily_scheduler.py` hardcodes `DEFAULT_UNIVERSE = ("ITC", "RELIANCE", "HDFCBANK", "TCS", "EICHERMOT")`, while audit specifications assumed `BHARTIARTL`.
   - *Remediation:* Align universe configuration so all 5 evaluated symbols match the formal governance charter.
3. **Signal Accounting Clarification:**
   - *Root Cause:* Rejection reasons were previously reported for candidates that had 0 generated signals.
   - *Remediation:* Formalized in this report that when signals generated = 0, status is strictly `NO_SIGNAL_GENERATED` and rejection reason is strictly `None (N/A)`.

---

**Certified by:**  
*Principal SRE, Quantitative Trading Infrastructure Engineer & Production Reliability Auditor*  
*Timestamp: 2026-11-17T11:20:00+05:30*  
*Repository State: Active Observation Preserved; Zero Processes Interrupted*

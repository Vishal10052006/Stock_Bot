# STOCK_BOT — NOVEMBER 23 OBSERVATION AUDIT REPORT
**Session ID:** `SESSION-20261123-STAGE-B`  
**Date:** Monday, November 23, 2026 (Live Session Audit)  
**Audit Timestamp:** 2026-11-23T09:50:00+05:30  
**Role:** Principal Quantitative Systems Architect, Production SRE, and Independent QA Auditor  
**Governance Standard:** Zero-Fabrication, Strict Seven-Gate Independent Evidence Verification

---

## 1. Executive Summary & Audit Determination

In accordance with Prompt 1 of the Four-Stage Directive, an independent audit of the scheduled prospective session `SESSION-20261123-STAGE-B` was conducted on the physical Ubuntu host.

### **Final Qualification Status: `AUDIT_BLOCKED`**
- **Completeness:** **0 / 375 bars (0.0%)**
- **Total Accepted Ticks:** **0**
- **Observation Evidence Directory:** Not created (`.stock_bot_runtime/production_observation/SESSION-20261123-STAGE-B` absent).
- **Prospective Counter Impact:**
  - Candidate C6: Remains **0 / 30 prospective sessions** (0 qualification credit awarded).
  - Candidate C9: Remains **0 / 50 prospective trades** (0 qualification credit awarded).
  - Production Champion: `v2.5-prod-champion` **LOCKED AND IMMUTABLE**.
- **Broker Safety:** Strict invariant preserved (`STOCK_BOT_LIVE_BROKER_ENABLED=false`; 0 broker orders).

---

## 2. Pre-Run Operational Checklist Verification

Before session launch on Monday, November 23, 2026, the pre-run checklist was audited against the host runtime state:

| Checklist Item | Target Specification | Actual Live Host State | Audit Status |
|:---|:---|:---|:---:|
| **Previous scheduler process** | Confirm previous scheduler process is not running | PID 2203 released flock at 23:01:47 IST on Nov 22; no lingering orphan process | **CONFIRMED** |
| **Stale lock prevention** | Confirm no stale lock prevents startup | `.stock_bot_runtime/daily_observation_scheduler.pid` was clean; PID 2302 acquired lock | **CONFIRMED** |
| **systemd user service enabled** | `systemctl --user is-enabled stock-bot-scheduler.service` | Enabled under `default.target` | **CONFIRMED** |
| **Service startup at login/boot** | Verify unattended boot behavior and user manager lingering | `loginctl show-user vishal-rajbans -p Linger` -> `Linger=yes`. Process launched automatically at boot (09:42:17 IST) | **CONFIRMED** |
| **Upstox read-only authorization** | Upstox API token validity & network reachability | **FAILED**: OS boot DNS failure `[Errno -3]` at 09:42:20 IST followed by `HTTP 401 [UDAPI1221]` static IP restriction on new egress IP `152.58.86.12` | ❌ **FAILED (BLOCKER)** |
| **Five instrument subscriptions** | `HDFCBANK`, `BHARTIARTL`, `ITC`, `RELIANCE`, `TCS` | Configured in pipeline, but WebSocket connection blocked by preflight failure | **CONFIGURED (UNCONNECTED)** |
| **Broker execution disabled** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Logical & physical lock verified; 0 broker orders placed | **CONFIRMED** |
| **Correct Session ID** | Format `SESSION-YYYYMMDD-STAGE-B` | `SESSION-20261123-STAGE-B` instantiated | **CONFIRMED** |
| **Telemetry & raw tick persistence** | Ticks streamed to `.stock_bot_runtime/` | Telemetry active; raw tick persistence remained idle due to preflight block | **CONFIRMED** |

---

## 3. Co-Founder Nine-Item Forensic Audit Results

### 1. Scheduler Startup and Uptime
- **Host Boot Timestamp:** `2026-11-23T09:42:17.391102+05:30` (Machine was powered off between 23:01 IST Nov 22 and 09:42 IST Nov 23).
- **Service Invocation:** `stock-bot-scheduler.service` automatically revived under PID 2302 at 09:42:17 IST.
- **Lock Acquisition:** `2026-11-23T09:42:20.449970+05:30` (Flock acquired cleanly, Gen 0).
- **Scheduler Uptime:** Continuously active since boot (>750 seconds, heartbeat healthy).
- **Pre-Market Miss:** Market opened at 09:15:00 IST. The host booted 27 minutes and 17 seconds post-open, causing intervals 09:15 to 09:40 (25 bars) to be irrecoverably absent.

### 2. Raw Accepted Ticks and Duplicate Rejections
- **Accepted Ticks:** **0**
- **Duplicate Ticks Rejected:** **0**
- **Out-of-Order Ticks Rejected:** **0**
- **Explanation:** In accordance with fail-closed governance, zero ticks were ingested because the Upstox market data stream was not permitted to start without passing preflight authentication.

### 3. Completed Candles per Instrument
| Instrument | Upstox Instrument Key | Expected Completed Bars | Actual Completed Bars | Percentage |
|:---|:---|:---:|:---:|:---:|
| **HDFCBANK** | `NSE_EQ\|INE040A01034` | 75 | 0 | 0.0% |
| **BHARTIARTL** | `NSE_EQ\|INE397D01024` | 75 | 0 | 0.0% |
| **ITC** | `NSE_EQ\|INE154A01025` | 75 | 0 | 0.0% |
| **RELIANCE** | `NSE_EQ\|INE002A01018` | 75 | 0 | 0.0% |
| **TCS** | `NSE_EQ\|INE467B01029` | 75 | 0 | 0.0% |
| **Consolidated** | Full Canonical Universe | **375** | **0** | **0.0%** |

### 4. Feed Continuity
- **Expected Intervals:** 75 continuous five-minute intervals per instrument (09:15–15:30 IST).
- **Actual Contiguous Intervals:** 0.
- **Continuous Feed Ratio:** 0.0% (Threshold for qualification is $\ge 95.0\%$).
- **Continuity vs Monotonicity Distinction:** Feed continuity measures the absence of time gaps between expected bars ($t_i - t_{i-1} \le 5\text{m}$); monotonicity measures non-decreasing timestamp ordering ($t_i > t_{i-1}$). Here, continuity failed completely.

### 5. Latency Distribution
- **P50 Latency:** N/A (Zero ticks ingested)
- **P95 Latency:** N/A
- **P99 Latency:** N/A
- **Max Latency:** N/A
- **Staleness Gating Policy:** If any tick latency exceeds 5,000 ms, downstream models are gated from trading decisions. Zero ticks were available for latency evaluation.

### 6. Reconnection and Interruption History: Service Restart vs WebSocket Reconnect
The system strictly distinguishes between a **Host/Service Restart** and an in-flight **WebSocket Transport Reconnect**:
- **Host / Service Restart:**
  - *Definition:* Termination and re-initialization of the Python process (`daily_scheduler.py`) by systemd/OS reboot, requiring flock re-acquisition, recovery state loading from disk, and preflight re-execution.
  - *Nov 23 Events:* **1 Host Reboot / Service Start Event** at 09:42:17 IST (PID 2302 spawned after overnight power-off).
- **WebSocket Reconnect:**
  - *Definition:* Transport-level disconnection (e.g. TCP reset, EOF, TLS drop) handled by `AuthoritativeMarketDataPipeline` while the scheduler process remains alive, maintaining in-memory state and resuming tick sequencing.
  - *Nov 23 Events:* **0 WebSocket Reconnects** (The WebSocket was never opened because preflight blocked connection establishment).

### 7. C5 / C6 / C9 Parity
- **Candidate C5 (Frozen Benchmark):** Received 0 bars; generated 0 predictions.
- **Candidate C6 (Primary Challenger):** Received 0 bars; generated 0 predictions.
- **Candidate C9 (Experimental Challenger):** Received 0 bars; generated 0 predictions.
- **Candidate Parity Ratio:** **N/A** (No market bars were delivered to any candidate; gate cannot be evaluated).
- **Parity Gate Evaluation:** ⏸️ **NOT EVALUATED** (Identical zero-input state cannot be counted as a positive demonstration of live parity).

### 8. Authoritative Seven-Gate Reconciliation
| Gate | Name | Criterion | Evaluation Result | Verdict |
|:---|:---|:---|:---|:---:|
| **G1** | **Feed Continuity** | $\ge 95.0\%$ of canonical 5m intervals | 0 / 375 bars (0.0%) | ❌ **FAIL** |
| **G2** | **Candle Completeness** | All 5 symbols have $\ge 95\%$ expected bars | 0 bars per symbol | ❌ **FAIL** |
| **G3** | **Timestamp Monotonicity** | Strictly increasing timestamps ($t_i > t_{i-1}$) | Zero stream data ingested | ⏸️ **NOT EVALUATED** |
| **G4** | **Candidate Parity** | Identical inputs dispatched to C5, C6, C9 | No inputs delivered; ratio is N/A | ⏸️ **NOT EVALUATED** |
| **G5** | **Prediction Geometry** | Generated signals meet entry/SL/target rules | Zero signals generated | ⏸️ **NOT EVALUATED** |
| **G6** | **Broker Safety** | Physical & logical execution locked | `STOCK_BOT_LIVE_BROKER_ENABLED=false` |  **PASS** |
| **G7** | **Ledger Idempotency** | Sealing and audit records deterministic | Runtime uninvoked (zero records $\ne$ proof) | ⏸️ **NOT EVALUATED (RUNTIME)** |

#### Independent Ledger Idempotency Regression Test Status
While runtime session sealing was uninvoked due to the session being blocked at preflight, offline deterministic ledger idempotency has been verified separately via automated test suites:
- `tests/trading/test_phase4_21_reconnect_and_failure_recovery.py::test_seven_gate_reconciliation_policy`:  **PASS**
- `tests/trading/test_phase4_21_reconnect_and_failure_recovery.py::test_sealing_hashes_evidence_files_correctly`:  **PASS**
- Runtime sealing idempotency will be evaluated during the first qualifying full prospective session upon session completion and artifact sealing.

### 9. Final Session Classification
- **Classification:** **`AUDIT_BLOCKED`**
- **Qualification Credit Awarded:** **0 credit**
- **Prospective Counters:**
  - Candidate C6: Remains **0 / 30 prospective sessions**.
  - Candidate C9: Remains **0 / 50 prospective trades**.
  - Candidate C5: 31 historical sessions preserved and untouched.
  - Production Champion: `v2.5-prod-champion` locked and immutable.

---

## 5. Evidence Artifacts & Cryptographic Hash Audit

Because preflight blocked session initiation, no runtime files were generated in `.stock_bot_runtime/production_observation/SESSION-20261123-STAGE-B/`.

| Expected Artifact | File Path | Status | SHA-256 Digest |
|:---|:---|:---:|:---:|
| `observation_ticks.jsonl` | `.stock_bot_runtime/.../observation_ticks.jsonl` | ABSENT | N/A (Failed closed) |
| `rejected_ticks.jsonl` | `.stock_bot_runtime/.../rejected_ticks.jsonl` | ABSENT | N/A (Failed closed) |
| `observation_candles.jsonl` | `.stock_bot_runtime/.../observation_candles.jsonl` | ABSENT | N/A (Failed closed) |
| `candidate_parity_records.jsonl` | `.stock_bot_runtime/.../candidate_parity_records.jsonl` | ABSENT | N/A (Failed closed) |
| `recovery_state.json` | `.stock_bot_runtime/.../recovery_state.json` | ABSENT | N/A (Failed closed) |

**Fail-Closed Hashing Rule Verification:** In accordance with Section D of Prompt 1, evidence integrity evaluation fails closed when artifacts are missing; zero synthetic digests were created, and no prospective credit is awarded.

---

## 6. Candidate Governance & Prospective Counters

| Model / Candidate | Status / Counter | Threshold Required | Credit Awarded Today | Updated Status |
|:---|:---|:---|:---:|:---|
| **`v2.5-prod-champion`** | **LOCKED & IMMUTABLE** | Baseline | None | Locked & Active |
| **Candidate C5** | Frozen Historical Benchmark | 31 Historical Sessions | None | Preserved & Unmodified |
| **Candidate C6** | **0 / 30 Sessions** | 30 qualifying sessions | **0** | **0 / 30 Sessions** |
| **Candidate C9** | **0 / 50 Trades** | 50 qualifying trades | **0** | **0 / 50 Trades** |

---

## 7. Operational Remediation & Path to Next Prospective Session

1. **Static IP Allowlisting:**  
   The host public egress IP (`152.58.86.12`) must be registered in the Upstox Developer Console App Static IP Allowlist (`https://account.upstox.com/developer/apps`) to resolve `UDAPI1221`.
2. **Pre-Market Boot Requirement:**  
   The host laptop must be powered on and connected to the internet before **09:00 IST** on trading days to prevent missing the 09:15 market open.
3. **Session Re-evaluation:**  
   `SESSION-20261123-STAGE-B` remains classified as `AUDIT_BLOCKED` and cannot qualify as an authoritative full prospective observation session.

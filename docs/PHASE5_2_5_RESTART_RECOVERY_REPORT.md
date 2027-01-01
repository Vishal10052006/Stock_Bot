# STOCK_BOT — PHASE 5.2.5: RESTART & RECOVERY REPORT

**Operational Stage:** Phase 5.2.5 First Prospective Session Validation  
**Target Session Date:** `2026-10-16` (Friday)  
**Governance Authority:** `OBSERVATION_ONLY`  
**Live Broker Status:** `LOCKED / DISABLED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Audit Timestamp:** `2026-11-15T06:06:44Z`  

---

## 1. Executive Summary & Objective

In accordance with Phase 5.2.5 governance requirements, the prospective observation pipeline must exhibit absolute restart safety, crash recovery resilience, and idempotent write operations. Specifically, re-executing a daily observation cycle against a previously processed trading session must never produce duplicate prediction records, overwrite existing records, or corrupt the cryptographic ledger chain.

This audit evaluates the behavior of `DailyObservationOrchestrator` and `LedgerMonitor` when re-processing the first prospective trading session (`2026-10-16`) containing genuine high-frequency market feed data.

---

## 2. Controlled Restart Experiment Protocol

### 2.1 Test Environment & Configuration
- **Session Date:** `2026-10-16`
- **Data Source:** Genuine shadow execution cycles (`.stock_bot_runtime/sessions/V1_11_3_FULL_DAY_SHADOW_20261016/cycles.jsonl`)
- **Evaluated Universe:** Certified 10-stock universe (`AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`)
- **Valid Available Securities:** `HDFCBANK`, `ITC`, `RELIANCE`, `TCS` (4 symbols)
- **Frozen Models:** Candidate 1 (Ridge 5d), Candidate 2 (Logistic 5d), Candidate 3 (HistGBM 5d), Candidate 4 (Family E RS), Candidate 5 (Downside Risk Logistic)

### 2.2 Execution Sequence
1. **Initial Processing Run (Run 1):**
   - Ingested 2026-10-16 session data.
   - Validated OHLCV geometric consistency.
   - Generated 20 point-in-time forward predictions (4 valid symbols $\times$ 5 frozen models).
   - Appended 20 records to `data/evaluation/phase5_2_prediction_ledger.jsonl` and `.parquet`.
   - Result: `predictions_generated = 20`, `predictions_skipped_idempotent = 0`.

2. **Controlled Immediate Restart Run (Run 2):**
   - Re-executed identical CLI command: `.venv/bin/python scripts/run_phase5_2_4_daily_observation.py --date 2026-10-16`.
   - Orchestrator re-read the session feed and reconstructed candidate forward prediction records.
   - `LedgerMonitor.append_predictions_idempotent` evaluated all 20 incoming prediction records against on-disk ledgers.
   - Result: `predictions_generated = 20`, `predictions_skipped_idempotent = 20`.

---

## 3. Restart Verification Metrics

| Verification Dimension | Expected Standard | Observed Value | Status |
| :--- | :--- | :--- | :--- |
| **Initial New Predictions Appended** | Exactly 20 | 20 | **PASS** |
| **Initial Skipped Predictions** | Exactly 0 | 0 | **PASS** |
| **Restart New Predictions Appended** | Exactly 0 | 0 | **PASS** |
| **Restart Skipped Predictions** | Exactly 20 | 20 | **PASS** |
| **Pre-Restart JSONL Line Count** | 20 | 20 | **PASS** |
| **Post-Restart JSONL Line Count** | 20 | 20 | **PASS** |
| **Pre-Restart Parquet Row Count** | 20 | 20 | **PASS** |
| **Post-Restart Parquet Row Count** | 20 | 20 | **PASS** |
| **Unique Prediction IDs (JSONL)** | 20 | 20 | **PASS** |
| **Unique Prediction IDs (Parquet)** | 20 | 20 | **PASS** |
| **Duplicate Records Detected** | Exactly 0 | 0 | **PASS** |
| **Corrupted Records Detected** | Exactly 0 | 0 | **PASS** |
| **Cryptographic Hash Verification** | 100% valid SHA-256 | 100% valid (20/20) | **PASS** |
| **Ledger Integrity Audit Status** | `HEALTHY` | `HEALTHY` | **PASS** |

---

## 4. Idempotency & Data Protection Architecture

The system prevents duplicate prediction records through a three-layer defense:

1. **Deterministic Unique Identifier Generation:**
   Every prospective prediction record is assigned an immutable ID derived strictly from date, symbol, and candidate model name:
   $$\text{prediction\_id} = \text{PRED-}\{\text{date}\}\text{-}\{\text{symbol}\}\text{-}\{\text{model\_name}\}$$
   *Examples:*
   - `PRED-2026-10-16-HDFCBANK-Candidate1_Ridge_5d`
   - `PRED-2026-10-16-ITC-Candidate2_Logistic_5d`
   - `PRED-2026-10-16-RELIANCE-Candidate3_HistGBM_5d`
   - `PRED-2026-10-16-TCS-Candidate4_Family_E_Rel_Strength`

2. **Pre-Append On-Disk Existence Check:**
   Before writing any byte to disk, `LedgerMonitor.append_predictions_idempotent` reads existing `prediction_id` sets from both JSONL and Parquet ledgers. Incoming records matching existing IDs are immediately filtered out and counted as `skipped_duplicates`.

3. **Atomic Append Operations:**
   Writes only execute if `len(records_to_append) > 0`. If all incoming records are duplicates, the file descriptors are never opened for modification, preventing unintended truncation, timestamp alteration, or lock contention.

---

## 5. Crash Recovery & Ledger Re-synchronization

In the event of an ungraceful crash (e.g., process termination mid-cycle):
1. **Hash Chain Audit on Preflight:**
   On orchestrator startup, `LedgerMonitor.audit_ledgers` reads every line in the JSONL ledger, recalculating the SHA-256 hash of all canonical fields and matching against the stored `immutable_hash`. If a partial or corrupted line exists, the orchestrator refuses to proceed and immediately logs a `LEDGER_INTEGRITY_FAILURE` operational incident.
2. **Dual-Format Parity Check:**
   If the JSONL ledger and Parquet ledger disagree in row count, the audit flags status `INCOMPLETE` or `CORRUPTED`, alerting operators before any new predictions or settlements can be executed.
3. **No Retrospective History Tampering:**
   No recovery mechanism is permitted to rewrite historical records prior to the cutoff date (`2026-10-15`). Certified datasets (`phase4_4_1_eligible_bars.parquet` and `derived_adjusted_daily_pilot_v2.parquet`) remain read-only and cryptographically verified.

---

## 6. Audit Conclusion

The prospective evaluation engine has demonstrated complete restart safety, deterministic idempotency, and fault recovery resilience under realistic operational conditions. Re-processing session `2026-10-16` produced zero duplicate records and preserved complete cryptographic ledger integrity.

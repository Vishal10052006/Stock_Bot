# Phase 5.2.4: Operational Recovery Report — Restart Safety, Fault Recovery & Incident Handling

**Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Components:** `daily_observation_orchestrator.py`, `incident_manager.py`, `ledger_monitor.py`  
**Date:** 2026-11-15T11:21:50+05:30  
**Phase:** Phase 5.2.4  

---

## 1. Overview & Operational Resilience Mandate

A quantitative observation pipeline operating over multi-month evaluation windows must survive hardware restarts, network timeouts, power interruptions, and process crashes without human intervention, duplicate records, or data loss.

Phase 5.2.4 achieves operational resilience through **stateless in-memory execution backed by deterministic on-disk ledgers**:
- No critical state is held exclusively in memory.
- All pipeline progress (pending predictions, settled outcomes, logged incidents) is reconstructed directly from append-only ledgers.
- Every operation is idempotent.

---

## 2. Failure Scenarios & Recovery Behaviors

### 2.1 Scenario 1: Process Interruption During Prediction Generation
- **Failure Condition:** The daily observation script crashes (e.g., SIGKILL, out-of-memory) after writing predictions for 3 out of 10 symbols.
- **Recovery Action:**
  1. The orchestrator is restarted by cron or operator.
  2. `LedgerMonitor.append_predictions_idempotent` queries existing committed `prediction_id`s in `phase5_2_prediction_ledger.jsonl`.
  3. The 3 already-committed predictions are recognized and skipped (`skipped=3`).
  4. The remaining 7 predictions are calculated and appended (`appended=7`).
- **Outcome:** Exact 10 predictions on record; zero duplicates; zero data loss.

### 2.2 Scenario 2: Process Interruption During Outcome Settlement
- **Failure Condition:** The daily script crashes while settling 5-day outcomes for a cohort of predictions.
- **Recovery Action:**
  1. Upon restart, `_settle_eligible_outcomes` scans the prediction ledger against the outcome ledger.
  2. Predictions with existing entries in `phase5_2_outcome_ledger.jsonl` are marked settled.
  3. Only unsettled predictions that have satisfied the 5-session completed horizon are processed.
- **Outcome:** Zero duplicate settlements; remaining outcomes settled cleanly.

### 2.3 Scenario 3: Duplicate Daily Execution
- **Failure Condition:** An operator or scheduler accidentally triggers `run_phase5_2_4_daily_observation.py` multiple times for the same session date.
- **Recovery Action:**
  1. Orchestrator detects all candidate predictions for that date already exist on disk.
  2. Reports `predictions_skipped_idempotent = N`, `predictions_generated = 0`.
  3. Emits daily report showing `HEALTHY` with zero new writes.
- **Outcome:** 100% idempotent; no duplicate records created.

### 2.4 Scenario 4: Missing or Corrupted Market Feed
- **Failure Condition:** A market data provider delivers an empty file, missing symbols, or corrupted OHLC data.
- **Recovery Action:**
  1. `MarketDataQualityMonitor` catches the anomaly fail-closed.
  2. Quarantines affected symbols and logs an `OperationalIncident` with severity `ERROR`.
  3. No predictions are generated for corrupted symbols.
  4. Daily report marks session as `DEGRADED` (if partial) or `FAILED` (if total).
- **Outcome:** Corrupted data never contaminates model inference or prospective ledgers.

### 2.5 Scenario 5: Model Hash Mismatch / Unauthorized Modification
- **Failure Condition:** A model artifact on disk is accidentally edited or replaced with an uncertified checkpoint.
- **Recovery Action:**
  1. `ModelIntegrityMonitor` detects SHA-256 hash mismatch during preflight.
  2. Raises `MODEL_CHECKSUM_MISMATCH` with severity `CRITICAL`.
  3. Prediction cycle immediately halts before reading market data.
  4. No fallback model is loaded.
- **Outcome:** Prevents silent model drift; operator intervention required.

---

## 3. Incident Lifecycle & Classification Matrix

All incidents are persisted to [data/evaluation/incidents/operational_incidents.jsonl](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/evaluation/incidents/operational_incidents.jsonl):

| Incident Category | Default Severity | Stage | Automatic Action |
| :--- | :---: | :--- | :--- |
| `MARKET_DATA_MISSING` | `ERROR` | Data Ingestion | Reject session or missing symbols |
| `MARKET_DATA_INVALID` | `ERROR` | Data Quality Monitor | Quarantine invalid symbols |
| `MARKET_DATA_STALE` | `WARNING` | Data Quality Monitor | Flag warning in daily report |
| `MODEL_CHECKSUM_MISMATCH`| `CRITICAL`| Model Integrity Monitor| **Halt cycle immediately** |
| `MODEL_LOAD_FAILURE` | `CRITICAL`| Model Integrity Monitor| **Halt cycle immediately** |
| `FEATURE_SCHEMA_MISMATCH`| `CRITICAL`| Schema Validation | **Halt cycle immediately** |
| `PREDICTION_FAILURE` | `ERROR` | Prediction Generation | Log error, exclude affected prediction |
| `LEDGER_INTEGRITY_FAILURE`| `CRITICAL`| Ledger Monitor | Flag ledger corruption, alert operator |
| `DUPLICATE_RECORD` | `ERROR` | Ledger Monitor | Reject duplicate write |
| `OUTCOME_SETTLEMENT_FAILURE`| `WARNING` | Outcome Settlement | Defer settlement to next cycle |
| `HISTORICAL_BOUNDARY_VIOLATION`| `CRITICAL`| Boundary Guard | **Halt cycle immediately** |
| `GOVERNANCE_VIOLATION` | `CRITICAL`| Governance Guard | **Halt cycle immediately** |

---

## 4. Recovery Testing Evidence

All restart and recovery routines were validated by automated tests in [tests/ml/test_phase5_2_4_prospective_operations.py](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/ml/test_phase5_2_4_prospective_operations.py):
- `test_phase5_2_4_prediction_ledger_idempotency`: **PASSED**
- `test_phase5_2_4_outcome_ledger_duplicate_settlement_rejection`: **PASSED**
- `test_phase5_2_4_incident_manager_persistence`: **PASSED**
- `test_phase5_2_4_orchestrator_non_trading_day`: **PASSED**
- `test_phase5_2_4_orchestrator_historical_boundary_violation`: **PASSED**

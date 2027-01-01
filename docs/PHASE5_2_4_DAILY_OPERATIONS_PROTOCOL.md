# Phase 5.2.4: Daily Operations Protocol — Standard Operating Procedures (SOP)

**Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Target Environment:** Linux / Python 3.14+  
**Date:** 2026-11-15T11:22:10+05:30  
**Phase:** Phase 5.2.4  

---

## 1. Purpose & Scope

This Standard Operating Procedure (SOP) defines the daily operational lifecycle for prospective model evaluation and paper portfolio observation in STOCK_BOT.

**Strict Boundaries:**
- The pipeline executes exclusively in `OBSERVATION_ONLY` mode.
- No live broker connections, real capital, or order placement are permitted.
- The 5 candidate models remain permanently frozen.
- All evaluation occurs on newly observed NSE market sessions strictly after `2026-10-15`.

---

## 2. Daily Execution Schedule (IST)

| Timing (IST) | Operational Stage | Responsible Subsystem | Primary Output |
| :--- | :--- | :--- | :--- |
| **09:15–15:30** | NSE Regular Trading Session | Market Feed / Exchange | Live market trades |
| **16:00** | Daily Observation Trigger | Scheduler / Cron | Orchestrator startup |
| **16:01** | Calendar & Cutoff Check | `NSETradingCalendar` | Session verification |
| **16:02** | Model Integrity Preflight | `ModelIntegrityMonitor` | SHA-256 hash match |
| **16:03** | Market Data Quality Audit | `MarketDataQualityMonitor` | Fail-closed data validation |
| **16:05** | Point-in-Time Prediction | `DailyObservationOrchestrator` | Appended to `prediction_ledger.jsonl` |
| **16:07** | 5-Session Outcome Settlement | `LedgerMonitor` | Appended to `outcome_ledger.jsonl` |
| **16:08** | Ledger Hash Verification | `LedgerMonitor` | Hash chain audit |
| **16:10** | Daily Report Emission | `DailyObservationOrchestrator` | `daily_operations_{date}.json & .md` |

---

## 3. CLI Execution Reference

### 3.1 Normal Daily Cycle (Current Date)
```bash
.venv/bin/python scripts/run_phase5_2_4_daily_observation.py
```
- Automatically determines today's date.
- Executes calendar check, model integrity audit, data validation, prediction generation, outcome settlement, and report emission.

### 3.2 Specific Session Date Execution
```bash
.venv/bin/python scripts/run_phase5_2_4_daily_observation.py --date 2026-10-16
```

### 3.3 Preflight Health & Audit Mode (Read-Only)
```bash
.venv/bin/python scripts/run_phase5_2_4_daily_observation.py --check-only --date 2026-10-16
```
- Performs calendar detection, model hash verification, and ledger audits without writing predictions or outcomes.

### 3.4 Outcome Settlement Only
```bash
.venv/bin/python scripts/run_phase5_2_4_daily_observation.py --settle-only --date 2026-10-26
```
- Scans for predictions eligible for five-session completed settlement and records realized outcomes.

---

## 4. Operational Health States & Triage

Every cycle reports one of four explicit health states:

### 1. `HEALTHY`
- Calendar confirmed active trading session.
- All 5 model hashes match registered values.
- Market data for all 10 universe securities passed geometric and consistency validation.
- Predictions generated and persisted idempotently.
- Outcomes settled for mature cohorts.
- **Action:** No operator intervention required.

### 2. `DEGRADED`
- Partial session: 1 or more securities exhibited missing or invalid data, but other securities were clean.
- Predictions generated strictly for clean securities.
- Operational incidents logged for rejected securities.
- **Action:** Review `data/evaluation/reports/daily_operations_{date}.md`. Check data feed for affected symbols.

### 3. `FAILED`
- Catastrophic issue encountered: missing mandatory columns, model checksum mismatch, broker enabled, or historical boundary violation.
- Entire prediction cycle aborted before writes.
- Critical incident logged in `data/evaluation/incidents/operational_incidents.jsonl`.
- **Action:** Operator alert triggered. Investigate incident log. Do NOT manually force predictions.

### 4. `NO_TRADING_SESSION`
- Target date is a Saturday, Sunday, or official NSE trading holiday.
- Zero predictions generated; clean exit code 0.
- **Action:** Expected behavior; no action required.

---

## 5. Incident Escalation & Response Matrix

| Incident Category | Severity | Immediate Pipeline Action | Operator Response |
| :--- | :---: | :--- | :--- |
| `GOVERNANCE_VIOLATION` | `CRITICAL` | Halt immediately | Verify `STOCK_BOT_LIVE_BROKER_ENABLED=false` |
| `MODEL_CHECKSUM_MISMATCH`| `CRITICAL` | Halt immediately | Restore certified frozen artifact from git |
| `HISTORICAL_BOUNDARY_VIOLATION`| `CRITICAL`| Halt immediately | Ensure session date is $> 2026-10-15$ |
| `FEATURE_SCHEMA_MISMATCH`| `CRITICAL` | Halt immediately | Verify feed column schema |
| `MARKET_DATA_MISSING` | `ERROR` | Exclude missing symbol | Re-fetch session bhavcopy from exchange |
| `MARKET_DATA_INVALID` | `ERROR` | Quarantine symbol | Inspect symbol prices for bad ticks |
| `DUPLICATE_RECORD` | `ERROR` | Reject duplicate write | Check data feed deduplication |
| `OUTCOME_SETTLEMENT_FAILURE`| `WARNING` | Defer to next cycle | Verify price availability on session $t+5$ |

---

## 6. Prohibited Actions

1. **NEVER** set `STOCK_BOT_LIVE_BROKER_ENABLED=true`.
2. **NEVER** edit or overwrite `data/evaluation/phase5_2_prediction_ledger.jsonl` or `phase5_2_outcome_ledger.jsonl` manually.
3. **NEVER** retrain or replace the 5 frozen models in `data/models/phase5_frozen/`.
4. **NEVER** backfill historical data into prospective ledgers.
5. **NEVER** fabricate missing bars or forward-fill prices.

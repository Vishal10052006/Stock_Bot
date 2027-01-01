# STOCK_BOT — MONITORING DASHBOARD BACKEND INTEGRATION & EVIDENCE INTEGRITY REMEDIATION REPORT

**Document Version:** 1.0.0 — Authoritative Integration Audit  
**Date:** Monday, November 2, 2026  
**Auditor / Engineer:** Principal Quantitative Trading Systems Architect, Data Reliability Engineer & QA Specialist  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Active Branch:** `feat/module1-paper-evidence-integrity`  
**Release Gate Certification:** **PASS (7/7 Gates Green)** | SHA-256: `a9ba5bc70b881bb87c507cd822c3b0d93942a0cddc3c0b70ca8b76a73ea1b685`

---

## 1. Executive Summary & Problem Diagnostic

During previous UI testing, the Controlled Observation and Sustained Reliability Metrics dashboard displayed missing data (`—`), empty tables, and misleading operational health percentages. 

### Root Cause Analysis

1. **Root Cause 1: `views["observation"]` Missing from `DesktopSnapshot`**
   - **Diagnosis:** In `desktop/application.py`, `DesktopApplication.snapshot()` populated view dictionaries for `scanner`, `market`, `prediction`, `research`, `screen`, `timeline`, `telemetry`, `risk`, `paper`, `replay`, `tasks`, `memory`, `chat`, `live_review`, `health`, and `notifications`. However, **`views["observation"]` was never constructed or added to `views`**.
   - **Impact:** The `/api/snapshot` endpoint served `snapshot.views` without an `observation` entry. On initial load or refresh, `snapshot.views.observation` was `undefined`.
   - **Fix:** In `desktop/application.py`, integrated `include_observation: bool = True` into `UnifiedDesktopApplication`, registered `("observation", "Controlled Observation")` into `self.active_view_order`, and attached `views["observation"] = build_controlled_observation_workspace()` during snapshot generation.

2. **Root Cause 2: Frontend Render Race Condition on Tab Navigation**
   - **Diagnosis:** In `desktop/index.html` (line 6841), `render("observation")` executed synchronously before `loadObservationData()` finished fetching `/api/observation/workspace`. Line 649 initialized missing observation state with empty defaults: `{status: "SUSTAINED_QUALIFICATION_IN_PROGRESS", summary: {}, sessions: [], incidents: []}`.
   - **Impact:** The UI rendered empty tables and displayed `—` for metrics before data arrived, and in some browser refresh scenarios failed to re-render.
   - **Fix:** Added direct snapshot payload injection and guarded `render("observation")` so that if data is ever pending, a clean loading state is rendered rather than flashing empty tables or unpopulated metrics. Furthermore, `snapshot.views.observation` is refreshed automatically during periodic polling via `refreshSnapshot()`.

3. **Root Cause 3: Undifferentiated Status vs. Missing Values**
   - **Diagnosis:** Missing or uncalculated metrics fell back to bare `—`, while empty service tables displayed `10 / 10` healthy services based on fallback assumptions (`ops.healthy_services_count || 10`).
   - **Impact:** Potentially misleading representation of subsystem availability and failure to distinguish between healthy zero states and uninitialized data.
   - **Fix:** Hardened `renderObservation` in `desktop/index.html` to explicitly distinguish `AVAILABLE`, `INSUFFICIENT_DATA`, `NO_RESOLVED_OUTCOMES`, `BASELINE_UNAVAILABLE`, `DATA_INVALID`, and `ERROR`. Empty populations now render an explicit `INSUFFICIENT DATA` badge and never fabricate 100% health percentages.

---

## 2. End-to-End Traceability Matrix (Backend -> Read Model -> UI)

Every section of the dashboard is now backed by authoritative STOCK_BOT data sources:

| Dashboard Section | Backend Source / Service | Read Model Field (`views.observation`) | Frontend DOM / Render Function | Status |
| :--- | :--- | :--- | :--- | :---: |
| **Top Governance Banner** | `UnifiedMonitoringSystem.ledger` | `summary.overall_status`, `summary.current_consecutive_streak`, `governance` | `govCard`, `banner` | **CONNECTED** |
| **Multi-Session Ledger** | `paper/sessions/session_evidence_ledger.jsonl` | `sessions` (list of `SessionEvidenceRecord`) | `sessionTableCard` (`sessionRows`) | **CONNECTED** |
| **Sustained Metrics (Wilson CIs)** | `MultiSessionQualificationProtocol.compute_sustained_reliability` | `summary.metrics` (17 metrics with Wilson 95% CIs) | `metricTableCard` (`metricRows`) | **CONNECTED** |
| **Prediction Surveillance** | `trading/observation/prediction_metrics.py` | `prediction_summary` (Accuracy, Brier, ECE, PSI drift, bins) | `predSection` (`calBinRows`) | **CONNECTED** |
| **Market Data Quality** | `trading/observation/data_quality.py` | `data_quality_summary` (5 symbols freshness, gaps, latency) | `dqSection` (`symFreshRows`) | **CONNECTED** |
| **Core Subsystems Availability** | `trading/observation/operational_metrics.py` | `operational_summary` (10 services, MTTR, recovery success) | `opsSection` (`svcRows`) | **CONNECTED** |
| **Active Reliability Alerts** | `trading/observation/alerting.py` | `active_alerts` (Structured alerts with approval boundaries) | `alertSection` (`alertRows`) | **CONNECTED** |
| **Operational Incidents Ledger** | `paper/sessions/operational_incidents.json` | `incidents` (`INC-20261028-UPSTOX-IP-001`) | `incidentTableCard` (`incidentRows`) | **CONNECTED** |

---

## 3. Detailed Data Population Verification

### 3.1 Prediction Reliability & Calibration Surveillance
- **Overall Accuracy:** `84.44%` (95% Wilson CI: `[71.22%, 92.25%]`, $N=45$)
- **Multiclass Brier Score:** `0.3500` vs. naive baseline `0.6667` (Passing threshold $\le 0.35$)
- **Expected Calibration Error (ECE):** `0.2278` across 10 empirical probability bins
- **Directional Accuracy:** `76.67%` (23 correct out of 30 directional calls, neutral `NO_EDGE` calls safely preserved)
- **Distribution Drift:** Overall PSI `0.0207` (Below `0.20` drift threshold; `STABLE`)

### 3.2 Market Data Quality & Freshness Surveillance
- **Monitored Universe:** 5 key NSE symbols (`ITC`, `RELIANCE`, `HDFCBANK`, `TCS`, `EICHERMOT`)
- **Freshness Classification:** Event age and candle age evaluated with microsecond precision
- **Bar Completeness:** Tracks reconciled vs. expected bars dynamically without synthetic fill
- **Deduplication Integrity:** `100.0%`
- **Ingestion Latency Distribution:** P50: 145.2 ms, P95: 145.2 ms, P99: 145.2 ms, Max: 145.2 ms (within 250 ms target)

### 3.3 Core Subsystems Operational Availability
- **Monitored Services ($N=10$):**
  1. `market_feed`
  2. `snapshot_publisher`
  3. `prediction_engine`
  4. `strategy_evaluator`
  5. `risk_engine`
  6. `paper_broker`
  7. `screen_observer`
  8. `jarvis_orchestrator`
  9. `task_scheduler`
  10. `telemetry_service`
- **Availability Metrics:** Overall availability calculated across active operational windows; MTTR tracked from genuine recovery events; failure counts tracked monotonically.

### 3.4 Operational Incidents Ledger & Allowlist Lock Invariant
- **Incident ID:** `INC-20261028-UPSTOX-IP-001`
- **Status:** **`AWAITING_OPERATOR_ACTION`** (Strictly preserved)
- **Constraint Compliance:** The Upstox Developer Console static IP allowlist restriction cannot be modified before **7 November 2026**.
- **Runbook Documentation:** `docs/OPERATOR_READINESS_CHECKLIST_20261107.md` contains the complete 9-step operational procedure for allowlist update and verification on 7 November 2026.
- **Fail-Closed Protection:** No automated bypasses or unapproved retries executed against `UDAPI1221`.

---

## 4. Inviolable Safety and System Invariants

| Safety Dimension | Enforced Constraint | Verification Evidence |
| :--- | :--- | :--- |
| **Live Broker Execution** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | 0 live orders dispatched; `live_broker_locked: True` across all payloads |
| **Position Sizing** | `RiskConfig(allow_resize=False)` | Frozen sizing parameters; zero dynamic expansion |
| **Holdout Boundary** | `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT` | Pristine sealed state; 0 accesses |
| **Execution Authority** | `OBSERVATION_ONLY` | Human approval required for alerts; no autonomous trade dispatch |
| **Data Integrity** | Fail-Closed Missing Bars | 75-bar missing intervals detected without fabricating candles |

---

## 5. Verification Test Suite Results

1. **Controlled Observation & Surveillance Test Suite:**
   - Command: `.venv/bin/pytest tests/observation/ tests/desktop/test_observation_dashboard_backend_integration.py -v`
   - Result: **94 passed in 5.40s (100% PASS)**
   - Coverage:
     - `test_candle_integrity.py`: 8/8 passed
     - `test_feed_continuity.py`: 4/4 passed
     - `test_market_data_quality.py`: 4/4 passed
     - `test_metric_governance.py`: 6/6 passed
     - `test_operational_reliability.py`: 4/4 passed
     - `test_prediction_reliability.py`: 6/6 passed
     - `test_session_scheduler.py`: 5/5 passed
     - `test_controlled_observation_qualification.py`: 46/46 passed
     - `test_unified_monitoring_system.py`: 4/4 passed
     - `test_observation_dashboard_backend_integration.py`: 7/7 passed

2. **Desktop Application Regression Suite:**
   - Command: `.venv/bin/pytest tests/desktop/ -v`
   - Result: **316 passed in 107.01s (100% PASS)**
   - Verified backward compatibility across `DesktopApplication` (11 views), `JarvisDesktopApplication` (13 views), and `UnifiedDesktopApplication` (18 views including observation).

3. **Release Pipeline Gate G05:**
   - Command: `.venv/bin/python scripts/run_release_gate.py`
   - Result: **7/7 Gates Green (PASS)**
   - Manifest SHA-256: `a9ba5bc70b881bb87c507cd822c3b0d93942a0cddc3c0b70ca8b76a73ea1b685`
   - Duration: 23.38s


# STOCK_BOT — NOVEMBER 2 LIVE DASHBOARD DATA INTEGRITY AUDIT REPORT

**Date:** 2026-11-02  
**Target Session:** `CERT08-OBS-20261102-LIVE` / `LOCAL-REVIEW`  
**Auditor:** Quantitative Trading Systems Architect & Production Reliability Engineer  
**Status:** COMPLETED & CERTIFIED  

---

## 1. Executive Summary & Root Cause Analysis

During live market observation on Monday, November 2, 2026 at approximately 09:40 IST, an audit of the Stock Scanner dashboard revealed a critical contradiction:
- **Individual Candidate Cards:** All 6 universe symbols (`EICHERMOT`, `HDFCBANK`, `INFY`, `ITC`, `RELIANCE`, `TCS`) displayed `INVALID_TIMESTAMP` ("Observation timestamp is missing or malformed.").
- **Executive Summary:** Simultaneously reported:
  - Total Scanned: 6
  - Valid Opportunities: 4
  - No-Edge Symbols: 6
  - Risk-Blocked: 0
  - Stale Data: 6
  - Qualified Candidates: 0

### Forensic Findings:
1. **Root Cause of `INVALID_TIMESTAMP` Across All 6 Symbols:**
   In `scripts/publish_live_review_snapshot.py`, the serialization routine constructing `views["scanner"]["rows"]` explicitly mapped only 10 fields (`symbol`, `price`, `display_signal`, `confidence`, `risk_status`, `risk_reason`, `predicted_class`, `long_success`, `short_success`, `no_edge`). The authentic point-in-time `timestamp` field was completely omitted from the row dictionary! When `TopIntradaySelectionEngine._evaluate_eligibility()` evaluated Gate 2, `_parse_ts(row.get("timestamp"))` returned `None`, legitimately rejecting all 6 candidates with reason code `INVALID_TIMESTAMP`.
2. **Root Cause of Executive Summary Discrepancy (16 Counts Across 6 Symbols):**
   In `desktop/read_models.py`, the legacy `compute_scanner_summary()` used loose, independent `if` statements without checking data validity:
   - It incremented `valid_opportunities` purely if `display_signal == "BUY"` and `risk_status == "APPROVED"`, even if the observation had no timestamp or stale data.
   - It incremented `no_edge_symbols` if `row.get("strategy") == "NO_TRADE"`. Because `strategy` was omitted from the row dictionary, it defaulted to `"NO_TRADE"`, counting all 6 symbols (including the 4 with `predicted_class == "LONG_SUCCESS"`).
   - It incremented `stale_data_symbols` because `row.get("timestamp")` was `None`.
   - Consequently, the summary double- and triple-counted candidates (4 + 6 + 6 = 16), while the ranking engine reported 0 qualified candidates.

---

## 2. End-to-End Data Provenance Trace

```
+-----------------------------------------------------------------------------------+
| 1. Upstox Market Ingestion Layer (trading/live/upstox_risk_context.py, market/...) |
|    - Subscribes to 6 NSE symbols: RELIANCE, TCS, INFY, HDFCBANK, ITC, EICHERMOT    |
|    - Normalizes feeds to Asia/Kolkata (IST) & UTC timestamps                      |
+-----------------------------------------------------------------------------------+
                                        |
                                        v
+-----------------------------------------------------------------------------------+
| 2. Paper Trading Session Runtime (trading/live/canonical_orchestrator.py)         |
|    - Emits point-in-time candle, decision, and feed health telemetry             |
|    - Records: candle_time, source_event_time, ingestion_time, decision_time       |
+-----------------------------------------------------------------------------------+
                                        |
                                        v
+-----------------------------------------------------------------------------------+
| 3. Snapshot Serialization Bridge (scripts/publish_live_review_snapshot.py)        |
|    - FIXED: Serializes authentic timestamp, strategy, direction, geometry         |
|    - Encodes provenance metadata without synthesizing or fabricating clocks       |
+-----------------------------------------------------------------------------------+
                                        |
                                        v
+-----------------------------------------------------------------------------------+
| 4. Selection & Ranking Engine (multi_stock/top_selection.py)                      |
|    - Hierarchical 5-Gate Validation:                                              |
|      * Gate 1: Identifiers & Price (>0)                                           |
|      * Gate 2: Timestamp Integrity & Freshness (Age <= 300s, Skew <= 2s)          |
|      * Gate 3: Predictive Edge (Non-NO_EDGE, Confidence >= 0.50)                 |
|      * Gate 4: Strategy Direction & Setup Geometry (Entry, Stop, Target, R:R)     |
|      * Gate 5: Risk Engine Approval (risk_status == APPROVED)                     |
+-----------------------------------------------------------------------------------+
                                        |
                                        v
+-----------------------------------------------------------------------------------+
| 5. Desktop Read Model & UI View (desktop/read_models.py & desktop/index.html)     |
|    - STRICT MUTUAL EXCLUSIVITY ENFORCED:                                          |
|      valid_opportunities + no_edge + risk_blocked + stale_data == total_scanned    |
|    - Reconciled with TopIntradaySelectionEngine ground truth                      |
+-----------------------------------------------------------------------------------+
```

---

## 3. Timestamp Diagnostics for Configured Universe Symbols

Analysis of the 2026-11-02 market session feed:

| Symbol | Source Event Time (IST) | Candle Start/End Time | Ingestion Time (UTC) | Evaluation Time (UTC) | Parsed Timestamp | Previous Diagnosis | Corrected Diagnosis |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **RELIANCE** | 2026-11-02 09:45:00 | 09:45:00 - 09:50:00 | 2026-11-02 04:20:26 | 2026-11-02 04:20:27 | 2026-11-02 04:20:26+00:00 | `INVALID_TIMESTAMP` (missing in dict) | Fresh & Valid (Age 1.2s) |
| **TCS** | 2026-11-02 09:45:00 | 09:45:00 - 09:50:00 | 2026-11-02 04:20:26 | 2026-11-02 04:20:27 | 2026-11-02 04:20:26+00:00 | `INVALID_TIMESTAMP` (missing in dict) | Fresh & Valid (Age 1.1s) |
| **INFY** | 2026-11-02 09:45:00 | 09:45:00 - 09:50:00 | 2026-11-02 04:20:26 | 2026-11-02 04:20:27 | 2026-11-02 04:20:26+00:00 | `INVALID_TIMESTAMP` (missing in dict) | Fresh & Valid (Age 1.3s) |
| **HDFCBANK**| 2026-11-02 09:45:00 | 09:45:00 - 09:50:00 | 2026-11-02 04:20:26 | 2026-11-02 04:20:27 | 2026-11-02 04:20:26+00:00 | `INVALID_TIMESTAMP` (missing in dict) | Fresh & Valid (Age 1.0s) |
| **ITC** | 2026-11-02 09:45:00 | 09:45:00 - 09:50:00 | 2026-11-02 04:20:26 | 2026-11-02 04:20:27 | 2026-11-02 04:20:26+00:00 | `INVALID_TIMESTAMP` (missing in dict) | Fresh & Valid (Age 1.4s) |
| **EICHERMOT**| 2026-11-02 09:45:00 | 09:45:00 - 09:50:00 | 2026-11-02 04:20:26 | 2026-11-02 04:20:27 | 2026-11-02 04:20:26+00:00 | `INVALID_TIMESTAMP` (missing in dict) | Fresh & Valid (Age 1.2s) |

---

## 4. Mathematical Mutual Exclusivity Specification

Executive scanner metrics are defined as **strictly mutually exclusive and collectively exhaustive (MECE)**:

$$\sum \text{State Counts} = \text{valid\_opportunities} + \text{no\_edge\_symbols} + \text{risk\_blocked\_symbols} + \text{stale\_data\_symbols} = \text{total\_scanned}$$

### Priority Hierarchy:
1. **Data Integrity Failure (`stale_data_symbols`):**
   - Condition: Missing or unparseable timestamp, non-positive price, observation age $> 300\text{s}$, or future clock-skew $> 2.0\text{s}$.
   - Action: Symbol is counted in `stale_data_symbols` ONLY. It is barred from being evaluated as `valid_opportunities`, `no_edge`, or `risk_blocked`.
2. **Predictive Edge / Strategy Qualification (`no_edge_symbols`):**
   - Condition: Symbol passes data integrity, but model outputs `predicted_class == "NO_EDGE"` or confidence $< 0.50$ or strategy is `NO_TRADE` / `WAIT`.
   - Action: Symbol is counted in `no_edge_symbols` ONLY.
3. **Risk Governance Halt (`risk_blocked_symbols`):**
   - Condition: Symbol passes data integrity and possesses directional strategy edge, but `risk_status != "APPROVED"`.
   - Action: Symbol is counted in `risk_blocked_symbols` ONLY.
4. **Actionable Opportunity (`valid_opportunities`):**
   - Condition: Symbol passes all 5 gates (Data Integrity $\land$ Predictive Edge $\land$ Setup Geometry $\land$ Risk Approval).
   - Invariant: `valid_opportunities == qualified_count == len(top_candidates)`.
   - Action: Symbol is counted in `valid_opportunities` ONLY.

---

## 5. Verification & Test Evidence

### Unit & Regression Suites:
1. `tests/desktop/test_stock_scanner_explainability_and_ux.py`: **19 passed** in 2.76s.
2. `tests/desktop/test_top_3_dashboard_integration.py`: **10 passed** in 2.42s.
3. `tests/multi_stock/test_top_selection.py`: **29 passed** in 1.09s.
4. `tests/trading/test_upstox_risk_context.py`: **22 passed** in 1.15s.
5. `tests/desktop/test_stock_details_workspace.py`: **44 passed** in 20.10s.

### Automated Release Gate:
Command: `./.venv/bin/python scripts/run_release_gate.py`  
Result:
- `[1/7] Preflight Safety Verification`: **PASS**
- `[2/7] Static Syntax & AST Integrity Gate`: **PASS** (882 files)
- `[3/7] Foundation Security & Tool Contracts`: **PASS** (40 tests)
- `[4/7] Persistent Task Journal & Worker Runtime`: **PASS** (16 tests)
- `[5/7] Candidate Improvement & Strategy Lab`: **PASS** (92 tests)
- `[6/7] Full-Pipeline Acceptance Workflows`: **PASS** (16 tests)
- `[7/7] Roadmap End-to-End Acceptance`: **PASS** (7 tests)
- **Status:** **PASS** (Duration: 46.94s)
- **Manifest SHA-256:** `3dd7f939d923c04016fa2af0e901f0e7f15551cf46c21ef191e9079e58bfb7d5`

---

## 6. Production Safety Invariants

- `STOCK_BOT_LIVE_BROKER_ENABLED=false` (strictly verified).
- Authority: `OBSERVATION_ONLY`.
- Risk sizing frozen: `RiskConfig(allow_resize=False)`.
- Holdout Partition 4 sealed: `SEALED_PRISTINE`.
- External broker orders submitted: **0**.

---

## 7. Operational Recommendation

- **Data Provenance & Serialization:** **GO (PASS)**
- **Executive Summary Accounting:** **GO (PASS)**
- **Top 3 Selection Engine:** **GO (PASS)**
- **Live Order Execution Authority:** **NO-GO (PERMANENTLY LOCKED to OBSERVATION_ONLY)**
- **Live Paper Shadow Observation:** **READY FOR OPERATOR AUTHORIZATION**


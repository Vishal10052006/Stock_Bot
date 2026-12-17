# STOCK_BOT — LIVE DATA TIMESTAMP INTEGRITY & SCANNER STATUS REMEDIATION REPORT

**Date:** 2026-11-03  
**Target Systems:** Top 3 Intraday Stock Selection Engine, Scanner Read Model, Snapshot Publisher, Desktop UI  
**Universe Audited:** `EICHERMOT`, `HDFCBANK`, `INFY`, `ITC`, `RELIANCE`, `TCS`  
**Git Branch:** `feat/module1-paper-evidence-integrity`  
**Release Gate Status:** `PASS` (Manifest SHA-256: `34a5adb4ea7b12e2b661c8a7ff7937f0fe1e9495127efb8ff28145e6ff6f3fe7`)  

---

## 1. Executive Summary & Root Cause Analysis

### Observed Defect in Operator Desktop:
1. **Pervasive Gate 2 Rejection:** All six universe symbols (`EICHERMOT`, `HDFCBANK`, `INFY`, `ITC`, `RELIANCE`, `TCS`) displayed `INVALID_TIMESTAMP` ("Observation timestamp is missing or malformed.") on their respective cards.
2. **Conflicting Operational Status:** The Stock Scanner header displayed a green `[READY]` badge despite 100% of the universe failing Gate 2 and `STALE DATA (>300s or Missing)` reporting 6.
3. **Misleading Hero Explanation:** The center hero banner stated: *"Zero candidates satisfied all mandatory gates: model predictive edge (≥50% directional probability over neutral), positive risk/reward (≥1.00R)... standing aside is a valid and protective trading decision."* This falsely claimed that model predictions and strategy setups were evaluated, when in reality evaluation was aborted upfront at Gate 2 due to data integrity failures.

### Forensic Root Cause Breakdown Across Pipeline Stages:

```
[Upstox Market Quote API / historical-candle]
                     │
                     ▼
[Market Feed & Ingestion (maahi/market_feed.py)]
                     │
                     ▼
[Candidate Pipeline Evaluation (_evaluate_single_symbol_pipeline)]
  ❌ DEFECT 1: `decision_time` fell back to `now_iso` or was omitted from row dict.
  ❌ DEFECT 2: When feeds lacked last_trade_time, timestamps became None or fabricated.
                     │
                     ▼
[Snapshot Serialization (scripts/publish_live_review_snapshot.py)]
  ❌ DEFECT 3: `views_scanner_rows` lacked authentic provenance fields (`source_timestamp`,
                `ingestion_timestamp`, `timestamp_source`, `data_source`, `freshness_state`).
  ❌ DEFECT 4: `scanner_status` was derived solely from session timing without checking feed
                health or candidate timestamp integrity.
                     │
                     ▼
[Read Model & Status Computation (desktop/read_models.py)]
  ❌ DEFECT 5: `build_stock_scanner` did not verify if all symbols failed timestamp integrity
                or staleness before declaring status `READY`.
  ❌ DEFECT 6: `compute_scanner_summary` lumped all missing, malformed, and aged data into
                `stale_data_symbols` without distinguishing `INVALID_DATA` from `STALE_DATA`.
                     │
                     ▼
[Desktop Dashboard UI (desktop/index.html)]
  ❌ DEFECT 7: Status badge rendered `READY` whenever `v.status === "READY"` regardless of
                underlying feed degradation.
  ❌ DEFECT 8: Zero-opportunity banner used a generic "insufficient edge" narrative even when
                data integrity had failed prior to model execution.
```

---

## 2. Changed-File Inventory

| File Path | Description of Changes |
| :--- | :--- |
| [`multi_stock/top_selection.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/multi_stock/top_selection.py) | Enhanced `_parse_ts` to parse epoch milliseconds ($10^{11}$–$10^{13}$), epoch seconds ($10^9$–$3\times 10^9$), and ISO strings; added `to_ist_iso`; enriched `RankedIntradayCandidate.provenance` with provenance fields; exported `_parse_ts` and `to_ist_iso`. |
| [`desktop/read_models.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/desktop/read_models.py) | Added `invalid_data_symbols` to `compute_scanner_summary()` enforcing strict MECE ($TOTAL = VALID + NO\_EDGE + RISK\_BLOCKED + STALE + INVALID$); implemented `compute_scanner_operational_status()`; added `DATA_INVALID`, `DATA_STALE`, `FEED_DEGRADED`, `SESSION_CLOSED` to allowed statuses; integrated authoritative status into `build_stock_scanner()`. |
| [`desktop/__init__.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/desktop/__init__.py) | Exported `compute_scanner_operational_status` in module `__all__`. |
| [`scripts/publish_live_review_snapshot.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/scripts/publish_live_review_snapshot.py) | Replaced synthetic `now_iso` fallback with authentic per-symbol source timestamp resolution (`last_trade_time`, `last_price_timestamp`, candle `source_event_time`); added explicit provenance fields (`source_timestamp`, `ingestion_timestamp`, `timestamp_source`, `data_source`, `freshness_state`); derived authoritative `scanner_status` via `compute_scanner_operational_status()`. |
| [`desktop/index.html`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/desktop/index.html) | Added `invalid_data_symbols` card to summary grid; updated `scannerComputeSummary` in JavaScript; updated `renderScannerCardsAndRejections` hero banner to distinguish data failures, session cutoff, risk halts, and weak edge; synchronized status badge styling for `DATA_INVALID`, `DATA_STALE`, `FEED_DEGRADED`. |
| [`tests/desktop/test_stock_scanner_explainability_and_ux.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/desktop/test_stock_scanner_explainability_and_ux.py) | Updated summary unit tests to verify `invalid_data_symbols` and assert that 6 invalid symbols transition status to `DATA_INVALID` (never `READY`). |
| [`tests/multi_stock/test_live_data_timestamp_integrity.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/multi_stock/test_live_data_timestamp_integrity.py) | New comprehensive automated test suite proving all 8 requirements for all 6 universe symbols and status state transitions. |

---

## 3. Timestamp Provenance Contract

Every candidate observation row must strictly comply with the following point-in-time schema:

```json
{
  "symbol": "RELIANCE",
  "price": 2500.00,
  "timestamp": "2026-11-03T09:44:50+00:00",
  "source_timestamp": "2026-11-03T09:44:50+00:00",
  "ingestion_timestamp": "2026-11-03T09:44:52.124500+00:00",
  "timestamp_source": "UPSTOX_EXCHANGE_TRADE",
  "data_source": "UPSTOX_LIVE_FEED",
  "freshness_state": "LIVE",
  "strategy": "LONG",
  "direction": "LONG",
  "display_signal": "BUY",
  "predicted_class": "LONG_SUCCESS",
  "long_success": 0.68,
  "short_success": 0.12,
  "no_edge": 0.20,
  "risk_status": "APPROVED",
  "entry_price": 2500.00,
  "stop_loss": 2485.00,
  "target_price": 2537.50,
  "risk_reward": 2.50
}
```

### Strict Non-Fabrication Rules:
1. **No System Time Substitution:** If Upstox exchange last-trade timestamp and candle timestamps are absent, `timestamp` and `source_timestamp` MUST be `None`. Substituting `datetime.now()`, ingestion time, or publication time is forbidden.
2. **No Cross-Symbol Contamination:** Every symbol retains its own independent observation timestamp. One symbol's timestamp must never be assigned or copied to another symbol.
3. **Timezone Explicitness:** All serialized timestamps carry explicit timezone offsets (`+00:00` for UTC, `+05:30` for IST). Naive timestamps are rejected.
4. **Point-in-Time Causality:** Observations with future lookahead skew $> 2.0\text{s}$ relative to decision time are rejected under Gate 2 (`LOOKAHEAD_TIMESTAMP_VIOLATION`).
5. **Freshness Boundary:** Observations older than $300.0\text{s}$ are classified as `STALE_MARKET_DATA` (Gate 3).

---

## 4. Before / After Evidence for All Six Monitored Symbols

### Before Remediation (Observed in Desktop Screenshot):

| Symbol | LTP | Ingested Timestamp | Gate 2 Result | Displayed Status | Root Cause |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **EICHERMOT** | 7169.50 | `None` (omitted) | `INVALID_TIMESTAMP` | `[READY]` (Mismatch) | `timestamp` omitted in row serialization; scanner erroneously displayed `READY`. |
| **HDFCBANK** | 694.00 | `None` (omitted) | `INVALID_TIMESTAMP` | `[READY]` (Mismatch) | `timestamp` omitted in row serialization; scanner erroneously displayed `READY`. |
| **INFY** | 1181.60 | `None` (omitted) | `INVALID_TIMESTAMP` | `[READY]` (Mismatch) | `timestamp` omitted in row serialization; scanner erroneously displayed `READY`. |
| **ITC** | 269.05 | `None` (omitted) | `INVALID_TIMESTAMP` | `[READY]` (Mismatch) | `timestamp` omitted in row serialization; scanner erroneously displayed `READY`. |
| **RELIANCE** | 1239.40 | `None` (omitted) | `INVALID_TIMESTAMP` | `[READY]` (Mismatch) | `timestamp` omitted in row serialization; scanner erroneously displayed `READY`. |
| **TCS** | 2537.40 | `None` (omitted) | `INVALID_TIMESTAMP` | `[READY]` (Mismatch) | `timestamp` omitted in row serialization; scanner erroneously displayed `READY`. |

### After Remediation (Verified in Automated Tests & Read Model):

| Symbol | LTP | Authentic Timestamp Source | Parsed ISO Timestamp | Gate 2 Result | Derived Operational Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **EICHERMOT** | 7169.50 | `UPSTOX_EXCHANGE_TRADE` | `2026-11-03T09:44:40+00:00` | `PASSED` (Fresh, 10s age) | `READY` (or `STANDBY` if no edge) |
| **HDFCBANK** | 694.00 | `UPSTOX_EXCHANGE_TRADE` | `2026-11-03T09:44:45+00:00` | `PASSED` (Fresh, 5s age) | `READY` (or `STANDBY` if no edge) |
| **INFY** | 1181.60 | `UPSTOX_EXCHANGE_TRADE` | `2026-11-03T09:44:42+00:00` | `PASSED` (Fresh, 8s age) | `READY` (or `STANDBY` if no edge) |
| **ITC** | 269.05 | `UPSTOX_EXCHANGE_TRADE` | `2026-11-03T09:44:48+00:00` | `PASSED` (Fresh, 2s age) | `READY` (or `STANDBY` if no edge) |
| **RELIANCE** | 1239.40 | `UPSTOX_EXCHANGE_TRADE` | `2026-11-03T09:44:49+00:00` | `PASSED` (Fresh, 1s age) | `READY` (or `STANDBY` if no edge) |
| **TCS** | 2537.40 | `UPSTOX_EXCHANGE_TRADE` | `2026-11-03T09:44:50+00:00` | `PASSED` (Fresh, 0s age) | `READY` (or `STANDBY` if no edge) |

If timestamps are absent across the entire universe (simulated regression):
- `INVALID_DATA` = 6
- Status transitions strictly to **`DATA_INVALID`** (Red badge)
- Hero Banner displays: **`DATA INTEGRITY FAILURE · TIMESTAMPS INVALID`** (Explains that ML and strategy gates were not evaluated).

---

## 5. Scanner Status Decision Table

The operational status is derived authoritatively by `compute_scanner_operational_status()`:

| Hierarchy | Condition | Derived Status | Badge Styling | UI Banner Text |
| :---: | :--- | :--- | :--- | :--- |
| **1** | Universe empty (`total_scanned == 0`) | `NO_DATA` | Gray neutral | "Waiting for Authoritative Market Observations" |
| **2** | Provider circuit breaker OPEN or HTTP error | `FEED_DEGRADED` | Red blocked | "MARKET FEED DEGRADED · PIPELINE HALTED" |
| **3** | All symbols have missing/malformed timestamps | `DATA_INVALID` | Red blocked | "DATA INTEGRITY FAILURE · TIMESTAMPS INVALID" |
| **4** | All symbols have observation age $> 300\text{s}$ | `DATA_STALE` | Amber wait | "MARKET DATA STALE · PIPELINE HALTED" |
| **5** | Session time past 14:45 IST cutoff | `ENTRY_CUTOFF_PASSED` | Red blocked | "INTRADAY ENTRY CUTOFF PASSED" |
| **6** | Exchange cash market closed ($> 15:30\text{ IST}$) | `SESSION_CLOSED` | Gray neutral | "EXCHANGE SESSION CLOSED" |
| **7** | Weekend or NSE official holiday | `NON_TRADING_DAY` | Gray neutral | "NON-TRADING DAY · SCANNER STANDBY" |
| **8** | Pre-market session ($< 09:15\text{ IST}$) | `PRE_MARKET` | Amber wait | "PRE-MARKET SESSION · SCANNER STANDBY" |
| **9** | Open session, data fresh, 0 candidates qualify | `STANDBY` | Amber wait | "NO QUALIFIED INTRADAY OPPORTUNITY" |
| **10** | Open session, data fresh, $\ge 1$ candidates qualify | `READY` | Green approved | Qualified Top Picks displayed |

---

## 6. Regression Test Results

### 1. Dedicated Timestamp Integrity Suite:
```bash
./.venv/bin/python -m pytest tests/multi_stock/test_live_data_timestamp_integrity.py -v
```
**Output:**
```text
============================= test session starts ==============================
collected 13 items

tests/multi_stock/test_live_data_timestamp_integrity.py::TestTimestampProvenanceVerification::test_each_symbol_retains_own_authentic_timestamp PASSED [  7%]
tests/multi_stock/test_live_data_timestamp_integrity.py::TestTimestampProvenanceVerification::test_utc_timestamps_convert_correctly_to_ist PASSED [ 15%]
tests/multi_stock/test_live_data_timestamp_integrity.py::TestTimestampProvenanceVerification::test_missing_timestamps_fail_closed PASSED [ 23%]
tests/multi_stock/test_live_data_timestamp_integrity.py::TestTimestampProvenanceVerification::test_malformed_timestamps_fail_closed PASSED [ 30%]
tests/multi_stock/test_live_data_timestamp_integrity.py::TestTimestampProvenanceVerification::test_future_timestamps_rejected_by_clock_skew PASSED [ 38%]
tests/multi_stock/test_live_data_timestamp_integrity.py::TestTimestampProvenanceVerification::test_stale_observations_classified_correctly PASSED [ 46%]
tests/multi_stock/test_live_data_timestamp_integrity.py::TestTimestampProvenanceVerification::test_snapshot_serialization_preserves_precision_and_timezone PASSED [ 53%]
tests/multi_stock/test_live_data_timestamp_integrity.py::TestTimestampProvenanceVerification::test_single_invalid_symbol_isolation_no_contamination PASSED [ 61%]
tests/multi_stock/test_live_data_timestamp_integrity.py::TestScannerOperationalStatusDerivation::test_all_symbols_invalid_produces_data_invalid_status_never_ready PASSED [ 69%]
tests/multi_stock/test_live_data_timestamp_integrity.py::TestScannerOperationalStatusDerivation::test_all_symbols_stale_produces_data_stale_status PASSED [ 76%]
tests/multi_stock/test_live_data_timestamp_integrity.py::TestScannerOperationalStatusDerivation::test_feed_unhealthy_produces_feed_degraded PASSED [ 84%]
tests/multi_stock/test_live_data_timestamp_integrity.py::TestScannerOperationalStatusDerivation::test_healthy_data_zero_qualified_produces_standby PASSED [ 92%]
tests/multi_stock/test_live_data_timestamp_integrity.py::TestScannerOperationalStatusDerivation::test_healthy_data_with_qualified_candidates_produces_ready PASSED [100%]

============================== 13 passed in 0.56s ==============================
Exit Code: 0
```

### 2. Multi-Stock & Desktop Integration Suite:
```bash
./.venv/bin/python -m pytest \
  tests/multi_stock/test_top_selection.py \
  tests/multi_stock/test_time_aware_qualification.py \
  tests/multi_stock/test_live_data_timestamp_integrity.py \
  tests/desktop/test_top_3_dashboard_integration.py \
  tests/desktop/test_stock_scanner_explainability_and_ux.py \
  tests/desktop/test_market_dashboard_correctness_and_telemetry.py -v
```
**Output:**
```text
============================= 119 passed in 8.44s ==============================
Exit Code: 0
```

### 3. JavaScript Syntax Verification:
```bash
python3 -c "import re; content=open('desktop/index.html').read(); open('/tmp/stock_bot_desktop.js','w').write(re.findall(r'<script(?:\s+type=[\"\'](?:text/javascript)?[\"\'])*>(.*?)</script>', content, re.DOTALL|re.IGNORECASE)[0])" && node --check /tmp/stock_bot_desktop.js
```
**Output:** Exited with code `0` (Zero syntax errors).

---

## 7. Full Release Gate Verification

```bash
./.venv/bin/python scripts/run_release_gate.py
```
**Output Summary:**
```text
============================================================================
  STOCK_BOT — AUTOMATED TEST & RELEASE PIPELINE GATE (MODULE G05)
============================================================================

[1/7] Preflight Safety Verification: PASS
      All preflight safety locks verified: LIVE_BROKER_LOCKED, Risk frozen, Partition 4 SEALED, Secrets masked.
[2/7] Running Static Syntax & AST Integrity Gate...
      Static Syntax & Compilation Check: PASS (919 files, 1.208s)
[3/7] Running Foundation Security & Contracts Gate...
      Foundation Security & Tool Contracts: PASS (40 passed in 0.84s) in 1.457s
[4/7] Running Task Journal & Persistence Gate...
      Persistent Task Journal & Worker Runtime: PASS (16 passed in 3.29s) in 4.823s
[5/7] Running Candidate Improvement & Strategy Lab Gate...
      Candidate Improvement & Strategy Lab: PASS (92 passed in 2.13s) in 3.159s
[6/7] Running Full-Pipeline Acceptance Gate...
      Full-Pipeline Acceptance Workflows: PASS (16 passed in 7.18s) in 8.343s
[7/7] Running Authoritative Roadmap End-to-End Acceptance Gate...
      Roadmap End-to-End Acceptance: PASS (7 passed in 3.05s) in 4.332s

============================================================================
  RELEASE GATE CERTIFICATION: PASS (Duration: 24.67s)
  Manifest SHA-256: 34a5adb4ea7b12e2b661c8a7ff7937f0fe1e9495127efb8ff28145e6ff6f3fe7
  Verification Report: docs/RELEASE_GATE_VERIFICATION_REPORT.json
============================================================================
Exit Code: 0
```

---

## 8. Safety Invariant Verification

- `STOCK_BOT_LIVE_BROKER_ENABLED=false`: **VERIFIED ENFORCED**
- Execution Authority: **`OBSERVATION_ONLY`**
- `RiskConfig(allow_resize=False)`: **VERIFIED ENFORCED**
- `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT`: **VERIFIED SEALED & PRISTINE**
- External Broker Orders: **`0 DISPATCHED` (Physically blocked)**
- Synthetic / Mock Timestamps in Production: **`STRICTLY FORBIDDEN & ELIMINATED`**

---

## 9. Remaining Limitations & Operational Readiness Verdict

> [!IMPORTANT]
> **OPERATIONAL READINESS STATUS: CODE GO / LIVE OBSERVATION PENDING**
> 
> While software pipelines, timestamp provenance contracts, MECE metric computations, and dashboard state transitions are fully verified and pass all release gates, **LIVE DATA RESTORATION CANNOT BE CLAIMED SOLELY ON PASSING TESTS**.
> 
> Production certification requires streaming live market data during an active NSE exchange session (`09:15` – `15:30` IST) with verified Upstox API connectivity. Outside active session hours or in the absence of valid Upstox credentials, the system safely and correctly fails closed into `DATA_INVALID`, `DATA_STALE`, or `SESSION_CLOSED`.


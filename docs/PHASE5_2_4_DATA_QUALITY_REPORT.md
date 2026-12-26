# Phase 5.2.4: Data Quality Report — Market Data Integrity & Fail-Closed Validation

**Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Component:** `ml/evaluation/market_data_quality_monitor.py`  
**Date:** 2026-11-15T11:21:20+05:30  
**Phase:** Phase 5.2.4  

---

## 1. Overview & Data Quality Philosophy

In quantitative trading research, silent data corruption—such as forward-filling missing bars, ignoring inverted OHLC geometry, or permitting negative prices—destroys out-of-sample statistical validity and can mask catastrophic failure modes.

Phase 5.2.4 establishes a strict **fail-closed data quality policy**:
- **Zero Synthetic Bars:** Missing market bars are **never** fabricated, linearly interpolated, or forward-filled.
- **Fail-Closed Security Filtering:** If a security exhibits data quality violations, it is immediately quarantined for that session, and no predictions are generated for it.
- **Transparent Incident Persistence:** Every validation failure is recorded as an immutable `OperationalIncident` with exact error descriptions and metadata.

---

## 2. Invariant Rules & Validation Specification

The [MarketDataQualityMonitor](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/ml/evaluation/market_data_quality_monitor.py) evaluates every prospective daily session against ten mandatory data quality invariants:

| Invariant Check | Mathematical / Logical Condition | Failure Category | Severity | Failure Action |
| :--- | :--- | :--- | :--- | :--- |
| **1. Calendar Validity** | `is_trading_day(session_date) == True` | `MARKET_DATA_INVALID` | `ERROR` | Abort session cycle (`NO_TRADING_SESSION`) |
| **2. Historical Cutoff** | `session_date > 2026-10-15` | `HISTORICAL_BOUNDARY_VIOLATION` | `CRITICAL` | Abort cycle (`FAILED`), log incident |
| **3. Non-Empty Feed** | `len(df_session) > 0` | `MARKET_DATA_MISSING` | `ERROR` | Abort cycle (`FAILED`), log incident |
| **4. Schema Completeness**| `{date, symbol, open, high, low, close, volume} \subseteq columns` | `FEATURE_SCHEMA_MISMATCH` | `CRITICAL` | Abort cycle (`FAILED`), log incident |
| **5. Universe Whitelist** | `symbol \in {AXISBANK, SBIN, ..., BHARTIARTL}` | `MARKET_DATA_INVALID` | `ERROR` | Reject unauthorized symbol |
| **6. Record Uniqueness** | `count(symbol, date) == 1` | `DUPLICATE_RECORD` | `ERROR` | Reject affected symbol |
| **7. Price Positivity** | $Open > 0 \land High > 0 \land Low > 0 \land Close > 0$ | `MARKET_DATA_INVALID` | `ERROR` | Reject affected symbol |
| **8. Volume Non-Negativity**| $Volume \ge 0$ | `MARKET_DATA_INVALID` | `ERROR` | Reject affected symbol |
| **9. Geometric Consistency**| $Low \le High \land Low \le Open \le High \land Low \le Close \le High$ | `MARKET_DATA_INVALID` | `ERROR` | Reject affected symbol |
| **10. Feed Staleness** | $\ge 5$ consecutive identical closing prices | `MARKET_DATA_STALE` | `WARNING` | Flag warning, evaluate symbol |

---

## 3. Validation States & Partial Session Handling

When daily session data is evaluated, the orchestrator assigns one of three validation states:

1. **`VALID` (Full Clean Session):**
   - All 10 universe securities are present.
   - All records satisfy geometric, positivity, and uniqueness checks.
   - Full prediction generation proceeds for all 10 securities.
2. **`DEGRADED` (Partial Clean Session):**
   - At least 1 security is clean, but 1 or more securities failed validation or were absent.
   - Predictions are generated **strictly for the verified clean securities**.
   - Quarantined securities are excluded, and an incident is raised for each.
   - Overall session status is marked `DEGRADED`.
3. **`REJECTED` (Unusable Session):**
   - Zero securities passed validation, or a catastrophic failure occurred (missing mandatory columns, boundary violation, or exchange holiday).
   - Entire prediction cycle is halted.

---

## 4. Empirical Test Evidence

The data quality monitor was tested under adversarial scenarios in [tests/ml/test_phase5_2_4_prospective_operations.py](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/ml/test_phase5_2_4_prospective_operations.py):

1. **Clean Session Test (`test_phase5_2_4_data_quality_valid_session`):**
   - Validated clean bars for SBIN and INFY.
   - Result: `status: VALID`, `valid_symbols: ['INFY', 'SBIN']`, zero rejections. **PASSED**.
2. **Geometric Inversion Test (`test_phase5_2_4_data_quality_ohlc_inversions`):**
   - Tested $Low (610.0) > High (590.0)$ and $Close (620.0) > High (610.0)$.
   - Result: Correctly rejected SBIN with error messages logged to `OperationalIncidentManager`. **PASSED**.
3. **Negative Price & Volume Test (`test_phase5_2_4_data_quality_negative_prices_and_volume`):**
   - Tested $Open = -10.0$ and $Volume = -50$.
   - Result: Correctly detected and rejected. **PASSED**.
4. **Historical Cutoff Test (`test_phase5_2_4_data_quality_historical_cutoff_rejection`):**
   - Tested submission of date `2026-10-15`.
   - Result: Rejected with `HISTORICAL_BOUNDARY_VIOLATION`. **PASSED**.

---

## 5. Conclusion & Operational Guarantee

The Market Data Quality Monitor provides an unyielding barrier against data contamination. No corrupted or uncertified market observation can leak into feature calculation, prospective prediction, or paper portfolio execution.

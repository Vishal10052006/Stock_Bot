# STOCK_BOT — PHASE 4.15: TEST & VERIFICATION REPORT
## FAIL-CLOSED ACCEPTANCE & EMPIRICAL LIVE WEBSOCKET VERIFICATION

**Document ID:** `DOC-P415-TEST-REPORT-2026-V1`  
**Classification:** Automated Testing, Systems Verification & Test Evidence  
**Author:** Quantitative Trading-System Auditor & Principal SRE  
**Date:** `2026-11-17`  
**Target Test Suite:** `tests/trading/test_phase4_15_observation_pipeline_integrity.py`  
**Live Probe Script:** `scripts/verify_authoritative_live_websocket.py`  
**Production Champion:** `v2.5-prod-champion` (Locked & Intact)  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false` Strictly Enforced)  

---

### 1. TEST SUITE EXECUTION SUMMARY

The Phase 4.15 test suite was executed to prove that the observation pipeline is fail-closed, rejects REST substitutions, enforces the approved 5-symbol universe, immutably records raw Protobuf payload hashes, computes latency percentiles strictly from persisted pairs, and enforces broker locks.

```bash
.venv/bin/pytest tests/trading/test_phase4_15_observation_pipeline_integrity.py -v
```

#### Test Results Summary
- **Total Tests Collected:** 12
- **Passed:** 12 (100%)
- **Failed:** 0
- **Duration:** 1.72s
- **Status:** **ALL 12 ACCEPTANCE TESTS PASSED**

In addition, the complete multi-phase regression suite was executed:
```bash
.venv/bin/pytest tests/trading/test_phase4_12_dual_tier_and_ip_resolution.py \
                 tests/trading/test_phase4_13_scheduler_endurance.py \
                 tests/trading/test_phase4_13_controlled_endurance_simulation.py \
                 tests/trading/test_phase4_15_observation_pipeline_integrity.py
```
- **Combined Regression Total:** 40 Tests Collected, **40 Passed (100% Pass Rate)**.

---

### 2. DETAILED TEST SPECIFICATION & EVIDENCE

| Test ID | Test Method | Objective / Invariant Tested | Execution Result |
| :--- | :--- | :--- | :--- |
| **TEST-01** | `test_universe_governance_and_config_hash` | Approved universe strictly equals `("HDFCBANK", "BHARTIARTL", "ITC", "RELIANCE", "TCS")`. Config hash matches `1c4ee5073c17a8b04fb72988031f04acb791ee0776237d3b23139e1087f18c84`. Mismatched universe raises `ValueError`. | **PASSED** |
| **TEST-02** | `test_persisted_tick_traced_to_original_payload_hash` | Raw Protobuf frame is decoded, SHA-256 computed, and written to `observation_ticks.jsonl` matching payload hash and latency. | **PASSED** |
| **TEST-03** | `test_duplicate_and_out_of_order_ticks_rejected` | Duplicate tick signature rejected as `REJECTED_DUPLICATE`. Decreasing exchange timestamp rejected as `REJECTED_OUT_OF_ORDER`. Both logged to `rejected_ticks.jsonl`. | **PASSED** |
| **TEST-04** | `test_rest_candles_cannot_enter_prospective_websocket_ledger` | Passing REST dictionary / non-bytes payload is rejected as `REJECTED_MALFORMED`; zero ticks written to `observation_ticks.jsonl`. | **PASSED** |
| **TEST-05** | `test_latency_percentiles_cannot_be_reported_from_unpersisted_samples` | Empty ledger yields `sample_size: 0` and `None` for all percentiles. 5 persisted ticks compute exact numpy percentiles. | **PASSED** |
| **TEST-06** | `test_authorized_websocket_with_no_ticks_does_not_count_as_active_observation` | Preflight HTTP 200 with 0 received bars seals post-market session as `INCOMPLETE`. | **PASSED** |
| **TEST-07** | `test_desktop_publisher_cannot_impersonate_scheduler_uptime` | Scheduler telemetry reports monotonic scheduler uptime, not desktop publisher cycle count. | **PASSED** |
| **TEST-08** | `test_strict_candidate_signal_accounting` | C5, C6, C9 report `NO_SIGNAL_GENERATED` and `rejection_reason: null`. | **PASSED** |
| **TEST-09** | `test_missing_subscription_prevents_affected_symbol_from_qualifying` | Unsubscribed symbol (`BHARTIARTL`) receives 0 ticks, status `NO_TICKS_YET`, preventing candle completion. | **PASSED** |
| **TEST-10** | `test_restart_recovery_is_idempotent` | Re-instantiating pipeline recovers committed ticks from disk, rejecting re-ingested ticks without duplicating records. | **PASSED** |
| **TEST-11** | `test_candidate_parity_cannot_pass_without_persisted_candidate_input_records` | Empty parity records report 0 verified decisions. Mismatched candidate inputs flag parity violations. | **PASSED** |
| **TEST-12** | `test_broker_execution_remains_physically_locked` | Setting `STOCK_BOT_LIVE_BROKER_ENABLED=true` raises `LiveTradingLockedError`. Order placement physically locked. | **PASSED** |

---

### 3. LIVE HOST WEBSOCKET OBSERVATION EVIDENCE

Execution of `scripts/verify_authoritative_live_websocket.py` on the live host:
- **Session ID:** `SESSION-VERIFY-20261117063438`
- **Frames Ingested:** 20 live binary Protobuf frames.
- **Accepted Ticks:** 30 ticks across all 5 symbols.
- **Rejected Duplicates:** 9 ticks (`REJECTED_DUPLICATE`).
- **Persisted Tick Evidence:** `.stock_bot_runtime/test_live_observation/observation_ticks.jsonl` (30 lines).
- **Persisted Rejection Evidence:** `.stock_bot_runtime/test_live_observation/rejected_ticks.jsonl` (9 lines).
- **Measured Latency:** Min 114.69 ms, Median 294.54 ms, Max 2,018.25 ms.
- **Live Broker Lock:** Verified active.

---

### 4. REMAINING SYSTEM LIMITATIONS

1. **Active Market Hours for Full Prospective Qualification:**  
   The isolated live test verified connection, decoding, deduplication, and persistence over 20 frames (10.8s). To qualify as a full prospective session under Phase 4.14/4.15 governance, the pipeline must observe an entire 375-minute market window (75 bars per instrument, 09:15–15:30 IST).
2. **Post-Market Candidate Inference Run:**  
   Candidate C5, C6, C9 parity evaluation runs on completed 5-minute bars. When market closes, all 75 bars will be processed through `CandidateDataParityAuditor`.

---

**Certified by:**  
*Quantitative Trading-System Auditor & Principal SRE*  
*Timestamp: 2026-11-17T12:10:00+05:30*

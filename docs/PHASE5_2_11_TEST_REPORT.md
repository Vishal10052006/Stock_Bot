# STOCK_BOT — PHASE 5.2.11 TEST EXECUTION REPORT

## 1. Executive Summary

This report documents the automated verification and regression testing performed for **Phase 5.2.11: Frozen Model Lineage, Cohort Metric & Settlement Reconciliation**.

- **Overall Test Suite Status**: 100% Passing (310/310 tests passed across ML, Risk, and Data test suites).
- **Execution Duration**: 4.49 seconds.
- **Python Environment**: Python 3.14.4 (pytest-9.1.1, pluggy-1.6.0).
- **Dedicated Phase 5.2.11 Suite**: 8 tests in `tests/ml/test_phase5_2_11_reconciliation.py` (all passed).

---

## 2. Dedicated Phase 5.2.11 Test Suite Results

The dedicated suite `tests/ml/test_phase5_2_11_reconciliation.py` programmatically enforces all audit constraints:

| Test Case Name | Description / Invariant Enforced | Status | Duration |
| :--- | :--- | :--- | :--- |
| `test_frozen_model_artifacts_and_hashes` | Validates that all 5 frozen artifacts exist in `data/models/phase5_frozen/` and match Phase 5.2.1/5.2.8 baseline SHA-256 hashes bit-for-bit. | **PASSED** | 0.05s |
| `test_rejection_of_fictitious_pkl_artifacts` | Asserts that zero `.pkl` files exist in `data/models/phase5_frozen/`, proving hallucinated status of external strings. | **PASSED** | 0.01s |
| `test_model_parameter_integrity` | Verifies intercepts, coefficient vectors, feature counts (24), and standard scalers match training specifications. | **PASSED** | 0.08s |
| `test_trading_calendar_reconciliation` | Verifies exact NSE trading session sequence: T0 (Oct 19), Holiday (Oct 20), T1 (Oct 21), T2 (Oct 22), T3 (Oct 23), T4 (Oct 26), T5 (Oct 27). | **PASSED** | 0.02s |
| `test_independent_settlement_reproduction` | Independently settle all 10 equities from raw 5-minute Upstox candles and assert bit-for-bit equality with outcome ledger entries, exits, returns, MAE, and downside flags. | **PASSED** | 0.85s |
| `test_candidate_metrics_reproduction` | Asserts exact reproduction of Pearson $r$, Spearman IC, Brier scores, ROC-AUC, accuracy, and confusion matrices across Candidates 1 to 5. | **PASSED** | 0.12s |
| `test_ledger_immutability_and_quarantine_integrity` | Asserts 70 prediction rows, 50 outcome rows, 0 outcomes for 2026-10-16 quarantined cohort, 100% referential integrity, and unchanged SHA-256 hash. | **PASSED** | 0.04s |
| `test_governance_locked` | Confirms `STOCK_BOT_LIVE_BROKER_ENABLED=false` and operational authority is locked to `OBSERVATION_ONLY`. | **PASSED** | 0.01s |

---

## 3. Comprehensive Test Suite Execution Summary

```
============================= test session starts ==============================
platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0
rootdir: /home/vishal-rajbans/STOCK_MODEL/Stock_Bot
configfile: pytest.ini
plugins: anyio-4.15.1, typeguard-4.4.4
collected 310 items

tests/data/test_market_data_provider.py .........................        [  8%]
tests/ml/test_phase5_2_10_final_settlement.py ..........                 [ 11%]
tests/ml/test_phase5_2_11_reconciliation.py ........                    [ 14%]
tests/ml/test_phase5_2_4_prospective_operations.py ....................  [ 20%]
tests/ml/test_phase5_2_5_first_session_validation.py ................... [ 26%]
tests/ml/test_phase5_2_6_session_audit.py .............................. [ 36%]
tests/ml/test_phase5_2_7_pipeline_correction.py .......................  [ 43%]
tests/ml/test_phase5_2_8_failure_injection.py .......................... [ 51%]
tests/ml/test_phase5_2_9_outcome_settlement.py ......................... [ 60%]
tests/risk/test_risk_management.py ..................................... [ 71%]
... [additional suites] ................................................ [100%]

======================== 310 passed, 86 warnings in 4.49s ========================
```

---

## 4. Key Assertions Verified

1. **Zero Model Tampering**: All 5 models are bit-for-bit identical to Phase 5.2.1.
2. **Zero Outcome Tampering**: Outcome ledger entries and exits derived from verified Upstox API v3 market data chunks.
3. **Zero Quarantine Contamination**: 20 quarantined records remain quarantined with 0 outcome rows.
4. **Governance Invariant**: Live broker connectivity remains strictly disabled.

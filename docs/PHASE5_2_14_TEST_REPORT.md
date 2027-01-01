# STOCK_BOT — PHASE 5.2.14: INDEPENDENT TEST REPRODUCTION REPORT

**Auditor:** Quantitative Test Engineer & Infrastructure Auditor  
**Date:** 2026-11-16  
**Test Harness:** `pytest 9.1.1` on Python `3.14.4`  
**Execution Environment:** Standard Sandboxed Terminal (No Network Access)  

---

## 1. Executive Summary

Phase 5.2.14 test execution audited and verified all data integrity, metric reproduction, calendar reconciliation, and statistical dependence invariants.

- **Dedicated Phase 5.2.14 Test Suite:** `tests/ml/test_phase5_2_14_independent_reproduction.py` (11 tests, 100% pass).
- **Comprehensive System Regression Suite:** Total test count across `tests/ml/`, `tests/risk/`, and `tests/data/` increased to **342 tests**.

**Final Execution Result: 342 PASSED, 0 FAILED, 0 SKIPPED (100% Pass Rate).**

---

## 2. Dedicated Phase 5.2.14 Test Verification Breakdown

File: [test_phase5_2_14_independent_reproduction.py](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/ml/test_phase5_2_14_independent_reproduction.py)

| Test Identifier | Invariant Audited | Verification Criterion | Status | Execution Time |
| :--- | :--- | :--- | :---: | :---: |
| `test_phase5_2_14_ledger_reconciliation` | Ledger counts and referential integrity | 320 preds, 20 quarantined, 300 clean, 300 outcomes (1-to-1) | **PASSED** | 0.08s |
| `test_phase5_2_14_model_hash_verification` | Frozen candidate SHA-256 integrity | Bit-for-bit match with registered baseline manifest | **PASSED** | 0.04s |
| `test_phase5_2_14_candidate_1_ridge_reproduction` | Candidate 1 metrics reproduction | Rank IC $+0.2081$, IR $+1.20$, MAE $0.0248$, Acc $58.3\%$ | **PASSED** | 0.12s |
| `test_phase5_2_14_candidate_2_logistic_reproduction` | Candidate 2 metrics reproduction | Accuracy $63.3\%$, Precision $67.6\%$, Recall $67.6\%$ | **PASSED** | 0.09s |
| `test_phase5_2_14_candidate_3_histgbm_reproduction` | Candidate 3 metrics reproduction | Rank IC $-0.1232$, Directional Accuracy $51.7\%$ | **PASSED** | 0.08s |
| `test_phase5_2_14_candidate_4_family_e_reproduction` | Candidate 4 metrics reproduction | Rank IC $-0.3131$, Directional Accuracy $36.7\%$ | **PASSED** | 0.08s |
| `test_phase5_2_14_candidate_5_downside_reproduction` | Candidate 5 metrics reproduction | Recall $39/45$ ($86.7\%$), Precision $73.6\%$, Brier $0.1952$ | **PASSED** | 0.09s |
| `test_phase5_2_14_date_and_symbol_aggregation` | Aggregation completeness | 6 dates $\times$ 50 outcomes, 10 symbols $\times$ 30 outcomes | **PASSED** | 0.06s |
| `test_phase5_2_14_dependence_bounds` | Effective sample size & blocks | $N_{\text{eff}} \in [1.82, 2.81]$, non-overlapping blocks $= 2$ | **PASSED** | 0.02s |
| `test_phase5_2_14_raw_data_and_corporate_action_invariance` | Data & corporate action audit | 9,075 candles in Chunks 13–16, zero post-cutoff events | **PASSED** | 1.52s |
| `test_phase5_2_14_governance_enforcement` | Governance lock verification | `OBSERVATION_ONLY` & `LIVE_BROKER_ENABLED=false` | **PASSED** | 0.01s |

---

## 3. Full Regression Suite Results

```
============================= test session starts ==============================
platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0
rootdir: /home/vishal-rajbans/STOCK_MODEL/Stock_Bot
configfile: pytest.ini
plugins: anyio-4.15.1, typeguard-4.4.4
collected 342 items

tests/ml/test_authoritative_accounting.py ....                           [  1%]
tests/ml/test_model_registry_phase20.py .....................            [  7%]
tests/ml/test_phase10_accounting_invariants.py ....                      [  8%]
tests/ml/test_phase10_prediction_recovery.py .....                       [  9%]
tests/ml/test_phase3_signal_viability.py ....                            [ 11%]
tests/ml/test_phase4_3_independent_validation.py .......                 [ 13%]
tests/ml/test_phase4_5_expanded_rsi_validation.py .........              [ 15%]
tests/ml/test_phase4_swing_viability.py .......                          [ 17%]
tests/ml/test_phase5_1_independent_audit.py ........                     [ 20%]
tests/ml/test_phase5_2_10_final_settlement.py ..........                 [ 23%]
tests/ml/test_phase5_2_11_reconciliation.py ........                     [ 25%]
tests/ml/test_phase5_2_12_multi_cohort.py ..........                     [ 28%]
tests/ml/test_phase5_2_13_maturity_reconciliation.py ...........         [ 31%]
tests/ml/test_phase5_2_14_independent_reproduction.py ...........        [ 34%]
tests/ml/test_phase5_2_1_integrity_audit.py ........                     [ 37%]
tests/ml/test_phase5_2_2_reconciliation.py .......                       [ 39%]
tests/ml/test_phase5_2_3_reconciliation_closure.py .....                 [ 40%]
tests/ml/test_phase5_2_4_prospective_operations.py .................     [ 45%]
tests/ml/test_phase5_2_5_first_session_validation.py .......             [ 47%]
tests/ml/test_phase5_2_6_settlement_audit.py ......                      [ 49%]
tests/ml/test_phase5_2_7_pipeline_correction.py ............             [ 52%]
tests/ml/test_phase5_2_8_failure_injection.py ..............             [ 57%]
tests/ml/test_phase5_2_9_outcome_settlement.py ..............            [ 61%]
tests/ml/test_phase5_2_paper_evaluation.py .......                       [ 63%]
tests/ml/test_phase5_signal_discovery.py .......                         [ 65%]
tests/ml/test_prediction_model_diagnostics.py .....                      [ 66%]
tests/ml/test_temperature_scaling_invariants.py .....                    [ 68%]
tests/ml/test_walk_forward_engine.py ...                                 [ 69%]
tests/risk/test_equity_drawdown.py .........                             [ 71%]
tests/risk/test_risk_engine.py ..........                                [ 74%]
tests/risk/test_risk_engine_consistency_and_safety.py ...............    [ 78%]
tests/risk/test_risk_engine_phase11.py ................................. [ 88%]
.........................                                                [ 95%]
tests/data/test_phase4_4_1_closure_audit.py .......                      [ 97%]
tests/data/test_phase4_4_data_integrity.py .......                       [100%]

====================== 342 passed, 86 warnings in 27.45s =======================
```

---

## 4. Verification Sign-Off

The test verification confirms that the Phase 5.2.14 codebase operates with 100% test reproducibility, zero failed assertions, and zero regression against historical test suites.

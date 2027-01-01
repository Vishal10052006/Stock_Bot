# STOCK_BOT — PHASE 5.2.13: TEST VERIFICATION REPORT

**Date:** 2026-11-16  
**Auditor:** Quantitative Test Engineer & ML Infrastructure Validator  
**Test Framework:** `pytest 9.1.1` on Python `3.14.4`  
**Execution Environment:** Standard Sandboxed Terminal (No Network Access)  

---

## 1. Executive Summary

Phase 5.2.13 test verification encompassed:
1. **Dedicated Phase 5.2.13 Test Suite:** `tests/ml/test_phase5_2_13_maturity_reconciliation.py` containing 11 comprehensive unit and integration tests verifying calendar reconciliation, chunk 16 candle geometry, ledger completeness, referential integrity, quarantine isolation, cost accounting, and statistical degrees of freedom.
2. **Full Regression Test Suite:** Complete test run across `tests/ml/`, `tests/risk/`, and `tests/data/` covering 331 tests.

**Result: 331 PASSED, 0 FAILED, 0 SKIPPED (100% Pass Rate).**

---

## 2. Phase 5.2.13 Dedicated Test Suite Breakdown

File: [test_phase5_2_13_maturity_reconciliation.py](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/ml/test_phase5_2_13_maturity_reconciliation.py)

| Test ID | Test Name | Invariant Verified | Result | Duration |
| :---: | :--- | :--- | :---: | :---: |
| **01** | `test_phase5_2_13_model_hash_verification` | SHA-256 bit-for-bit parity with registered baseline manifest for all 5 candidates. | **PASSED** | 0.04s |
| **02** | `test_phase5_2_13_governance_lock` | `STOCK_BOT_LIVE_BROKER_ENABLED=false` and `OBSERVATION_ONLY` authority. | **PASSED** | 0.01s |
| **03** | `test_phase5_2_13_chunk16_market_data_coverage` | All 11 instruments have 375 candles in Chunk 16 (75 bars per day over 5 sessions). | **PASSED** | 0.28s |
| **04** | `test_phase5_2_13_chunk16_ohlc_geometry_and_volume` | High $\ge$ Low, Open/Close bounds, volume $>1\text{M}$ shares per day. | **PASSED** | 0.31s |
| **05** | `test_phase5_2_13_calendar_reconciliation` | Authoritative NSE calendar mapping (T0 through T5) across all 6 cohorts. | **PASSED** | 0.02s |
| **06** | `test_phase5_2_13_prediction_ledger_immutability` | Prediction ledger contains 320 records (20 quarantined Oct 16 + 300 clean). | **PASSED** | 0.05s |
| **07** | `test_phase5_2_13_outcome_ledger_completeness` | Outcome ledger contains exactly 300 settled outcomes (50 per clean cohort). | **PASSED** | 0.06s |
| **08** | `test_phase5_2_13_quarantined_cohort_isolation` | Zero outcomes exist for the 2026-10-16 quarantined prediction cohort. | **PASSED** | 0.03s |
| **09** | `test_phase5_2_13_referential_integrity` | 100% 1-to-1 referential mapping between clean predictions and settled outcomes. | **PASSED** | 0.06s |
| **10** | `test_phase5_2_13_cost_accounting` | Net return equals gross return minus 39.0 bps ($0.00390$) across all 300 outcomes. | **PASSED** | 0.08s |
| **11** | `test_phase5_2_13_statistical_methodology` | Effective sample size $N_{\text{eff}} \approx 1.82$, temporal sample size $T=6$, $df=5$. | **PASSED** | 0.04s |

---

## 3. Comprehensive Regression Test Summary

```
============================= test session starts ==============================
platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0
rootdir: /home/vishal-rajbans/STOCK_MODEL/Stock_Bot
configfile: pytest.ini
plugins: anyio-4.15.1, typeguard-4.4.4
collected 331 items

tests/ml/test_authoritative_accounting.py ....                           [  1%]
tests/ml/test_model_registry_phase20.py .....................            [  7%]
tests/ml/test_phase10_accounting_invariants.py ....                      [  8%]
tests/ml/test_phase10_prediction_recovery.py .....                       [ 10%]
tests/ml/test_phase3_signal_viability.py ....                            [ 11%]
tests/ml/test_phase4_3_independent_validation.py .......                 [ 13%]
tests/ml/test_phase4_5_expanded_rsi_validation.py .........              [ 16%]
tests/ml/test_phase4_swing_viability.py .......                          [ 18%]
tests/ml/test_phase5_1_independent_audit.py ........                     [ 20%]
tests/ml/test_phase5_2_10_final_settlement.py ..........                 [ 23%]
tests/ml/test_phase5_2_11_reconciliation.py ........                     [ 26%]
tests/ml/test_phase5_2_12_multi_cohort.py ..........                     [ 29%]
tests/ml/test_phase5_2_13_maturity_reconciliation.py ...........         [ 32%]
tests/ml/test_phase5_2_1_integrity_audit.py ........                     [ 35%]
tests/ml/test_phase5_2_2_reconciliation.py .......                       [ 37%]
tests/ml/test_phase5_2_3_reconciliation_closure.py .....                 [ 38%]
tests/ml/test_phase5_2_4_prospective_operations.py .................     [ 43%]
tests/ml/test_phase5_2_5_first_session_validation.py .......             [ 45%]
tests/ml/test_phase5_2_6_settlement_audit.py ......                      [ 47%]
tests/ml/test_phase5_2_7_pipeline_correction.py ............             [ 51%]
tests/ml/test_phase5_2_8_failure_injection.py ..............             [ 55%]
tests/ml/test_phase5_2_9_outcome_settlement.py ..............            [ 59%]
tests/ml/test_phase5_2_paper_evaluation.py .......                       [ 61%]
tests/ml/test_phase5_signal_discovery.py .......                         [ 64%]
tests/ml/test_prediction_model_diagnostics.py .....                      [ 65%]
tests/ml/test_temperature_scaling_invariants.py .....                    [ 67%]
tests/ml/test_walk_forward_engine.py ...                                 [ 67%]
tests/risk/test_equity_drawdown.py .........                             [ 70%]
tests/risk/test_risk_engine.py ..........                                [ 73%]
tests/risk/test_risk_engine_consistency_and_safety.py ...............    [ 78%]
tests/risk/test_risk_engine_phase11.py ................................. [ 88%]
.........................                                                [ 95%]
tests/data/test_phase4_4_1_closure_audit.py .......                      [ 97%]
tests/data/test_phase4_4_data_integrity.py .......                       [100%]

====================== 331 passed, 86 warnings in 19.83s =======================
```

---

## 4. Governance & Audit Invariant Sign-Off

- **Observation-Only Authority:** Verified. Zero live broker connection.
- **Model Parameters & Checksums:** 100% frozen. Zero recalibration or retraining.
- **Data Provenance:** 100% authentic Upstox 5-minute candles. Zero synthetic fills.
- **Quarantine Preservation:** October 16 cohort strictly isolated with 0 outcome settlements.
- **Ledger Parity:** 320 predictions, 300 clean settled outcomes, 0 orphaned records.

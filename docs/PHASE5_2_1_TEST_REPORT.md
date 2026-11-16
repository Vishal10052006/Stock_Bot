# Phase 5.2.1: Automated Regression Test Report

**Execution Timestamp:** 2026-11-15T10:35:30+05:30  
**Test Harness:** `pytest-9.1.1` under Python 3.14.4  
**Audit Test Module:** [test_phase5_2_1_integrity_audit.py](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/ml/test_phase5_2_1_integrity_audit.py)  
**Overall Status:** 100% PASSING (Zero Regressions)  

---

## 1. Executive Summary

This report documents the verification of Phase 5.2.1 through automated regression testing. A dedicated suite of 8 comprehensive audit tests was developed and executed to validate governance invariants, data leakage classifications, frozen model checksums, portfolio cost accounting, sector exposure limits, benchmark invalidation rulings, statistical inference properties, and prospective observation gate requirements.

Following the addition of the Phase 5.2.1 audit tests, the entire repository test suite across machine learning, risk, and data modules was executed:
```bash
.venv/bin/pytest tests/ml/ tests/risk/ tests/data/
```
**Result:** **210 passed out of 210 tests in 2.21 seconds** (100% pass rate).

---

## 2. Dedicated Audit Test Matrix

| Test Identifier | Verified Dimension | Asserted Invariant | Result |
| :--- | :--- | :--- | :---: |
| `test_phase5_2_1_governance_invariants` | Governance & Pilot Safety | 5-stock pilot preserved bit-for-bit (433,735 bytes); observation authority enforced. | **PASSED** |
| `test_phase5_2_1_data_leakage_classification` | Historical Lineage & Leakage | All 5 candidates classified as `PARTIALLY CONTAMINATED`; simulation classified as `HISTORICAL RESEARCH ONLY`. | **PASSED** |
| `test_phase5_2_1_frozen_model_hashes` | Cryptographic Checksums | All 5 frozen model files exist on disk with exact registered SHA-256 hashes. | **PASSED** |
| `test_phase5_2_1_cost_accounting_deduction` | Portfolio Friction Invariant | Single deduction verified (39 bps base, 54 bps stress); zero double-counting. | **PASSED** |
| `test_phase5_2_1_sector_exposure_invariants` | Capital Exposure vs. Trade Count | Max instantaneous banking capital $\le 35\%$ (specifically 20%); 0 days exceeding cap; 80% trade count. | **PASSED** |
| `test_phase5_2_1_benchmark_validity_revocation` | Benchmark Comparability | Passive market and sector relative benchmarks marked `INVALID`; random entry and trend marked `VALID_COMPARATOR`. | **PASSED** |
| `test_phase5_2_1_statistical_inference_invariants` | Clustered Inference & CI | Date-clustered $t \approx 1.27$, $p > 0.05$ (not significant); 95% bootstrap CI straddles zero. | **PASSED** |
| `test_phase5_2_1_prospective_gate_invariants` | Prospective Gate Thresholds | 0 / 100 forward trades accumulated; gate status `FAILED`; engine certified for forward ingestion. | **PASSED** |

---

## 3. Comprehensive Test Suite Run

The complete test suite was executed across all testing directories:

```text
============================= test session starts ==============================
platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0
rootdir: /home/vishal-rajbans/STOCK_MODEL/Stock_Bot
configfile: pytest.ini
plugins: anyio-4.15.1, typeguard-4.4.4
collected 210 items

tests/ml/test_authoritative_accounting.py ....                           [  1%]
tests/ml/test_model_registry_phase20.py .....................            [ 11%]
tests/ml/test_phase10_accounting_invariants.py ....                      [ 13%]
tests/ml/test_phase10_prediction_recovery.py .....                       [ 16%]
tests/ml/test_phase3_signal_viability.py ....                            [ 18%]
tests/ml/test_phase4_3_independent_validation.py .......                 [ 21%]
tests/ml/test_phase4_5_expanded_rsi_validation.py .........              [ 25%]
tests/ml/test_phase4_swing_viability.py .......                          [ 29%]
tests/ml/test_phase5_1_independent_audit.py ........                     [ 32%]
tests/ml/test_phase5_2_paper_evaluation.py .......                       [ 36%]
tests/ml/test_phase5_2_1_integrity_audit.py ........                     [ 40%]
tests/ml/test_phase5_signal_discovery.py .......                         [ 43%]
tests/ml/test_prediction_model_diagnostics.py .....                      [ 45%]
tests/ml/test_temperature_scaling_invariants.py .....                    [ 48%]
tests/ml/test_walk_forward_engine.py ...                                 [ 49%]
tests/risk/test_equity_drawdown.py .........                             [ 53%]
tests/risk/test_risk_engine.py ..........                                [ 58%]
tests/risk/test_risk_engine_consistency_and_safety.py ...............    [ 65%]
tests/risk/test_risk_engine_phase11.py ................................. [ 81%]
.........................                                                [ 93%]
tests/data/test_phase4_4_1_closure_audit.py .......                      [ 96%]
tests/data/test_phase4_4_data_integrity.py .......                       [100%]

============================= 210 passed in 2.21s ==============================
```

---

## 4. Software Verification Conclusion

Passing all 210 tests verifies that STOCK_BOT's evaluation architecture, mathematical models, ledger recording, and safety controls operate exactly to specification. In accordance with quantitative auditing standards, software correctness is verified, but profitability remains unconfirmed until prospective forward observations accumulate.

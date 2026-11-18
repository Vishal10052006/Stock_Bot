# PHASE 5.2.25 — TEST EXECUTION & VERIFICATION REPORT

**Audit Date:** November 17, 2026  
**Auditor:** Senior Quantitative Auditor, Financial Systems Engineer, and Python Test Engineer  
**Governance:** OBSERVATION_ONLY | LIVE_BROKER_ENABLED=false | ZERO Live Orders | Retain 40-Block Protocol  
**Repository Branch:** feat/module1-paper-evidence-integrity  

---

## 1. Executive Summary

This report documents the verification test suite executed to validate the forensic reconciliation of Phase 5.2.25:
- Verification of raw market data extraction from Upstox chunks 16 and 17.
- Resolution of the Phase 5.2.24 markdown narrative discrepancy (-1.0129% vs +8.4124% for AXISBANK; +9.1570% vs +9.3739% for SBIN).
- Independent reproduction of Ridge Top-2 and Candidate 5 filtered portfolio returns under both Next-Open and Same-Close conventions.
- Complete transaction cost accounting (STT, stamp duty, exchange fees, SEBI charges, GST, DP charges, and slippage).
- Three-block compounding equity progression and bottom-up five-tranche portfolio reconstruction.

---

## 2. Test Execution Suite: `tests/ml/test_phase5_2_25_raw_price_and_portfolio_reconciliation.py`

### Test Command
```bash
.venv/bin/pytest tests/ml/test_phase5_2_25_raw_price_and_portfolio_reconciliation.py -v
```

### Results Summary
- **Tests Collected:** 10
- **Passed:** 10
- **Failed:** 0
- **Duration:** 0.49s
- **Status:** **100% PASSED**

### Test Inventory & Verification Details

| Test Function | Verification Scope | Status | Notes |
| :--- | :--- | :---: | :--- |
| `test_governance_locks` | Enforces `OBSERVATION_ONLY`, `LIVE_BROKER=false`, zero live broker connections | **PASSED** | Immutable safety locks intact |
| `test_frozen_model_hashes` | Validates SHA-256 hashes of all 5 frozen candidate model artifacts | **PASSED** | Zero model drift or recalibration |
| `test_raw_price_extraction_and_hashes` | Validates chunk 16 & 17 raw file extraction, SHA-256 hashes, and candle ordering | **PASSED** | Verified descending raw order handled properly |
| `test_muhurat_special_session_exclusion` | Verifies Sunday Muhurat session is properly captured but excluded from regular count | **PASSED** | Special session metrics verified |
| `test_instrument_return_audit_and_markdown_erratum_detection` | Confirms authentic prices and identifies the Phase 5.2.24 markdown narrative text error | **PASSED** | Identifies ₹1,189.70 & ₹818.50 markdown erratum |
| `test_block3_portfolio_reconstruction_math` | Verifies portfolio return calculations for Ridge Top-2 and benchmarks | **PASSED** | Next-Open (+8.3300%) & Same-Close (+8.5582%) |
| `test_candidate5_filter_opportunity_cost` | Verifies Candidate 5 downside filtering produced positive incremental alpha | **PASSED** | Reallocation into SBIN yielded positive delta |
| `test_transaction_cost_ledger_completeness` | Verifies transaction cost ledger contains all statutory, broker, and slippage components | **PASSED** | 30 trade legs verified |
| `test_three_block_equity_progression` | Verifies sequential three-block compounding progression from ₹10,000,000 | **PASSED** | ₹11,441,865.73 (Open) / ₹11,465,992.35 (Close) |
| `test_five_tranche_bottom_up_reconstruction` | Verifies bottom-up 5-tranche portfolio equity reconstruction without shortcuts | **PASSED** | Bottom-up TWR = +2.9335% |

---

## 3. Regression Suite Verification

The full quantitative test suite across `tests/ml/` was executed:
- **Command:** `.venv/bin/pytest tests/ml/ -q`
- **Results:** **363 passed, 0 failed, 86 warnings** in 71.45s
- **Zero Regression Confirmed:** All prospective validation, ledger integrity, and calendar accounting tests continue to pass cleanly.

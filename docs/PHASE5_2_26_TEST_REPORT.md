# PHASE 5.2.26 — COMPREHENSIVE TEST EXECUTION REPORT

**Audit Date:** November 17, 2026  
**Auditing Authority:** Senior Quantitative Portfolio Auditor and Financial Accounting Engineer  
**Governance Framework:** `OBSERVATION_ONLY` | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Pure Paper Ledger  
**Repository Branch:** `feat/module1-paper-evidence-integrity`  

---

## 1. Test Execution Summary

The testing program for Phase 5.2.26 independently verified:
1. Exact equal-weight constituent returns and unrounded price calculations.
2. Position-weight calculations and discrete integer share sizing.
3. Turnover-dependent transaction costs across Next-Open and Same-Close conventions.
4. DP debits and GST application rules.
5. Bottom-up 5-tranche balance summation and the resolution of the exact ₹156.36 historical cohort P&L discrepancy.
6. Cash holding idle status of Tranches 1 through 4 during Block 3.
7. Authoritative 40-block prospective schedule, session arrays, and non-overlapping invariants.
8. Preservation of all 5 frozen candidate model SHA-256 hashes.
9. Governance locks (`OBSERVATION_ONLY`, `LIVE_BROKER=false`).

---

## 2. Unit Test Suite Results

- **Test Suite:** `tests/ml/test_phase5_2_26_final_portfolio_and_cost_reconciliation.py`
- **Execution Command:** `.venv/bin/pytest tests/ml/test_phase5_2_26_final_portfolio_and_cost_reconciliation.py -v`
- **Platform:** Linux, Python 3.14.4, pytest-9.1.1
- **Status:** **8 PASSED in 0.80s (100% Pass Rate)**

```text
============================= test session starts ==============================
platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /home/vishal-rajbans/STOCK_MODEL/Stock_Bot/.venv/bin/python
cachedir: .pytest_cache
rootdir: /home/vishal-rajbans/STOCK_MODEL/Stock_Bot
configfile: pytest.ini
plugins: anyio-4.15.1, typeguard-4.4.4
collected 8 items

tests/ml/test_phase5_2_26_final_portfolio_and_cost_reconciliation.py::test_governance_locks PASSED [ 12%]
tests/ml/test_phase5_2_26_final_portfolio_and_cost_reconciliation.py::test_frozen_model_hashes PASSED [ 25%]
tests/ml/test_phase5_2_26_final_portfolio_and_cost_reconciliation.py::test_next_open_return_reconciliation PASSED [ 37%]
tests/ml/test_phase5_2_26_final_portfolio_and_cost_reconciliation.py::test_transaction_cost_reconciliation PASSED [ 50%]
tests/ml/test_phase5_2_26_final_portfolio_and_cost_reconciliation.py::test_tranche_equity_and_discrepancy_reconciliation PASSED [ 62%]
tests/ml/test_phase5_2_26_final_portfolio_and_cost_reconciliation.py::test_authoritative_block_calendar PASSED [ 75%]
tests/ml/test_phase5_2_26_final_portfolio_and_cost_reconciliation.py::test_portfolio_performance_audit PASSED [ 87%]
tests/ml/test_phase5_2_26_final_portfolio_and_cost_reconciliation.py::test_benchmark_comparison PASSED [100%]

============================== 8 passed in 0.80s ===============================
```

### Test Case Verification Details
1. `test_governance_locks`: Asserts `STOCK_BOT_LIVE_BROKER_ENABLED` is disabled and live execution is blocked. **PASSED**.
2. `test_frozen_model_hashes`: Verifies all five frozen candidate model checksums match registered values. **PASSED**.
3. `test_next_open_return_reconciliation`: Proves constituent unrounded returns (+8.5004% AXISBANK, +8.8299% SBIN), discrete share allocations (4,059 and 5,127 shares), invested return (+8.6652%), reported total portfolio return (+8.6641%), and exact cash drag (+0.1035 bps). **PASSED**.
4. `test_transaction_cost_reconciliation`: Verifies Next-Open turnover costs (₹33,413.38), Same-Close turnover costs (₹33,450.62), and resolves the flat 32.11 bps narrative erratum (₹32,110.40). **PASSED**.
5. `test_tranche_equity_and_discrepancy_reconciliation`: Verifies sum of historical cohort net P&Ls of Tranches 1–4 equals +₹156.36, total ending equity equals ₹10,293,353.84, and confirms Tranches 1–4 were 100% idle cash. **PASSED**.
6. `test_authoritative_block_calendar`: Verifies exactly 40 blocks, 3 settled, 37 pending, and strictly zero session overlap between adjacent blocks. **PASSED**.
7. `test_portfolio_performance_audit`: Verifies all performance figures are isolated and non-mixed. **PASSED**.
8. `test_benchmark_comparison`: Verifies Candidate 1 Next-Open net return (+8.3300%), Alpha vs NIFTY (+195.82 bps), and Alpha vs Universe (+300.04 bps). **PASSED**.

---

## 3. Full ML Regression Test Suite

- **Execution Command:** `.venv/bin/pytest tests/ml/ -q`
- **Scope:** All 371 ML prospective validation, cost modeling, risk management, and calendar tests.
- **Result:** **371 PASSED, 0 FAILED** with zero warnings.

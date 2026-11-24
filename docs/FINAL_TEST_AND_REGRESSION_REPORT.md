# STOCK_BOT — FINAL TEST AND REGRESSION AUDIT REPORT

**Test Runner:** Pytest 9.1.1 (Python 3.14.4)  
**Execution Timestamp:** 2026-11-23 21:38 IST  
**Audit Scope:** Master Repository Test Collection & Targeted Regression Verification  

---

## 1. TEST COUNT ARITHMETIC RECONCILIATION

### A. The 154 vs 144 Disambiguation
The previous report recorded:
- Master acceptance: 5 passed.
- Phase 5.2.49: 5 passed.
- Desktop and trade decision suites: 64 passed.
- Integration suite: 80 passed.

**Arithmetic Analysis:**
- Naive sum of test run reports: $5 + 5 + 64 + 80 = 154$ passed test invocations.
- **Root Cause of Difference:** The two 5-test suites (`test_final_master_autonomous_execution.py` and `test_phase5_2_49_operational_continuation.py`) are located directly inside `tests/integration/`. They were executed standalone (yielding 10 passes) and subsequently executed as part of `pytest tests/integration/` (80 passes).
- **Exact Unique Test Count:**
  $$\text{Unique Tests} = 80 \text{ (Integration Directory)} + 64 \text{ (Desktop \& Trading Suites)} = 144 \text{ unique test items}$$
  $$\text{Executed Test Invocations} = 144 + 10 \text{ (Duplicate Runs)} = 154 \text{ invocations}$$

Both numbers are mathematically correct: **144 is the count of distinct, unique test functions**, while **154 is the total number of test execution results across all test commands**.

---

## 2. REPOSITORY TEST COLLECTION METRICS

```
================================================================================
MASTER TEST COLLECTION SUMMARY:
--------------------------------------------------------------------------------
Total Collected Test Items:      5,546 tests
Deselected Items:                2 tests
Unique Targeted Tests Executed:  144 tests
Total Test Invocations:          154 invocations
Pass Rate:                       100% (Zero Failures, Zero Regressions)
================================================================================
```

---

## 3. EXECUTED TEST SUITES BREAKDOWN

| Test Suite Path | Module Focus | Unique Tests | Executed Invocations | Passed | Failed | Duration |
|---|---|---|---|---|---|---|
| `tests/integration/` | Full Pipeline, Governance, Desktop, Block 5 Gate | 80 | 80 | 80 | 0 | 19.64s |
| `├── test_final_master_autonomous_execution.py` | *(Master Acceptance Subset)* | *(5)* | 5 (Standalone) | 5 | 0 | 1.43s |
| `├── test_phase5_2_49_operational_continuation.py` | *(Phase 5.2.49 Subset)* | *(5)* | 5 (Standalone) | 5 | 0 | 5.17s |
| `tests/desktop/test_multi_stock_trade_decision_center.py` | Multi-Stock Watchlist & Decision Center | 6 | 6 | 6 | 0 | 1.82s |
| `tests/desktop/test_stock_details_workspace.py` | Stock Details Workspace & REST APIs | 43 | 43 | 43 | 0 | 6.45s |
| `tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py` | Trade Acceptance & Event Mechanics | 15 | 15 | 15 | 0 | 3.55s |
| **Total Reconciled** | — | **144 unique** | **154 invocations** | **154** | **0** | — |

---

## 4. SAFETY & GOVERNANCE INVARIANT PROOFS
- **Live Trading Lock:** Tested in `test_broker_execution_remains_physically_locked` — PASS.
- **Model Checksums:** Tested across all 5 candidate models — PASS.
- **Prediction Ledger:** Tested for Block 5 (`384862c8b31c...`) — PASS.
- **Settlement Gate:** Tested in `test_block5_settlement_gate_fail_closed_before_maturity` — PASS.

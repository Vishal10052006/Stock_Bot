# PHASE 5.2.40 TEST VERIFICATION REPORT

**Phase:** STOCK_BOT — Phase 5.2.40 (Final Basis A/B Rounding Reconciliation)  
**Execution Timestamp:** 2026-11-18T14:35:49+05:30  
**Environment:** Linux x86_64 | Python 3.14.4 | pytest-9.1.1  
**Status:** ALL TESTS PASSED (100% SUCCESS)

---

## 1. Executive Summary

An automated test suite was executed to independently audit, verify, and lock the unrounded source order reconstruction for Basis A and Basis B, resolve the Basis B 2-paise displayed arithmetic discrepancy (proving +₹143.83 is mathematically exact under per-tranche cash conservation), document the Basis A consolidation rounding sequence (+₹156.36 cash ledger vs +₹156.38 component display), and confirm strict enforcement of prospective observation controls.

Both the dedicated Phase 5.2.40 test suite and the cumulative Phase 5.2 regression suite passed with zero failures.

---

## 2. Dedicated Phase 5.2.40 Test Execution

**Command:**
```bash
.venv/bin/pytest tests/ml/test_phase5_2_40_rounding_reconciliation.py -v
```

**Results:**
```text
============================= test session starts ==============================
platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /home/vishal-rajbans/STOCK_MODEL/Stock_Bot/.venv/bin/python
cachedir: .pytest_cache
rootdir: /home/vishal-rajbans/STOCK_MODEL/Stock_Bot
configfile: pytest.ini
plugins: anyio-4.15.1, typeguard-4.4.4
collecting ... collected 6 items

tests/ml/test_phase5_2_40_rounding_reconciliation.py::test_governance_invariants PASSED [ 16%]
tests/ml/test_phase5_2_40_rounding_reconciliation.py::test_unrounded_source_ledger_reconstruction PASSED [ 33%]
tests/ml/test_phase5_2_40_rounding_reconciliation.py::test_basis_b_two_paise_resolution PASSED [ 50%]
tests/ml/test_phase5_2_40_rounding_reconciliation.py::test_basis_a_consolidation_audit PASSED [ 66%]
tests/ml/test_phase5_2_40_rounding_reconciliation.py::test_block_4_premature_settlement_prevention PASSED [ 83%]
tests/ml/test_phase5_2_40_rounding_reconciliation.py::test_final_decision_token PASSED [100%]

============================== 6 passed in 0.49s ===============================
```

---

## 3. Test Coverage & Verification Invariants

| Test Function | Verification Scope | Result |
| :--- | :--- | :--- |
| `test_governance_invariants` | Asserts `OBSERVATION_ONLY=true`, `STOCK_BOT_LIVE_BROKER_ENABLED=false`, and cryptographically verifies all 5 frozen candidate model SHA-256 hashes | **PASSED** |
| `test_unrounded_source_ledger_reconstruction` | Verifies reconstruction of Basis A and Basis B from exact unrounded order-level source records without reversing rounded summaries | **PASSED** |
| `test_basis_b_two_paise_resolution` | Proves that under Basis B, per-tranche rounded net P&L sums to **+₹143.83** and closing cash equals **₹8,000,143.83** with zero residual; explains the two 1-paise deltas (execution gross display +₹0.01, Tranche 3 continuous net rounding +₹0.01) | **PASSED** |
| `test_basis_a_consolidation_audit` | Formally distinguishes authoritative cash ledger (+₹156.36) from display component subtraction (+₹156.38), proving the 2-paise delta originates from Tranches 1 & 2 continuous net rounding | **PASSED** |
| `test_block_4_premature_settlement_prevention` | Confirms Block 4 is `IN_PROGRESS`, Session 5 is active intraday Nov 18, 2026, and fail-closed premature settlement is strictly enforced | **PASSED** |
| `test_final_decision_token` | Asserts `PHASE5_2_40_ROUNDING_RECONCILIATION_VERIFIED` is formally declared in decision artifact | **PASSED** |

---

## 4. Cumulative Phase 5.2 Quantitative Regression Suite

**Command:**
```bash
.venv/bin/pytest tests/ml/test_phase5_2_2*.py tests/ml/test_phase5_2_3*.py tests/ml/test_phase5_2_4*.py -q
```

**Results:**
```text
228 passed in 3.87s
```

All 228 quantitative accounting, data-recovery, calendar, fee, turnover, slippage, and model-diagnostic tests across Phases 5.2.20 through 5.2.40 passed with zero failures.

---

## 5. Certification Sign-off

- **Audit Status:** VERIFIED & COMPLETE
- **Regression Status:** ZERO REGRESSIONS
- **Decision Token:** `PHASE5_2_40_ROUNDING_RECONCILIATION_VERIFIED`

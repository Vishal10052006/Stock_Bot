# PHASE 5.2.27 — INDEPENDENT VERIFICATION & TEST REPORT

**Audit Date:** November 17, 2026  
**Auditing Authority:** Senior Quantitative Auditor, Exchange-Tariff Verification Engineer, and Portfolio Accounting Specialist  
**Governance Framework:** `OBSERVATION_ONLY` | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Pure Paper Ledger  
**Repository Branch:** `feat/module1-paper-evidence-integrity`  

---

## 1. Test Suite Execution Summary

The testing program for Phase 5.2.27 independently verified:
1. Regulatory tariffs from official primary acts and exchange circulars (SEBI, NSE Circular NSE/INSP/64253, CDSL Circular CDSL/OPS/DP/POLCY/2024/499, Finance Act).
2. The ₹307/crore standardized NSE+IPFT tariff basis vs legacy ₹355/crore parameter.
3. Separation of buy-side and sell-side turnover, taxable service bases, GST application, and fixed DP charges.
4. Integer share sizing, uninvested cash, and trade-to-portfolio P&L reconciliation.
5. Bottom-up tranche equity summation to total portfolio equity with zero residual.
6. Block 4 horizon maturity enforcement (verifying Session 4 in progress, Session 5 pending, premature settlement blocked).
7. Preservation of all 5 frozen candidate model SHA-256 hashes.
8. `OBSERVATION_ONLY` governance locks.

---

## 2. Unit Test Suite Results

- **Test Suite:** `tests/ml/test_phase5_2_27_tariff_verification_and_block4_control.py`
- **Execution Command:** `.venv/bin/pytest tests/ml/test_phase5_2_27_tariff_verification_and_block4_control.py -v`
- **Platform:** Linux, Python 3.14.4, pytest-9.1.1
- **Status:** **7 PASSED in 0.44s (100% Pass Rate)**

```text
============================= test session starts ==============================
platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /home/vishal-rajbans/STOCK_MODEL/Stock_Bot/.venv/bin/python
cachedir: .pytest_cache
rootdir: /home/vishal-rajbans/STOCK_MODEL/Stock_Bot
configfile: pytest.ini
plugins: anyio-4.15.1, typeguard-4.4.4
collected 7 items

tests/ml/test_phase5_2_27_tariff_verification_and_block4_control.py::test_governance_locks PASSED [ 14%]
tests/ml/test_phase5_2_27_tariff_verification_and_block4_control.py::test_frozen_model_hashes PASSED [ 28%]
tests/ml/test_phase5_2_27_tariff_verification_and_block4_control.py::test_official_tariff_source_register PASSED [ 42%]
tests/ml/test_phase5_2_27_tariff_verification_and_block4_control.py::test_trade_level_accounting_math PASSED [ 57%]
tests/ml/test_phase5_2_27_tariff_verification_and_block4_control.py::test_transaction_cost_reconciliation_comparison PASSED [ 71%]
tests/ml/test_phase5_2_27_tariff_verification_and_block4_control.py::test_tranche_equity_progression PASSED [ 85%]
tests/ml/test_phase5_2_27_tariff_verification_and_block4_control.py::test_block4_observation_status_and_causality PASSED [100%]

============================== 7 passed in 0.44s ===============================
```

### Test Case Verification Details
1. `test_governance_locks`: Asserts `STOCK_BOT_LIVE_BROKER_ENABLED` is strictly disabled. **PASSED**.
2. `test_frozen_model_hashes`: Cryptographically verifies all 5 frozen candidate model joblib/json SHA-256 hashes against registry. **PASSED**.
3. `test_official_tariff_source_register`: Verifies statutory citations (Finance Act, Stamp Act, NSE Circular NSE/INSP/64253, SEBI Schedule III, CDSL circular) and confirms GST applicability on services while exempting STT and Stamp Duty. **PASSED**.
4. `test_trade_level_accounting_math`: Verifies separate buy and sell legs for SBIN and AXISBANK, itemized statutory fees, taxable bases, and total leg friction. **PASSED**.
5. `test_transaction_cost_reconciliation_comparison`: Proves that the divergence between verified ₹307/crore tariff (₹33,295.19) and legacy ₹355/crore tariff (₹33,413.38) is exactly ₹118.19 (turnover fee diff ₹100.14 + GST ₹18.03). **PASSED**.
6. `test_tranche_equity_progression`: Proves that all five tranches sum bottom-up to ₹10,293,383.46 with zero discrepancy. **PASSED**.
7. `test_block4_observation_status_and_causality`: Verifies Block 4 holding period is currently in progress (Session 4 active, Session 5 pending), and confirms that premature settlement before Nov 18 close is strictly blocked. **PASSED**.

---

## 3. Regression Test Verification

Both Phase 5.2.26 and Phase 5.2.27 test suites execute cleanly:
- `.venv/bin/pytest tests/ml/test_phase5_2_26_final_portfolio_and_cost_reconciliation.py tests/ml/test_phase5_2_27_tariff_verification_and_block4_control.py -v`:
  - **15 passed in 0.89s (100% Pass Rate)**.

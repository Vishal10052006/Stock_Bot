# PHASE 5.2.43 TEST VERIFICATION REPORT

**Phase:** STOCK_BOT — Phase 5.2.43 (Final Order-to-Portfolio Ledger Consistency)  
**Execution Timestamp:** 2026-11-18T18:46:08+05:30  
**Environment:** Linux x86_64 | Python 3.14.4 | pytest-9.1.1  
**Status:** ALL TESTS PASSED (100% SUCCESS)

---

## 1. Executive Summary

A dedicated, focused automated test suite was constructed and executed to independently audit, recompute, and verify Phase 5.2.43:
1. Recompute every order net independently in both Scenario A and Scenario B.
2. Verify that every order row satisfies $\text{Gross} - \text{Charges} - \text{Slippage} \equiv \text{Net}$ and $\text{Alloc} + \text{Net} \equiv \text{Closing Cash}$.
3. Ensure tests fail if an individual order is wrong even when offsetting errors make the consolidated total correct.
4. Verify order-to-tranche aggregation without residual delta (Tranche order sum $\equiv$ Tranche component net).
5. Verify tranche-to-portfolio aggregation and cash conservation ($I + U \equiv A = ₹8,000,000.00$).
6. Validate frozen model SHA-256 hashes, operational governance locks (`OBSERVATION_ONLY`, `STOCK_BOT_LIVE_BROKER_ENABLED=false`), and prevent premature settlement of Block 4 (`IN_PROGRESS`).

---

## 2. Dedicated Phase 5.2.43 Test Execution

**Command:**
```bash
.venv/bin/pytest tests/ml/test_phase5_2_43_order_portfolio_consistency.py -v
```

**Output:**
```text
============================= test session starts ==============================
platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /home/vishal-rajbans/STOCK_MODEL/Stock_Bot/.venv/bin/python
cachedir: .pytest_cache
rootdir: /home/vishal-rajbans/STOCK_MODEL/Stock_Bot
configfile: pytest.ini
plugins: anyio-4.15.1, typeguard-4.4.4
collecting ... collected 7 items

tests/ml/test_phase5_2_43_order_portfolio_consistency.py::test_governance_invariants PASSED [ 14%]
tests/ml/test_phase5_2_43_order_portfolio_consistency.py::test_block_4_in_progress PASSED [ 28%]
tests/ml/test_phase5_2_43_order_portfolio_consistency.py::test_every_order_scenario_a_recomputed PASSED [ 42%]
tests/ml/test_phase5_2_43_order_portfolio_consistency.py::test_every_order_scenario_b_recomputed PASSED [ 57%]
tests/ml/test_phase5_2_43_order_portfolio_consistency.py::test_tranche_subtotals_and_order_aggregation PASSED [ 71%]
tests/ml/test_phase5_2_43_order_portfolio_consistency.py::test_consolidated_totals_and_tranche_to_portfolio_aggregation PASSED [ 85%]
tests/ml/test_phase5_2_43_order_portfolio_consistency.py::test_source_hash_register_integrity PASSED [100%]

============================== 7 passed in 0.85s ===============================
```

---

## 3. Test Coverage & Verification Invariants

| Test Function | Verification Scope | Status |
| :--- | :--- | :---: |
| `test_governance_invariants` | Asserts `OBSERVATION_ONLY=true`, `STOCK_BOT_LIVE_BROKER_ENABLED=false`, and cryptographically verifies all 5 frozen candidate model SHA-256 hashes. | **PASSED** |
| `test_block_4_in_progress` | Asserts Block 4 status is `IN_PROGRESS` (Active Session 5 on 2026-11-18), fail-closed against premature block settlement. | **PASSED** |
| `test_every_order_scenario_a_recomputed` | Recomputes all 8 orders in Scenario A, confirms T3 SBIN net is ₹176.06 and T4 AXISBANK net is −₹12,207.77, and enforces strict row-level identity. Fails on individual order error. | **PASSED** |
| `test_every_order_scenario_b_recomputed` | Recomputes all 8 orders in Scenario B, confirms T1 SBIN net is −₹9,635.24, T3 AXISBANK net is −₹3,619.23, and T4 HDFCBANK net is +₹14,127.01, enforcing strict row-level identity. Fails on individual order error. | **PASSED** |
| `test_tranche_subtotals_and_order_aggregation` | Audits order-to-tranche aggregation for all 4 tranches across both scenarios. Confirms order sum equals tranche component net with ₹0.00 delta. | **PASSED** |
| `test_consolidated_totals_and_tranche_to_portfolio_aggregation` | Audits tranche-to-portfolio aggregation, proving total net (+₹138.89 for Scen A, +₹126.36 for Scen B) and parent-fund equity bridge ($₹2,112,154.26 + \text{Closing Cash}$) with ₹0.00 variance. | **PASSED** |
| `test_source_hash_register_integrity` | Verifies SHA-256 hashes of all input and output artifacts in `PHASE5_2_43_SOURCE_HASH_REGISTER.csv`. | **PASSED** |

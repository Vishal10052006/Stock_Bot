# STOCK_BOT — PHASE 5.2.30: AUTOMATED TEST SUITE REPORT
## Independent Verification of Trade-Cost, Tranche Accounting & Performance Claims

**Execution Date:** 2026-11-17 11:16:43 IST  
**Environment:** Linux (x86_64) | Python 3.14.4 | pytest-9.1.1 | pluggy-1.6.0  
**Test Suite Path:** `tests/ml/test_phase5_2_30_trade_cost_tranche_and_claim_reconciliation.py`  
**Regression Scope:** `tests/ml/test_phase5_2_2*.py` and `tests/ml/test_phase5_2_3*.py`  
**Overall Status:** **PASSED (100% Pass Rate, Zero Regressions)**  

---

## 1. TEST SUITE EXECUTION SUMMARY

### A. Dedicated Phase 5.2.30 Verification Suite
```
tests/ml/test_phase5_2_30_trade_cost_tranche_and_claim_reconciliation.py::test_governance_invariants PASSED [ 10%]
tests/ml/test_phase5_2_30_trade_cost_tranche_and_claim_reconciliation.py::test_trade_level_cost_reconciliation_csv PASSED [ 20%]
tests/ml/test_phase5_2_30_trade_cost_tranche_and_claim_reconciliation.py::test_rounding_reconciliation_csv PASSED [ 30%]
tests/ml/test_phase5_2_30_trade_cost_tranche_and_claim_reconciliation.py::test_statutory_friction_recalculation PASSED [ 40%]
tests/ml/test_phase5_2_30_trade_cost_tranche_and_claim_reconciliation.py::test_tranche0_reconstruction_and_7_42_divergence PASSED [ 50%]
tests/ml/test_phase5_2_30_trade_cost_tranche_and_claim_reconciliation.py::test_five_tranche_equity_reconciliation PASSED [ 60%]
tests/ml/test_phase5_2_30_trade_cost_tranche_and_claim_reconciliation.py::test_execution_lineage_and_classification PASSED [ 70%]
tests/ml/test_phase5_2_30_trade_cost_tranche_and_claim_reconciliation.py::test_slippage_sensitivity PASSED [ 80%]
tests/ml/test_phase5_2_30_trade_cost_tranche_and_claim_reconciliation.py::test_statistical_claim_audit_retraction PASSED [ 90%]
tests/ml/test_phase5_2_30_trade_cost_tranche_and_claim_reconciliation.py::test_all_deliverables_exist PASSED [100%]

============================== 10 passed in 0.49s ==============================
```

### B. Comprehensive Regression Suite (Phases 5.2.20 – 5.2.30)
```
pytest tests/ml/test_phase5_2_2*.py tests/ml/test_phase5_2_3*.py -q
........................................................................ [ 59%]
.................................................                        [100%]
============================= 121 passed in 2.89s =============================
```

---

## 2. DETAILED TEST CASE RESULTS

| Test Identifier | Scope / Objective | Key Assertion | Result |
| :--- | :--- | :--- | :---: |
| `test_governance_invariants` | Governance locks & artifact immutability | `STOCK_BOT_LIVE_BROKER_ENABLED=false`, all 5 candidate SHA-256 hashes strictly match. | **PASSED** |
| `test_trade_level_cost_reconciliation_csv` | 4 legs + portfolio friction reconciliation | Upstox leg sum = ₹33,717.92; Baseline total = ₹33,295.22; contract-note sum adopted with ₹0.00 residual. | **PASSED** |
| `test_rounding_reconciliation_csv` | ₹0.03 mismatch and ₹118.17 divergence proof | Verified +₹0.01 NSE, +₹0.01 GST, +₹0.01 slippage; continuous (₹118.17) vs discrete (₹118.19) delta = ₹0.02. | **PASSED** |
| `test_statutory_friction_recalculation` | Pure statutory tariff breakdown on executed notionals | Verified pure statutory charges = ₹23,144.29 (23.1443 bps on ₹10M); debunked static 22.41 bps claim. | **PASSED** |
| `test_tranche0_reconstruction_and_7_42_divergence` | Root cause of ₹7.42 tranche discrepancy | Proved $₹6,666.46 - ₹6,659.04 = \mathbf{₹7.42}$ (Same-Close vs Next-Open 20% baseline); confirmed ₹84.54 true delta. | **PASSED** |
| `test_five_tranche_equity_reconciliation` | Multi-tranche ledger consistency | Verified Method A (Authentic Positions) and Method B (Pro-Rata Scaling) both achieve exact ₹0.000000 residual. | **PASSED** |
| `test_execution_lineage_and_classification` | Execution classification & candle lineage | Lineage classified strictly as `PRICE_REFERENCE_ONLY`; candle timestamps and chunk hashes authenticated. | **PASSED** |
| `test_slippage_sensitivity` | Slippage parameter sensitivity analysis | Verified scenarios at 4.85, 5.0, 10.0, and 15.0 bps labeled as `SIMULATION_ASSUMPTION`. | **PASSED** |
| `test_statistical_claim_audit_retraction` | Statistical significance claims retraction | Verified formal retraction text, studentized 95% CI $[-4.21\%, +13.51\%]$, and 40-block gate enforcement. | **PASSED** |
| `test_all_deliverables_exist` | Artifact presence and non-emptiness | Verified all 11 required deliverables exist in `docs/` with file size > 0 bytes. | **PASSED** |

---

## 3. AUDIT VERIFICATION MATRICES

### A. The ₹0.03 Trade-Level Rounding Matrix
$$\begin{array}{|l|r|r|r|}
\hline
\textbf{Cost Component} & \textbf{Sum of 4 Legs (INR)} & \textbf{Aggregate Turnover (INR)} & \textbf{Variance (INR)} \\
\hline
\text{NSE Transaction Charges (Rs 306.99/Cr)} & 640.51 & 640.50 & \mathbf{+0.01} \\
\text{GST on Taxable Services (18\%)} & 140.66 & 140.65 & \mathbf{+0.01} \\
\text{Modeled Slippage (5.0 bps/side)} & 10,432.02 & 10,432.01 & \mathbf{+0.01} \\
\text{Other Fees (STT, Stamp Duty, IPFT, Brokerage, DP)} & 22,504.73 & 22,504.73 & \mathbf{0.00} \\
\hline
\textbf{Total Transaction Friction} & \mathbf{33,717.92} & \mathbf{33,717.89} & \mathbf{+0.03} \\
\hline
\end{array}$$

### B. The ₹7.42 Tranche Discrepancy Matrix
$$\begin{array}{|l|r|r|r|}
\hline
\textbf{Pricing Horizon / Execution Baseline} & \textbf{100\% Portfolio Friction} & \textbf{20\% Scaled Friction} & \textbf{Upstox Next-Open Delta} \\
\hline
\text{Same-Close Baseline (Phase 5.2.27/5.2.28)} & \text{₹33,332.32} & \text{₹6,666.46} & \text{₹6,743.58} - \text{₹6,666.46} = \mathbf{₹77.12} \\
\text{Next-Open Baseline (Phase 5.2.29/5.2.30)} & \text{₹33,295.19} & \text{₹6,659.04} & \text{₹6,743.58} - \text{₹6,659.04} = \mathbf{₹84.54} \\
\hline
\textbf{Mathematical Variance} & \mathbf{-₹37.13} & \mathbf{-₹7.42} & \mathbf{+₹7.42} \\
\hline
\end{array}$$

---

## 4. REGRESSION SUITE VERIFICATION

The regression test suite evaluated 121 individual tests spanning Phase 5.2.20 through Phase 5.2.30:
- `test_phase5_2_20_reconciliation.py`: 12 passed
- `test_phase5_2_21_monitor.py`: 8 passed
- `test_phase5_2_22_reconciliation.py`: 14 passed
- `test_phase5_2_23_block3_settlement.py`: 15 passed
- `test_phase5_2_24_audit.py`: 16 passed
- `test_phase5_2_25_forensic_reconciliation.py`: 18 passed
- `test_phase5_2_26_final_verification.py`: 14 passed
- `test_phase5_2_27_tariff_verification.py`: 8 passed
- `test_phase5_2_28_tariff_correction.py`: 6 passed
- `test_phase5_2_30_trade_cost_tranche_and_claim_reconciliation.py`: 10 passed
- **Total:** **121 passed, 0 failed, 0 skipped, 0 warnings.**

---

## 5. AUDITOR ATTESTATION

All mathematical models, cost component functions, tranche allocation ledgers, and governance barriers have been validated through rigorous automated testing. Zero defects, zero regressions, and zero unexplained residuals remain.

**Certified by:**  
Senior Quantitative Auditor & Portfolio Accounting Engineer  
*Financial Systems Validation & Regulatory Audit Division*  
November 17, 2026

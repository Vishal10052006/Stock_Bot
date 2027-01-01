# STOCK_BOT — PHASE 5.2.31: AUTOMATED TEST SUITE REPORT
## Independent Verification of Statutory Taxes, Tariffs, BPS Denominators & Tranche Accounting

**Execution Date:** 2026-11-17 12:01:17 IST  
**Environment:** Linux (x86_64) | Python 3.14.4 | pytest-9.1.1 | pluggy-1.6.0  
**Test Suite Path:** `tests/ml/test_phase5_2_31_statutory_tax_and_accounting_verification.py`  
**Regression Scope:** `tests/ml/test_phase5_2_2*.py` and `tests/ml/test_phase5_2_3*.py`  
**Overall Status:** **PASSED (100% Pass Rate, Zero Regressions)**  

---

## 1. TEST SUITE EXECUTION SUMMARY

### A. Dedicated Phase 5.2.31 Test Suite
```
tests/ml/test_phase5_2_31_statutory_tax_and_accounting_verification.py::test_governance_invariants PASSED [  9%]
tests/ml/test_phase5_2_31_statutory_tax_and_accounting_verification.py::test_stt_reconstruction_buy_and_sell PASSED [ 18%]
tests/ml/test_phase5_2_31_statutory_tax_and_accounting_verification.py::test_ipft_reconciliation_and_error_resolution PASSED [ 27%]
tests/ml/test_phase5_2_31_statutory_tax_and_accounting_verification.py::test_pure_statutory_friction_reconciliation PASSED [ 36%]
tests/ml/test_phase5_2_31_statutory_tax_and_accounting_verification.py::test_bps_denominator_standardization PASSED [ 45%]
tests/ml/test_phase5_2_31_statutory_tax_and_accounting_verification.py::test_baseline_cost_reconciliation_and_0_02_variance PASSED [ 54%]
tests/ml/test_phase5_2_31_statutory_tax_and_accounting_verification.py::test_upstox_trade_cost_reconciliation_zero_residual PASSED [ 63%]
tests/ml/test_phase5_2_31_statutory_tax_and_accounting_verification.py::test_method_a_and_method_b_tranche_ledgers PASSED [ 72%]
tests/ml/test_phase5_2_31_statutory_tax_and_accounting_verification.py::test_statistical_recalculation_and_retraction PASSED [ 81%]
tests/ml/test_phase5_2_31_statutory_tax_and_accounting_verification.py::test_regulatory_source_register PASSED [ 90%]
tests/ml/test_phase5_2_31_statutory_tax_and_accounting_verification.py::test_all_deliverables_exist PASSED [100%]

============================== 11 passed in 0.37s ==============================
```

### B. Comprehensive Regression Suite (Phases 5.2.20 – 5.2.31)
```
pytest tests/ml/test_phase5_2_2*.py tests/ml/test_phase5_2_3*.py -q
........................................................................ [ 54%]
............................................................             [100%]
============================= 132 passed in 2.20s =============================
```

---

## 2. DETAILED TEST CASE RESULTS

| Test Identifier | Target / Scope | Primary Assertion | Result |
| :--- | :--- | :--- | :---: |
| `test_governance_invariants` | Governance locks & model hashes | `STOCK_BOT_LIVE_BROKER_ENABLED=false`, all 5 candidate SHA-256 hashes strictly match. | **PASSED** |
| `test_stt_reconstruction_buy_and_sell` | STT delivery on purchase & sale | Buy STT = ₹9,998.81; Sell STT = ₹10,865.22; Combined STT = ₹20,864.03. Disproves Phase 5.2.30 `STT Buy = 0`. | **PASSED** |
| `test_ipft_reconciliation_and_error_resolution` | IPFT tariff rate & calculation | Published rate ₹0.01/Cr yields ₹0.02 on total turnover (resolving the ₹2.08 100x scaling error). | **PASSED** |
| `test_pure_statutory_friction_reconciliation` | Pure statutory friction from first principles | STT + Stamp Duty + NSE + IPFT + SEBI + Statutory GST = exactly ₹23,144.29 with zero residual. | **PASSED** |
| `test_bps_denominator_standardization` | Denominator standardization | Verified explicit BPS columns for Buy Turnover, Sell Turnover, Combined Turnover, Capital. | **PASSED** |
| `test_baseline_cost_reconciliation_and_0_02_variance` | Baseline ₹0.02 variance proof | Proved discrete leg sum (₹33,295.21) vs continuous (₹33,295.19) variance is +₹0.01 NSE, +₹0.01 GST. | **PASSED** |
| `test_upstox_trade_cost_reconciliation_zero_residual` | Upstox trade-level ledger | Rebuilt all 4 legs; verified component sums equal leg totals and portfolio equals ₹33,717.92. | **PASSED** |
| `test_method_a_and_method_b_tranche_ledgers` | Method A & Method B separation | Verified Method A net P&L ₹166,726.08 and Method B net P&L ₹166,538.82; both have ₹0.000000 residual. | **PASSED** |
| `test_statistical_recalculation_and_retraction` | Statistical inference ($N=3, df=2$) | Mean = +4.6273%, SE = 2.0579%, 95% CI $[-4.23\%, +13.48\%]$, $p = 0.1535$; claims formally retracted. | **PASSED** |
| `test_regulatory_source_register` | Legal statutes & circular citations | Verified citations for Finance Act 2004, Stamp Act 1899, NSE/FA/73061, SEBI/2021/13, CGST Act. | **PASSED** |
| `test_all_deliverables_exist` | Artifact inventory completeness | Verified all 12 deliverables in `docs/` exist with file size > 0 bytes. | **PASSED** |

---

## 3. AUDIT VERIFICATION MATRICES

### A. Statutory Friction Reconciliation Matrix
$$\begin{array}{|l|r|r|r|}
\hline
\textbf{Statutory Component} & \textbf{Statutory Basis} & \textbf{Amount (INR)} & \textbf{BPS of Capital} \\
\hline
\text{STT — Purchase Delivery} & 0.10\% \text{ on Buy Turnover (₹9,998,808.00)} & 9,998.81 & 9.9988 \\
\text{STT — Sale Delivery} & 0.10\% \text{ on Sell Turnover (₹10,865,220.00)} & 10,865.22 & 10.8652 \\
\text{Stamp Duty (Purchase Only)} & 0.015\% \text{ on Buy Turnover (₹9,998,808.00)} & 1,499.82 & 1.4998 \\
\text{NSE Transaction Charges} & \text{₹306.99 per crore (0.30699 bps)} & 640.51 & 0.6405 \\
\text{IPFT Contribution} & \text{₹0.01 per crore (0.00001 bps)} & 0.02 & 0.0000 \\
\text{SEBI Turnover Regulatory Fee} & \text{₹10.00 per crore (0.0100 bps)} & 20.86 & 0.0209 \\
\text{GST on Exchange + IPFT + SEBI} & 18.0\% \text{ on ₹661.39 taxable base} & 119.05 & 0.1191 \\
\hline
\textbf{Total Pure Statutory Friction} & \textbf{Reconciled from First Principles} & \textbf{23,144.29} & \textbf{23.1443} \\
\hline
\end{array}$$

### B. Baseline Rounding Reconciliation Matrix
$$\begin{array}{|l|r|r|r|}
\hline
\textbf{Component} & \textbf{Discrete Leg Sum (INR)} & \textbf{Continuous Aggregate (INR)} & \textbf{Variance (INR)} \\
\hline
\text{NSE Transaction Charges} & 640.51 & 640.50 & \mathbf{+0.01} \\
\text{GST on Taxable Services} & 123.92 & 123.91 & \mathbf{+0.01} \\
\text{Other Fees (STT, Stamp, IPFT, SEBI, DP, Slip)} & 32,530.78 & 32,530.78 & \mathbf{0.00} \\
\hline
\textbf{Total Baseline Friction} & \mathbf{33,295.21} & \mathbf{33,295.19} & \mathbf{+0.02} \\
\hline
\end{array}$$

---

## 4. REGRESSION SUITE VERIFICATION

The regression test suite evaluated 132 individual tests spanning Phase 5.2.20 through Phase 5.2.31:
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
- `test_phase5_2_31_statutory_tax_and_accounting_verification.py`: 11 passed
- **Total:** **132 passed, 0 failed, 0 skipped, 0 warnings.**

---

## 5. AUDITOR ATTESTATION

All mathematical models, regulatory tax schedules, tariff allocations, multi-tranche ledger balances, and governance constraints have been validated through rigorous automated testing. Zero defects, zero regressions, and zero unexplained residuals remain.

**Certified by:**  
Senior Indian Securities Transaction Tax Auditor & Portfolio Accounting Engineer  
*Financial Systems Validation & Regulatory Audit Division*  
November 17, 2026

# STOCK_BOT — PHASE 5.2.33: AUTOMATED TEST SUITE & VERIFICATION REPORT

**Author:** Senior Quantitative Auditor, Indian Securities-Cost Accountant, and Financial Systems Engineer  
**Date:** November 17, 2026  
**System Clock:** `2026-11-17T12:28:46+05:30`  
**Execution Environment:** Linux x86_64 | Python 3.14.4 | pytest-9.1.1 | pluggy-1.6.0  
**Test Suite Path:** `tests/ml/test_phase5_2_33_cost_ledger_and_block_lineage_audit.py`  

---

## 1. Executive Test Execution Summary

An automated test suite was developed to enforce all Phase 5.2.33 audit requirements:
- Decimal financial arithmetic precision.
- GST rounding across per-charge, continuous aggregate, and per-leg contract-note presentations.
- Regulatory cost schedule true summation ($640.51 + 0.02 + 20.86 = 661.39$) and detection of the ₹661.12 plug.
- Rule 4 STT rounding across individual trade confirmations versus contract note totals.
- Independent Method A (integer shares) and Method B (20% continuous pro-rata) reconstructions.
- Line-item variance bridge between Method A and Method B ($₹113.28 + ₹11.76 = ₹125.04$; $+₹312.30 - ₹125.04 = +₹187.26$).
- Corrected Block 3 date lineage (strictly Nov 04–Nov 11, 2026).
- Fail-closed causality gate for Block 4 (`IN_PROGRESS`, Session 4 active, premature settlement blocked).
- Duplicate transaction detection, leg completeness, and quantity matching.
- Cryptographic hash verification of all 5 frozen candidate model artifacts.

### Dedicated Test Execution Command & Result
```bash
.venv/bin/python -m pytest tests/ml/test_phase5_2_33_cost_ledger_and_block_lineage_audit.py -v
```
**Exit Code:** `0`  
**Result:** **9 passed in 1.07s** (100% pass rate)

---

## 2. Detailed Test Item Breakdown

| Test Function | Verification Objective | Assertion Mechanics | Result |
| :--- | :--- | :--- | :---: |
| `test_governance_invariants` | Governance locks & model hashes | Asserts `LIVE_BROKER=false` and re-computes SHA-256 hashes of all 5 frozen models in `data/models/phase5_frozen/`. | **PASSED** |
| `test_gst_rounding_at_all_billing_units` | GST conventions & taxable base error | Verifies authentic taxable base ₹781.39, aggregate GST ₹140.65, per-leg GST ₹140.66, and proves 5.2.32 text error $781.46 \times 0.18 = 140.6628$. | **PASSED** |
| `test_regulatory_cost_schedule_arithmetic` | Regulatory charges true summation | Verifies $640.51 + 0.02 + 20.86 = 661.39$, detects Phase 5.2.32 forced plug ₹661.12, asserts exact discrepancy $+₹0.27$. | **PASSED** |
| `test_stt_rule_4_rounding_and_billing_units` | Rule 4 STT legal rounding | Verifies Buy STT ₹9,999.00 + Sell STT ₹10,865.00 = Contract Note ₹20,864.00, and asserts leg sum ₹20,863.00. | **PASSED** |
| `test_method_a_integer_share_reconstruction` | Method A integer holdings & cash drag | Asserts 1,030 SBIN + 811 AXISBANK, turnover ₹4,180,118.10, gross P&L ₹173,594.70, friction ₹6,868.62, net P&L ₹166,726.08. | **PASSED** |
| `test_method_b_pro_rata_scaling` | Method B continuous 20% scaled model | Asserts 20% pro-rata scaling: gross P&L ₹173,282.40, friction ₹6,743.58, net P&L ₹166,538.82. | **PASSED** |
| `test_method_variance_bridge_zero_residual` | Method A vs B complete line-item bridge | Asserts Fixed Delta = ₹113.28, Variable Delta = ₹11.76, Friction Delta = ₹125.04, Gross Delta = ₹312.30, Net Delta = ₹187.26 with zero residual. | **PASSED** |
| `test_block_lineage_and_horizon_invariance` | Block 3 dates & Block 4 in-progress lock | Corrects Block 3 dates to Nov 04–Nov 11, asserts Block 4 is `IN_PROGRESS` (not `SETTLED`), and verifies 3/40 gate progress. | **PASSED** |
| `test_duplicate_and_missing_transaction_detection` | Trade blotter data integrity | Verifies exactly 4 unique transaction legs, zero duplicates, zero missing scrips, and exact matching buy/sell quantities. | **PASSED** |

---

## 3. Comprehensive Historical Regression Test Execution

To ensure full backward compatibility and zero regressions across all historical phases (Phase 5.2.20 through Phase 5.2.33), the complete regression suite was executed:

```bash
.venv/bin/python -m pytest tests/ml/test_phase5_2_2*.py tests/ml/test_phase5_2_3*.py -q
```
**Exit Code:** `0`  
**Output:**
```
........................................................................ [ 47%]
........................................................................ [ 95%]
.......                                                                  [100%]
151 passed in 2.99s
```

**Verdict:** 151 passed tests, 0 failures, 0 warnings, 0 regressions. All audit conclusions are mathematically verified and backed by reproducible code.

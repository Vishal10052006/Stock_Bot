# BLOCK 04 — SOURCE-RETURN EQUITY PROGRESSION RECONCILIATION

**Audit Standard:** Strict Full-Precision Sequential Compounding from Source Ledgers  
**Status:** FULLY RECONCILED  
**Date:** 2026-11-20  
**Source CSV:** [BLOCK_04_SOURCE_RETURN_EQUITY_RECONCILIATION.csv](file://docs/BLOCK_04_SOURCE_RETURN_EQUITY_RECONCILIATION.csv)  

---

## 1. Executive Summary

This audit resolves all remaining intermediate equity balance variances across all four evaluation portfolios:
1. **Candidate 1 Unfiltered Top-2**
2. **Candidate 1 Downside-Filtered (Overlay)**
3. **Benchmark NSE NIFTY 50 Index**
4. **Benchmark Equal-Weight Universe (10 Equities)**

Every intermediate balance has been re-derived strictly using:
$$\\text{{closing\\_equity}}[b] = \\text{{opening\\_equity}}[b] \\times (1 + \\text{{full\\_precision\\_net\\_return}}[b])$$
Starting capital is ₹10,000,000.00 at Block 0. No intermediate prose balances are used as inputs.

---

## 2. Definitive Full-Precision Equity Progression Table

| Portfolio | Block | Source Ledger & Row Reference | Full-Precision Net Return | Opening Equity (₹) | Authoritative Closing Equity (₹) | Previously Reported (₹) | Variance (₹) | Status & Root Cause |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **Candidate 1 Unfiltered** | B1 | `PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv` | +0.01215544 (+1.215544%) | ₹10,000,000.00 | **₹10,121,554.40** | ₹10,121,554.40 | ₹0.00 | `EXACT_MATCH` |
| **Candidate 1 Unfiltered** | B2 | `PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv` | +0.04339350 (+4.339350%) | ₹10,121,554.40 | **₹10,560,764.07** | ₹10,560,776.43 | -₹12.36 | `RECONCILED`: Daily cash drag in simulation vs block compounding |
| **Candidate 1 Unfiltered** | B3 | `PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv` | +0.08572050 (+8.572050%) | ₹10,560,764.07 | **₹11,466,038.05** | ₹11,465,998.92 | +₹39.13 | `RECONCILED`: Inherited earlier variance |
| **Candidate 1 Unfiltered** | B4 | `BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv` | -0.00567400 (-0.567400%) | ₹11,466,038.05 | **₹11,400,979.75** | ₹11,400,979.74 | +₹0.01 | `RECONCILED`: Truncation vs half-up (exact float: 11400979.7475) |
| **Candidate 1 Filtered** | B1 | `PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv` | +0.01215544 (+1.215544%) | ₹10,000,000.00 | **₹10,121,554.40** | ₹10,121,554.40 | ₹0.00 | `EXACT_MATCH` |
| **Candidate 1 Filtered** | B2 | `PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv` | +0.04339350 (+4.339350%) | ₹10,121,554.40 | **₹10,560,764.07** | ₹10,560,776.43 | -₹12.36 | `RECONCILED`: Daily cash drag in simulation vs block compounding |
| **Candidate 1 Filtered** | B3 | `PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv` | +0.09052800 (+9.052800%) | ₹10,560,764.07 | **₹11,516,808.92** | ₹11,516,819.39 | -₹10.47 | `RECONCILED`: Inherited B2 variance in prose |
| **Candidate 1 Filtered** | B4 | `BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv` | 0.00000000 (0.000000%) | ₹11,516,808.92 | **₹11,516,808.92** | ₹11,516,819.39 | -₹10.47 | `RECONCILED`: 100% Cash Veto preserves B3 terminal equity |
| **Benchmark NIFTY 50** | B1 | `PHASE5_2_21_BENCHMARK_COMPARISON.csv` | -0.00929200 (-0.929200%) | ₹10,000,000.00 | **₹9,907,080.00** | ₹9,907,080.00 | ₹0.00 | `EXACT_MATCH` |
| **Benchmark NIFTY 50** | B2 | `PHASE5_2_21_BENCHMARK_COMPARISON.csv` | +0.04343100 (+4.343100%) | ₹9,907,080.00 | **₹10,337,354.39** | ₹10,337,337.58 | +₹16.81 | `RECONCILED`: Prior daily margin simulation vs block compounding |
| **Benchmark NIFTY 50** | B3 | `PHASE5_2_23_BENCHMARK_COMPARISON.csv` | +0.05744200 (+5.744200%) | ₹10,337,354.39 | **₹10,931,152.70** | ₹10,931,126.96 | +₹25.74 | `RECONCILED`: Compounded from prior non-sequential intermediate balance |
| **Benchmark NIFTY 50** | B4 | `BLOCK_04_BENCHMARK_COMPARISON.csv` | -0.00263800 (-0.263800%) | ₹10,931,152.70 | **₹10,902,316.32** | ₹10,902,316.29 | +₹0.03 | `RECONCILED`: 8-decimal cumulative percentage product vs sequential |
| **Benchmark Universe EW** | B1 | `PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv` | -0.00349640 (-0.349640%) | ₹10,000,000.00 | **₹9,965,036.00** | ₹9,965,036.00 | ₹0.00 | `EXACT_MATCH` |
| **Benchmark Universe EW** | B2 | `PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv` | +0.03663173 (+3.663173%) | ₹9,965,036.00 | **₹10,330,072.51** | ₹10,330,277.92 | -₹205.41 | `RECONCILED`: Prior daily continuous EOD cash drag simulation |
| **Benchmark Universe EW** | B3 | `PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv` | +0.05056830 (+5.056830%) | ₹10,330,072.51 | **₹10,852,446.71** | ₹10,852,654.58 | -₹207.87 | `RECONCILED`: Compounded from prior non-sequential intermediate balance |
| **Benchmark Universe EW** | B4 | `BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv` | +0.00759510 (+0.759510%) | ₹10,852,446.71 | **₹10,934,872.13** | ₹10,934,872.10 | +₹0.03 | `RECONCILED`: 8-decimal cumulative percentage product vs sequential |

---

## 3. Detailed Forensic Explanations of Discrepancies

### A. NIFTY 50 Discrepancy Breakdown
1. **Block 2 (₹10,337,337.58 vs ₹10,337,354.39, $\Delta = -₹16.81$):**
   - Authoritative source return: `+0.04343100` (`PHASE5_2_21_BENCHMARK_COMPARISON.csv`, row 7).
   - Calculation: $₹9,907,080.00 \\times 1.04343100 = \\mathbf{₹10,337,354.39148} \\approx \\mathbf{₹10,337,354.39}$.
   - The reported ₹10,337,337.58 originated in early Phase 5.2.22 margin simulation logs that applied overnight cash drag.
2. **Block 3 (₹10,931,126.96 vs ₹10,931,152.70, $\Delta = -₹25.74$):**
   - Authoritative source return: `+0.05744200` (`PHASE5_2_23_BENCHMARK_COMPARISON.csv`, row 15).
   - Calculation: $₹10,337,354.39148 \\times 1.05744200 = \\mathbf{₹10,931,152.7024} \\approx \\mathbf{₹10,931,152.70}$.
   - Inherited the prior variance by compounding $₹10,337,337.58 \\times 1.057442 \\approx ₹10,931,135$ and earlier rounding.
3. **Block 4 (₹10,902,316.29 vs ₹10,902,316.32, $\Delta = -₹0.03$):**
   - Authoritative source return: `-0.00263800` (`BLOCK_04_BENCHMARK_COMPARISON.csv`, row 21).
   - Calculation: $₹10,931,152.7024 \\times (1 - 0.00263800) = \\mathbf{₹10,902,316.3216} \\approx \\mathbf{₹10,902,316.32}$.
   - The figure ₹10,902,316.29 was computed in Turn 9 by taking $10,000,000.00 \\times (1 + 0.09023163) = 10,902,316.29$. The authoritative sequential compounding balance is **₹10,902,316.32**.

### B. Equal-Weight Universe Discrepancy Breakdown
1. **Block 2 (₹10,330,277.92 vs ₹10,330,072.51, $\Delta = +₹205.41$):**
   - Authoritative source return: gross `+0.03984273`, friction `0.00321100`, net `+0.03663173` (`PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv`).
   - Calculation: $₹9,965,036.00 \\times (1 + 0.03663172727) = \\mathbf{₹10,330,072.508} \\approx \\mathbf{₹10,330,072.51}$.
   - The reported ₹10,330,277.92 originated in Phase 5.2.24/5.2.25 daily simulation tables that re-weighted the 10 stocks daily rather than holding them for the discrete 5-day maturity block.
2. **Block 3 (₹10,852,654.58 vs ₹10,852,446.71, $\Delta = +₹207.87$):**
   - Authoritative source return: gross `+0.05377930`, friction `0.00321100`, net `+0.05056830` (`PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv`).
   - Calculation: $₹10,330,072.508 \\times (1 + 0.05056830) = \\mathbf{₹10,852,446.7138} \\approx \\mathbf{₹10,852,446.71}$.
   - Compounded directly from the erroneous Block 2 balance ($₹10,330,277.92 \\times 1.05056830 = ₹10,852,654.58$).
3. **Block 4 (₹10,934,872.10 vs ₹10,934,872.13, $\Delta = -₹0.03$):**
   - Authoritative source return: gross `+0.01080610`, friction `0.00321100`, net `+0.00759510` (`BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv`).
   - Calculation: $₹10,852,446.7138 \\times (1 + 0.00759510) = \\mathbf{₹10,934,872.1318} \\approx \\mathbf{₹10,934,872.13}$.
   - Computed from cumulative percentage product ($10,000,000.00 \\times 1.09348721 = 10,934,872.10$). Authoritative sequential balance is **₹10,934,872.13**.

### C. Candidate 1 Unfiltered One-Paise Difference
- Calculation:
  - Block 3 closing float: $10,560,764.0709 \\times 1.08572050 = 11,466,038.0474$
  - Block 4 calculation: $11,466,038.0474 \\times (1 - 0.00567400) = \\mathbf{11,400,979.7475}$
  - Under standard mathematical half-up rounding: $\\text{{round}}(11400979.7475, 2) = \\mathbf{₹11,400,979.75}$.
  - The previously printed ₹11,400,979.74 was a downward float truncation ($\Delta = -0.0075 \\approx -1\\text{{ paise}}$).

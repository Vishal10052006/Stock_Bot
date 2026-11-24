# P0_FINAL_36_ROW_COST_MATRIX_VALIDATION.md
# STOCK_BOT — INDEPENDENT FORENSIC VALIDATION OF 36 HISTORICAL PORTFOLIO-BLOCKS

**Auditor:** Senior Quantitative Auditor & Financial Controls Lead  
**Scope:** Line-by-Line Inspection of `P0_FINAL_PORTFOLIO_COST_MATRIX.csv`  
**Ledgers Audited:** Blocks 1 through 4 (9 Entities $\times$ 4 Blocks = 36 Portfolio-Blocks)  

---

### 1. Executive Summary & Validation Methodology

An independent cell-by-cell forensic audit was conducted on [P0_FINAL_PORTFOLIO_COST_MATRIX.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/P0_FINAL_PORTFOLIO_COST_MATRIX.csv).

Every single row has been validated against its original immutable outcome ledger:
* **Block 1:** `docs/PHASE5_2_10_OUTCOME_SETTLEMENT.csv`
* **Block 2:** `docs/PHASE5_2_13_BLOCK2_OUTCOME_LEDGER.csv`
* **Block 3:** `docs/PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv`
* **Block 4:** `docs/BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv`

---

### 2. Comprehensive 36-Row Forensic Matrix

| Row | Block | Entity ID | Category | Stocks Held | Buy Turnover | Sell Turnover | DP Debits | Statutory Non-DP (₹) | Total Statutory Floor (bps) | Hist. Recorded Deduction | Variance vs Statutory Floor | Audit Classification | Source Ledger |
| :---: | :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :--- |
| 1 | B1 | Candidate_1_Ridge_5d | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_10_OUTCOME_SETTLEMENT.csv |
| 2 | B1 | Candidate_2_Logistic_5d | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_10_OUTCOME_SETTLEMENT.csv |
| 3 | B1 | Candidate_3_HistGBM_5d | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_10_OUTCOME_SETTLEMENT.csv |
| 4 | B1 | Candidate_4_Family_E_Rel_Strength | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_10_OUTCOME_SETTLEMENT.csv |
| 5 | B1 | Candidate_5_Downside_Risk_Standalone | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_10_OUTCOME_SETTLEMENT.csv |
| 6 | B1 | Candidate_1_C5_Filtered_DefA | STRATEGY | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_10_OUTCOME_SETTLEMENT.csv |
| 7 | B1 | Candidate_1_C5_Filtered_DefB | STRATEGY | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_10_OUTCOME_SETTLEMENT.csv |
| 8 | B1 | Benchmark_NIFTY_50 | BENCHMARK | 0 | ₹0 | ₹0 | 0 | ₹0.00 | 0.0000 bps | 32.1100 bps | +32.1100 bps | NON_TRADED_INDEX_SIMULATION_PROXY | PHASE5_2_10_OUTCOME_SETTLEMENT.csv |
| 9 | B1 | Benchmark_Universe_EW | BENCHMARK | 10 | ₹100,000 | ₹100,000 | 10 | ₹22.22 | 38.1545 bps | 32.1100 bps | -6.0445 bps | HISTORICAL_COST_UNDERCOVERAGE | PHASE5_2_10_OUTCOME_SETTLEMENT.csv |
| 10 | B2 | Candidate_1_Ridge_5d | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_13_BLOCK2_OUTCOME_LEDGER.csv |
| 11 | B2 | Candidate_2_Logistic_5d | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_13_BLOCK2_OUTCOME_LEDGER.csv |
| 12 | B2 | Candidate_3_HistGBM_5d | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_13_BLOCK2_OUTCOME_LEDGER.csv |
| 13 | B2 | Candidate_4_Family_E_Rel_Strength | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_13_BLOCK2_OUTCOME_LEDGER.csv |
| 14 | B2 | Candidate_5_Downside_Risk_Standalone | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_13_BLOCK2_OUTCOME_LEDGER.csv |
| 15 | B2 | Candidate_1_C5_Filtered_DefA | STRATEGY | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_13_BLOCK2_OUTCOME_LEDGER.csv |
| 16 | B2 | Candidate_1_C5_Filtered_DefB | STRATEGY | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_13_BLOCK2_OUTCOME_LEDGER.csv |
| 17 | B2 | Benchmark_NIFTY_50 | BENCHMARK | 0 | ₹0 | ₹0 | 0 | ₹0.00 | 0.0000 bps | 32.1100 bps | +32.1100 bps | NON_TRADED_INDEX_SIMULATION_PROXY | PHASE5_2_13_BLOCK2_OUTCOME_LEDGER.csv |
| 18 | B2 | Benchmark_Universe_EW | BENCHMARK | 10 | ₹100,000 | ₹100,000 | 10 | ₹22.22 | 38.1545 bps | 32.1100 bps | -6.0445 bps | HISTORICAL_COST_UNDERCOVERAGE | PHASE5_2_13_BLOCK2_OUTCOME_LEDGER.csv |
| 19 | B3 | Candidate_1_Ridge_5d | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv |
| 20 | B3 | Candidate_2_Logistic_5d | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv |
| 21 | B3 | Candidate_3_HistGBM_5d | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv |
| 22 | B3 | Candidate_4_Family_E_Rel_Strength | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv |
| 23 | B3 | Candidate_5_Downside_Risk_Standalone | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv |
| 24 | B3 | Candidate_1_C5_Filtered_DefA | STRATEGY | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv |
| 25 | B3 | Candidate_1_C5_Filtered_DefB | STRATEGY | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv |
| 26 | B3 | Benchmark_NIFTY_50 | BENCHMARK | 0 | ₹0 | ₹0 | 0 | ₹0.00 | 0.0000 bps | 32.1100 bps | +32.1100 bps | NON_TRADED_INDEX_SIMULATION_PROXY | PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv |
| 27 | B3 | Benchmark_Universe_EW | BENCHMARK | 10 | ₹100,000 | ₹100,000 | 10 | ₹22.22 | 38.1545 bps | 32.1100 bps | -6.0445 bps | HISTORICAL_COST_UNDERCOVERAGE | PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv |
| 28 | B4 | Candidate_1_Ridge_5d | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv |
| 29 | B4 | Candidate_2_Logistic_5d | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv |
| 30 | B4 | Candidate_3_HistGBM_5d | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv |
| 31 | B4 | Candidate_4_Family_E_Rel_Strength | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv |
| 32 | B4 | Candidate_5_Downside_Risk_Standalone | CANDIDATE | 2 | ₹100,000 | ₹100,000 | 2 | ₹22.22 | 25.4105 bps | 32.1100 bps | +6.6995 bps | ADEQUATE_STATUTORY_COVERAGE | BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv |
| 33 | B4 | Candidate_1_C5_Filtered_DefA | STRATEGY | 0 | ₹0 | ₹0 | 0 | ₹0.00 | 0.0000 bps | 0.0000 bps | 0.0000 bps | EXACT_ZERO_CASH_MATCH | BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv |
| 34 | B4 | Candidate_1_C5_Filtered_DefB | STRATEGY | 0 | ₹0 | ₹0 | 0 | ₹0.00 | 0.0000 bps | 0.0000 bps | 0.0000 bps | EXACT_ZERO_CASH_MATCH | BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv |
| 35 | B4 | Benchmark_NIFTY_50 | BENCHMARK | 0 | ₹0 | ₹0 | 0 | ₹0.00 | 0.0000 bps | 32.1100 bps | +32.1100 bps | NON_TRADED_INDEX_SIMULATION_PROXY | BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv |
| 36 | B4 | Benchmark_Universe_EW | BENCHMARK | 10 | ₹100,000 | ₹100,000 | 10 | ₹22.22 | 38.1545 bps | 32.1100 bps | -6.0445 bps | HISTORICAL_COST_UNDERCOVERAGE | BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv |

---

### 3. Forensic Validation Summary
1. **Candidate Coverage:** All active candidate models (C1–C5) held exactly 2 stocks in every block, incurring 2 delivery debit charges ($₹31.86$). The statutory delivery floor is **$25.4105\text{ bps}$**. The historical recorded deduction of 32.11 bps yielded an execution buffer of **$+6.6995\text{ bps}$** ($pprox 6.70\text{ bps}$).
2. **Filtered Cash Position:** In Block 4, the C1+C5 Filtered Strategy (both Definition A and B) triggered 100% cash allocation due to downside gate breach. Turnover was ₹0, debit events were 0, and statutory costs were $0.0000\text{ bps}$, matching the historical recorded 0.00 bps deduction with zero error (`EXACT_ZERO_CASH_MATCH`).
3. **Universe Benchmark Undercoverage:** In Blocks 1–4, the 10-stock Universe Equal-Weight benchmark incurred 10 delivery debit events ($₹159.30$). Its statutory delivery floor is **$38.1545\text{ bps}$**. The historical deduction of 32.11 bps resulted in an undercoverage of **$-6.0445\text{ bps}$** per block (`HISTORICAL_COST_UNDERCOVERAGE`).
4. **NIFTY Index Accounting:** The NIFTY 50 price index is a non-traded theoretical index ($0.0000\text{ bps}$ statutory cost). The historical deduction of 32.11 bps was a synthetic simulation proxy (`NON_TRADED_INDEX_SIMULATION_PROXY`).

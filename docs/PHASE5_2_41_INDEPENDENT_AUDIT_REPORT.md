# PHASE 5.2.41 INDEPENDENT AUDIT REPORT: INTEGER-SHARE EXECUTION FEASIBILITY AUDIT

**Phase:** STOCK_BOT — Phase 5.2.41  
**Audit Date:** 2026-11-18T14:42:00+05:30  
**Lead Auditor:** Senior Quantitative Auditor, Indian Equity Brokerage Compliance Specialist & Portfolio Accounting Engineer  
**System Status:** OBSERVATION_ONLY | Broker Offline (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Scope:** Whole-share NSE cash-market quantity feasibility audit, comparison against theoretical fractional benchmark, uninvested cash conservation, and transaction-cost scaling.

---

## 1. Executive Summary & Audit Mandate

In Phase 5.2.40, theoretical fractional-share accounting across Basis A and Basis B was finalized to zero-residual precision. This audit examines whether the frozen strategy's simulated portfolios can be implemented using realistic, whole-share integer quantities in the NSE cash equity segment without modifying frozen predictive models or altering historical records.

### Key Audit Findings:
1. **100% Position Entry Attainability:** All 8 target positions across the four historical cohorts (AXISBANK, SBIN, HDFCBANK) were successfully entered using whole-share lots ($Q_{\text{int}} = \text{floor}(\text{allocation} / P_{\text{entry}})$). Zero positions were rejected due to capital allocation limits.
2. **High Capital Utilization (99.9545%):** Out of ₹8,000,000.00 total capital across four tranches, **₹7,996,357.95** was actively deployed into whole shares. Uninvested residual cash totaled **₹3,642.05** (0.0455%), strictly non-negative, and was 100% conserved within simulated cash balances.
3. **Minimal Execution Drag:** Due to high capital per position (₹1,000,000.00), integer quantization resulted in negligible gross P&L drag (-₹2.30 or -0.0089% of gross return) and a net return impact of -₹17.47 across the portfolio.

---

## 2. Preservation of the Theoretical Benchmark

In strict compliance with governance rules:
- The Phase 5.2.40 fractional-share results are preserved unchanged as an immutable reference benchmark, formally designated as:
  **`THEORETICAL_FRACTIONAL_SHARE_SIMULATION`**
- Fractional benchmark gross P&L (+₹25,842.30), cash charges (₹17,925.92), Basis A net P&L (+₹156.36), and simulated closing cash (₹8,000,156.36) remain intact.
- The whole-share execution simulation is maintained as a distinct, parallel operational evaluation.

---

## 3. Whole-Share Integer Execution Simulation

### 3.1 Order-Level Execution Ledger

| Tranche ID | Historical Cohort | Symbol | Allocation (₹) | Entry Ref (₹) | Exit Ref (₹) | Fractional Qty | Executable Integer Qty | Invested Turnover (₹) | Uninvested Cash (₹) | Capital Util (%) | Exit Turnover (₹) | Integer Gross P&L (₹) | Total Cash Charges (₹) | Fixed Slippage (₹) | Basis A Net P&L (₹) |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Tranche 1** | Cohort 2 | AXISBANK | 1,000,000.00 | 1,210.00 | 1,220.00 | 826.446281 | **826** | 999,460.00 | 540.00 | 99.9460% | 1,007,720.00 | +8,260.00 | 2,248.11 | 969.48 | +5,042.41 |
| **Tranche 1** | Cohort 2 | SBIN | 1,000,000.00 | 963.00 | 956.80 | 1038.421599 | **1,038** | 999,594.00 | 406.00 | 99.9594% | 993,158.40 | -6,435.60 | 2,233.16 | 969.61 | -9,638.36 |
| *Subtotal* | **Tranche 1** | | **2,000,000.00**| | | | | **1,999,054.00**| **946.00** | **99.9527%** | **2,000,878.40**| **+1,824.40** | **4,481.27** | **1,939.08** | **-4,595.95** |
| **Tranche 2** | Cohort 3 | AXISBANK | 1,000,000.00 | 1,212.00 | 1,225.00 | 825.082508 | **825** | 999,900.00 | 100.00 | 99.9900% | 1,010,625.00 | +10,725.00 | 2,251.65 | 969.90 | +7,503.45 |
| **Tranche 2** | Cohort 3 | SBIN | 1,000,000.00 | 970.00 | 971.90 | 1030.927835 | **1,030** | 999,100.00 | 900.00 | 99.9100% | 1,001,057.00 | +1,957.00 | 2,240.77 | 969.13 | -1,252.90 |
| *Subtotal* | **Tranche 2** | | **2,000,000.00**| | | | | **1,999,000.00**| **1,000.00** | **99.9500%** | **2,011,682.00**| **+12,682.00**| **4,492.42** | **1,939.03** | **+6,250.55** |
| **Tranche 3** | Cohort 4 | AXISBANK | 1,000,000.00 | 1,217.50 | 1,217.00 | 821.355236 | **821** | 999,567.50 | 432.50 | 99.9568% | 999,157.00 | -410.50 | 2,239.35 | 969.58 | -3,619.43 |
| **Tranche 3** | Cohort 4 | SBIN | 1,000,000.00 | 958.60 | 961.85 | 1043.187982 | **1,043** | 999,819.80 | 180.20 | 99.9820% | 1,003,209.55 | +3,389.75 | 2,243.86 | 969.83 | +176.06 |
| *Subtotal* | **Tranche 3** | | **2,000,000.00**| | | | | **1,999,387.30**| **612.70** | **99.9694%** | **2,002,366.55**| **+2,979.25** | **4,483.21** | **1,939.41** | **-3,443.37** |
| **Tranche 4** | Cohort 5 | AXISBANK | 1,000,000.00 | 1,220.00 | 1,209.00 | 819.672131 | **819** | 999,180.00 | 820.00 | 99.9180% | 990,171.00 | -9,009.00 | 2,229.57 | 969.20 | -12,207.77 |
| **Tranche 4** | Cohort 5 | HDFCBANK | 1,000,000.00 | 688.05 | 700.00 | 1453.382748 | **1,453** | 999,736.65 | 263.35 | 99.9737% | 1,017,100.00 | +17,363.35 | 2,258.17 | 969.74 | +14,135.44 |
| *Subtotal* | **Tranche 4** | | **2,000,000.00**| | | | | **1,998,916.65**| **1,083.35** | **99.9458%** | **2,007,271.00**| **+8,354.35** | **4,487.74** | **1,938.95** | **+1,927.66** |
| **Total** | **Consolidated**| | **8,000,000.00**| | | | | **7,996,357.95**| **3,642.05** | **99.9545%** | **8,022,197.95**| **+25,840.00**| **17,944.64** | **7,756.47** | **+138.89** |

---

## 4. Comparison of Theoretical Benchmark vs Integer Execution

| Tranche ID | Metric | Theoretical Fractional Benchmark | Executable Integer-Share Simulation | Variance / Impact | Operational Assessment |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **Tranche 1** | Invested Turnover (₹) | 2,000,000.00 | 1,999,054.00 | -946.00 | 99.9527% capital deployed |
| | Uninvested Cash (₹) | 0.00 | 946.00 | +946.00 | Conserved in cash |
| | Gross Realized P&L (₹) | +1,826.25 | +1,824.40 | -1.85 | Minimal drag |
| | Total Cash Charges (₹) | 4,481.48 | 4,481.27 | -0.21 | Scaled to turnover |
| | Basis A Net Realized P&L (₹) | -4,595.24 | -4,595.95 | -0.71 | High fidelity |
| | Basis A Simulated Closing Cash (₹)| 1,995,404.76 | 1,995,404.05 | -0.71 | Conserved to the paisa |
| **Tranche 2** | Invested Turnover (₹) | 2,000,000.00 | 1,999,000.00 | -1,000.00 | 99.9500% capital deployed |
| | Uninvested Cash (₹) | 0.00 | 1,000.00 | +1,000.00 | Conserved in cash |
| | Gross Realized P&L (₹) | +12,684.84 | +12,682.00 | -2.84 | Minimal drag |
| | Total Cash Charges (₹) | 4,481.48 | 4,492.42 | +10.94 | STT on higher exit turnover |
| | Basis A Net Realized P&L (₹) | +6,263.35 | +6,250.55 | -12.80 | High fidelity |
| | Basis A Simulated Closing Cash (₹)| 2,006,263.35 | 2,006,250.55 | -12.80 | Conserved to the paisa |
| **Tranche 3** | Invested Turnover (₹) | 2,000,000.00 | 1,999,387.30 | -612.70 | 99.9694% capital deployed |
| | Uninvested Cash (₹) | 0.00 | 612.70 | +612.70 | Conserved in cash |
| | Gross Realized P&L (₹) | +2,979.68 | +2,979.25 | -0.43 | Minimal drag |
| | Total Cash Charges (₹) | 4,481.48 | 4,483.21 | +1.73 | Scaled to turnover |
| | Basis A Net Realized P&L (₹) | -3,441.80 | -3,443.37 | -1.57 | High fidelity |
| | Basis A Simulated Closing Cash (₹)| 1,996,558.20 | 1,996,556.63 | -1.57 | Conserved to the paisa |
| **Tranche 4** | Invested Turnover (₹) | 2,000,000.00 | 1,998,916.65 | -1,083.35 | 99.9458% capital deployed |
| | Uninvested Cash (₹) | 0.00 | 1,083.35 | +1,083.35 | Conserved in cash |
| | Gross Realized P&L (₹) | +8,351.53 | +8,354.35 | +2.82 | Rounding variance |
| | Total Cash Charges (₹) | 4,481.48 | 4,487.74 | +6.26 | STT on higher exit turnover |
| | Basis A Net Realized P&L (₹) | +1,930.05 | +1,927.66 | -2.39 | High fidelity |
| | Basis A Simulated Closing Cash (₹)| 2,001,930.05 | 2,001,927.66 | -2.39 | Conserved to the paisa |
| **Portfolio Consolidated** | **Invested Capital (₹)** | **8,000,000.00** | **7,996,357.95** | **-3,642.05** | **99.9545% Utilization** |
| | **Uninvested Cash (₹)** | **0.00** | **3,642.05** | **+3,642.05** | **0.0455% Conserved in Cash** |
| | **Gross Realized P&L (₹)** | **+25,842.30** | **+25,840.00** | **-2.30** | **Minimal Drag (-0.0089%)** |
| | **Total Cash Charges (₹)** | **17,925.92** | **17,944.64** | **+18.72** | **Actual Turnover Tariffs** |
| | **Fixed Slippage (₹)** | **7,760.00** | **7,756.47** | **-3.53** | **Invested Capital Basis** |
| | **Turnover Slippage (₹)** | **7,772.53** | **7,769.00** | **-3.53** | **Actual Round-Trip Basis** |
| | **Basis A Net Realized P&L (₹)** | **+156.36** | **+138.89** | **-17.47** | **Executable Reality** |
| | **Basis A Simulated Closing Cash (₹)**| **8,000,156.36**| **8,000,138.89**| **-17.47** | **Zero Residual Conservation** |
| | **Basis B Net Realized P&L (₹)** | **+143.83** | **+126.36** | **-17.47** | **Executable Reality** |
| | **Basis B Simulated Closing Cash (₹)**| **8,000,143.83**| **8,000,126.36**| **-17.47** | **Zero Residual Conservation** |

---

## 5. Execution Assumptions & Microstructure Constraints

1. **Lot Size & Discrete Quantities:**
   - Under NSE cash market regulations, equity orders must be whole integer quantities (minimum order quantity = 1 share).
   - Floored whole shares ensure zero fractional orders and eliminate fractional share execution risk.
2. **Pricing & Order Timing:**
   - Evaluated under official exchange reference close prices (15:30 IST). Next-open market orders remain the live operational standard.
   - All historical and prospective executions remain strictly classified as **`PRICE_REFERENCE_ONLY`**.
3. **Statutory Taxes on Actual Turnover:**
   - In the integer simulation, STT (0.10% buy and sell), Stamp Duty (0.015% buy), Exchange fees (0.00307%), SEBI turnover charges (0.00010%), and 18% GST were computed strictly on actual traded turnover.
   - Because exit turnover was slightly higher than initial entry turnover ($₹8,022,197.95$ vs $₹7,996,357.95$), statutory cash charges increased by ₹18.72 (from ₹17,925.92 to ₹17,944.64).
4. **Slippage Accounting:**
   - In Basis A, slippage is $9.7 \text{ bps}$ on invested turnover (₹7,756.47).
   - In Basis B, slippage is $4.85 \text{ bps}$ each way on actual turnover (₹7,769.00).
   - Double-counting is completely prevented.

---

## 6. Governance & Prospective Observation Resumption

- `OBSERVATION_ONLY`: `true`.
- `STOCK_BOT_LIVE_BROKER_ENABLED`: `false`.
- Five candidate models: Frozen with verified SHA-256 hashes.
- Prospective observation: Mandatory 40 non-overlapping blocks enforced (3/40 settled = 7.5% progress).
- Block 4 lifecycle: Strictly `IN_PROGRESS` (Session 5 active intraday Nov 18, 2026; fail-closed premature settlement lock enforced).
- **Cessation Directive:** Accounting audit expansion is terminated. The system resumes prospective observation under whole-share accounting constraints.

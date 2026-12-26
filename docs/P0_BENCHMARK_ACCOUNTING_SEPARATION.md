# P0_BENCHMARK_ACCOUNTING_SEPARATION.md
# STOCK_BOT — FOUR-LAYER BENCHMARK ACCOUNTING SEPARATION & SYNTHETIC CONVENTION DISCLOSURE

**Auditor:** Senior Quantitative Auditor & Financial Accounting Engineer  
**Scope:** NIFTY 50 and Universe Equal-Weight Benchmark Performance Accounting  
**Governance Invariant:** Historical settled returns remain 100% unmodified  

---

### 1. Executive Summary & Audit Mandate

Previous evaluation cycles conflated theoretical mathematical price indices with investable portfolios by applying a flat 32.11 bps delivery friction deduction to the NIFTY 50 index.

This audit formalizes the **strict four-layer separation** between theoretical index benchmarks, investable tracking implementations, historical synthetic reporting conventions, and actual prospective execution friction.

```
+---------------------------------------------------------------------------------------+
|                         FOUR-LAYER BENCHMARK ARCHITECTURE                             |
+---------------------------------------------------------------------------------------+
|  LAYER 1: THEORETICAL PRICE INDEX                                                     |
|  - Entity: NIFTY 50 (PR) published by NSE Indices Ltd                                |
|  - Physical Turnover: 0 | DP Debits: 0 | Statutory Cost: 0.0000 bps                   |
|  - Gross Return = Net Return                                                          |
+---------------------------------------------------------------------------------------+
|  LAYER 2: INVESTABLE BENCHMARK IMPLEMENTATION (If Modelled)                          |
|  - Entity: NIFTYBEES ETF / Index Fund                                                 |
|  - Friction: ETF Expense Ratio (3-5 bps p.a.) + Secondary Brokerage/STT             |
|  - Status: NOT currently traded or modelled by STOCK_BOT (Future enhancement)         |
+---------------------------------------------------------------------------------------+
|  LAYER 3: HISTORICAL SYNTHETIC REPORTING CONVENTION (Blocks 1–4)                      |
|  - Entity: Historical Benchmark Simulation Proxy                                      |
|  - Applied Flat Deduction: 32.1100 bps                                                |
|  - Accounting Nature: Purely an analytical comparability convention                   |
|  - Status: PRESERVED without retroactive alteration                                  |
+---------------------------------------------------------------------------------------+
|  LAYER 4: ACTUAL FORWARD COST ACCOUNTING (Block 5+)                                   |
|  - Physical Traded Portfolios: Dynamic component-level statutory accounting           |
|  - Theoretical Reference Benchmarks: Exactly 0.0000 bps transaction cost              |
+---------------------------------------------------------------------------------------+
```

---

### 2. Detailed Layer Specifications

#### Layer 1: Theoretical NIFTY 50 Price Index (Pure Mathematical Benchmark)
* **Definition:** The official NIFTY 50 market-capitalization-weighted price index calculated in real time by NSE Indices Limited.
* **Turnover & Cash Flows:** Purely synthetic mathematical index. There is no trading entity, no physical buying or selling of shares, and zero Demat account activity.
* **Statutory Obligation:** Because no securities transaction occurs, STT, Stamp Duty, NSE charges, SEBI fees, GST, and DP charges are **strictly $0.0000\text{ bps}$**.
* **Accounting Invariant:**
  $$\text{Return}_{\text{net}}(\text{NIFTY 50 Theoretical}) \equiv \text{Return}_{\text{gross}}(\text{NIFTY 50 Theoretical}) = \frac{P_{\text{exit}} - P_{\text{entry}}}{P_{\text{entry}}}$$

#### Layer 2: Investable Benchmark Implementation (ETF / Index Fund)
* **Definition:** A tradable proxy that an institutional or retail portfolio manager could physically buy to track the NIFTY 50 (e.g., Nippon India ETF Nifty BeES).
* **Cost Mechanics:**
  - Annualized Management Expense Ratio (TER): $\approx 3.0\text{ to }5.0\text{ bps p.a.}$
  - Tracking Error: $\approx 2.0\text{ to }5.0\text{ bps p.a.}$
  - Secondary Market Trading Turnover: Delivery brokerage (₹0), STT (20 bps round-trip), Stamp Duty (1.5 bps), NSE+SEBI+GST (0.72 bps), DP charge (₹15.93 per exit).
* **Current Model State:** STOCK_BOT does not currently model or hold NIFTYBEES positions. Therefore, Layer 2 is documented for institutional architectural completeness but is **not active** in evaluation accounting.

#### Layer 3: Historical Synthetic Reporting Convention (Blocks 1–4)
* **Definition:** The historical methodology adopted in Blocks 1–4 where every portfolio entity, including the NIFTY 50 price benchmark, had a uniform 32.11 bps deducted from gross return.
* **Auditor Finding:** Applying 32.11 bps to NIFTY 50 was an artificial analytical convention intended to simulate hypothetical friction on an index fund. However, labeling this as an "actual transaction cost" was technically incorrect.
* **Preservation Mandate:** Under Non-Negotiable Governance Rule 4, historical settled records in Blocks 1–4 are **never retroactively rewritten**. The 32.11 bps deduction in Blocks 1–4 is classified permanently as `NON_TRADED_INDEX_SIMULATION_PROXY`.

#### Layer 4: Prospective Forward Benchmark Rules (Block 5+)
* In all forward evaluation cycles (commencing with Block 5 settlement):
  1. **NIFTY 50 Reference Return:** Reported strictly as a theoretical zero-cost reference benchmark ($0.0000\text{ bps}$ cost).
  2. **Traded Strategy Portfolios:** Deduct exact component-wise statutory delivery costs ($22.2245\text{ bps} + \text{DP charges} + \text{slippage}$).
  3. **Alpha Metric Definition:**
     $$\text{Alpha}_{\text{net}} = \text{Net Strategy Return} - \text{Theoretical Benchmark Return}$$

---

### 3. Four-Block Historical Net Return Breakdown

| Evaluation Block | NIFTY 50 Gross Return | Historical Synthetic Deduction | Historical Recorded Net Return | True Theoretical Net Return (0 bps cost) | Reporting Classification |
| :---: | :---: | :---: | :---: | :---: | :--- |
| **BLOCK_01** | -0.608100% | 32.1100 bps | **-0.929200%** | -0.608100% | `NON_TRADED_INDEX_SIMULATION_PROXY` |
| **BLOCK_02** | +4.664200% | 32.1100 bps | **+4.343100%** | +4.664200% | `NON_TRADED_INDEX_SIMULATION_PROXY` |
| **BLOCK_03** | +6.065300% | 32.1100 bps | **+5.744200%** | +6.065300% | `NON_TRADED_INDEX_SIMULATION_PROXY` |
| **BLOCK_04** | +0.057300% | 32.1100 bps | **-0.263800%** | +0.057300% | `NON_TRADED_INDEX_SIMULATION_PROXY` |
| **Compounded TWR** | **+10.4285%** | **N/A** | **+9.0232%** | **+10.4285%** | **Historical Display Maintained @ +9.02%** |

---

### 4. Governance Invariants
1. Historical ledgers `PHASE5_2_10_OUTCOME_SETTLEMENT.csv`, `PHASE5_2_13_BLOCK2_OUTCOME_LEDGER.csv`, `PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv`, and `BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv` remain unaltered.
2. Official performance dashboards maintain historical +9.02% NIFTY 50 net return as published, with explicit explanatory footnote referencing this document.

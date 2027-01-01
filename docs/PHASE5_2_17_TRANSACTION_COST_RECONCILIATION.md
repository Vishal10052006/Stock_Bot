# PHASE 5.2.17: COMPLETE INDIAN EQUITY DELIVERY TRANSACTION COST AUDIT

## 1. Executive Summary & Audit Mandate

In Phase 5.2.16, statutory taxes and exchange charges were reconciled to $22.25\text{ bps}$ round-trip, but broker-specific brokerage and DP fee variations were modeled under a single zero-brokerage discount assumption.

This audit resolves **Section 4 of Phase 5.2.17**:
1. Rebuilding the delivery cost model from transaction-level notionals and official historical rates.
2. Disentangling depository tariffs (CDSL's published ₹3.50 debit charge) from retail/institutional broker DP markups.
3. Evaluating strategy performance across four realistic brokerage tiers:
   * **Scenario 1:** Discount Zero-Brokerage (e.g. Zerodha, Groww).
   * **Scenario 2:** Discount Flat-Fee Brokerage (e.g. Upstox, Angel One at ₹20/order).
   * **Scenario 3:** Institutional Direct Market Access (DMA) / Custodial Account.
   * **Scenario 4:** Traditional Full-Service Broker (e.g. ICICI Direct, HDFC Securities).

---

## 2. Statutory vs Depository vs Broker Fee Architecture

### 2.1 Statutory & Regulatory Baseline (Universal Across All Brokers)
These statutory charges are levied directly by the Central Government, State Governments, and the Market Regulator:

* **Securities Transaction Tax (STT):** $0.10\%$ buy $+ 0.10\%$ sell = $\mathbf{20.000\text{ bps}}$ round-trip. (Finance Act 2004).
* **Stamp Duty:** $0.015\%$ buy side only = $\mathbf{1.500\text{ bps}}$ round-trip. (Indian Stamp Act 1899).
* **NSE Transaction Charges & IPFT:** ₹306.99/crore $+ ₹0.01\text{ IPFT}$ = $0.307\text{ bps}$ per side = $\mathbf{0.614\text{ bps}}$ round-trip. (NSE Circular `NSE/FA/73061`).
* **SEBI Turnover Fee:** ₹10.00/crore per side = $0.010\text{ bps}$ per side = $\mathbf{0.020\text{ bps}}$ round-trip. (SEBI Regulations 1992).
* **GST on Regulatory Charges:** $18\%$ on $(0.614 + 0.020)\text{ bps} = \mathbf{0.114\text{ bps}}$ round-trip. (Central GST Act 2017).
* **Statutory Subtotal:** $\mathbf{22.248\text{ bps}}$ round-trip.

### 2.2 CDSL Published Tariff vs Broker DP Markup
A critical distinction required by Phase 5.2.17:
* **CDSL Published Depository Tariff:** Central Depository Services Ltd charges the Depository Participant (broker) **₹3.50 (plus 18% GST = ₹4.13)** per debit instruction.
* **Broker DP Markup:** The broker acts as a Depository Participant and marks up the fee to cover account maintenance, depository infrastructure, and profit margin.
* **Retail Pass-Through Charges:**
  * Zerodha / Groww: ₹13.50 + 18% GST = **₹15.93 per sell debit**.
  * Upstox / Angel One: ₹20.00 + 18% GST = **₹23.60 per sell debit**.
  * Full-Service Brokers: ₹25.00 + 18% GST = **₹29.50 per sell debit**.
  * Custodial Institutional Accounts: Direct custody fee $\sim ₹5.00$ per trade instruction.

---

## 3. Four Brokerage Scenario Reconciliations

Evaluating a standard position notional of ₹10,00,000 ($50\%$ of a ₹20,00,000 tranche):

| Component | Scenario 1: Zero-Brokerage (Zerodha/Groww) | Scenario 2: Flat ₹20 Broker (Upstox/Angel One) | Scenario 3: Institutional DMA (Custodial) | Scenario 4: Full-Service Broker (ICICI/HDFC) |
|:---|:---:|:---:|:---:|:---:|
| **Brokerage Rate** | ₹0.00 | ₹20 per order (₹40 round-trip) | $1.5\text{ bps}$ per side ($3.0\text{ bps}$ RT) | $0.15\%$ per side ($30.0\text{ bps}$ RT) |
| **Brokerage on ₹10L** | ₹0.00 ($0.00\text{ bps}$) | ₹40.00 ($0.40\text{ bps}$) | ₹300.00 ($3.00\text{ bps}$) | ₹3,000.00 ($30.00\text{ bps}$) |
| **STT (20.0 bps)** | ₹2,000.00 | ₹2,000.00 | ₹2,000.00 | ₹2,000.00 |
| **Stamp Duty (1.5 bps)**| ₹150.00 | ₹150.00 | ₹150.00 | ₹150.00 |
| **NSE Charges (0.614 bps)**| ₹61.40 | ₹61.40 | ₹61.40 | ₹61.40 |
| **SEBI Fee (0.020 bps)** | ₹2.00 | ₹2.00 | ₹2.00 | ₹2.00 |
| **DP Charge (Debit)** | ₹15.93 ($0.16\text{ bps}$) | ₹23.60 ($0.24\text{ bps}$) | ₹5.00 ($0.05\text{ bps}$) | ₹29.50 ($0.30\text{ bps}$) |
| **GST (18% on Services)**| ₹11.41 ($0.11\text{ bps}$) | ₹18.61 ($0.19\text{ bps}$) | ₹65.41 ($0.65\text{ bps}$) | ₹551.41 ($5.51\text{ bps}$) |
| **Subtotal Ex-Slippage**| **₹2,240.74 (22.41 bps)**| **₹2,295.61 (22.96 bps)**| **₹2,583.81 (25.84 bps)**| **₹5,794.31 (57.94 bps)**|
| **Slippage (9.7 bps)** | ₹970.00 ($9.70\text{ bps}$) | ₹970.00 ($9.70\text{ bps}$) | ₹970.00 ($9.70\text{ bps}$) | ₹970.00 ($9.70\text{ bps}$) |
| **Total Effective Cost**| **₹3,210.74 (32.11 bps)**| **₹3,265.61 (32.66 bps)**| **₹3,553.81 (35.54 bps)**| **₹6,764.31 (67.64 bps)**|

Dataset reference: [PHASE5_2_17_BROKERAGE_AND_DP_SCENARIOS.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_17_BROKERAGE_AND_DP_SCENARIOS.csv).

---

## 4. Impact of Broker Tariffs on Candidate Strategy Returns

Simulating all strategies under the four verified broker fee schedules:

| Strategy / Benchmark | Zero-Brokerage Net TWR (%) | Flat ₹20 Broker Net TWR (%) | Institutional DMA Net TWR (%) | Full-Service Broker Net TWR (%) | Return Erosion (Zero $\to$ Full Svc) |
|:---|:---:|:---:|:---:|:---:|:---:|
| **Candidate 1 Top-1 Long** | $+0.61\%$ | $+0.61\%$ | $+0.57\%$ | $+0.19\%$ | **$-0.42\%$** |
| **Candidate 1 Top-2 Long** | $+1.12\%$ | $+1.12\%$ | $+1.08\%$ | $+0.69\%$ | **$-0.43\%$** |
| **Candidate 1 Top-3 Long** | $+1.51\%$ | $+1.50\%$ | $+1.47\%$ | $+1.08\%$ | **$-0.43\%$** |
| **Candidate 2 Logistic Long**| $+1.07\%$ | $+1.05\%$ | $+1.03\%$ | $+0.64\%$ | **$-0.43\%$** |
| **Candidate 3 HistGBM Top-2**| $-0.03\%$ | $-0.03\%$ | $-0.07\%$ | $-0.45\%$ | **$-0.42\%$** |
| **Candidate 4 Family E Top-2**| $-1.49\%$ | $-1.50\%$ | $-1.53\%$ | $-1.92\%$ | **$-0.43\%$** |
| **Candidate 1 + C5 Filter** | $+1.19\%$ | $+1.19\%$ | $+1.18\%$ | $+1.05\%$ | **$-0.14\%$** |
| **Benchmark: Equal-Weight Universe**| $+1.10\%$ | $+1.07\%$ | $+1.07\%$ | $+0.67\%$ | **$-0.43\%$** |
| **Benchmark: NIFTY 50 Index**| $+1.55\%$ | $+1.54\%$ | $+1.50\%$ | $+1.12\%$ | **$-0.43\%$** |

### Key Audit Finding
1. **Discount Brokers:** Between Zero-Brokerage and Flat ₹20 brokerage, performance differences are negligible ($\le 1\text{ bps}$), because on institutional trade sizes of ₹10,00,000, ₹40 flat brokerage represents just $0.4\text{ bps}$.
2. **Full-Service Broker Destruction:** Under a traditional full-service broker ($30\text{ bps}$ brokerage $+ 5.5\text{ bps}$ GST), Candidate 1 Top-2 return collapses from **$+1.12\%$ to $+0.69\%$**, destroying $38.4\%$ of net return.
3. **Net Alpha Invariance:** Under ALL four broker scenarios, Candidate 1 Top-2 matches the Equal-Weight Universe Benchmark within $\pm 2\text{ bps}$ and underperforms the NIFTY 50 Index by $-43\text{ bps}$.

---

## 5. Audit Conclusion

1. Fixed and variable costs have been comprehensively modeled with exact GST taxable bases and broker DP fee schedules.
2. Strategy viability is viable only under discount or DMA brokers, but even under zero-brokerage assumptions, Candidate 1 Top-2 fails to generate net alpha over passive market benchmarks.

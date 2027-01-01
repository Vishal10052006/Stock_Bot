# PHASE 5.2.18: VERIFICATION OF THE SEBI 80% SALE-PROCEEDS RULE & SAME-DAY MARGIN RESTRICTIONS

**Operational Authority:** `OBSERVATION_ONLY`  
**Execution Broker Status:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Regulatory Scope:** Indian Equity Cash Segment (NSE CM) under T+1 Settlement Regime.

---

## 1. Authoritative Regulatory Framework

This independent audit examined the statutory regulations, clearing corporation rules, and broker buying-power policies governing the reinvestment of same-day sale proceeds in the Indian equity cash market.

### 1.1 Applicable Statutory Circulars
1. **SEBI Circular `SEBI/HO/MRD2/DCAP/CIR/P/2020/127` (July 20, 2020):**  
   *Title:* "Collection of margins in cash and derivatives segments."  
   *Mandate:* Mandated upfront collection of VaR and Extreme Loss Margin (ELM) for all cash market orders and phased in the 100% Peak Margin reporting mechanism.
2. **SEBI Circular `SEBI/HO/MIRSD/DOP/CIR/P/2020/143` (August 1, 2020):**  
   *Title:* "Margin obligations to be given by way of Pledge / Re-pledge in the Depository System."  
   *Mandate:* Established that when an investor sells securities from their demat account, the broker must verify shares or perform Early Pay-In (EPI) of securities to the Clearing Corporation.
3. **SEBI Circular `SEBI/HO/MRD2/DCAP/P/CIR/2021/628` (September 7, 2021) & Full Transition (January 27, 2023):**  
   *Title:* "Introduction of T+1 rolling settlement cycle in Indian equity markets."  
   *Status:* Effective January 27, 2023, all equity shares on NSE/BSE settle on a strict $T+1$ rolling basis.

---

## 2. Distinction of Regulatory Mechanisms

To ensure rigorous application, three distinct microstructure mechanisms must be separated:

```mermaid
flowchart TD
    A["Demat Sell Order Executed on Day T"] --> B{"Is Early Pay-In (EPI) Performed?"}
    B -->|Yes| C["Clearing Corporation Waives Upfront Margin on Sell Order"]
    B -->|No| D["Broker Must Block VaR + ELM from Client Cash"]
    C --> E["Client Seeks to Reinvest Proceeds on Day T"]
    E --> F["SEBI Peak Margin Rule on Credit Utilization"]
    F --> G["Max 80% of Sale Value Usable for New Purchases on Day T"]
    F --> H["20% Withheld as Delivery / Settlement Margin until T+1"]
```

### 2.1 Peak Margin Collection
Under SEBI's peak margin mandate, the Clearing Corporation takes 4 intraday snapshots of client positions to verify that 100% of upfront margins (VaR + ELM) are available.

### 2.2 Early Pay-In (EPI)
When shares held in demat are sold, the depository (CDSL/NSDL) facilitates Early Pay-In (EPI) of securities directly to the Clearing Corporation (NSE Clearing Ltd - NCL). EPI satisfies the pay-in obligation for the sell trade upfront, eliminating margin penalty on the sale.

### 2.3 The 80% Buying Power Restriction on Same-Day Purchases
Even when EPI is completed:
* Under SEBI's margin collection rules and exchange operational guidelines (NSE Circular `NSE/INSP/45191`), **brokers can extend buying power credit of at most $80\%$ of the credit arising from the sale of demat shares for fresh intraday or delivery purchases on Day $T$**.
* The remaining **$20\%$ is blocked until the settlement payout cycle completes on $T+1$ morning**.
* This withholding ensures coverage against pay-in failures, statutory levies, DP charges, and clearing house obligation adjustments.

---

## 3. Applicability to the Portfolio Simulation

### 3.1 Delivery Segment Confirmation
* The simulation operates exclusively in the **equity cash delivery segment (CNC / Normal Delivery)**.
* Shares bought are intended for delivery into demat; shares sold are settled from demat holdings.

### 3.2 Transaction Sequencing on `2026-10-27`
On `2026-10-27` at 15:25 Close:
1. **Cohort 1 Exit:** Tranche 0 sold AXISBANK and BHARTIARTL, generating total sale credit of **₹20,24,311.39** (original ₹20,00,000 capital + ₹24,311.39 net profit).
2. **Cohort 6 Entry:** Tranche 0 simultaneously entered HDFCBANK and SBIN.
3. **Unconstrained Simulation Assumption:** In Phase 5.2.16, 100% of the ₹20,24,311.39 was immediately deployed into Cohort 6.
4. **Regulatory Reality:** Under SEBI's 80% credit utilization rule:
   $$\text{Maximum Permissible Day-T Investment} = 80\% \times ₹20,24,311.39 = \mathbf{₹16,19,449.11}$$
   $$\text{Blocked T+1 Settlement Margin Buffer} = 20\% \times ₹20,24,311.39 = \mathbf{₹4,04,862.28}$$

---

## 4. Quantitative Recalculation Under SEBI 80% Constraint

A dedicated simulation was executed under the strict 80% margin rule ([PHASE5_2_18_RECONSTRUCTED_DAILY_EQUITY.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_18_RECONSTRUCTED_DAILY_EQUITY.csv)):

* On `2026-10-27`, Tranche 0 deployed ₹16,19,449.11 into Cohort 6 (₹8,09,724.56 in HDFCBANK and ₹8,09,724.56 in SBIN).
* The remaining ₹4,04,862.28 was retained as uninvested cash buffer.
* Because Cohort 6 was the highest-performing cohort (+4.66% gross), withholding 20% of its capital reduced dollar profits:
  * Tranche 0 Net Profit in Cohort 6: reduced from +₹87,842.87 to +₹70,267.89.
  * Final Total Account Equity: **₹1,00,94,735.68** (compared to ₹1,01,12,310.62 unconstrained).
  * **SEBI-Constrained Investable TWR:** **$+0.9474\% \equiv \mathbf{+0.95\%}$**.

### Benchmark Comparison Under Identical 80% Constraint:
* **Candidate 1 Top-2:** **$+0.95\%$ Net TWR**
* **Equal-Weight Universe Benchmark:** **$+0.96\%$ Net TWR**
* **NIFTY 50 Benchmark:** **$+1.37\%$ Net TWR**
* **Net Alpha vs Universe:** **$-1.1\text{ bps}$**

---

## 5. Audit Conclusion

1. **Regulatory Foundation Validated:** The 80% same-day reinvestment limit is an authentic, legally enforceable regulatory rule in the Indian cash market under SEBI Peak Margin guidelines and exchange circulars.
2. **Impact on Strategy:** Modeling the 80% limit reduces Candidate 1 Top-2 TWR from $+1.12\%$ to **$+0.95\%$**.
3. **Alpha Invariance Confirmed:** The rule reduces the Universe benchmark proportionately from $+1.10\%$ to **$+0.96\%$**. Margin restrictions do not manufacture or conceal predictive edge; Candidate 1 Top-2 remains completely devoid of excess economic alpha.

# PHASE 5.2.19: REGULATORY MARGIN VERIFICATION & SAME-DAY SALE CREDIT POLICY

**Operational Authority:** `OBSERVATION_ONLY`  
**Execution Broker Status:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Strict Sandbox Lock)  
**Microstructure Context:** Indian Equity Cash Segment (NSE CM) under T+1 Rolling Settlement.

---

## 1. Statutory vs. Broker Operational Policy Audit

This independent investigation audits the legal basis, clearing house mechanics, and broker implementation of the **80% same-day sale-proceeds reinvestment restriction**.

### 1.1 The Legal & Clearing House Mandate
* **SEBI Circular `SEBI/HO/MRD2/DCAP/CIR/P/2020/127` (July 20, 2020):**  
  Mandated 100% upfront collection of VaR and Extreme Loss Margin (ELM) across all equity trades and introduced intraday peak margin reporting.
* **SEBI Circular `SEBI/HO/MIRSD/DOP/CIR/P/2020/143` (August 1, 2020):**  
  Stipulated that when securities held in demat are sold, the upfront margin requirement on the sale is satisfied if the broker completes **Early Pay-In (EPI)** of securities to the Clearing Corporation.
* **Clearing Corporation Treatment:**  
  At the clearing corporation level (NSE Clearing Ltd - NCL), when EPI is successfully processed, the CC grants **100% margin credit** to the Clearing Member against the value of the delivered securities.

### 1.2 Retail Broker Operational Policy (The 80% Buying Power Rule)
While the Clearing Corporation provides 100% margin relief to the broker upon EPI:
* **The Retail Risk Policy:** All leading Indian retail discount brokers (Zerodha, Groww, Upstox, Angel One) enforce an operational buying power restriction on delivery sales:
  $$\text{Available Buying Power on Day } T = 80\% \times \text{Net Sale Value}$$
  $$\text{Withheld Overnight Margin Buffer} = 20\% \times \text{Net Sale Value (Released on } T+1 \text{ morning)}$$
* **Why Brokers Enforce 80%:**
  1. **Settlement Risk:** Under T+1 settlement, trade obligations are finalized overnight. If a corporate action, auction debit, or clearing dispute arises, the broker remains legally liable to the clearing corporation.
  2. **Statutory & Fee Coverage:** Withholding 20% guarantees sufficient liquidity to cover STT, Stamp Duty, DP charges, and exchange fees upon final payout.
  3. **Peak Margin Penalty Protection:** In the event of intraday index volatility shifts, the 20% buffer prevents client accounts from triggering peak margin shortfall penalties (which carry severe SEBI fines).

---

## 2. Institutional DMA vs. Retail Broker Disaggregation

The 80% restriction is an **operational policy enforced by retail brokers**, rather than a statutory ceiling imposed directly by SEBI on clearing corporations.

```mermaid
flowchart TD
    A["Demat Shares Sold on Day T"] --> B["Depository Early Pay-In (EPI) Uploaded to Clearing Corp"]
    B --> C["Clearing Corporation (NCL) Grants 100% Margin Credit to Clearing Member"]
    
    C --> D{"Account Execution Structure"}
    D -->|Institutional Custodial Account / PCM| E["Institutional DMA: Up to 100% Same-Day Utilization Permitted"]
    D -->|Retail Discount Brokerage| F["Retail Broker Policy: 80% Usable on Day T, 20% Released T+1 Morning"]
    
    E --> G["Unconstrained Delivery Reinvestment (+1.12% TWR)"]
    F --> H["Margin-Constrained Delivery Reinvestment (+0.95% TWR)"]
```

---

## 3. Comparative Scenario Recalculation

To ensure zero ambiguity, the portfolio was simulated under both structural operating models ([PHASE5_2_19_CORRECTED_STRATEGY_RESULTS.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_19_CORRECTED_STRATEGY_RESULTS.csv)):

### 3.1 Scenario A: Institutional Unconstrained Model (100% Same-Day Credit)
* **Mechanism:** 100% of Cohort 1 exit proceeds (₹20,24,311.39) deployed into Cohort 6 on October 27 close.
* **Candidate 1 Top-2 Terminal Equity:** **₹1,01,12,310.62**
* **Candidate 1 Top-2 Net TWR:** **$+1.1231\% \equiv \mathbf{+1.12\%}$**
* **Equal-Weight Universe Net TWR:** **$+1.1049\% \equiv \mathbf{+1.10\%}$**
* **Net Alpha vs. Universe:** **$+1.8\text{ bps}$**
* **Net Alpha vs. NIFTY 50 (+1.55%):** **$-42.2\text{ bps}$**

### 3.2 Scenario B: Retail Broker Enforced Model (80% Same-Day Credit)
* **Mechanism:** 80% of Cohort 1 exit proceeds (₹16,19,449.11) deployed into Cohort 6 on October 27; 20% (₹4,04,862.28) held in cash.
* **Candidate 1 Top-2 Terminal Equity:** **₹1,00,94,735.68**
* **Candidate 1 Top-2 Net TWR:** **$+0.9474\% \equiv \mathbf{+0.95\%}$**
* **Equal-Weight Universe Net TWR:** **$+0.9588\% \equiv \mathbf{+0.96\%}$**
* **Net Alpha vs. Universe:** **$-1.1\text{ bps}$**
* **Net Alpha vs. NIFTY 50 (+1.37%):** **$-42.6\text{ bps}$**

---

## 4. Audit Conclusion

1. **Policy Status Clarified:** The 80% same-day reinvestment limit is an **enforced retail broker risk policy** rooted in SEBI Peak Margin penalty protection, while institutional clearing members with Early Pay-In can achieve 100% credit.
2. **Structural Invariance:** Whether evaluated under 100% institutional credit (+1.12% TWR) or 80% retail broker policy (+0.95% TWR), Candidate 1 Top-2 performs identically to the passive Equal-Weight Universe and substantially underperforms the market index.
3. **No Edge Manufactured or Concealed:** Margin policies do not create or mask alpha.

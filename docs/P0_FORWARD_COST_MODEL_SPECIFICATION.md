# STOCK_BOT — P0 FORWARD COST MODEL SPECIFICATION
## PARAMETRIC TRANSACTION-COST ENGINE FOR BLOCK 6+ PROSPECTIVE EVALUATIONS

**Authority:** Senior Quantitative Auditor, Financial Controls Engineer, and Independent CTO Reviewer  
**Audit Date:** Saturday, November 21, 2026 (System Local Time: `2026-11-21T08:10:00+05:30`)  
**Scope:** Architecture and Mathematical Specification for Dynamic Portfolio Cost Accounting  

---

### 1. Parametric Cost Equation

For any forward evaluation portfolio with tranche capital $C$ (INR), holding $K$ distinct delivery equity instruments with equity weight $w_{\text{eq}} \in [0, 1]$ and cash weight $w_{\text{cash}} = 1 - w_{\text{eq}}$:

$$\text{TotalCostRate}(K, C, w_{\text{eq}}) = w_{\text{eq}} \times \left[ \text{STT}_{\text{rt}} + \text{Stamp}_{\text{buy}} + \text{NSE}_{\text{rt}} + \text{SEBI}_{\text{rt}} + \text{GST}_{\text{stat}} \right] + \frac{K \times \text{DP}_{\text{per\_scrip}}}{C} + \text{Friction}_{\text{exec}}$$

Where:
- $\text{STT}_{\text{rt}} = 0.002000$ ($20.0000\text{ bps}$, 0.10% buy + 0.10% sell)
- $\text{Stamp}_{\text{buy}} = 0.000150$ ($1.5000\text{ bps}$, 0.015% buy only)
- $\text{NSE}_{\text{rt}} = 0.0000594$ ($0.5940\text{ bps}$, 0.00297% on $2C$)
- $\text{SEBI}_{\text{rt}} = 0.0000020$ ($0.0200\text{ bps}$, ₹10/Cr on $2C$)
- $\text{GST}_{\text{stat}} = 0.00001105$ ($0.1105\text{ bps}$, 18% of NSE + SEBI fees)
- $\text{StatutoryTaxesRate} = 20.0 + 1.5 + 0.594 + 0.020 + 0.1105 = \mathbf{22.2245\text{ bps}}$
- $\text{DP}_{\text{per\_scrip}} = ₹13.50 \times 1.18 = \mathbf{₹15.93}$
- $\text{Friction}_{\text{exec}} =$ Empirically captured opening auction crossing spread and queue slippage (from Level 2 depth).

---

### 2. Forward Cost Matrix by Portfolio Size and Tranche Capital

Below is the verified statutory non-execution floor (excluding empirical slippage) across portfolio sizes and capital tranches:

| Tranche Capital ($C$) | 1 Stock ($K=1$) | 2 Stocks ($K=2$, Top-2) | 5 Stocks ($K=5$) | 10 Stocks ($K=10$, Universe) | 100% Cash ($w_{\text{cash}}=1$) | 50% Cash + 1 Stock |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **₹50,000** | 54.08 bps | 85.94 bps | 181.52 bps | 340.82 bps | 0.00 bps | 42.97 bps |
| **₹100,000 (Current Tranche)** | **23.82 bps** | **25.41 bps** | **30.19 bps** | **38.15 bps** | **0.00 bps** | **27.04 bps** |
| **₹500,000** | 22.54 bps | 22.86 bps | 23.82 bps | 25.41 bps | 0.00 bps | 14.30 bps |
| **₹1,000,000** | 22.38 bps | 22.54 bps | 23.02 bps | 23.82 bps | 0.00 bps | 12.71 bps |

---

### 3. Component Classification & Governance Rules

1. **Statutory Non-Execution Taxes:** STT ($20.0\text{ bps}$), Stamp Duty ($1.5\text{ bps}$), NSE ($0.594\text{ bps}$), SEBI ($0.020\text{ bps}$), and GST ($0.111\text{ bps}$). Total = **$22.225\text{ bps}$**. These are legal mandates.
2. **Broker Depository Charges:** DP charges of $₹15.93$ per scrip debit. For $₹100,000$ capital, DP cost is $3.186\text{ bps}$ for 2 stocks, and $15.930\text{ bps}$ for 10 stocks.
3. **Assumed Execution Friction:** In Blocks 1–5, an assumed static residual of $6.70\text{ bps}$ was used.
4. **Empirical Execution Friction:** For Block 6+, dynamic Level 2 order book capture is mandated to measure true bid-ask spread crossing and queue slippage.

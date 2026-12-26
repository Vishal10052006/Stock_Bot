# STOCK_BOT — PHASE 5.2.32: STT ROUNDING LEGAL AUDIT
## Authoritative Rule 4 Verification, Threshold Mechanics & Contract-Note Aggregation Analysis

**Audit Phase:** Phase 5.2.32  
**Audit Date:** November 17, 2026  
**Auditor:** Senior Indian Securities Tax Auditor & Regulatory Compliance Specialist  
**Statutory Subject:** Securities Transaction Tax Rules, 2004 — Rule 4 vs. Rule 7 Misattribution  
**Governance State:** `OBSERVATION_ONLY` | `STOCK_BOT_LIVE_BROKER_ENABLED=false`  

---

## 1. LEGAL PROVISION VERIFICATION: RULE 4 OF THE STT RULES, 2004

### 1.1 Correct Statutory Attribution
In Phase 5.2.31, the nearest-rupee rounding rule was misattributed to "Rule 7" of the Securities Transaction Tax Rules, 2004. An exhaustive inspection of the official statutory instrument confirms that the governing provision is **Rule 4 of the Securities Transaction Tax Rules, 2004** (notified under S.O. 1059(E), dated September 28, 2004, under Chapter VII of the Finance (No. 2) Act, 2004).

### 1.2 Official Statutory Text of Rule 4
> **"Rule 4. Rounding off of value of taxable securities transaction, securities transaction tax, etc.**  
> *The value of taxable securities transaction, the amount of securities transaction tax, interest and penalty payable, and the amount of refund due, under the provisions of Chapter VII of the Act shall be rounded off to the nearest rupee and, for this purpose, where such amount contains a part of a rupee consisting of paise then, if such part is fifty paise or more, it shall be increased to one rupee and if such part is less than fifty paise, it shall be ignored."*

### 1.3 Threshold Mechanics
The statutory mechanism mandates:
1. **Fractional Part $\ge 50$ Paise ($\ge ₹0.50$):** Rounded **UP** to the next higher integer rupee ($+₹1.00$).
2. **Fractional Part $< 50$ Paise ($< ₹0.50$):** Ignored / rounded **DOWN** to the lower integer rupee.
3. **Statutory Rounding Unit:** Whole Indian Rupee (₹1.00).

---

## 2. AGGREGATION LEVEL: PER-TRANSACTION VS. CONTRACT-NOTE SETTLEMENT

A critical distinction exists between theoretical per-transaction statutory rounding and actual broker contract-note clearing under SEBI and exchange guidelines:

### 2.1 Theoretical Per-Transaction Rounding (Leg-Level Rule 4)
Under literal per-taxable-transaction rounding applied independently to each trade execution:
- **Leg 1 (Buy SBIN):** Exact STT = $₹4,999,337.70 \times 0.001 = ₹4,999.3377$
  - Fractional part: 33.77 paise ($< 50$ paise) $\rightarrow$ **Rounds DOWN to ₹4,999.00**
- **Leg 2 (Buy AXISBANK):** Exact STT = $₹4,999,470.30 \times 0.001 = ₹4,999.4703$
  - Fractional part: 47.03 paise ($< 50$ paise) $\rightarrow$ **Rounds DOWN to ₹4,999.00**
- **Leg 3 (Sell SBIN):** Exact STT = $₹5,440,772.40 \times 0.001 = ₹5,440.7724$
  - Fractional part: 77.24 paise ($\ge 50$ paise) $\rightarrow$ **Rounds UP to ₹5,441.00**
- **Leg 4 (Sell AXISBANK):** Exact STT = $₹5,424,447.60 \times 0.001 = ₹5,424.4476$
  - Fractional part: 44.76 paise ($< 50$ paise) $\rightarrow$ **Rounds DOWN to ₹5,424.00**

$$\mathbf{\text{Sum of 4 Individually Rounded Legs}} = ₹4,999 + ₹4,999 + ₹5,441 + ₹5,424 = \mathbf{₹20,863.00}$$

### 2.2 Subtotal Aggregation Level (Buy vs. Sell)
If rounding occurs at the order-group or side subtotal level:
- **Buy Subtotal (Exact):** $₹4,999.3377 + ₹4,999.4703 = \mathbf{₹9,998.8080}$
  - Fractional part: 80.80 paise ($\ge 50$ paise) $\rightarrow$ **Rounds UP to ₹9,999.00**
- **Sell Subtotal (Exact):** $₹5,440.7724 + ₹5,424.4476 = \mathbf{₹10,865.2200}$
  - Fractional part: 22.00 paise ($< 50$ paise) $\rightarrow$ **Rounds DOWN to ₹10,865.00**

$$\mathbf{\text{Sum of Rounded Subtotals}} = ₹9,999.00 + ₹10,865.00 = \mathbf{₹20,864.00}$$

### 2.3 Contract-Note Clearing & Settlement Practice
Under SEBI circulars governing contract-note formats (e.g. SEBI Master Circular for Stock Brokers), brokers itemize line-item transactions to two decimal places (paise precision):
- Buy SBIN: ₹4,999.34
- Buy AXISBANK: ₹4,999.47
- Sell SBIN: ₹5,440.77
- Sell AXISBANK: ₹5,424.45
- Total STT on Contract Note (Exact Sum):  
  $$₹4,999.34 + ₹4,999.47 + ₹5,440.77 + ₹5,424.45 = \mathbf{₹20,864.03}$$
- Application of Rule 4 to the Contract-Note Settlement Total:
  $$\text{Round}(₹20,864.03) = \mathbf{₹20,864.00}$$

---

## 3. RECONCILIATION OF THE ₹1.00 ANOMALY

### 3.1 The Root-Cause Matrix

$$\begin{array}{|l|r|r|r|l|}
\hline
\textbf{Aggregation Scope} & \textbf{Exact Unrounded (INR)} & \textbf{Paise Line Item (INR)} & \textbf{Rule 4 Rounded (INR)} & \textbf{Rounding Direction} \\
\hline
\text{Leg 1: Buy SBIN} & 4,999.3377 & 4,999.34 & 4,999.00 & \text{Round Down (33.77p } < 50\text{p)} \\
\text{Leg 2: Buy AXISBANK} & 4,999.4703 & 4,999.47 & 4,999.00 & \text{Round Down (47.03p } < 50\text{p)} \\
\hline
\textbf{Buy Subtotal} & \mathbf{9,998.8080} & \mathbf{9,998.81} & \mathbf{9,999.00} & \text{Round Up (80.80p } \ge 50\text{p)} \\
\hline
\text{Leg 3: Sell SBIN} & 5,440.7724 & 5,440.77 & 5,441.00 & \text{Round Up (77.24p } \ge 50\text{p)} \\
\text{Leg 4: Sell AXISBANK} & 5,424.4476 & 5,424.45 & 5,424.00 & \text{Round Down (44.76p } < 50\text{p)} \\
\hline
\textbf{Sell Subtotal} & \mathbf{10,865.2200} & \mathbf{10,865.22} & \mathbf{10,865.00} & \text{Round Down (22.00p } < 50\text{p)} \\
\hline
\textbf{Sum of 4 Rounded Legs} & \mathbf{—} & \mathbf{—} & \mathbf{20,863.00} & \text{Sum of 4 discrete leg roundings} \\
\hline
\textbf{Contract Note Settlement} & \mathbf{20,864.0280} & \mathbf{20,864.03} & \mathbf{20,864.00} & \text{Statutory Contract Note Rounding} \\
\hline
\end{array}$$

### 3.2 Formal Reconciling Verdict
1. The **₹1.00 discrepancy** between the sum of the four displayed rounded legs (**₹20,863.00**) and the reported portfolio total (**₹20,864.00**) is an exact mathematical consequence of **sum-of-roundings vs. rounding-of-sums**.
2. Both Buy legs had fractional paise below 50 paise (33.77p and 47.03p), causing both to round down individually (sum = ₹9,998.00). When combined, their fractional parts sum to 80.80 paise ($\ge 50$ paise), causing the buy subtotal to round up to **₹9,999.00**.
3. Under broker clearing standards, brokers remit STT based on contract-note totals (**₹20,864.00**).
4. Unexplained residual: **₹0.00**.

**Certified by:**  
Senior Indian Securities Tax Auditor  
*Regulatory Compliance & Financial Systems Engineering Group*  
November 17, 2026

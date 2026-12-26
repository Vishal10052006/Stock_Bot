# STOCK_BOT — PHASE 5.2.31: STATUTORY TAX RECONSTRUCTION, INDEPENDENT ACCOUNTING VERIFICATION & FINAL LEDGER INTEGRITY REPORT

**Audit Date:** November 17, 2026  
**Auditor Role:** Senior Indian Securities Transaction Tax Auditor, Quantitative Portfolio Accountant & Financial Systems Engineer  
**Audit Finding:** `STATUTORY_AND_TRADE_LEDGER_VERIFIED`  
**Governance State:** `OBSERVATION_ONLY` | `STOCK_BOT_LIVE_BROKER_ENABLED=false`  

---

## 1. EXECUTIVE SUMMARY & MISSION

In Phase 5.2.30, while the ₹0.03 rounding mismatch and the ₹7.42 tranche baseline lineage were accurately identified, several material inconsistencies and drafting errors were introduced into the statutory cost summary and statistical audit narratives:
1. **Omission of Buy Delivery STT:** A markdown summary table in Phase 5.2.30 erroneously stated `STT — Buy Delivery = ₹0.00` ("Exempt on buy"), creating a **₹9,983.75 internal contradiction** against its own trade-level ledger.
2. **100x Decimal Scaling Error in IPFT:** The table reported IPFT as **₹2.08**, despite the statutory rate being ₹0.01 per crore, which yields **₹0.02** on ₹20,864,028 turnover.
3. **Mixed BPS Denominators:** Basis point figures using buy turnover, sell turnover, combined turnover, and initial capital were cited without explicit denominator labels.
4. **Baseline ₹0.02 Rounding Discrepancy:** Baseline leg totals summed to **₹33,295.21**, while aggregate continuous friction was cited as **₹33,295.19**.
5. **Statistical Conflation:** Phase 5.2.30 listed returns from different historical candidates, creating a disconnect between the listed returns ($[1.22\%, 1.07\%, 8.33\%]$), the stated mean ($4.65\%$), the stated standard error ($2.32\%$), and the standard error used in the CI formula ($2.06\%$).

Phase 5.2.31 executes a complete, ground-up reconstruction of all cost schedules, statutory tax calculations, trade ledgers, multi-tranche portfolio balance sheets, and statistical inference tables from immutable raw market data and regulatory statutes.

---

## 2. RECONSTRUCTION OF DELIVERY STT FROM FIRST PRINCIPLES

### 2.1 Regulatory Basis
Under Chapter VII of the Finance (No. 2) Act, 2004, Section 98:
- **Purchase of Equity Delivery:** Levied at **0.10% (10.0 bps)** on purchase notional turnover, payable by the purchaser.
- **Sale of Equity Delivery:** Levied at **0.10% (10.0 bps)** on sale notional turnover, payable by the seller.
- The Finance (No. 2) Act, 2024 increased derivatives rates but left equity delivery STT **unchanged at 0.10% on both purchase and sale**.

### 2.2 Execution Trade-Level STT Ledger
Using the actual Next-Open executed notionals:
- **Buy SBIN:** 5,127 shares @ ₹975.10 = ₹4,999,337.70 $\rightarrow$ $\text{STT} = 4,999,337.70 \times 0.001 = \mathbf{₹4,999.34}$
- **Buy AXISBANK:** 4,059 shares @ ₹1,231.70 = ₹4,999,470.30 $\rightarrow$ $\text{STT} = 4,999,470.30 \times 0.001 = \mathbf{₹4,999.47}$
- **Buy Subtotal (Turnover ₹9,998,808.00):** $\mathbf{₹9,998.81}$ (Paise Rounded) / $\mathbf{₹9,999.00}$ (Rule 7 Nearest Rupee)
- **Sell SBIN:** 5,127 shares @ ₹1,061.20 = ₹5,440,772.40 $\rightarrow$ $\text{STT} = 5,440,772.40 \times 0.001 = \mathbf{₹5,440.77}$
- **Sell AXISBANK:** 4,059 shares @ ₹1,336.40 = ₹5,424,447.60 $\rightarrow$ $\text{STT} = 5,424,447.60 \times 0.001 = \mathbf{₹5,424.45}$
- **Sell Subtotal (Turnover ₹10,865,220.00):** $\mathbf{₹10,865.22}$ (Paise Rounded) / $\mathbf{₹10,865.00}$ (Rule 7 Nearest Rupee)
- **Combined Portfolio STT (Turnover ₹20,864,028.00):**  
  $$\mathbf{\text{Total STT}} = ₹9,998.81 + ₹10,865.22 = \mathbf{₹20,864.03} \quad (\mathbf{₹20,864.00} \text{ Rule 7 Nearest Rupee})$$

*The Phase 5.2.30 claim that buy delivery STT is ₹0.00 is definitively refuted.*

---

## 3. INDEPENDENT RECALCULATION OF STATUTORY FRICTION & IPFT

### 3.1 Resolution of the IPFT Calculation Error
- **Official Tariff:** NSE Circular NSE/FA/73061 specifies the IPFT rate as **₹0.01 per crore per side** ($10^{-9}$ multiplier).
- **Actual IPFT on Total Turnover (₹20,864,028.00):**
  $$\text{IPFT} = 20,864,028.00 \times 10^{-9} = \mathbf{₹0.020864} \approx \mathbf{₹0.02}$$
- **Per-Leg Charges:**
  - Buy SBIN: ₹0.0050
  - Buy AXISBANK: ₹0.0050
  - Sell SBIN: ₹0.0054
  - Sell AXISBANK: ₹0.0054
  - Sum of 4 Legs = $0.0050 + 0.0050 + 0.0054 + 0.0054 = \mathbf{₹0.0208} \rightarrow \mathbf{₹0.02}$
- **Root Cause of ₹2.08 in Phase 5.2.30:** The author applied ₹1.00 per crore instead of ₹0.01 per crore ($20.86\text{M} \times 10^{-7} = 2.0864$). The authentic IPFT liability is **₹0.02**.

### 3.2 Pure Statutory Friction Reconciliation from First Principles
Pure statutory friction encompasses all mandatory government and exchange regulatory levies, excluding commercial brokerage, depository markups, and modeled slippage:

$$\begin{array}{|l|r|r|l|}
\hline
\textbf{Statutory Component} & \textbf{Amount (INR)} & \textbf{BPS of Capital} & \textbf{Statutory Governing Mandate} \\
\hline
\text{Securities Transaction Tax (Buy)} & 9,998.81 & 9.9988 & \text{Finance (No. 2) Act, 2004 (0.10\% on Buy)} \\
\text{Securities Transaction Tax (Sell)} & 10,865.22 & 10.8652 & \text{Finance (No. 2) Act, 2004 (0.10\% on Sell)} \\
\text{Stamp Duty (Buy Delivery Only)} & 1,499.82 & 1.4998 & \text{Indian Stamp Act, 1899 (0.015\% on Buy)} \\
\text{NSE Transaction Charges (Cash)} & 640.51 & 0.6405 & \text{NSE Circular NSE/FA/73061 (₹306.99/Cr)} \\
\text{Investor Protection Fund Trust (IPFT)} & 0.02 & 0.0000 & \text{NSE Circular NSE/FA/73061 (₹0.01/Cr)} \\
\text{SEBI Turnover Regulatory Fee} & 20.86 & 0.0209 & \text{SEBI/LAD-NRO/GN/2021/13 (₹10/Cr)} \\
\text{GST on Exchange + IPFT + SEBI} & 119.05 & 0.1191 & \text{CGST/SGST Acts (18\% on ₹661.39)} \\
\hline
\textbf{Total Pure Statutory Friction} & \textbf{23,144.29} & \textbf{23.1443} & \textbf{Reconciled from First Principles (Exact Sum)} \\
\hline
\end{array}$$

$$\text{Component Sum Verification: } 9998.81 + 10865.22 + 1499.82 + 640.51 + 0.02 + 20.86 + 119.05 = \mathbf{₹23,144.29}$$
*Discrepancy against total = **₹0.00**.*

---

## 4. SEPARATION OF THE SIX TRANSACTION COST CATEGORIES

To prevent conflation between statutory taxes, commercial fees, and simulation assumptions, all charges are strictly categorized into six distinct buckets:

$$\begin{array}{|c|l|r|r|r|l|}
\hline
\textbf{Cat \#} & \textbf{Cost Category Name} & \textbf{Upstox (INR)} & \textbf{Baseline (INR)} & \textbf{BPS (Capital)} & \textbf{Audit Classification} \\
\hline
1 & \text{Government Taxes \& Statutory Levies} & 22,363.85 & 22,363.85 & 22.3639 & \text{MANDATORY\_GOVT\_TAXES} \\
2 & \text{Exchange \& Market Infra Charges} & 661.39 & 661.39 & 0.6614 & \text{MANDATORY\_INFRA\_CHARGES} \\
3 & \text{Depository Charges (Sell Delivery)} & 40.00 & 27.00 & 0.0400 & \text{DEPOSITORY\_PARTICIPANT\_FEES} \\
4 & \text{Broker Charges (Brokerage)} & 80.00 & 0.00 & 0.0800 & \text{COMMERCIAL\_BROKERAGE} \\
5 & \text{Goods \& Services Tax (GST 18\%)} & 140.66 & 123.92 & 0.1407 & \text{STATUTORY\_INDIRECT\_TAX} \\
6 & \text{Modeled Execution Slippage} & 10,432.02 & 10,119.05 & 10.4320 & \text{SIMULATION\_ASSUMPTION} \\
\hline
\textbf{TOTAL} & \textbf{Comprehensive Portfolio Friction} & \textbf{33,717.92} & \textbf{33,295.21} & \textbf{33.7179} & \textbf{CONTRACT\_NOTE\_SETTLEMENT} \\
\hline
\end{array}$$

---

## 5. STANDARDIZATION OF BPS DENOMINATORS

$$\begin{array}{|l|r|r|r|r|r|}
\hline
\textbf{Fee Component} & \textbf{Amount (INR)} & \textbf{BPS (Buy Turn)} & \textbf{BPS (Sell Turn)} & \textbf{BPS (Comb Turn)} & \textbf{BPS (Capital)} \\
\hline
\text{STT Buy (0.10\%)} & 9,998.81 & \mathbf{10.0000} & — & 4.7924 & 9.9988 \\
\text{STT Sell (0.10\%)} & 10,865.22 & — & \mathbf{10.0000} & 5.2076 & 10.8652 \\
\text{Stamp Duty (0.015\% Buy)} & 1,499.82 & \mathbf{1.5000} & — & 0.7189 & 1.4998 \\
\text{NSE Charges (₹306.99/Cr)} & 640.51 & 0.3070 & 0.3070 & \mathbf{0.3070} & 0.6405 \\
\text{IPFT Contribution (₹0.01/Cr)} & 0.02 & 0.0000 & 0.0000 & \mathbf{0.0000} & 0.0000 \\
\text{SEBI Fee (₹10/Cr)} & 20.86 & 0.0100 & 0.0100 & \mathbf{0.0100} & 0.0209 \\
\text{Upstox DP Charges} & 40.00 & — & 0.0368 & 0.0192 & 0.0400 \\
\text{Upstox Brokerage} & 80.00 & 0.0400 & 0.0368 & 0.0383 & 0.0800 \\
\text{GST on Taxable Services} & 140.66 & 0.0643 & 0.0703 & 0.0674 & 0.1407 \\
\text{Modeled Slippage (5 bps)} & 10,432.02 & 5.0000 & 5.0000 & \mathbf{5.0000} & 10.4320 \\
\hline
\textbf{Total Portfolio Upstox Std} & \textbf{33,717.92} & 17.1408 & 16.5828 & \textbf{16.1608} & \textbf{33.7179} \\
\hline
\end{array}$$

*Denominators: Buy Turnover = ₹9,998,808.00; Sell Turnover = ₹10,865,220.00; Combined Turnover = ₹20,864,028.00; Initial Capital = ₹10,000,000.00.*

---

## 6. RECONCILIATION OF THE BASELINE ₹0.02 ROUNDING DISCREPANCY

In earlier reports, baseline friction was cited as **₹33,295.19** on an aggregate turnover basis, while summing the four displayed trade legs yielded **₹33,295.21**.

### Detailed Decomposition:
1. **Sum of Four Discrete Baseline Legs:**
   - Buy SBIN: ₹8,360.92
   - Buy AXISBANK: ₹8,361.15
   - Sell SBIN: ₹8,298.99
   - Sell AXISBANK: ₹8,274.15
   - Total Sum of Legs = $\mathbf{₹33,295.21}$
2. **Continuous Aggregate Turnover Calculation:**
   - STT: ₹20,864.03
   - Stamp Duty: ₹1,499.82
   - NSE Charges: ₹20,864,028 $\times 0.000030699 = ₹640.5048 \rightarrow \mathbf{₹640.50}$ (vs leg sum ₹640.51, $\Delta = \mathbf{+₹0.01}$)
   - IPFT: ₹0.02
   - SEBI Fee: ₹20.86
   - DP Charges: ₹27.00
   - GST (18% on ₹688.38 base): $688.38 \times 0.18 = ₹123.9084 \rightarrow \mathbf{₹123.91}$ (vs leg sum ₹123.92, $\Delta = \mathbf{+₹0.01}$)
   - Slippage (4.85 bps): ₹20,864,028 $\times 0.000485 = ₹10,119.053 \rightarrow \mathbf{₹10,119.05}$ (exact match)
   - Total Continuous Baseline = $\mathbf{₹33,295.19}$
3. **Variance Origin:**  
   $$\Delta = \Delta_{\text{NSE}} (+₹0.01) + \Delta_{\text{GST}} (+₹0.01) = \mathbf{+₹0.02}$$
4. **Resolution:** Under contract-note clearing rules, the discrete leg sum (**₹33,295.21**) is adopted as the binding settlement total.

---

## 7. RECONSTRUCTION OF THE ₹33,717.92 UPSTOX TRADE LEDGER

$$\begin{array}{|l|l|l|r|r|r|r|r|}
\hline
\textbf{Leg ID} & \textbf{Symbol} & \textbf{Side} & \textbf{Shares} & \textbf{Price (INR)} & \textbf{Notional (INR)} & \textbf{Component Sum (INR)} & \textbf{Leg Total (INR)} \\
\hline
\text{NO\_BUY\_SBIN} & \text{SBIN} & \text{BUY} & 5,127 & 975.10 & 4,999,337.70 & 8,459.51 & \mathbf{8,459.51} \\
\text{NO\_BUY\_AXIS} & \text{AXISBANK} & \text{BUY} & 4,059 & 1,231.70 & 4,999,470.30 & 8,459.74 & \mathbf{8,459.74} \\
\text{NO\_SELL\_SBIN} & \text{SBIN} & \text{SELL} & 5,127 & 1,061.20 & 5,440,772.40 & 8,411.89 & \mathbf{8,411.89} \\
\text{NO\_SELL\_AXIS} & \text{AXISBANK} & \text{SELL} & 4,059 & 1,336.40 & 5,424,447.60 & 8,386.78 & \mathbf{8,386.78} \\
\hline
\textbf{PORTFOLIO TOTAL} & \textbf{All 4 Legs} & \textbf{RT} & \textbf{18,372} & \textbf{—} & \textbf{20,864,028.00} & \textbf{33,717.92} & \textbf{33,717.92} \\
\hline
\end{array}$$

- Sum of component charges equals each leg total with **₹0.00** residual.
- Sum of the four legs equals the portfolio total (**₹33,717.92**) with **₹0.00** residual.

---

## 8. RECONSTRUCTION OF METHOD A & METHOD B TRANCHE LEDGERS

Method A and Method B represent two fundamentally distinct operational frameworks and must not be conflated:

### 8.1 Method A: Authentic Position Ledger (Integer Share Allocation)
- Models actual discrete execution in a 5-tranche fund where Tranche 0 executes 1,030 SBIN and 811 AXISBANK.
- Incurs **actual discrete flat fees**: ₹80 brokerage (4 orders @ ₹20) and ₹40 DP charges (2 scrips @ ₹20).
- Opening Equity: ₹2,122,039.05 (₹2M capital + ₹122,039.05 prior P&L).
- Entry Position Value: ₹2,003,261.70.
- Cash Remaining During Trade: ₹118,777.35.
- Exit Position Value: ₹2,176,856.40.
- Gross P&L: **+₹173,594.70**.
- Total Friction: **₹6,868.62**.
- Net P&L: **+₹166,726.08**.
- Closing Equity: **₹2,288,765.13**.
- Tranches 1–4 (Idle Cash): ₹2,000,039.09 each (sum = ₹8,000,156.36).
- Total Fund Equity: **₹10,288,921.49** (Unexplained residual = **₹0.000000**).

### 8.2 Method B: Consistent Pro-Rata Scaling (20% Share of Parent Fund)
- Proportionally scales the monolithic ₹10M parent fund (₹866,412.00 gross P&L, ₹33,717.92 friction) to 20%:
- Proportionally scales fixed fees to 20% (₹16.00 brokerage, ₹8.00 DP charges).
- Opening Equity: ₹2,126,688.28.
- Gross P&L: **+₹173,282.40** ($₹866,412.00 \times 0.20$).
- Total Friction: **₹6,743.58** ($₹33,717.92 \times 0.20$).
- Net P&L: **+₹166,538.82**.
- Closing Equity: **₹2,293,227.10**.
- Total Fund Equity: **₹10,293,383.46** (Unexplained residual = **₹0.000000**).

### 8.3 Why the Two Methods Differ:
$$\begin{array}{|l|r|r|r|}
\hline
\textbf{Metric} & \textbf{Method A (Authentic)} & \textbf{Method B (Pro-Rata)} & \textbf{Variance (A - B)} \\
\hline
\text{Gross P\&L} & ₹173,594.70 & ₹173,282.40 & \mathbf{+₹312.30} \\
\text{Total Friction} & ₹6,868.62 & ₹6,743.58 & \mathbf{+₹125.04} \\
\text{Net P\&L} & ₹166,726.08 & ₹166,538.82 & \mathbf{+₹187.26} \\
\hline
\end{array}$$
- **Gross P&L Variance (+₹312.30):** Integer rounding allocated 1,030 SBIN + 811 AXIS (₹2,003,261.70 deployed), slightly exceeding the theoretical 20% fractional notional (₹1,999,761.60).
- **Friction Variance (+₹125.04):** In Method A, the single tranche pays full discrete retail ticket fees (₹120 flat fees + ₹21.60 GST = ₹141.60), whereas Method B artificially scales flat fees down by 20% (₹24 flat fees + ₹4.32 GST = ₹28.32). The flat fee difference alone accounts for $141.60 - 28.32 = \mathbf{₹113.28}$.

---

## 9. REBUILD OF STATISTICAL CALCULATIONS & RETRACTION OF CLAIMS

### 9.1 Independent Recalculation ($N = 3, df = 2$)
Under Candidate 1 Ridge Top-2 Next-Open Upstox Standard execution:
- Block 1: `+1.2155%`
- Block 2: `+4.3394%`
- Block 3: `+8.3269%`
- Sample Mean ($\bar{R}$): **+4.6273%**
- Sample Standard Deviation ($s$, $ddof=1$): **3.5644%**
- Standard Error ($\text{SE} = s / \sqrt{3}$): **2.0579%**
- Student's $t$ critical value ($df = 2, \alpha = 0.05$): **4.3027**
- 95% Confidence Interval:  
  $$\text{CI}_{95\%} = 4.6273\% \pm (4.3027 \times 2.0579\%) = 4.6273\% \pm 8.8546\% = \mathbf{[-4.23\%, \, +13.48\%]}$$
- Student's $t$-statistic: $t = \frac{4.6273\%}{2.0579\%} = \mathbf{2.2485}$
- Two-tailed $p$-value: $p = \mathbf{0.1535}$ ($p > 0.15$)

### 9.2 Statistical Verdict
Because the 95% confidence interval spans negative territory (lower bound $-4.23\%$) and $p = 0.1535 \gg 0.05$, the null hypothesis $H_0: \mu \le 0$ **cannot be rejected**. All claims of statistical significance, commercial profitability, or trading edge are **REVOLKED**. The **40 non-overlapping block gate** remains in full force (3 / 40 settled, 7.5% progress).

---

## 10. CONCLUSION & AUDIT SIGN-OFF

The entire statutory cost, trade ledger, and tranche accounting architecture has been reconstructed from first principles. Zero unexplained residuals remain across any schedule.

**Formal Decision Token:**
```
STATUTORY_AND_TRADE_LEDGER_VERIFIED
```

**Certified by:**  
Senior Indian Securities Transaction Tax Auditor & Portfolio Accounting Engineer  
*Financial Systems Validation & Regulatory Audit Division*  
November 17, 2026

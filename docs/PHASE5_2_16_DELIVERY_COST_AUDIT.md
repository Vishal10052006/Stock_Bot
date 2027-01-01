# PHASE 5.2.16: INDIAN EQUITY DELIVERY TRANSACTION COST AUDIT

## 1. Executive Summary & Audit Mandate

In Phase 5.2.15, transaction friction for delivery equity trades on the National Stock Exchange of India (NSE) was estimated at $39.0\text{ bps}$ round-trip, broken down as:
* STT: $20.0\text{ bps}$
* Exchange and SEBI fees: $6.2\text{ bps}$
* Stamp duty: $1.5\text{ bps}$
* GST: $1.2\text{ bps}$
* Slippage: $9.7\text{ bps}$
* DP charges: $0.4\text{ bps}$

This audit independently verifies every cost component against official exchange circulars, statutory acts, and regulatory tax schedules applicable to the evaluation period.

### Key Audit Findings
1. **Exchange & SEBI Fee Overstatement (~10x Error in Phase 5.2.15):**
   Official NSE circulars mandate cash-market transaction charges of ₹306.99 per crore plus ₹0.01 per crore IPFT, while SEBI mandates ₹10 per crore. Round-trip exchange and SEBI charges equal **$0.634\text{ bps}$**, NOT $6.2\text{ bps}$. Phase 5.2.15 overstated exchange fees by nearly $10\times$.
2. **GST Miscalculation in Phase 5.2.15:**
   GST is charged at $18\%$ strictly on taxable services (Exchange + SEBI + Brokerage). Statutory taxes (STT and Stamp Duty) are legally exempt from GST. On institutional exchange/SEBI charges ($0.634\text{ bps}$), GST is **$0.114\text{ bps}$**, NOT $1.2\text{ bps}$.
3. **DP Charge Structure (Fixed INR vs Flat bps):**
   Depository Participant (DP) fees are charged per debit instruction on sale transactions: ₹13.50 + 18% GST = **₹15.93 per ISIN sold**. Treating DP fees as a flat $0.4\text{ bps}$ is inaccurate across different trade sizes: on a ₹20,00,000 institutional trade, ₹15.93 is $0.08\text{ bps}$; on a ₹50,000 retail trade, it is $3.19\text{ bps}$.
4. **Reconciled Delivery Cost Schedule:**
   True statutory and exchange friction is **$22.25\text{ bps}$** round trip. Adding assumed slippage ($9.7\text{ bps}$) and fixed DP charges yields an effective institutional delivery cost of **$32.03\text{ bps}$**, rather than $39.0\text{ bps}$.

---

## 2. Regulatory & Exchange Source Reconciliation

### 2.1 Securities Transaction Tax (STT) — 20.0 bps Round-Trip
* **Governing Statute:** Chapter VII of the Finance (No. 2) Act, 2004 (amended).
* **Delivery Purchase Side:** $0.10\%$ on traded turnover ($10.0\text{ bps}$).
* **Delivery Sale Side:** $0.10\%$ on traded turnover ($10.0\text{ bps}$).
* **Round-Trip Cost:** $10.0\text{ bps} + 10.0\text{ bps} = \mathbf{20.00\text{ bps}}$ ($0.00200$).
* **Tax Status:** Statutory direct tax. Legally exempt from GST.

### 2.2 Stamp Duty — 1.5 bps Buy Side
* **Governing Statute:** Indian Stamp Act, 1899, as amended by Part I of Chapter IV of the Finance Act, 2019 (effective July 1, 2020).
* **Delivery Purchase Side:** $0.015\%$ on value of shares ($1.5\text{ bps}$).
* **Delivery Sale Side:** $0.000\%$ (exempt on seller).
* **Round-Trip Cost:** $\mathbf{1.50\text{ bps}}$ ($0.00015$).
* **Tax Status:** State sovereign stamp duty. Legally exempt from GST.

### 2.3 NSE Cash Market Transaction Charges & IPFT — 0.614 bps Round-Trip
* **Authoritative Reference:** NSE Circular `NSE/FA/73061` dated 27 February 2026 (effective 1 March 2026).
* **Transaction Charge:** ₹306.99 per crore of turnover per side.
* **Investor Protection Fund Trust (IPFT):** ₹0.01 per crore of turnover per side.
* **Total NSE Levy per Side:** ₹307.00 per crore.
* **Conversion to Basis Points:**
  $$\text{Per side} = \frac{₹307.00}{₹10,000,000} = 0.0000307 = 0.00307\% = 0.307\text{ bps}$$
* **Round-Trip Cost (Buy + Sell):** $2 \times 0.307\text{ bps} = \mathbf{0.614\text{ bps}}$ ($₹614\text{ per crore}$).
* **Audit Finding:** Phase 5.2.15's listing of 6.2 bps was an erroneous decimal shift by an order of magnitude.

### 2.4 SEBI Turnover Fee — 0.020 bps Round-Trip
* **Authoritative Reference:** SEBI (Stock Brokers) Regulations, 1992, Schedule III (Regulatory turnover fees).
* **Fee Rate:** ₹10.00 per crore of turnover per side.
* **Conversion to Basis Points:**
  $$\text{Per side} = \frac{₹10.00}{₹10,000,000} = 0.000001 = 0.0001\% = 0.010\text{ bps}$$
* **Round-Trip Cost (Buy + Sell):** $2 \times 0.010\text{ bps} = \mathbf{0.020\text{ bps}}$ ($₹20\text{ per crore}$).

### 2.5 Goods & Services Tax (GST) — 0.114 bps Round-Trip
* **Governing Statute:** Central Goods and Services Tax Act, 2017 (CGST + SGST/IGST).
* **Standard Rate:** $18.0\%$ on financial service charges.
* **Taxable Base:**
  GST applies strictly to taxable service fees: Brokerage + Exchange Transaction Charges + SEBI Turnover Fees.
  $$\text{Taxable Base (Institutional Zero-Brokerage)} = 0.614\text{ bps (NSE)} + 0.020\text{ bps (SEBI)} = 0.634\text{ bps}$$
  $$\text{GST Round-Trip} = 18\% \times 0.634\text{ bps} = \mathbf{0.11412\text{ bps}} \approx \mathbf{0.114\text{ bps}}$$
* **Brokerage Scenarios:**
  * In Indian discount brokerages (Zerodha, Groww), equity delivery brokerage is ₹0, yielding $0.114\text{ bps}$ total GST.
  * In flat-fee brokerages (₹20 per order), on a ₹20,00,000 order, brokerage is $0.10\text{ bps}$ per side ($0.20\text{ bps}$ round-trip), adding $0.036\text{ bps}$ GST (total GST = $0.150\text{ bps}$).
  * Phase 5.2.15's assertion of $1.2\text{ bps}$ GST was incorrect by $10\times$.

### 2.6 Depository Participant (DP) Charges — Fixed INR Structure
* **Authoritative Reference:** Central Depository Services (India) Limited (CDSL) / National Securities Depository Limited (NSDL) tariff schedules.
* **Execution Event:** Charged strictly on debit (sale) instructions. Buy instructions are ₹0.
* **Standard Tariff:** ₹13.50 + 18% GST = **₹15.93 per company sold per day**, regardless of share volume or rupee value.
* **Scale Impact:**
  * Trade Notional ₹20,00,000 (Institutional Tranche): $₹15.93 / ₹20,00,000 = \mathbf{0.080\text{ bps}}$.
  * Trade Notional ₹1,00,000: $₹15.93 / ₹1,00,000 = \mathbf{1.593\text{ bps}}$.
  * Trade Notional ₹50,000 (Retail): $₹15.93 / ₹50,000 = \mathbf{3.186\text{ bps}}$.
* **Audit Finding:** DP charges cannot be modeled as a constant percentage across fund sizes.

### 2.7 Slippage & Execution Spread
* **Nature:** Slippage is not an exchange tariff, but market impact and bid-ask spread friction.
* **Observation Audit:** Historical order book Level 2 / Level 3 tick quote data is not stored in the repository. The $9.7\text{ bps}$ parameter used in Phase 5.2.15 is an **assumed parameter**, not an empirically measured spread.
* **Sensitivity Requirement:** Evaluated across scenarios of 5, 10, 15, and 25 bps round-trip slippage.

---

## 3. Side-by-Side Cost Model Reconciliation

| Cost Component | Phase 5.2.15 Claim | Verified Regulatory Reality | Audit Variance |
|:---|:---:|:---:|:---:|
| **STT** | $20.00\text{ bps}$ | $20.000\text{ bps}$ | Verified exact |
| **Stamp Duty** | $1.50\text{ bps}$ | $1.500\text{ bps}$ | Verified exact |
| **Exchange (NSE + IPFT)** | $6.20\text{ bps}$ | **$0.614\text{ bps}$** | **Overstated by $5.59\text{ bps}$ (~10x error)** |
| **SEBI Turnover Fee** | Included in 6.2 | **$0.020\text{ bps}$** | Verified schedule |
| **GST (18% on Services)**| $1.20\text{ bps}$ | **$0.114\text{ bps}$** | **Overstated by $1.09\text{ bps}$ (~10x error)** |
| **DP Charges** | $0.40\text{ bps}$ | **Fixed ₹15.93 ($0.08\text{ bps}$ on ₹20L)** | Size-dependent fixed fee |
| **Fixed Statutory Subtotal** | **$29.30\text{ bps}$** | **$22.248\text{ bps}$** | **Overstated by $7.05\text{ bps}$** |
| **Assumed Slippage** | $9.70\text{ bps}$ | $9.700\text{ bps}$ (Assumed) | Parameter assumption |
| **Total Effective Friction** | **$39.00\text{ bps}$** | **$32.028\text{ bps}$** | **Overstated by $6.97\text{ bps}$** |

Detailed trade-by-trade cost records for all 200 trades are stored in [PHASE5_2_16_TRANSACTION_COST_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_16_TRANSACTION_COST_LEDGER.csv).

---

## 4. Audit Conclusion & Remediation

1. Phase 5.2.15's component breakdown contained arithmetic errors regarding exchange fees and GST bases, which overstated statutory costs by ~7.0 bps.
2. Under institutional capital ($₹1,00,00,000$ with $₹20,00,000$ per tranche), true delivery friction is **$32.03\text{ bps}$** (with 9.7 bps slippage), not $39.0\text{ bps}$.
3. Slippage sensitivity confirms that even if friction is reduced to $27.25\text{ bps}$ (5 bps slippage), Candidate 1 Top-2 earns $+1.18\%$ net, which still matches the universe benchmark ($+1.16\%$) and lags NIFTY 50 ($+1.60\%$). The strategy's lack of alpha is structural, not a cost-accounting artifact.

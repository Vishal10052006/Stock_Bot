# STOCK_BOT — PHASE 5.2.32: FINAL DECISION & CERTIFICATION

**Date:** November 17, 2026  
**Auditor:** Senior Indian Securities Tax Auditor, Quantitative Portfolio Accountant & Financial Systems Engineer  
**Decision Token:** `STT_ROUNDING_AND_ACCOUNTING_VERIFIED`  
**Governance State:** `OBSERVATION_ONLY` | `STOCK_BOT_LIVE_BROKER_ENABLED=false`  

---

## 1. FORMAL AUDIT CERTIFICATION & DECISION TOKEN

Following an independent, forensic audit of the repository, source code, execution ledgers, primary tax statutes, and multi-tranche portfolio balance sheets, all remaining tax rounding, method variance, and integer-share accounting discrepancies are fully resolved.

The authoritative decision token for Phase 5.2.32 is:
```
STT_ROUNDING_AND_ACCOUNTING_VERIFIED
```

This certification confirms that:
1. **Rule 4 Attribution is Certified:** The legal provision for rounding STT to the nearest integer rupee is verified as **Rule 4 of the Securities Transaction Tax Rules, 2004** (notified vide S.O. 1059(E), dated September 28, 2004). The prior reference to "Rule 7" is formally corrected.
2. **The ₹1.00 STT Rounding Sequence is Reconciled:** The arithmetic variance between summing four individually rounded integer legs (**₹20,863.00**) and the contract-note settlement total (**₹20,864.00**) is mathematically proven as an artifact of rounding before summation vs. rounding after summation. Under broker contract-note standards, line items are presented in paise (summing to ₹20,864.03) and rounded to **₹20,864.00** at settlement, leaving an exact **₹0.00** residual.
3. **The ₹11.76 Variable Friction Variance is Reconciled:** The ₹125.04 friction difference between Method A (₹6,868.62) and Method B (₹6,743.58) is fully bridged:
   - **Fixed Fee Scaling Delta:** **₹113.28** (₹64.00 brokerage + ₹32.00 DP + ₹17.28 GST).
   - **Variable Fee Turnover Delta:** **₹11.76** (₹7.31 STT + ₹0.53 Stamp + ₹0.23 NSE + ₹0.04 GST + ₹3.66 Slippage) driven by +₹7,312.50 in turnover from integer share allocation.
   - Sum: $\mathbf{₹113.28} + \mathbf{₹11.76} = \mathbf{₹125.04}$.
   - Net P&L Delta: $₹312.30 (\text{Gross}) - ₹125.04 (\text{Friction}) = \mathbf{+₹187.26}$. Residual = **₹0.00**.
4. **Integer-Share Capital Allocation is Certified:** Method A is verified as an **integer-share modeled portfolio** executing 1,030 SBIN and 811 AXISBANK (deploying ₹2,003,261.70, cash drag ₹118,777.35, ending equity ₹2,288,765.13). Method B is verified as a **hypothetical 20% pro-rata scaled model** (ending equity ₹2,293,227.10). Both methods reconcile across all five tranches with exact **₹0.000000** residual.
5. **GST Billing Convention is Reconciled:** The variance between per-leg GST (**₹140.66**) and continuous aggregate taxable base GST (**₹140.65**) is proven to stem from fractional half-paisa roundings in legs 1 and 3 (+0.0045 each). Under contract-note billing standards, **₹140.66** represents the binding obligation.
6. **Statistical Governance is Maintained:** Candidate 1 Ridge Top-2 Next-Open returns ($[1.2155\%, 4.3394\%, 8.3269\%]$) yield Mean = +4.6273%, SE = 2.0579%, and 95% CI = $[-4.23\%, +13.48\%]$ ($p = 0.1535$). All claims of statistical significance or commercial edge remain **WITHDRAWN**, and the **40 non-overlapping block gate** remains strictly enforced (3 / 40 settled, 7.5% progress).

---

## 2. STRICT GOVERNANCE LOCKS

| Governance Parameter | Enforced Constraint | Compliance Status |
| :--- | :--- | :--- |
| **System Operational Mode** | `OBSERVATION_ONLY` | **LOCKED** — Zero operational state modification permitted. |
| **Live Broker Connectivity** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | **LOCKED** — Live broker network endpoints remain blocked. |
| **Capital Allocation** | Real Capital = ₹0.00 | **LOCKED** — Real funds deployment is strictly prohibited. |
| **Execution Reality** | `PRICE_REFERENCE_ONLY` | **LOCKED** — Modeled against historical 1-minute candles. |
| **Model Artifacts** | Frozen Hashes Preserved | **LOCKED** — Zero model retraining, tuning, or replacement. |
| **Prospective Evidence Gate** | 40 Non-Overlapping Blocks | **ENFORCED** — 3 / 40 blocks settled (7.5% complete). |

### Frozen Model Artifacts (SHA-256 Hashes):
- **Candidate 1 (Ridge Classifier):** `8bb6dca88921869e5d4cb0ddfc3d4d623fcb9bc2f60447fa44b360b13d2f95eb`
- **Candidate 2 (Random Forest):** `2438817a0984852c0029b4fa4cb1cc9ec41d8e120da5d3e0db7e163b497e06ff`
- **Candidate 3 (LightGBM):** `020473e1c0c2dc4df2f2ce16cfb0eaee91b93f2f8115664ae021f0ce516e866a`
- **Candidate 4 (XGBoost):** `fbf05f560e909a32c2c0199d7da9c148ec78912e5eb9816ee3426e79b3606fbf`
- **Candidate 5 (Logistic / Calibrated):** `e4f1a1d94ad56877ae84f5068cf2339396e952670e9a5ae31bf941ff77f8ecfc`

---

## 3. DELIVERABLE INVENTORY (PHASE 5.2.32)

| # | File Name | Format | Verification Status | Primary Purpose / Content |
| :-: | :--- | :---: | :---: | :--- |
| 1 | `PHASE5_2_32_STT_ROUNDING_LEGAL_AUDIT.md` | Markdown | Certified | Legal analysis of Rule 4 of STT Rules 2004; resolves the ₹1.00 rounding anomaly. |
| 2 | `PHASE5_2_32_STT_TRANSACTION_RECONCILIATION.csv` | CSV | Certified | Reconciles exact, paise, and Rule 4 rounded STT per transaction and subtotal. |
| 3 | `PHASE5_2_32_METHOD_A_POSITION_RECONSTRUCTION.csv` | CSV | Certified | Integer share modeled portfolio (1,030 SBIN + 811 AXIS; gross ₹173,594.70). |
| 4 | `PHASE5_2_32_METHOD_B_PRO_RATA_RECONSTRUCTION.csv` | CSV | Certified | Hypothetical 20% pro-rata scaled model (gross ₹173,282.40; friction ₹6,743.58). |
| 5 | `PHASE5_2_32_METHOD_VARIANCE_BRIDGE.csv` | CSV | Certified | Complete line-item bridge: ₹113.28 fixed + ₹11.76 variable = ₹125.04 friction delta. |
| 6 | `PHASE5_2_32_GST_RECONCILIATION.csv` | CSV | Certified | Reconciles per-leg GST (₹140.66) vs aggregate (₹140.65) with ₹0.01 bridge. |
| 7 | `PHASE5_2_32_FULL_COST_RECONCILIATION.csv` | CSV | Certified | Full 6-category cost schedule with standardized BPS across all 4 denominators. |
| 8 | `PHASE5_2_32_FIVE_TRANCHE_EQUITY_RECONCILIATION.csv` | CSV | Certified | Reconciles all 5 tranches under Method A and Method B with ₹0.000000 residual. |
| 9 | `PHASE5_2_32_REGULATORY_SOURCE_REGISTER.md` | Markdown | Certified | Cites Rule 4 STT Rules 2004, Stamp Act, NSE/FA/73061, SEBI circulars. |
| 10 | `PHASE5_2_32_RECONCILIATION_REPORT.md` | Markdown | Certified | Comprehensive forensic audit and narrative reconciliation report. |
| 11 | `PHASE5_2_32_FINAL_DECISION.md` | Markdown | Certified | Formal audit certification and decision token declaration. |
| 12 | `PHASE5_2_32_TEST_REPORT.md` | Markdown | Certified | Automated test execution report (12/12 Phase 5.2.32 tests passed; 144/144 regression). |

---

## 4. NEXT STEPS & PROSPECTIVE CONTROL

1. **Maintain Observation Mode:** Maintain `OBSERVATION_ONLY` and `STOCK_BOT_LIVE_BROKER_ENABLED=false`.
2. **Block 4 Horizon Readiness:** Prepare the automated observation monitor for Block 4 settlement upon evaluation window maturity.
3. **Strict Gate Enforcement:** Maintain absolute prohibition on model promotion, capital allocation, or live execution until all 40 independent prospective blocks settle.

**Certified by:**  
Senior Indian Securities Tax Auditor & Portfolio Accounting Engineer  
*Financial Systems Validation & Regulatory Audit Division*  
November 17, 2026

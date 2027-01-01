# STOCK_BOT — PHASE 5.2.31: FINAL DECISION & CERTIFICATION

**Date:** November 17, 2026  
**Auditor:** Senior Indian Securities Transaction Tax Auditor, Quantitative Portfolio Accountant & Financial Systems Engineer  
**Decision Token:** `STATUTORY_AND_TRADE_LEDGER_VERIFIED`  
**Governance State:** `OBSERVATION_ONLY` | `STOCK_BOT_LIVE_BROKER_ENABLED=false`  

---

## 1. FORMAL AUDIT CERTIFICATION & DECISION TOKEN

Following a thorough, independent forensic reconstruction of the entire statutory tax schedule, trade-level cost ledger, multi-tranche portfolio balance sheet, and canonical statistical inference model from primary regulatory sources and raw market data, Phase 5.2.31 achieves full mathematical and regulatory certification.

The authoritative decision token for Phase 5.2.31 is:
```
STATUTORY_AND_TRADE_LEDGER_VERIFIED
```

This certification confirms that:
1. **Delivery STT is Certified on Both Sides:** Buy-side STT (₹9,998.81) and sell-side STT (₹10,865.22) are reconstructed from actual executed turnover under Section 98 of Chapter VII of the Finance (No. 2) Act, 2004, establishing an authentic total STT liability of **₹20,864.03** (₹20,864.00 under Rule 7 nearest-rupee rounding). The Phase 5.2.30 omission (`STT Buy = ₹0`) is formally corrected.
2. **Pure Statutory Friction Reconciles with Zero Residual:** Pure statutory friction is verified from first principles at **₹23,144.29 (23.1443 bps of initial capital)**. All component charges (STT Buy ₹9,998.81 + STT Sell ₹10,865.22 + Stamp Duty ₹1,499.82 + NSE Charges ₹640.51 + IPFT ₹0.02 + SEBI Fee ₹20.86 + Statutory GST ₹119.05) sum to exactly **₹23,144.29** with **₹0.00** discrepancy.
3. **IPFT Liability is Certified at ₹0.02:** The 100x decimal shift error in Phase 5.2.30 (which erroneously reported ₹2.08) is resolved. The published tariff rate of ₹0.01 per crore on ₹20,864,028 total turnover yields exactly **₹0.02** (₹0.005 per leg).
4. **BPS Denominators are Standardized:** All basis point figures are explicitly mapped to their correct bases (Buy Turnover ₹9,998,808; Sell Turnover ₹10,865,220; Combined Turnover ₹20,864,028; Initial Capital ₹10,000,000).
5. **Baseline ₹0.02 Rounding Variance is Resolved:** Proved that continuous aggregate turnover friction is **₹33,295.19**, while summing the four discrete rounded legs yields **₹33,295.21** ($\Delta_{\text{NSE}} = +₹0.01$, $\Delta_{\text{GST}} = +₹0.01$). Under contract-note clearing rules, the discrete leg sum (**₹33,295.21**) is adopted as the binding standard.
6. **Upstox Trade Ledger (₹33,717.92) is Rebuilt with Zero Residual:** All four legs (Buy SBIN ₹8,459.51, Buy AXIS ₹8,459.74, Sell SBIN ₹8,411.89, Sell AXIS ₹8,386.78) are verified from first principles. Component sums equal leg totals, and the four legs sum to **₹33,717.92** with **₹0.00** residual.
7. **Method A & Method B Tranche Accounting are Reconciled:** Both Method A (Authentic Position Ledger: Tranche 0 net P&L ₹166,726.08; fund equity ₹10,288,921.49) and Method B (Consistent Pro-Rata Scaling: Tranche 0 net P&L ₹166,538.82; fund equity ₹10,293,383.46) are reconciled with exact **₹0.000000** residual across all five tranches.
8. **Statistical Recalculation Certified:** The Phase 5.2.30 transcription anomaly is resolved. Directly from the canonical block ledger, Candidate 1 Ridge Top-2 Next-Open returns $[1.2155\%, 4.3394\%, 8.3269\%]$ yield Mean = +4.6273%, Sample Std = 3.5644%, SE = 2.0579%, 95% CI = $[-4.23\%, +13.48\%]$, $t = 2.25$, and $p = 0.1535$. All statistical claims of edge or significance remain **FORMALLY RETRACTED**.

---

## 2. STRICT GOVERNANCE LOCKS & ARTIFACT PRESERVATION

| Governance Parameter | Enforced Constraint | Compliance Status |
| :--- | :--- | :--- |
| **System Operational Mode** | `OBSERVATION_ONLY` | **LOCKED** — Zero operational state alteration permitted. |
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

## 3. DELIVERABLE INVENTORY (PHASE 5.2.31)

| # | File Name | Format | Verification Status | Primary Purpose / Content |
| :-: | :--- | :---: | :---: | :--- |
| 1 | `PHASE5_2_31_STT_RECONSTRUCTION.csv` | CSV | Certified | Reconstructs buy STT (₹9,998.81) and sell STT (₹10,865.22); total ₹20,864.03. |
| 2 | `PHASE5_2_31_STATUTORY_COST_RECONCILIATION.csv` | CSV | Certified | 6-category cost schedule; proves pure statutory friction = ₹23,144.29. |
| 3 | `PHASE5_2_31_IPFT_RECONCILIATION.csv` | CSV | Certified | Corrects IPFT to ₹0.02 (resolving the ₹2.08 100x decimal shift error). |
| 4 | `PHASE5_2_31_BPS_DENOMINATOR_AUDIT.csv` | CSV | Certified | Standardizes BPS across Buy Turnover, Sell Turnover, Combined Turnover, Capital. |
| 5 | `PHASE5_2_31_BASELINE_COST_RECONCILIATION.csv` | CSV | Certified | Resolves the ₹0.02 baseline variance (discrete legs ₹33,295.21 vs cont ₹33,295.19). |
| 6 | `PHASE5_2_31_UPSTOX_TRADE_COST_RECONCILIATION.csv` | CSV | Certified | Rebuilds all 4 legs from raw notionals; confirms ₹33,717.92 with ₹0.00 residual. |
| 7 | `PHASE5_2_31_METHOD_A_TRANCHE_LEDGER.csv` | CSV | Certified | Authentic Position Ledger (integer shares, flat ticket fees, ₹0.000000 residual). |
| 8 | `PHASE5_2_31_METHOD_B_TRANCHE_LEDGER.csv` | CSV | Certified | Consistent 20% Pro-Rata Scaling Ledger (scaled fees, ₹0.000000 residual). |
| 9 | `PHASE5_2_31_STATISTICAL_RECALCULATION.md` | Markdown | Certified | Resolves transcription anomalies; canonical calculation table ($N=3, df=2$). |
| 10 | `PHASE5_2_31_REGULATORY_SOURCE_REGISTER.md` | Markdown | Certified | Primary legal statutes, circulars, and tariff schedules for all cost components. |
| 11 | `PHASE5_2_31_RECONCILIATION_REPORT.md` | Markdown | Certified | Comprehensive forensic audit and narrative reconciliation. |
| 12 | `PHASE5_2_31_FINAL_DECISION.md` | Markdown | Certified | Formal audit certification and decision token declaration. |
| 13 | `PHASE5_2_31_TEST_REPORT.md` | Markdown | Certified | Automated test execution report (13/13 Phase 5.2.31 tests passed; 134/134 regression). |

---

## 4. NEXT STEPS & PROSPECTIVE CONTROL

1. **Maintain Observation Mode:** Maintain `OBSERVATION_ONLY` and `STOCK_BOT_LIVE_BROKER_ENABLED=false`.
2. **Block 4 Horizon Readiness:** Prepare the automated observation monitor for Block 4 settlement upon evaluation window maturity.
3. **Strict Gate Enforcement:** Maintain absolute prohibition on model promotion, capital allocation, or live execution until all 40 independent prospective blocks settle.

**Certified by:**  
Senior Indian Securities Transaction Tax Auditor & Portfolio Accounting Engineer  
*Financial Systems Validation & Regulatory Audit Division*  
November 17, 2026

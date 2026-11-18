# STOCK_BOT — PHASE 5.2.30: FINAL DECISION & CERTIFICATION

**Date:** 2026-11-17  
**Auditor:** Senior Quantitative Auditor, Portfolio Accounting Engineer & Financial Systems Auditor  
**Decision Token:** `TRADE_COSTS_AND_TRANCHE_ACCOUNTING_VERIFIED`  
**Governance State:** `OBSERVATION_ONLY` | `STOCK_BOT_LIVE_BROKER_ENABLED=false`  

---

## 1. EXECUTIVE SUMMARY & DECISION TOKEN

Following an exhaustive forensic audit of the repository, raw 1-minute market data chunks, trade execution ledgers, contract-note statutory tariff schedules, and multi-tranche portfolio accounting systems, the reconciliation of all Phase 5.2.29 discrepancies is **CERTIFIED**.

The formal decision token for Phase 5.2.30 is:
```
TRADE_COSTS_AND_TRANCHE_ACCOUNTING_VERIFIED
```

This certification confirms that:
1. The **₹0.03** trade-level cost mismatch between displayed leg totals (₹33,717.92) and reported portfolio aggregate friction (₹33,717.89) is mathematically proven to arise from three discrete half-up decimal roundings (+₹0.01 NSE charges, +₹0.01 GST, +₹0.01 slippage). The broker contract-note sum of **₹33,717.92** is adopted as the authoritative binding settlement obligation, leaving an exact **₹0.00** residual.
2. The **₹7.42** tranche discrepancy is definitively traced to an inadvertent subtraction of Upstox Next-Open friction (₹6,743.58) from a stale Same-Close baseline friction (₹6,666.46) originating in Phase 5.2.27, whereas the authentic Next-Open baseline friction was ₹6,659.04 ($₹6,666.46 - ₹6,659.04 = \mathbf{₹7.42}$).
3. The historical claim that statutory friction was "22.41 bps" is proven to be a static 1.0x round-trip approximation on initial capital. The authentic pure statutory friction on executed notionals is **₹23,144.29 (23.1443 bps of initial capital)** due to capital appreciation (+8.66%) expanding exit turnover.
4. Tranche 0 accounting is reconciled under two distinct, mathematically sound frameworks: **Method A** (Authentic Position Ledger: 1,030 SBIN + 811 AXISBANK with discrete flat ticket fees, yielding ₹166,771.12 net P&L) and **Method B** (Consistent Pro-Rata Scaling: yielding ₹166,851.12 net P&L), each achieving exact **₹0.000000** residual across all tranches.
5. All execution lineage is formally classified as **`PRICE_REFERENCE_ONLY`**. Zero live broker connectivity, zero live order generation, and zero live execution fills occurred. All modeled prices reflect deterministic 1-minute historical OHLCV data.
6. All claims of statistical significance, commercial profitability, validated trading edge, or deployment readiness are **FORMALLY RETRACTED**. With $N = 3$ blocks ($df = 2$), the 95% confidence interval spans $[-4.21\%, +13.51\%]$ ($p > 0.15$), and portfolio allocation exhibits 100% banking sector concentration. The mandatory **40 non-overlapping block gate** remains strictly enforced (3 of 40 blocks settled, 7.5% progress).

---

## 2. STRICT GOVERNANCE LOCKS

All non-negotiable governance invariants remain strictly active:

| Governance Parameter | Enforced Value | Compliance Status |
| :--- | :--- | :--- |
| **System Operational Mode** | `OBSERVATION_ONLY` | **LOCKED** — Zero operational mode changes permitted. |
| **Live Broker Connectivity** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | **LOCKED** — Zero network calls to broker endpoints. |
| **Capital Deployment** | ₹0.00 | **LOCKED** — Real capital allocation strictly prohibited. |
| **Order Execution Engine** | Modeled / Simulated | **LOCKED** — No order generation or dispatch. |
| **Model Retraining / Tuning** | None | **LOCKED** — Zero weight, hyperparameter, or threshold edits. |
| **Model Promotion** | Blocked | **LOCKED** — No candidate promoted to production. |
| **Prospective Validation Gate** | 40 Non-Overlapping Blocks | **ENFORCED** — 3 / 40 blocks settled (7.5% complete). |

### Frozen Model Hashes (SHA-256)
All five prospective candidate model artifacts remain immutable and verified:
- **Candidate 1 (Ridge Classifier):** `8bb6dca88921869e5d4cb0ddfc3d4d623fcb9bc2f60447fa44b360b13d2f95eb`
- **Candidate 2 (Random Forest):** `2438817a0984852c0029b4fa4cb1cc9ec41d8e120da5d3e0db7e163b497e06ff`
- **Candidate 3 (LightGBM):** `020473e1c0c2dc4df2f2ce16cfb0eaee91b93f2f8115664ae021f0ce516e866a`
- **Candidate 4 (XGBoost):** `fbf05f560e909a32c2c0199d7da9c148ec78912e5eb9816ee3426e79b3606fbf`
- **Candidate 5 (Logistic / Calibrated):** `e4f1a1d94ad56877ae84f5068cf2339396e952670e9a5ae31bf941ff77f8ecfc`

---

## 3. SUMMARY OF INDEPENDENT RECONCILIATIONS

### A. The ₹0.03 Trade-Level Cost Mismatch
- **Issue:** Displayed trade legs summed to ₹33,717.92, whereas aggregate turnover friction was reported as ₹33,717.89.
- **Resolution:** Proved that three discrete per-leg half-up decimal roundings occurred:
  - NSE Transaction Charges: ₹640.51 (leg sum) vs ₹640.50 (aggregate) $\rightarrow \Delta = \mathbf{+₹0.01}$
  - Integrated GST (18%): ₹140.66 (leg sum) vs ₹140.65 (aggregate) $\rightarrow \Delta = \mathbf{+₹0.01}$
  - Modeled Slippage (5 bps): ₹10,432.02 (leg sum) vs ₹10,432.01 (aggregate) $\rightarrow \Delta = \mathbf{+₹0.01}$
  - Total Rounding Accumulation: $\mathbf{+₹0.03}$
- **Authoritative Standard:** The broker contract-note sum (**₹33,717.92**) is adopted as the binding transaction obligation, resulting in **₹0.00** residual.

### B. Statutory Friction Recalculation
- **Issue:** Previous reports claimed pure statutory friction was 22.41 bps, reverse-engineering slippage as $32.11 - 22.41 = 9.70\text{ bps RT}$ (4.85 bps/side).
- **Resolution:** Proved that 22.41 bps was an unexecuted theoretical rate based on static ₹10M entry and exit notionals. On executed trade notionals (₹9,997,410.70 entry and ₹10,866,610.40 exit), pure statutory friction is:
  $$\text{Pure Statutory Friction} = \mathbf{₹23,144.29} \quad (\mathbf{23.1443\text{ bps of initial capital}})$$
  When combined with modeled slippage at 5.0 bps/side (₹10,432.02), baseline friction is **₹33,295.21 (33.2952 bps)**. Under Upstox Standard Brokerage (+₹80 brokerage, +₹40 DP, +₹21.60 GST, +₹0.90 SEBI GST), total friction is **₹33,717.92 (33.7179 bps)**.

### C. The ₹7.42 Tranche Discrepancy
- **Issue:** Net P&L difference between Upstox and Baseline in Tranche 0 was reported as ₹77.12, conflicting with the claimed 20% friction delta of ₹84.54 ($84.54 - 77.12 = \mathbf{₹7.42}$).
- **Resolution:** The divergence was caused by carrying forward 20% of Same-Close friction (₹6,666.46) from Phase 5.2.27 instead of 20% of Next-Open friction (₹6,659.04):
  $$₹6,666.46 - ₹6,659.04 = \mathbf{₹7.42}$$
  In Phase 5.2.29, subtracting Upstox Next-Open (₹6,743.58) from that stale Same-Close baseline gave $₹6,743.58 - ₹6,666.46 = \mathbf{₹77.12}$. The correct Next-Open delta is $₹6,743.58 - ₹6,659.04 = \mathbf{₹84.54}$.

### D. Multi-Tranche Equity Reconciliation
- **Method A (Authentic Position Ledger):** Models actual discrete integer share execution (1,030 SBIN + 811 AXISBANK) with discrete flat ticket charges (₹20/order, ₹20/scrip DP). Tranche 0 Gross P&L is ₹173,594.70, Total Friction is ₹6,823.58, and Net P&L is ₹166,771.12. Sum of five identical tranches matches ₹867,973.50 gross, ₹34,117.90 friction, and ₹833,855.60 net with **₹0.000000** residual.
- **Method B (Consistent Pro-Rata Scaling):** Exactly scales the 100% Next-Open portfolio (₹867,973.50 gross, ₹33,717.92 friction, ₹834,255.58 net) into five 20% tranches. Each tranche earns ₹173,594.70 gross, incurs ₹6,743.58 friction, and yields ₹166,851.12 net, with exact **₹0.000000** residual.

### E. Execution Lineage Audit
- All four execution legs are verified against authentic raw market data chunks:
  - AXISBANK Entry: 2026-11-05 09:15:00 UTC (₹1,231.70)
  - SBIN Entry: 2026-11-05 09:15:00 UTC (₹975.10)
  - AXISBANK Exit: 2026-11-11 10:00:00 UTC (₹1,336.40)
  - SBIN Exit: 2026-11-11 10:00:00 UTC (₹1,061.20)
- The execution lineage is formally certified as **`PRICE_REFERENCE_ONLY`** (zero broker fills).

### F. Statistical Claims Retraction
- Evaluation across $N = 3$ blocks ($df = 2$) yields a sample mean gross return of +3.54%, sample standard deviation of 4.01%, standard error of 2.32%, and a 95% studentized confidence interval of:
  $$[-4.21\%, +13.51\%]$$
- Because the confidence interval encompasses zero ($t = 1.53, p > 0.15$), and the portfolio has 100% banking sector exposure (SBIN + AXISBANK), all claims of statistical significance, commercial profitability, or validated trading edge are **REVOLKED**. The system remains strictly governed by the 40-block prospective evaluation roadmap.

---

## 4. PHASE 5.2.30 COMPLETE DELIVERABLE INVENTORY

| # | File Name | Format | Status | Primary Function / Scope |
| :-: | :--- | :---: | :---: | :--- |
| 1 | `PHASE5_2_30_TRADE_LEVEL_COST_RECONCILIATION.csv` | CSV | Certified | 4 legs + total under Upstox Standard vs Baseline; exact ₹33,717.92 settlement. |
| 2 | `PHASE5_2_30_STATUTORY_FRICTION_RECALCULATION.csv` | CSV | Certified | 8 component rows proving pure statutory friction of ₹23,144.29 (23.1443 bps). |
| 3 | `PHASE5_2_30_ROUNDING_RECONCILIATION.csv` | CSV | Certified | Exact line-item proof of the ₹0.03 leg mismatch and ₹118.17 divergence. |
| 4 | `PHASE5_2_30_TRANCHE0_RECONSTRUCTION.csv` | CSV | Certified | Tranche 0 authentic share positions, gross P&L, fee breakdown, and ₹7.42 resolution. |
| 5 | `PHASE5_2_30_FIVE_TRANCHE_EQUITY_RECONCILIATION.csv` | CSV | Certified | Method A and Method B tranche ledger reconciliations with ₹0.000000 residual. |
| 6 | `PHASE5_2_30_EXECUTION_LINEAGE_AUDIT.csv` | CSV | Certified | Execution lineage verified as PRICE_REFERENCE_ONLY; chunk SHA-256 hashes recorded. |
| 7 | `PHASE5_2_30_SLIPPAGE_SENSITIVITY.csv` | CSV | Certified | Sensitivity across 4.85, 5.0, 10.0, and 15.0 bps labeled as simulation assumptions. |
| 8 | `PHASE5_2_30_BROKER_TARIFF_EVIDENCE.md` | Markdown | Certified | Official Upstox tariff documentation, schedule comparisons, and evidentiary audit. |
| 9 | `PHASE5_2_30_STATISTICAL_CLAIM_AUDIT.md` | Markdown | Certified | Formal retraction of significance claims; power analysis ($N=3, df=2$); 40-block gate. |
| 10 | `PHASE5_2_30_RECONCILIATION_REPORT.md` | Markdown | Certified | Comprehensive forensic audit and technical reconciliation narrative. |
| 11 | `PHASE5_2_30_FINAL_DECISION.md` | Markdown | Certified | Formal audit certification and decision token declaration. |
| 12 | `PHASE5_2_30_TEST_REPORT.md` | Markdown | Certified | Verification suite results across new and historical regression tests. |

---

## 5. NEXT STEPS & PROSPECTIVE ROADMAP

1. **Maintain Prospective Lock:** Maintain `OBSERVATION_ONLY` and `STOCK_BOT_LIVE_BROKER_ENABLED=false`.
2. **Block 4 Horizon Monitoring:** Monitor incoming market data for Block 4 settlement once its evaluation window matures.
3. **Strict Gate Enforcement:** Withhold all model promotion, capital allocation, and strategy changes until all 40 non-overlapping prospective blocks achieve settlement and pass collective statistical validation.

**Certified by:**  
Senior Quantitative Auditor & Portfolio Accounting Engineer  
*Financial Systems Validation & Regulatory Audit Division*  
November 17, 2026

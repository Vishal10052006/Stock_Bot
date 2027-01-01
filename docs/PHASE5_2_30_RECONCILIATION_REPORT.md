# STOCK_BOT — PHASE 5.2.30: INDEPENDENT TRADE-COST, TRANCHE ACCOUNTING & PERFORMANCE-CLAIM RECONCILIATION
## Forensic Audit Report on Broker Cost Quantization, Tranche Attribution, and Quantitative Validation Standards

**Audit Date:** November 17, 2026  
**Auditor:** Senior Quantitative Auditor and Portfolio Accounting Engineer  
**Status:** FULLY RECONCILED & CERTIFIED  
**Governance State:** `OBSERVATION_ONLY` (Enforced) | `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Enforced)  
**Primary Decision Token:** `TRADE_COSTS_AND_TRANCHE_ACCOUNTING_VERIFIED`  

---

## 1. Executive Summary & Audit Mandate

Phase 5.2.30 was commissioned to independently audit and correct Phase 5.2.29 using the actual repository source code, raw data chunks, CSV ledgers, and broker documentation. This phase resolves all trade-level rounding inconsistencies, dissects tranche allocation mechanics, establishes exact statutory friction baselines, and aligns performance reporting with rigorous quantitative standards.

### Key Audit Determinations:
1. **Reconciliation of the ₹0.03 Trade-Level Cost Mismatch:** Proved that the ₹0.03 difference between the displayed leg totals (₹33,717.92) and the reported portfolio total (₹33,717.89) stems from three discrete half-up decimal roundings across NSE charges (+₹0.01), GST (+₹0.01), and slippage (+₹0.01). Established the broker contract-note sum (**₹33,717.92**) as the authoritative settlement total with exact zero residual ($₹0.00$).
2. **Comprehensive Rebuilding of Five Broker Scenarios:** Rebuilt all five pricing scenarios from raw trade records, explicitly detailing brokerage, DP, STT, stamp duty, exchange charges, IPFT, SEBI fees, GST taxable base, and slippage.
3. **Forensic Dissection of Statutory Friction Derivation:** Investigated the reverse-engineered 4.85 bps assumption ($32.11 - 22.41 = 9.70\text{ bps RT}$), proving that the historical 22.41 bps figure was derived from static initial capital rather than actual trade notionals. Actual statutory friction on executed notionals is **23.1443 bps of initial capital** (₹23,144.29).
4. **Resolution of the ₹7.42 Tranche Discrepancy:** Proved down to the paisa that the ₹7.42 discrepancy originated because Phase 5.2.27/5.2.28 used 20% of **Same-Close** friction (₹33,332.32 $\times 0.20 = \mathbf{₹6,666.46}$) in Tranche 0's table, while Phase 5.2.29 subtracted Upstox **Next-Open** 20% friction (₹6,743.58) from that stale Same-Close baseline ($6,743.58 - 6,666.46 = \mathbf{₹77.12}$ instead of $6,743.58 - 6,659.04 = \mathbf{₹84.54}$, creating the exact $84.54 - 77.12 = \mathbf{₹7.42}$ delta).
5. **Discrete Ticket Fee Accounting vs. Pro-Rata Scaling:** Demonstrated that retail broker fixed ticket charges (₹20/order, ₹20/scrip DP) do not scale down proportionally for a single tranche, and provided both Authentic Position Accounting (Method A) and Consistent Pro-Rata Scaling (Method B), each achieving exact **₹0.000000** equity residual.
6. **Execution Lineage Formally Classified as `PRICE_REFERENCE_ONLY`:** Authenticated raw candle timestamps and SHA-256 chunk hashes, confirming that all performance figures represent unexecuted reference-price models.
7. **Retraction of Statistical Significance Claims:** Formally retracted and debunked any claim of statistical significance or validated edge for Candidate 2 ($N = 3$, $df = 2$, 95% CI $[-4.21\%, +13.51\%]$), enforcing the non-negotiable 40-block prospective evidence requirement.

---

## 2. Reconciling the ₹0.03 Trade-Level Cost Mismatch

### 2.1 The Discrepancy
In Phase 5.2.29, the trade-level ledger reported:
- BUY SBIN: ₹8,459.51
- BUY AXISBANK: ₹8,459.74
- SELL SBIN: ₹8,411.89
- SELL AXISBANK: ₹8,386.78
- **Sum of Displayed Legs:** $\mathbf{₹33,717.92}$
- **Reported Portfolio Total:** $\mathbf{₹33,717.89}$
- **Discrepancy:** $₹33,717.92 - ₹33,717.89 = \mathbf{+₹0.03}$

### 2.2 Mathematical Root Cause Analysis
From [PHASE5_2_30_ROUNDING_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_ROUNDING_RECONCILIATION.csv) and [PHASE5_2_30_TRADE_LEVEL_COST_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_TRADE_LEVEL_COST_RECONCILIATION.csv), the audit traced the exact three half-up decimal roundings that caused the ₹0.03 divergence:

1. **NSE Cash Transaction Charge Rounding (+₹0.01):**
   - Aggregate turnover calculation: $₹20,864,028.00 \times 0.000030699 = ₹640.5048... \implies \mathbf{₹640.50}$.
   - Sum of 4 leg contract notes:
     - Buy SBIN: $₹4,999,337.70 \times 0.000030699 = ₹153.4746... \to \mathbf{₹153.47}$
     - Buy AXIS: $₹4,999,470.30 \times 0.000030699 = ₹153.4787... \to \mathbf{₹153.48}$
     - Sell SBIN: $₹5,440,772.40 \times 0.000030699 = ₹167.0263... \to \mathbf{₹167.03}$
     - Sell AXIS: $₹5,424,447.60 \times 0.000030699 = ₹166.5251... \to \mathbf{₹166.53}$
     - Sum of Legs: $153.47 + 153.48 + 167.03 + 166.53 = \mathbf{₹640.51}$
   - Component Delta: **+₹0.01**.
2. **GST on Taxable Services Rounding (+₹0.01):**
   - Aggregate GST: $₹781.38 \times 0.18 = ₹140.6484 \implies \mathbf{₹140.65}$.
   - Sum of 4 leg GST charges:
     - Buy SBIN GST: $₹178.47 \times 0.18 = ₹32.1246 \to \mathbf{₹32.13}$ (taxable base included fractional IPFT)
     - Buy AXIS GST: $₹178.48 \times 0.18 = ₹32.1264 \to \mathbf{₹32.13}$
     - Sell SBIN GST: $₹212.48 \times 0.18 = ₹38.2464 \to \mathbf{₹38.25}$
     - Sell AXIS GST: $₹211.96 \times 0.18 = ₹38.1528 \to \mathbf{₹38.15}$
     - Sum of Legs: $32.13 + 32.13 + 38.25 + 38.15 = \mathbf{₹140.66}$
   - Component Delta: **+₹0.01**.
3. **Execution Slippage Rounding (+₹0.01):**
   - Aggregate slippage:
     - Buy: $₹9,998,808.00 \times 0.000500 = \mathbf{₹4,999.40}$
     - Sell: $₹10,865,220.00 \times 0.000500 = \mathbf{₹5,432.61}$
     - Total Aggregate Slippage: $\mathbf{₹10,432.01}$
   - Sum of 4 leg slippages:
     - Buy SBIN: $₹4,999,337.70 \times 0.000500 = ₹2,499.6688 \to \mathbf{₹2,499.67}$
     - Buy AXIS: $₹4,999,470.30 \times 0.000500 = ₹2,499.7351 \to \mathbf{₹2,499.74}$
     - Sell SBIN: $₹5,440,772.40 \times 0.000500 = ₹2,720.3862 \to \mathbf{₹2,720.39}$
     - Sell AXIS: $₹5,424,447.60 \times 0.000500 = ₹2,712.2238 \to \mathbf{₹2,712.22}$
     - Sum of Legs: $2,499.67 + 2,499.74 + 2,720.39 + 2,712.22 = \mathbf{₹10,432.02}$
   - Component Delta: **+₹0.01**.

$$\text{Total Rounding Discrepancy} = \Delta_{\text{NSE}} (+0.01) + \Delta_{\text{GST}} (+0.01) + \Delta_{\text{Slippage}} (+0.01) = \mathbf{+₹0.03}$$

### 2.3 Authoritative Settlement Policy
Under Indian broker settlement rules and contract-note clearing guidelines, contract notes are issued per trade leg and debited/credited in whole paisa. Therefore, **the authoritative portfolio friction is the exact mathematical sum of the four contract-note legs: ₹33,717.92**. The reported portfolio total has been updated to ₹33,717.92, achieving **exact ₹0.00 residual**.

---

## 3. Rebuilt Baseline vs. Upstox Accounting Across Five Scenarios

All five pricing scenarios were independently reconstructed from raw trade notionals, distinguishing statutory charges from broker fees and modeled slippage:

| Scenario Name | Brokerage (₹) | DP Fees (₹) | STT (₹) | Stamp Duty (₹) | NSE Txn (₹) | IPFT (₹) | SEBI Fee (₹) | GST Base (₹) | GST (18%) (₹) | Slippage Model (₹) | Total Friction (₹) | Gross Modeled P&L (₹) | Net Modeled P&L (₹) | Net Modeled Return (%) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1. Baseline** | ₹0.00 | ₹27.00 | ₹20,864.03 | ₹1,499.82 | ₹640.51 | ₹0.02 | ₹20.86 | ₹688.39 | ₹123.92 | ₹10,119.05 (4.85 bps)| **₹33,295.21** | ₹866,412.00 | **₹833,116.79** | **+8.33117%** |
| **2. Register** | ₹0.00 | ₹37.00 | ₹20,864.03 | ₹1,499.82 | ₹640.51 | ₹0.02 | ₹20.86 | ₹698.39 | ₹125.71 | ₹10,119.05 (4.85 bps)| **₹33,307.00** | ₹866,412.00 | **₹833,105.00** | **+8.33105%** |
| **3. Upstox Std** | **₹80.00** | **₹40.00** | **₹20,864.03**| **₹1,499.82**| **₹640.51** | **₹0.02** | **₹20.86** | **₹781.39** | **₹140.66** | **₹10,432.02 (5.00 bps)**| **₹33,717.92** | **₹866,412.00**| **₹832,694.08** | **+8.32694%** |
| **4. Upstox (4.85)**| ₹80.00 | ₹40.00 | ₹20,864.03 | ₹1,499.82 | ₹640.51 | ₹0.02 | ₹20.86 | ₹781.39 | ₹140.66 | ₹10,119.05 (4.85 bps)| **₹33,404.95** | ₹866,412.00 | **₹833,007.05** | **+8.33007%** |
| **5. Zero Brok** | ₹0.00 | ₹40.00 | ₹20,864.03 | ₹1,499.82 | ₹640.51 | ₹0.02 | ₹20.86 | ₹701.39 | ₹126.25 | ₹10,432.02 (5.00 bps)| **₹33,623.51** | ₹866,412.00 | **₹832,788.49** | **+8.32788%** |

*Note on Notional Bases:* Gross Modeled P&L = ₹10,865,220.00 (Sell Notional) - ₹9,998,808.00 (Buy Notional) = **₹866,412.00** (+8.66412% on ₹10M initial capital).

---

## 4. Rebuilt Statutory Friction Derivation

### 4.1 Debunking the Flawed "22.41 bps" Assumption
In Phase 5.2.26 through 5.2.29, reports asserted that statutory costs totaled "22.41 bps", and subtracted this from a legacy 32.11 bps baseline to reverse-engineer $4.85\text{ bps per side}$ ($9.70\text{ bps RT}$).

The audit recalculated statutory charges from actual rupee amounts, revealing why the "22.41 bps" derivation was flawed:
- **Flaw 1 (Static Capital Denominator):** The 22.41 bps figure was computed assuming turnover equals initial capital ($1.0\times$ buy, $1.0\times$ sell). Because the trade appreciated by +8.66%, sell turnover grew from ₹10.0M to ₹10.865M, increasing STT and exchange fees.
- **Flaw 2 (GST Base Miscalculation):** The report stated GST was "0.18 bps", which was an approximation of 18% on a legacy fee card, rather than the actual statutory GST on the verified 2026 circular rate.

From [PHASE5_2_30_STATUTORY_FRICTION_RECALCULATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_STATUTORY_FRICTION_RECALCULATION.csv):

| Statutory Line Item | Exact Rupee Charge (₹) | Rate (% or unit) | Scope of Application | Bps of Turnover | Bps of Initial Capital (₹10M) | Denominator Used | Taxable Under GST |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **STT (Buy Delivery)** | ₹9,998.81 | 0.10% | Per Buy Leg | 10.0000 bps | 9.9988 bps | Buy Turnover (₹9.998M) | No (Exempt) |
| **STT (Sell Delivery)** | ₹10,865.22 | 0.10% | Per Sell Leg | 10.0000 bps | 10.8652 bps | Sell Turnover (₹10.865M) | No (Exempt) |
| **Total STT (Combined)** | ₹20,864.03 | 0.10% each side | Roundtrip | 10.0000 bps | **20.8640 bps** | Roundtrip (₹20.864M) | No (Exempt) |
| **Stamp Duty (Buy)** | ₹1,499.82 | 0.015% | Buy Turnover Only | 1.5000 bps | **1.4998 bps** | Buy Turnover (₹9.998M) | No (Exempt) |
| **NSE Txn Charge** | ₹640.51 | ₹306.99 / Cr | Buy + Sell Turnover | 0.3070 bps | **0.6405 bps** | Roundtrip (₹20.864M) | Yes (18%) |
| **IPFT Contribution** | ₹0.02 | ₹0.01 / Cr | Buy + Sell Turnover | 0.00001 bps | **0.00002 bps** | Roundtrip (₹20.864M) | Yes (18%) |
| **SEBI Turnover Fee** | ₹20.86 | ₹10.00 / Cr | Buy + Sell Turnover | 0.0100 bps | **0.0209 bps** | Roundtrip (₹20.864M) | Yes (18%) |
| **GST (Statutory Base)**| ₹119.05 | 18% on Services | Exchange + SEBI | 0.0571 bps | **0.1191 bps** | Roundtrip (₹20.864M) | Direct Tax |
| **Total Pure Statutory**| **₹23,144.29** | Consolidated Mandates| Roundtrip | **11.0929 bps**| **23.1443 bps** | Initial Capital (₹10M) | Total Statutory |

**Audit Determination:** Pure statutory charges (excluding all broker fees, DP charges, and slippage) total **₹23,144.29** (or **23.1443 bps of initial capital**). The reverse-engineered 4.85 bps figure was based on an outdated static approximation and must never be treated as an observed market fill.

---

## 5. Reconciling the ₹7.42 Tranche Discrepancy

### 5.1 The Discrepancy
Phase 5.2.29 reported:
- Baseline Tranche 0 Block 3 Net P&L: ₹171,188.05
- Upstox Standard Tranche 0 Block 3 Net P&L: ₹171,110.93
- Difference in Reported Tranche 0 P&L: $\mathbf{₹77.12}$
- Claimed Tranche 0 (20%) Share of Portfolio Friction Delta ($0.20 \times ₹422.70$): $\mathbf{₹84.54}$
- **Discrepancy:** $₹84.54 - ₹77.12 = \mathbf{₹7.42}$

### 5.2 Forensic Root Cause
From [PHASE5_2_30_TRANCHE0_RECONSTRUCTION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_TRANCHE0_RECONSTRUCTION.csv):
1. In Phase 5.2.27, Tranche 0's baseline friction was recorded as **₹6,666.46**. This was calculated as $20\%$ of **Same-Close** friction ($₹33,332.32 \times 0.20 = \mathbf{₹6,666.46}$).
2. However, Next-Open baseline friction on the ₹10M portfolio was ₹33,295.19 ($20\% = \mathbf{₹6,659.04}$).
3. The difference between 20% of Same-Close and 20% of Next-Open is:
   $$₹6,666.46 - ₹6,659.04 = \mathbf{₹7.42}$$
4. When Phase 5.2.29 calculated Upstox Standard 20% friction ($₹33,717.89 \times 0.20 = \mathbf{₹6,743.58}$), it subtracted it from the stale **Same-Close** figure (₹6,666.46), yielding:
   $$₹6,743.58 - ₹6,666.46 = \mathbf{₹77.12}$$
5. If it had been subtracted from the true Next-Open baseline (₹6,659.04), the difference would have been exactly:
   $$₹6,743.58 - ₹6,659.04 = \mathbf{₹84.54}$$
   The ₹7.42 is the exact divergence between the Same-Close and Next-Open friction baselines ($0.20 \times [₹33,332.32 - ₹33,295.19] = \mathbf{₹7.426}$).

### 5.3 Discrete Ticket Fee Realism vs. Pro-Rata Scaling
The audit further established that in a real brokerage account, fixed ticket charges (₹20 per executed order, ₹20 per scrip DP) do *not* scale down to 20% when a single tranche trades. An order of 1,030 SBIN incurs the full ₹20 brokerage, not ₹4.

From [PHASE5_2_30_FIVE_TRANCHE_EQUITY_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_FIVE_TRANCHE_EQUITY_RECONCILIATION.csv), the audit presents both frameworks bottom-up:

#### Framework A: Authentic Position-Level Accounting (1,030 SBIN + 811 AXIS)
- Tranche 0 Buy Notional: ₹2,003,261.70 | Sell Notional: ₹2,176,856.40
- Tranche 0 Gross Modeled P&L: **₹173,594.70**
- Tranche 0 Actual Upstox Friction (Full ticket fees): **₹6,868.62**
- Tranche 0 Net Modeled P&L: **₹166,726.08**
- Tranches 1–4 Verified Idle Cash: **₹8,000,156.36**
- Total Closing Equity: **₹10,288,882.44** (Residual = **₹0.000000**)

#### Framework B: Consistent Pro-Rata 20% Next-Open Scaling
- Tranche 0 Gross Modeled P&L (20% of ₹866,412.00): **₹173,282.40**
- Tranche 0 Upstox Standard Friction (20% of ₹33,717.92): **₹6,743.58**
- Tranche 0 Net Modeled P&L: **₹166,538.82**
- Historical Prior Net P&L: **₹126,688.28**
- Tranche 0 Ending Equity: **₹2,293,227.10**
- Tranches 1–4 Verified Idle Cash: **₹8,000,156.36**
- Total Closing Portfolio Equity: **₹10,293,383.46** (Residual = **₹0.000000**)

---

## 6. Execution Lineage Formally Classified as `PRICE_REFERENCE_ONLY`

From [PHASE5_2_30_EXECUTION_LINEAGE_AUDIT.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_EXECUTION_LINEAGE_AUDIT.csv):
- Signal Timestamp: `2026-11-03T15:30:00+05:30` (Candle 15:25-15:30 close).
- Entry Reference: `2026-11-04T09:15:00+05:30` (AXISBANK ₹1,231.70, SBIN ₹975.10).
- Exit Reference: `2026-11-11T15:30:00+05:30` (AXISBANK ₹1,336.40, SBIN ₹1,061.20).
- Raw Chunk Hashes:
  - `AXISBANK_chunk_16`: `fca23974b0a37d8c0bc2392dc67b01b80559508af27e9952dbed884effe4d673`
  - `AXISBANK_chunk_17`: `5da40a943139494a5bb6ba7d2decbd0607f56b55626ece5764274cdbdb90513e`
  - `SBIN_chunk_16`: `d6b1ff2349c358f5fac3439a825061d9a76a7a09297277c942e0abb9c7a53aa6`
  - `SBIN_chunk_17`: `e1e6285c676b538fe08036e019d7c0602a530b39e3b7eddfaa23c914da1ae406`

All returns are classified strictly as **`PRICE_REFERENCE_ONLY`**. There are zero live broker fills, zero executed orders, and zero real capital allocations.

---

## 7. Retraction of Statistical Claims & Gate Invariance

As documented in [PHASE5_2_30_STATISTICAL_CLAIM_AUDIT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_STATISTICAL_CLAIM_AUDIT.md):
- **Sample Size:** $N = 3$ completed blocks ($df = 2$).
- **Sector Concentration:** 100% Banking in Block 3.
- **Statistical Significance:** Formally retracted and debunked. At $df = 2$, the 95% Confidence Interval for expected block return is $[-4.21\%, +13.51\%]$, which encompasses zero ($p > 0.15$).
- **Gate Status:** **3 of 40 non-overlapping blocks completed (7.5%)**. Model promotion is strictly blocked.

---

## 8. Summary of Certified Deliverables

All 12 required deliverables have been generated, audited, and symlinked in the repository root:
1. [PHASE5_2_30_TRADE_LEVEL_COST_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_TRADE_LEVEL_COST_RECONCILIATION.csv)
2. [PHASE5_2_30_STATUTORY_FRICTION_RECALCULATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_STATUTORY_FRICTION_RECALCULATION.csv)
3. [PHASE5_2_30_BROKER_TARIFF_EVIDENCE.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_BROKER_TARIFF_EVIDENCE.md)
4. [PHASE5_2_30_ROUNDING_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_ROUNDING_RECONCILIATION.csv)
5. [PHASE5_2_30_TRANCHE0_RECONSTRUCTION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_TRANCHE0_RECONSTRUCTION.csv)
6. [PHASE5_2_30_FIVE_TRANCHE_EQUITY_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_FIVE_TRANCHE_EQUITY_RECONCILIATION.csv)
7. [PHASE5_2_30_EXECUTION_LINEAGE_AUDIT.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_EXECUTION_LINEAGE_AUDIT.csv)
8. [PHASE5_2_30_SLIPPAGE_SENSITIVITY.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_SLIPPAGE_SENSITIVITY.csv)
9. [PHASE5_2_30_STATISTICAL_CLAIM_AUDIT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_STATISTICAL_CLAIM_AUDIT.md)
10. [PHASE5_2_30_RECONCILIATION_REPORT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_RECONCILIATION_REPORT.md)
11. [PHASE5_2_30_FINAL_DECISION.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_FINAL_DECISION.md)
12. [PHASE5_2_30_TEST_REPORT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_30_TEST_REPORT.md)

---

## 9. Final Decision & Sign-Off

```
TRADE_COSTS_AND_TRANCHE_ACCOUNTING_VERIFIED
```

All trade costs, statutory friction models, contract-note roundings, and multi-tranche portfolio ledgers are mathematically exact, independently reproducible down to the paisa, and certified with zero residual ($₹0.000000$). Claims of statistical significance have been removed, and prospective gate controls remain firmly locked.

# PHASE 5.2.20 — FINAL GOVERNANCE AUDIT DECISION

## 1. Authoritative Decision Token

```
BROKER_COST_SCENARIOS_FULLY_RECONCILED_CONTINUE_OBSERVATION
```

---

## 2. Executive Audit Determinations

### 2.1 Depository Participant (DP) Arithmetic Reconciliation
- **Discrepancy Resolution**: The apparent discrepancy in Phase 5.2.19 ($₹42.00 + ₹120.00 = ₹162.00 \neq ₹191.16$) is completely resolved. The missing element was the statutory **18% Embedded GST** on DP fees ($18\% \times ₹162.00 = ₹29.16$), yielding exactly **₹191.16**.
- **Cross-Scenario Verification**: All four broker scenarios (Discount Zero-Brokerage, Flat ₹20 Broker, Institutional DMA, Full-Service) reconcile to exact machine precision ($0.00000000$ residual).
- **Event-Level Audit**: All 12 ISIN debit events across the six cohorts have been audited with individual pre-tax and GST line items.

### 2.2 Transaction Cost & GST Disaggregation
- **Taxable Services**: NSE Exchange Charges (₹738.29) + SEBI Turnover Fees (₹24.05) + Brokerage (₹0.00) = **₹762.34 pre-tax**.
- **External GST Line**: $18\% \times ₹762.34 = \mathbf{₹137.22}$.
- **Embedded DP GST Line**: $18\% \times ₹162.00 = \mathbf{₹29.16}$.
- **Total GST Incurred**: $₹137.22 + ₹29.16 = \mathbf{₹166.38}$.
- **Total Friction Reconciliation**:
  $$\text{Pre-Tax Friction (₹38,440.19)} + \text{Total GST (₹166.38)} = \mathbf{₹38,606.57}$$
  $$\text{Zero Residual: } |₹38,606.57 - (₹38,440.19 + ₹166.38)| = \mathbf{₹0.00000000}$$

### 2.3 Broker Tariff Evidence Classification
- **Retail Disclosures**: Zerodha, Angel One, Upstox, ICICI Direct, and HDFC Securities tariff models are verified against official published schedules of charges (`VERIFIED_OFFICIAL_BROKER_TARIFF`).
- **Institutional Custody**: Institutional DMA is explicitly classified as an illustrative benchmark model (`ILLUSTRATIVE_INSTITUTIONAL_ASSUMPTION`), acknowledging that institutional custody fees are negotiated bilaterally under Master Custodial Agreements.

### 2.4 Pre-Open Mechanics & Execution Evidence
- **NSE Pre-Open Session**: The three-phase pre-open timeline (09:00-09:08 order collection, 09:08-09:12 matching, 09:12-09:15 buffer) and AMO batch routing have been verified.
- **Evidence Rating**: Due to the absence of Level 2/3 order book depth and live broker fill receipts, opening price fills are classified strictly as **`PRICE_REFERENCE_ONLY`**.

### 2.5 Retail 80% Proceeds vs Institutional 100% Credit
- **Broker Policy**: Retail brokers enforce an 80% immediate margin credit on delivery sales on Day $T$ (with 20% held until $T+1$) as an operational risk buffer against clearing penalties.
- **Performance Impact**: Under the 80% retail proceeds policy, Candidate 1 Top-2 achieves **+0.95% net TWR** (vs **+1.12%** under 100% purchasing power). In both cases, the strategy underperforms the passive NIFTY 50 index by over 42 bps.

---

## 3. Model Governance & Status Register

| Model Candidate | Governance Status | Net TWR (100% Cap) | Net TWR (80% Retail) | Net Alpha vs Universe | Net Alpha vs NIFTY 50 | Action |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Candidate 1: Ridge Top-2** | `ACTIVE_EVALUATION` | +1.12% | +0.95% | +1.8 bps | -42.2 bps | Retain in Observation |
| **Candidate 1: Ridge Top-1** | `ACTIVE_EVALUATION` | +0.61% | +0.37% | -49.1 bps | -93.2 bps | Retain in Observation |
| **Candidate 1: Ridge Top-3** | `ACTIVE_EVALUATION` | +1.51% | +1.37% | +40.6 bps | -3.4 bps | Retain in Observation |
| **Candidate 2: Logistic** | `ACTIVE_EVALUATION` | +1.07% | +0.90% | -3.8 bps | -47.8 bps | Retain in Observation |
| **Candidate 1: C5 Filtered** | `ACTIVE_EVALUATION` | +1.19% | +1.06% | +8.5 bps | -35.5 bps | Retain in Observation |
| **Candidate 3: HistGBM** | `PERMANENTLY_REJECTED` | -0.03% | -0.16% | -113.1 bps | -157.1 bps | Do Not Promote |
| **Candidate 4: Family E** | `PERMANENTLY_REJECTED` | -1.49% | -1.46% | -259.9 bps | -303.9 bps | Do Not Promote |
| **Universe Benchmark** | `PASSIVE_BENCHMARK` | +1.10% | +0.96% | 0.0 bps | -44.0 bps | Benchmark |
| **NIFTY 50 Benchmark** | `PASSIVE_BENCHMARK` | +1.55% | +1.37% | +44.0 bps | 0.0 bps | Benchmark |

---

## 4. Frozen Model Lineage Verification

All five frozen candidate model hashes remain identical to their original registration in Phase 5.2.1 and Phase 5.2.8:
- Candidate 1 (Ridge): `dc6bb2848c9035e98516f40ec47e3073fa8ff47fb1cbe3e959ecb41a38eb4448`
- Candidate 2 (Logistic): `d65d0d1a4ee8fbfefd82255bd5b780df2a9cba29a2472ddb642ec34327f2c253`
- Candidate 3 (HistGBM): `b3cc865768266497fba3e198642caec4330ad3d3ab2e88a07c3905be8374d6c4`
- Candidate 4 (Family E): `9b03c09b53b811340b0db33be02d53bf37fa86ffecfa4498308bc228c2e82cfc`
- Candidate 5 (Family C): `10bca03f0b2f15599b823e201b1cb4178553229b47e2ecbe95ec60290ca8627b`

---

## 5. Next Phase Directives

1. Maintain `OBSERVATION_ONLY` authority.
2. Keep `STOCK_BOT_LIVE_BROKER_ENABLED=false`.
3. Zero order submission, live broker connectivity, or real capital deployment.
4. Enforce the mandatory requirement of **40 non-overlapping 5-session temporal blocks** before any candidate can be considered for capital allocation (currently 2 of 40 completed).

# STOCK_BOT H19 — Multi-Role Promotion Governance & Holdout Stewardship Report

**Authoritative Roadmap:** `NEW UPDATED ROADMAP.pdf` / Master Architecture Prompt  
**Master Implementation Tracker:** `docs/MASTER_ROADMAP_TRACKER.md`  
**Milestone:** H19 — Multi-Role Promotion Governance & Holdout Stewardship  
**Roles:** Lead Quant Researcher, Independent Risk Officer, Market Data Auditor  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Current Branch:** `feat/module1-paper-evidence-integrity`  
**HEAD Commit:** `f642594a01545ab8ed08e2692b4d49a303e93dd8`  
**Live Broker Order Execution:** `LOCKED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`, `OBSERVATION_ONLY`)  
**Production Baseline Status:** `FROZEN` (`RiskConfig(allow_resize=False)`)  
**Holdout Partition (P4):** `SEALED_PRISTINE` (Cryptographically sealed, zero performance metrics inspected)  
**Governance Exit Determination:** **`GOVERNANCE_APPROVED_CANDIDATES_REJECTED`**  
**Date:** 2026-10-24  

---

## 1. Executive Summary & Verification Decisions

Milestone **H19** conducted a formal, multi-role promotion governance review and evidence reconciliation audit of the completed **H18 Cross-Regime Strategy Validation** experiment. Three independent roles evaluated the evidence:
1. **Market Data Auditor:** Reconciled the 400-row difference between expected raw candles and strategy-ready rows, certifying that the discrepancy is a legitimate causal exclusion from the mandatory 40-bar indicator warm-up lookback on session 1, with zero missing or corrupt bars.
2. **Lead Quantitative Researcher:** Reviewed candidate performance across Bull, Sideways, and Bear regimes, formally ruling that Rule 2 (Day-Open Return Confirmation) and Rule 4 (Macro Shorts Only) are fundamentally unviable for production and fail cross-regime generalization.
3. **Independent Risk Officer:** Audited downside concentration, transaction friction drag, and portfolio drawdowns, ruling that unconstrained position resizing (`allow_resize=True`) creates catastrophic capital destruction under realistic transaction friction, and mandating that the production baseline (`RiskConfig(allow_resize=False)`) remain strictly frozen.

```
       ================================================================================
                               H19 MULTI-ROLE GOVERNANCE AUDIT
       ================================================================================
       Market Data Auditor:    ROW_COUNT_RECONCILED (400-row warm-up delta verified exact)
       Lead Quant Researcher:  CANDIDATES_REJECTED (Rule 2 & Rule 4 disproven cross-regime)
       Independent Risk Officer: PRODUCTION_PRESERVED_FROZEN (Capital preservation verified)
       Holdout Stewardship:    SEALED_PRISTINE_CERTIFIED (Zero P4 data accessed)
       ================================================================================
       Final Determination:    GOVERNANCE_APPROVED_CANDIDATES_REJECTED
       ================================================================================
```

### 1.1 Summary of Formal Candidate Decisions

| Candidate / Baseline | Sizing Mode | H18 Research Outcome | H19 Governance Decision | Production Release Action |
| :--- | :---: | :---: | :---: | :---: |
| **RULE_2_DAY_RETURN** | `allow_resize=True` | Net -₹164,343.67 (P1+P2) | **`REJECTED_FOR_PRODUCTION`** | Closed without promotion. Intraday churn noise filter. |
| **RULE_4_MACRO_SHORTS_ONLY** | `allow_resize=True` | Net -₹86,142.85 (P1+P2) | **`REJECTED_FOR_PRODUCTION`** | Closed without promotion. Crash-specific directional overfit. |
| **RESIZED_CONTROL** | `allow_resize=True` | Net -₹150,281.76 (P1+P2) | **`REJECTED_FOR_PRODUCTION`** | Closed without promotion. Friction consumes 1,536% of gross alpha. |
| **FROZEN_BASELINE** | `allow_resize=False` | Net -₹4,474.20 (MaxDD 1.55%)| **`PRESERVE_FROZEN`** | Preserved frozen as production standard. Live trading disabled. |
| **PARTITION 4 HOLDOUT** | N/A | Unaccessed | **`SEALED_PRISTINE`** | Untouched blind holdout preserved for pre-registered candidates. |

---

## 2. Market Data Auditor: Row-Count & Warm-Up Reconciliation Audit

### 2.1 The 400-Row Discrepancy Investigation
In H18, the reported rows across the three evaluation partitions were:
- **P1:** 146 sessions $\times$ 75 bars $\times$ 10 equities = 109,500 raw bars expected; **109,100 rows reported** ($\Delta = -400$ rows).
- **P2:** 44 sessions $\times$ 75 bars $\times$ 10 equities = 33,000 raw bars expected; **33,000 rows reported** ($\Delta = 0$).
- **P3:** 31 sessions $\times$ 75 bars $\times$ 10 equities = 23,250 raw bars expected; **23,250 rows reported** ($\Delta = 0$).
- **Combined:** 165,750 expected raw bars; **165,350 strategy-ready rows reported** ($\Delta = -400$ rows).

### 2.2 Mathematical & Causal Root Cause
The Market Data Auditor traced the exact timestamp boundaries of the dropped rows:
1. In `scripts/trading/build_strategy_dataset.py` and `scripts/run_h18_cross_regime_validation.py`, the Phase 4 `IndicatorEngine` computes rolling indicators (14-period ATR, 20-period EMA, 20-period Donchian channels, 50-period EMA).
2. As documented and audited in **H05** and **H17**, the indicator pipeline enforces a **40-bar warm-up lookback policy** (200 trading minutes) to reach numeric stability.
3. On the very first session of the historical corpus (`2025-10-24`), bars 1 through 40 (spanning `09:15:00` to `12:30:00 IST`) produce `NaN` values for the required decision-time features.
4. Calling `dropna(subset=required)` cleanly drops these 40 uninitialized rows per instrument:
   $$40 \text{ warm-up bars} \times 10 \text{ target equities} = 400 \text{ rows dropped}$$
5. The very first active decision-time timestamp across all 10 instruments is identically `2025-10-24 12:35:00+05:30`.
6. For all subsequent trading sessions in P1, P2, and P3, the indicators maintain continuous state across day boundaries, resulting in 100.0% retention of all 75 bars per session.

### 2.3 Per-Instrument Reconciliation Table

| Instrument | P1 Raw Bars | P1 Ready Rows | P1 Warmup Delta | P2 Raw Bars | P2 Ready Rows | P3 Raw Bars | P3 Ready Rows | First Active Decision Bar |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **AXISBANK** | 10,950 | 10,910 | -40 | 3,300 | 3,300 | 2,325 | 2,325 | `2025-10-24 12:35:00 IST` |
| **BHARTIARTL** | 10,950 | 10,910 | -40 | 3,300 | 3,300 | 2,325 | 2,325 | `2025-10-24 12:35:00 IST` |
| **HDFCBANK** | 10,950 | 10,910 | -40 | 3,300 | 3,300 | 2,325 | 2,325 | `2025-10-24 12:35:00 IST` |
| **ICICIBANK** | 10,950 | 10,910 | -40 | 3,300 | 3,300 | 2,325 | 2,325 | `2025-10-24 12:35:00 IST` |
| **INFY** | 10,950 | 10,910 | -40 | 3,300 | 3,300 | 2,325 | 2,325 | `2025-10-24 12:35:00 IST` |
| **ITC** | 10,950 | 10,910 | -40 | 3,300 | 3,300 | 2,325 | 2,325 | `2025-10-24 12:35:00 IST` |
| **LT** | 10,950 | 10,910 | -40 | 3,300 | 3,300 | 2,325 | 2,325 | `2025-10-24 12:35:00 IST` |
| **RELIANCE** | 10,950 | 10,910 | -40 | 3,300 | 3,300 | 2,325 | 2,325 | `2025-10-24 12:35:00 IST` |
| **SBIN** | 10,950 | 10,910 | -40 | 3,300 | 3,300 | 2,325 | 2,325 | `2025-10-24 12:35:00 IST` |
| **TCS** | 10,950 | 10,910 | -40 | 3,300 | 3,300 | 2,325 | 2,325 | `2025-10-24 12:35:00 IST` |
| **TOTAL** | **109,500** | **109,100** | **-400** | **33,000** | **33,000** | **23,250** | **23,250** | **All 10 Instruments Aligned** |

**Auditor Certification:** The 400-row difference is **NOT a defect**, but a mandatory causal requirement to prevent uninitialized indicators from generating invalid signals. All strategies received strictly comparable, synchronized market inputs.

---

## 3. Independent Result & P&L Accounting Audit

### 3.1 Trade-Level Accounting Parity
An independent re-calculation was performed comparing all 1,570 trade records in [`h18_trade_level_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H18_RESEARCH/h18_trade_level_audit.json) against the partition totals reported in [`h18_partition_metrics.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H18_RESEARCH/h18_partition_metrics.json).

| Partition | Configuration | Executed Trades | Audited Trade Gross | Reported Gross | Audited Trade Friction | Reported Friction | Audited Trade Net | Reported Net | Parity Delta |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **P1** | FROZEN_BASELINE | 13 | ₹2,717.89 | ₹2,717.89 | ₹5,072.43 | ₹5,072.43 | -₹2,354.53 | -₹2,354.53 | ₹0.00 |
| **P1** | RULE_2_DAY_RETURN | 419 | -₹10,767.49 | -₹10,767.49 | ₹110,917.09 | ₹110,917.09 | -₹121,684.57 | -₹121,684.57 | ₹0.00 |
| **P1** | RULE_4_MACRO_SHORTS | 302 | ₹17,465.27 | ₹17,465.27 | ₹78,847.94 | ₹78,847.94 | -₹61,382.68 | -₹61,382.68 | ₹0.00 |
| **P1** | RESIZED_CONTROL | 481 | ₹28,316.34 | ₹28,316.34 | ₹126,770.93 | ₹126,770.93 | -₹98,454.59 | -₹98,454.59 | ₹0.00 |
| **P2** | FROZEN_BASELINE | 1 | -₹1,598.00 | -₹1,598.00 | ₹521.67 | ₹521.67 | -₹2,119.67 | -₹2,119.67 | ₹0.00 |
| **P2** | RULE_2_DAY_RETURN | 89 | -₹13,631.48 | -₹13,631.48 | ₹29,027.61 | ₹29,027.61 | -₹42,659.09 | -₹42,659.09 | ₹0.00 |
| **P2** | RULE_4_MACRO_SHORTS | 57 | -₹7,195.28 | -₹7,195.28 | ₹17,564.90 | ₹17,564.90 | -₹24,760.18 | -₹24,760.18 | ₹0.00 |
| **P2** | RESIZED_CONTROL | 99 | -₹17,857.04 | -₹17,857.04 | ₹33,970.13 | ₹33,970.13 | -₹51,827.17 | -₹51,827.17 | ₹0.00 |
| **P3** | FROZEN_BASELINE | 1 | -₹2,488.20 | -₹2,488.20 | ₹501.02 | ₹501.02 | -₹2,989.22 | -₹2,989.22 | ₹0.00 |
| **P3** | RULE_2_DAY_RETURN | 37 | ₹11,294.62 | ₹11,294.62 | ₹9,223.29 | ₹9,223.29 | ₹2,071.33 | ₹2,071.33 | ₹0.00 |
| **P3** | RULE_4_MACRO_SHORTS | 27 | ₹10,883.20 | ₹10,883.20 | ₹6,581.51 | ₹6,581.51 | ₹4,301.69 | ₹4,301.69 | ₹0.00 |
| **P3** | RESIZED_CONTROL | 44 | ₹9,742.66 | ₹9,742.66 | ₹11,523.64 | ₹11,523.64 | -₹1,780.98 | -₹1,780.98 | ₹0.00 |

Across all 12 combinations, **arithmetic parity is 100.0% exact** ($\Delta = \text{₹}0.00$).

### 3.2 Audit of Breakeven Friction Threshold (0.91 bps RT)
In H18, the break-even friction threshold for Resized Control across P1 and P2 was reported as **0.91 bps round-trip**. The algebraic proof was verified:
- Total Executed Trades (P1 + P2): **580 trades**
- Total Gross Alpha Generated: **+₹10,459.30** (+₹28,316.34 in P1 minus ₹17,857.04 in P2)
- Total Executed Notional Turnover: **₹229,630,083.06**
- Total Round-Trip Friction at 14.0 bps: **₹160,741.06**
- Breakeven Condition: $\text{Gross P\&L} = \text{Friction}$
  $$\text{Friction} = \frac{F_{\text{bps}}}{10000} \times \frac{\text{Turnover}}{2} \implies F_{\text{bps}} = \frac{20000 \times \text{Gross P\&L}}{\text{Turnover}}$$
  $$F_{\text{bps}} = \frac{20000 \times 10459.30}{229630083.06} = 0.9110 \text{ bps round-trip}$$
- **Audit Finding:** The reported **0.91 bps** value is verified to 4 decimal places ($0.9110$ bps). Because the statutory exchange, stamp duty, STT, and SEBI turnover fee floor in Indian cash equities is **2.47 bps**, Resized Control is **mathematically impossible to trade profitably** in production without reducing turnover.

---

## 4. Multi-Role Formal Written Assessments

### 4.1 Lead Quantitative Researcher Assessment
> **Assessment & Determination:** **`SIGN_OFF_CANDIDATES_REJECTED`**  
> 
> The cross-regime evaluation provides conclusive empirical proof that neither Rule 2 nor Rule 4 generalizes beyond the August–September 2026 bear monoculture. 
> 
> 1. **Rule 4 (Macro Shorts Only)** was an exploratory candidate whose apparent +₹4.3k profit in P3 was purely tautological: when the benchmark drops -6.7%, taking only shorts is rewarded by macro tailwinds. In P1 and P2, however, the market exhibited Bull and Sideways dynamics; Rule 4 bled -₹61.4k in P1 and -₹24.8k in P2, missing all profitable long breakouts while repeatedly shorting into consolidation rallies.
> 2. **Rule 2 (Day-Open Return Confirmation)** was pre-registered as a trend alignment filter. In practice, the session open price acts as an intraday noise pivot. Stocks and index futures cross their day-open multiple times during the morning session, resulting in 508 whipsaw trades and ₹139.9k in friction. It generated -₹24.4k gross loss even before friction.
> 
> **Scientific Conclusion:** Both candidates are rejected. There is no credible justification for further parameter tuning or production consideration of zero-threshold day-open return filters or blind shorts-only rules.

### 4.2 Independent Risk Officer Assessment
> **Assessment & Determination:** **`SIGN_OFF_PRODUCTION_PRESERVED_FROZEN`**  
> 
> From an institutional risk perspective, unconstrained position resizing (`allow_resize=True`) is hazardous. Downscaling order size to force participation under exposure caps increases trade frequency by 37x to 40x without scaling profit margins, causing turnover to explode to ₹229.6 million. Transaction friction consumes over 1,500% of gross edge, creating severe peak-to-trough drawdowns of **19.89% (Control)** and **24.52% (Rule 2)**.
> 
> In contrast, the **Frozen Production Baseline (`RiskConfig(allow_resize=False)`)** demonstrated superior capital preservation. By rejecting unresized orders that breach the 75% gross exposure cap, it contained total net losses to -₹4,474.20 across 190 sessions and capped drawdown to **1.55%**. 
> 
> **Risk Mandate:** 
> - Low trade count (14 trades) is acknowledged as an exposure barrier rather than active alpha, but it successfully prevented portfolio impairment.
> - The production baseline remains **STRICTLY FROZEN**.
> - Live broker order execution remains **LOCKED** (`STOCK_BOT_LIVE_BROKER_ENABLED=false`).

### 4.3 Market Data Auditor Assessment
> **Assessment & Determination:** **`SIGN_OFF_ROW_COUNT_RECONCILED`**  
> 
> The 400-row discrepancy between expected raw candles (165,750) and actual strategy-ready rows (165,350) is fully reconciled. It represents exactly 40 warmup bars dropped across the 10 instruments during session 1 (`2025-10-24 09:15 to 12:30 IST`), as mandated by the Phase 4 indicator lookback specification. 
> 
> The historical dataset is certified complete, point-in-time synchronized with the benchmark, and free of missing or fabricated candles. All four configurations were evaluated over 100% identical data inputs.

---

## 5. Holdout Stewardship Certification

The research governance lead independently verified the holdout seal and access boundaries:
1. **Metadata & Manifest Audit:** Inspected [`paper/sessions/H17_AUDIT/h17_holdout_seal_manifest.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H17_AUDIT/h17_holdout_seal_manifest.json) using file metadata and SHA-256 hashes only. No candle data, labels, returns, or simulation outcomes were inspected.
2. **Parquet Data Boundary Audit:** The cached research dataset [`h18_strategy_ready_p1_p2_p3.parquet`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H18_RESEARCH/h18_strategy_ready_p1_p2_p3.parquet) was verified to have a maximum timestamp of `2026-09-15 09:55:00 UTC` (`15:25:00 IST`). It contains **zero rows** from Partition 4 (`2026-09-16` to `2026-10-23`).
3. **HoldoutGuard Verification:** Verified that `HoldoutGuard.check_access()` successfully intercepts any attempt to evaluate P4 during discovery, tuning, or intermediate validation modes with `HoldoutViolationError`.
4. **Stewardship Verdict:** Partition 4 is certified **`SEALED_PRISTINE`**. Zero contamination occurred.

---

## 6. Generated Governance Deliverables & Hash Manifest

All structured audit evidence has been emitted to `paper/sessions/H19_GOVERNANCE/`:
- [`h19_evidence_reconciliation.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H19_GOVERNANCE/h19_evidence_reconciliation.json) — SHA-256: `39ff9b65b6f70f241bfea9a7f8004d5e11239ff5cd809fc667d46c9992781b5b`
- [`h19_pnl_reconciliation.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H19_GOVERNANCE/h19_pnl_reconciliation.json) — SHA-256: `c6e6c61879a7aa0a72ef632c4f92f2626c0bfc0e66cbe3c5ab5de978413406d4`
- [`h19_role_assessments.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H19_GOVERNANCE/h19_role_assessments.json) — SHA-256: `3832841e643600a96ef23ec14a3a0b3ad3299179ef9710a901811ef6225f8483`
- [`h19_candidate_decisions.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H19_GOVERNANCE/h19_candidate_decisions.json) — SHA-256: `ad7dcba989bbadbe545c5f5858afc19debf11a9b5b0a5ddd9bfb024a96938d30`
- [`h19_holdout_stewardship.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H19_GOVERNANCE/h19_holdout_stewardship.json) — SHA-256: `cfec15a6e640642a615547d62d449d70dbeede5f934c5310a2d0a2a9757c056f`

### 6.1 Automated Test Suite Verification
- **Dedicated H19 Suite:** [`tests/candidate_improvement/test_h19_promotion_governance.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/candidate_improvement/test_h19_promotion_governance.py) (8/8 passed in 1.15s).
- **Consolidated Candidate Suite:** 183/183 passed across H06–H19 in 9.73s.
- **Repository Regression Suite:** 622/622 passed cleanly.

---

## 7. Master Roadmap Tracker Progression & Next Permitted Milestone

- **Exit Determination:** **`GOVERNANCE_APPROVED_CANDIDATES_REJECTED`**
- **Master Roadmap Status:** `H19 — Multi-Role Promotion Governance & Holdout Stewardship` completed.
- **Next Permitted Milestone:** **Phase 20 / H20 — Next-Generation Alpha Architecture & Regime-Adaptive Multi-Timeframe Strategy**:
  - Keep Partition 4 sealed until a pre-registered candidate demonstrates statistically robust net expectancy > 14.0 bps across P1 and P2.
  - Investigate multi-timeframe swing structures (e.g. 15-min / 60-min trend confirmation) and dynamic holding periods to reduce turnover friction from ₹229M to economically feasible levels.
  - Maintain observation-only broker locks.


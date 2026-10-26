# STOCK_BOT H25 — Comprehensive Research-Program Decision Review & Research Baseline Closure

**Roles:** Quant Research Lead, Independent Risk Officer, Data Integrity Auditor  
**Date:** 2026-10-26  
**Status:** `RESEARCH_PROGRAM_REVIEW_COMPLETE_BASELINE_FROZEN`  
**Governance Verdict:** `ALL_CANDIDATES_FALSIFIED_BASELINE_PRESERVED_FROZEN`  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Modes & Invariants:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` | `OBSERVATION_ONLY` | Production Baseline Frozen (`RiskConfig(allow_resize=False)`) | Partition 4 Holdout `SEALED_PRISTINE`

---

## 1. Executive Governance Summary

Milestone **H25** delivers the formal, evidence-backed culmination and governance closure of the four-hypothesis research program (hypotheses **H-R1** through **H-R4**, evaluated in milestones **H21** through **H24**) on **Partition 1 Discovery** (146 trading sessions, 10 liquid NSE equities, 109,100 strategy-ready rows, `2025-10-24` to `2026-05-29`).

All four pre-registered hypotheses failed their pre-declared falsification criteria due to the dominating impact of statutory and retail transaction friction (14.0 bps round-trip friction):
1. **H21 (`H-R1_MULTI_TIMEFRAME_TREND`)**: **`FALSIFIED`** (Net P&L: **$-₹113,381.40$**, Net Expectancy: **$-6.86$ bps** of turnover).
2. **H22 (`H-R2_DYNAMIC_VOLATILITY_TRAILING_STOP`)**: **`FALSIFIED`** (Net P&L: **$-₹41,125.36$**, Net Profit Factor: **$0.7718$** vs target $\ge 1.15$).
3. **H23 (`H-R3_REGIME_ADAPTIVE_ASYMMETRIC_EXPOSURE`)**: **`FALSIFIED`** (Net P&L: **$-₹4,442.83$**, Net Profit Factor: **$0.8323$**, failing positive net economics requirement despite an Information Ratio of $+6.0391$).
4. **H24 (`H-R4_SPREAD_AWARE_HIGH_BETA_SELECTION`)**: **`FALSIFIED`** (Net P&L: **$-₹113,013.97$**, Breakeven Friction: **$0.27$ bps RT** vs statutory floor of $2.47$ bps RT).

### Formal Governance Ruling:
- **Zero Candidates Promoted**: No experimental strategy, parameter set, or rule variant from H21–H24 is authorized for deployment or progression to out-of-sample holdouts.
- **Production Baseline Frozen**: The production baseline configuration (`FROZEN_BASELINE_V1`, `RiskConfig(allow_resize=False)`) is preserved frozen in the production environment.
- **Holdout Partition 4 Certified Sealed**: Partition 4 (`2026-09-16` to `2026-10-24`, 26 sessions, 19,500 candles across 10 instruments) remains strictly sealed, untouched, and uninspected (`SEALED_PRISTINE`).

---

## 2. Research Hypothesis Synthesis & Comparative Audit (H21–H24)

Across the four hypotheses, 22 distinct configuration variants and ablations were evaluated on Partition 1 Discovery under standardized execution assumptions:
- **Turnover Friction**: 14.0 bps round-trip (2.0 bps fee per side + 5.0 bps slippage per side).
- **Statutory Cost Floor**: 2.47 bps round-trip non-negotiable floor in NSE cash equity (STT, exchange turnover fees, SEBI charges, stamp duty, GST).
- **Data Integrity**: Point-in-time causal inputs; zero future lookahead bias.

### Master Empirical Comparison Table (Partition 1 Discovery)

| Milestone & Candidate ID | Hypothesis Focus | Executed Trades | Gross P&L (₹) | Transaction Friction (₹) | Net P&L (₹) | Net PF | Breakeven Friction | Formal Decision |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **`FROZEN_BASELINE`** | Baseline Control (`allow_resize=False`) | 13 | +₹2,717.89 | ₹5,072.43 | **-₹2,354.53** | 0.810 | 3.75 bps | **`PRESERVE_FROZEN`** |
| **`RESIZED_CONTROL`** | Unfiltered Control (`allow_resize=True`) | 481 | +₹28,316.34 | ₹126,770.93 | **-₹98,454.59** | 0.462 | 1.56 bps | **`REJECTED`** |
| **H21 V1** (`PRICE_EMA20`) | 15m & 60m Trend Confirmation | 383 | +₹2,242.80 | ₹115,624.20 | **-₹113,381.40** | 0.350 | 0.14 bps | **`FALSIFIED`** |
| **H21 V2** (`DUAL_EMA_9_21`) | 15m & 60m Dual EMA Confirmation | 345 | +₹10,434.16 | ₹109,162.24 | **-₹98,728.08** | 0.395 | 0.67 bps | **`FALSIFIED`** |
| **H21 V3** (`EMA_STRUCTURE`) | Hourly Structure Alignment | 384 | +₹11,464.94 | ₹116,348.83 | **-₹104,883.89** | 0.380 | 0.69 bps | **`FALSIFIED`** |
| **H22 V1** (`TRAIL_2_5_ATR`) | Dynamic ATR Trailing Stop (Full Day) | 369 | +₹65,943.80 | ₹107,069.16 | **-₹41,125.36** | 0.772 | 4.31 bps | **`FALSIFIED`** |
| **H22 V2** (`TRAIL_2_0_ATR`) | Tighter ATR Trailing Stop | 382 | +₹92,661.32 | ₹114,539.31 | **-₹21,877.99** | 0.874 | 5.66 bps | **`FALSIFIED`** |
| **H22 V3** (`TRAIL_3_0_ATR`) | Looser ATR Trailing Stop | 345 | +₹87,193.38 | ₹102,182.36 | **-₹14,988.98** | 0.915 | 5.97 bps | **`FALSIFIED`** |
| **H22 V4** (`TRAIL_60M_CAP`) | Trailing Stop with 60m Time Cutoff | 412 | +₹33,262.85 | ₹127,696.52 | **-₹94,433.67** | 0.490 | 1.82 bps | **`FALSIFIED`** |
| **H23 V1** (`STRICT_GATING`) | Macro Bull/Bear Regime Directional Filter | 86 | +₹17,600.80 | ₹22,043.64 | **-₹4,442.83** | 0.832 | 5.59 bps | **`FALSIFIED`** |
| **H23 V2** (`TREND_TRANS`) | Trend + Transitional Gating | 155 | +₹27,793.71 | ₹38,983.51 | **-₹11,189.80** | 0.768 | 4.99 bps | **`FALSIFIED`** |
| **H23 V3** (`PERM_SIDEWAYS`)| Sideways Regime Permissive Trading | 280 | +₹16,690.55 | ₹77,874.54 | **-₹61,183.99** | 0.438 | 1.50 bps | **`FALSIFIED`** |
| **H24 V1** (`VOL_RVOL_EXP`) | ATR / Price >= 0.15% & RVOL >= 1.20 | 418 | +₹4,512.47 | ₹117,526.44 | **-₹113,013.97** | 0.354 | 0.27 bps | **`FALSIFIED`** |
| **H24 V2** (`TRAILING_BETA`)| Top-5 Trailing Beta Universe | 335 | +₹17,201.59 | ₹104,628.84 | **-₹87,427.26** | 0.428 | 1.15 bps | **`FALSIFIED`** |
| **H24 V3** (`TRAILING_VOL`) | Top-5 Trailing Volatility Universe | 345 | +₹1,953.45 | ₹102,371.87 | **-₹100,418.42** | 0.350 | 0.13 bps | **`FALSIFIED`** |

---

## 3. Detailed Hypothesis Breakdown

### 3.1 Hypothesis H-R1 (Milestone H21 — Multi-Timeframe Trend)
- **Concept:** Confirming 5m breakout entries with completed 15m and 60m trend indicators would eliminate counter-trend whipsaws and raise net expectancy $\ge +15.0$ bps.
- **Result:** Gross alpha collapsed by $92.1\%$ (from $+₹28.3\text{k}$ to $+₹2.2\text{k}$). Net P&L worsened to $-₹113,381.40$ ($-6.86$ bps net expectancy).
- **Core Diagnosis:** Higher-timeframe indicators introduce substantial phase lag (15–60 minutes). In Indian equity cash markets, by the time hourly moving averages confirm a trend, intraday momentum is near exhaustion, causing adverse selection (buying local tops and shorting local bottoms into major support).
- **Decision:** **`FALSIFIED`**; closed without promotion.

### 3.2 Hypothesis H-R2 (Milestone H22 — Dynamic Trailing Stop)
- **Concept:** Replacing fixed 1.5R profit targets with ATR-normalized dynamic trailing stops and extending holding horizons to full intraday would let momentum winners run and achieve Net Profit Factor $\ge 1.35$.
- **Result:** Successfully doubled holding duration from 44.3m to 91.4m ($+106.3\%$) and expanded gross alpha from $+₹28.3\text{k}$ to $+₹65.9\text{k}$ ($+132.9\%$) in V1 and $+₹92.7\text{k}$ in V2. However, retail friction (₹107k–₹114k) exceeded returns, leaving net P&L negative at $-₹41,125.36$ (Net PF: 0.7718).
- **Core Diagnosis:** Horizon extension is a necessary prerequisite to capture fat-tailed intraday extensions, but trailing stops alone cannot compensate for unconditioned entry noise.
- **Decision:** **`FALSIFIED`**; closed without promotion.

### 3.3 Hypothesis H-R3 (Milestone H23 — Regime-Adaptive Directional Gating)
- **Concept:** Gating long trades to macro Bull regimes, short trades to Bear regimes, and failing closed to No Trade in Sideways/Transitional states would eliminate friction churn and achieve an Information Ratio $\ge 1.00$ with positive net P&L.
- **Result:** Eliminated $82.1\%$ of trades (86 vs 481), cut friction by $82.6\%$ (saving ₹104,727.29), turned Bull-regime net returns positive ($+₹3,470.70$), reduced total net loss by $95.5\%$ ($-₹4,442.83$ vs $-₹98,454.59$), and delivered an Information Ratio of **$+6.0391$**. However, total net economics remained negative ($-₹4,442.83$, Net PF: 0.8323).
- **Core Diagnosis:** Directional regime gating is the single most effective risk filter discovered in STOCK_BOT. However, Bear-market short signals suffered friction drag during intraday counter-trend short-covering rallies, failing the non-negotiable positive net economics requirement.
- **Decision:** **`FALSIFIED`**; closed without promotion.

### 3.4 Hypothesis H-R4 (Milestone H24 — Spread-Aware Universe Selection)
- **Concept:** Point-in-time instrument selection based on volatility and relative volume expansion proxies would overcome transaction friction and achieve breakeven rates $\ge 5.0$ bps RT.
- **Result:** Genuine bid-ask quotes were audited as $100\%$ unavailable in 5m data (conducted strictly as proxy research). All proxy filters collapsed gross alpha (Primary V1 dropped $84.1\%$ to $+₹4,512.47$), worsening net loss to $-₹113,013.97$ with a breakeven friction rate of $0.27$ bps RT. Beta and volatility rankings also failed ($1.15$ bps and $0.13$ bps RT vs $2.47$ bps floor).
- **Core Diagnosis:** Coarse daily beta/volatility filtering without Level 2/3 order book queue state fails to capture true intraday execution liquidity.
- **Decision:** **`FALSIFIED`**; closed without promotion.

---

## 4. Approved Production Baseline & Provenance Record

The production baseline configuration remains frozen under formal governance:

```json
{
  "baseline_id": "FROZEN_BASELINE_V1",
  "status": "FROZEN_PRODUCTION_BASELINE",
  "governance_rule": "PRESERVE_FROZEN_DO_NOT_PROMOTE_CANDIDATES",
  "parameters": {
    "allow_resize": false,
    "max_risk_per_trade_pct": 0.5,
    "max_daily_loss_pct": 1.5,
    "max_gross_exposure_pct": 75.0,
    "max_open_positions": 3,
    "max_daily_entries": 5,
    "target_reward_ratio": 1.5,
    "max_holding_minutes": 60.0,
    "stop_loss_construction": "STRUCTURE_PLUS_ATR",
    "cost_model_assumptions": {
      "retail_roundtrip_friction_bps": 14.0,
      "brokerage_fee_bps_per_side": 2.0,
      "slippage_bps_per_side": 5.0,
      "statutory_floor_nse_cash_bps_rt": 2.47
    }
  }
}
```

### Capital Preservation Justification
- **Drawdown Containment**: Across 221 trading sessions (165,350 bars, Partitions 1 through 3), the frozen baseline restricted portfolio drawdown to **$1.55\%$**, while resized candidates experienced drawdowns exceeding **$19.8\%$ to $22.7\%$**.
- **Trading Safety Invariant**: The frozen baseline acts as an authoritative circuit breaker against micro-timeframe turnover churn in the absence of verified structural edge.

---

## 5. Holdout Stewardship Certification

The independent holdout partition is certified pristine:

| Holdout Parameter | Verified Specification |
| :--- | :--- |
| **Partition ID** | `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT` |
| **Date Range** | September 16, 2026 to October 24, 2026 |
| **Trading Sessions** | 26 sessions |
| **Candles per Instrument** | 1,950 5m candles |
| **Total Instruments** | 10 liquid NSE equities + NIFTY 50 benchmark |
| **Total Candles** | 19,500 candles |
| **Stewardship State** | **`SEALED_PRISTINE`** |
| **Leakage Audit** | Verified via `HoldoutGuard`. Discovery access strictly blocked (`HoldoutViolationError`). Zero trades generated or evaluated. |

---

## 6. Criteria for Future Baseline Unfreezing

Before any candidate strategy or parameter revision may be authorized to unfreeze the baseline or evaluate the sealed holdout, all six criteria must be verified:

1. **Positive Net Expectancy on Discovery**: Net expectancy must exceed $+5.0$ bps of turnover after full 14.0 bps round-trip transaction friction across Partition 1 Discovery.
2. **Statutory Viability**: Breakeven friction rate must strictly exceed the statutory NSE cash floor of $2.47$ bps RT (target: $\ge 5.0$ bps RT).
3. **Out-of-Sample Intermediate Generalization**: Must demonstrate positive net P&L across Partition 2 Intermediate Walk-Forward (`2026-06-01` to `2026-08-02`, 44 sessions).
4. **Cross-Regime Robustness**: Must demonstrate positive net expectancy across both Bull and Bear macro market regimes.
5. **Attributable Dual Authorization**: Must receive cryptographic digital signatures and authenticated session tokens from both the Lead Researcher and Independent Risk Officer via `ChampionController`.
6. **Single-Use Holdout Gate**: Partition 4 may only be unlocked ONCE for final acceptance verification prior to paper deployment; iterative tuning or selection on P4 is strictly prohibited.

---

## 7. Canonical Governance Deliverables

The formal JSON artifacts documenting Milestone H25 have been verified and persisted:
- [`paper/sessions/H25_GOVERNANCE/h25_research_decision_review.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H25_GOVERNANCE/h25_research_decision_review.json)
- [`paper/sessions/H25_GOVERNANCE/h25_baseline_freeze_record.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H25_GOVERNANCE/h25_baseline_freeze_record.json)
- [`paper/sessions/H25_GOVERNANCE/h25_holdout_integrity_certification.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H25_GOVERNANCE/h25_holdout_integrity_certification.json)
- [`paper/sessions/H25_GOVERNANCE/h25_future_research_criteria.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H25_GOVERNANCE/h25_future_research_criteria.json)
- [`scripts/run_h25_research_decision_review.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/scripts/run_h25_research_decision_review.py)
- [`tests/candidate_improvement/test_h25_research_decision_review.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/candidate_improvement/test_h25_research_decision_review.py)

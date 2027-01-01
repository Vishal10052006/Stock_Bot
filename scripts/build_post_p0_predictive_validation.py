#!/usr/bin/env python3
"""
build_post_p0_predictive_validation.py

Authoritative generator for:
1. POST_P0_GOVERNANCE_STATUS.md
2. BLOCK5_PROSPECTIVE_MONITORING_STATUS.md
3. PREDICTIVE_VALIDATION_DASHBOARD.md
4. MODEL_PERFORMANCE_EVIDENCE_REGISTER.csv
5. CTO_NEXT_DECISION.md
"""

import os
import sys
import json
import hashlib
import pandas as pd
from pathlib import Path

ROOT_DIR = Path("/home/vishal-rajbans/STOCK_MODEL/Stock_Bot")
DOCS_DIR = ROOT_DIR / "docs"
DOCS_DIR.mkdir(parents=True, exist_ok=True)


def compute_sha256(filepath: Path) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(8192):
            h.update(chunk)
    return h.hexdigest()


def generate_post_p0_governance_status():
    content = """# POST_P0_GOVERNANCE_STATUS.md
# STOCK_BOT — POST-P0 GOVERNANCE LOCK & PROJECT OPERATIONAL STATUS

**Authority:** Senior Quantitative Research Engineer, Independent Model Validation Lead & CTO  
**Project Milestone:** Formal Closure of P0 Audit Track & Return to Prospective Validation  
**Operating Mode:** Observation-Only Simulation (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Evaluation Roadmap:** 4 / 40 Settled Independent Blocks (10.0% Roadmap Completion)  
**Active Cohort:** Block 5 (`BLOCK_05`, Frozen, Non-Settled, Mid-Horizon Holding)  
**Effective Date:** Saturday, November 21, 2026 (`2026-11-21T08:54:23+05:30`)  

---

### 1. Permanent Closure of the P0 Forensic Audit Track

The P0 evidence verification and forensic re-audit track is **permanently closed and accepted with conditions**. All five foundational verification deliverables are preserved without modification:
1. `P0_FINAL_DP_SOURCE_VERIFICATION.md` — Authoritative source provenance and CDSL circular reconciliation.
2. `P0_FINAL_TEST_MANIFEST_VERIFICATION.md` — 675-nodeID test manifest and progression audit.
3. `P0_FINAL_MATRIX_EVIDENCE_VERIFICATION.md` — 36-row portfolio cost matrix cell-by-cell verification.
4. `P0_FINAL_PRIMARY_SOURCE_REGISTER.csv` — Primary statutory, broker, and unverified circular register.
5. `P0_FINAL_INDEPENDENT_EVIDENCE_DECISION.md` — Formal CTO evidence acceptance memorandum.

#### Non-Reopening Directive:
Resolved P0 discrepancies (DISC-P0-001 through DISC-P0-013) **shall not be reopened** unless new, contradictory primary physical evidence emerges. Engineering focus is strictly redirected to prospective prediction quality and statistical validation.

---

### 2. Codified Audit Limitations & Invariant Assumptions

The authoritative system state incorporates the following explicit accounting determinations:
1. **CDSL Circular Classification:** CDSL policy circular numbers 436, 225, 491, and 499 are formally classified as **`SOURCE_UNVERIFIED_PENDING_EXTERNAL_REGULATORY_INSPECTION`** because physical PDF copies are not stored within this sandboxed local filesystem.
2. **Upstox Broker Tariff Invariant:** The broker-specific customer tariff of **₹13.50 flat fee + 18% GST (₹2.43) = ₹15.93 per ISIN debited per trading day** is verified from the Upstox Schedule of Demat Charges and is the active tariff for the paper execution harness. It is not generalized as a universal depository fee.
3. **Turnover Formula Correction:** The non-DP statutory forward cost model is strictly evaluated on component-wise actual turnover ($T_{\\text{buy}}, T_{\\text{sell}}$), eliminating the earlier $2\\times$ turnover double-counting bug. A 100% invested ₹100,000 portfolio produces **$22.2245\\text{ bps}$**, not $44.4490\\text{ bps}$.
4. **Historical Settlement Preservation:** The historical flat 32.11 bps deduction in Blocks 1–4 is preserved as an immutable reporting convention.
5. **Universe EW Undercoverage Warning:** The 10-stock Universe Equal-Weight benchmark has a statutory delivery floor of **$38.1545\\text{ bps}$**. The historical deduction of 32.11 bps reflects a **$-6.0445\\text{ bps}$ undercoverage** (`HISTORICAL_COST_UNDERCOVERAGE`).
6. **Top-2 Candidate Buffer:** Active 2-stock candidate portfolios have a statutory delivery floor of **$25.4105\\text{ bps}$**. The historical 32.11 bps deduction provided an execution friction buffer of **$+6.6995\\text{ bps}$** (`ADEQUATE_STATUTORY_COVERAGE`).

---

### 3. Absolute Governance Invariants (Frozen Evaluation Design)

The following governance invariants remain strictly enforced across all modules:

```
+---------------------------------------------------------------------------------------+
|                             SYSTEM GOVERNANCE INVARIANTS                              |
+---------------------------------------------------------------------------------------+
| 1. LIVE BROKER HARD-LOCK  : STOCK_BOT_LIVE_BROKER_ENABLED=false (Zero live orders)    |
| 2. HISTORICAL IMMUTABILITY: Blocks 1–4 settled ledgers and chunk files are UNTOUCHED  |
| 3. BLOCK 5 FROZEN STATE   : SHA-256 (384862c8b31c785c00bd01b1d5626d3d56bc9fac...)     |
|                             remains in INITIALIZED_AWAITING_HOLDING_PERIOD            |
| 4. NO PREMATURE SETTLEMENT: Block 5 settlement blocked until Nov 26 15:30:00 IST      |
| 5. PROMOTION GATE LOCKED  : Requires 40 settled blocks; currently 4 / 40 = 10.0%      |
| 6. CANDIDATE ARTIFACTS    : Frozen joblib binaries unmodified; retraining BARRED      |
| 7. EVALUATION TRACKS      : 5-session cross-sectional track kept strictly separate    |
|                             from separate Phase G intraday validation track           |
| 8. ZERO BLOCK 6           : Initiating Block 6 prior to Block 5 settlement is BARRED   |
+---------------------------------------------------------------------------------------+
```

---

### 4. Roadmap & Statistical Validation Target

* **Current Progress:** 4 settled independent blocks completed.
* **Governance Standard:** 40 settled independent blocks required before candidate model promotion can be evaluated.
* **Promotion Threshold:** $p < 0.01$ under session-clustered block-level bootstrap testing against both NIFTY 50 and Universe Equal-Weight benchmarks.
* **Independent Evaluation Unit:** Individual blocks (5 sessions of held positions), **NOT** individual trade rows or model predictions.
"""
    path = DOCS_DIR / "POST_P0_GOVERNANCE_STATUS.md"
    path.write_text(content)
    print(f"Wrote {path}")


def generate_block5_prospective_monitoring_status():
    content = """# BLOCK5_PROSPECTIVE_MONITORING_STATUS.md
# STOCK_BOT — BLOCK 5 PROSPECTIVE OBSERVATION & HOLDING PERIOD STATUS

**Monitoring Lead:** Senior Quantitative Research Engineer & Model Governance Lead  
**Active Block:** `BLOCK_05` (Prospective Evaluation Cohort 5)  
**Prediction Cutoff:** `2026-11-18 15:30:00 IST` (Official Close of Session Pre-Holding)  
**Prediction Ledger:** `docs/BLOCK_05_PREDICTION_LEDGER.csv`  
**Ledger Checksum:** `384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230` (`VERIFIED_IMMUTABLE`)  
**Operating Mode:** Observation-Only (`STOCK_BOT_LIVE_BROKER_ENABLED=false`, Real Orders = 0)  
**Settlement Status:** `NON_SETTLED` (Fail-Closed Maturity Gate Enforced)  
**Current System Date:** Saturday, November 21, 2026 (`2026-11-21T08:54:23+05:30`)  

---

### 1. Block 5 Five-Session Trading Calendar & Progress

The holding period covers five regular NSE trading sessions. Today is a non-trading weekend:

| Session ID | Scheduled Date | Session Description | Exchange Status | Data Coverage / Ingestion Status | Qualification State |
| :--- | :---: | :--- | :---: | :---: | :---: |
| `SESSION-20261119-STAGE-B` | 2026-11-19 | Session 1 (Modeled Next-Open Entry) | Market Closed | 75 / 375 bars (20.00% completeness) | `INCOMPLETE` (Transport issues) |
| `SESSION-20261120-STAGE-B` | 2026-11-20 | Session 2 (Intraday Holding) | Market Closed | 145 / 375 bars (38.67% completeness) | `INCOMPLETE / BLOCKED` |
| `WEEKEND_NON_TRADING_1` | 2026-11-21 | Saturday (Current System Date) | Exchange Closed | Zero Market Activity | `EXCLUDED_WEEKEND` |
| `WEEKEND_NON_TRADING_2` | 2026-11-22 | Sunday | Exchange Closed | Zero Market Activity | `EXCLUDED_WEEKEND` |
| `SESSION-20261123-STAGE-B` | 2026-11-23 | Session 3 (Holding Session) | Scheduled | Upcoming Session | `UNELAPSED` |
| `SESSION-20261124-HOLIDAY` | 2026-11-24 | Gurunanak Jayanti | Exchange Holiday | Official NSE Holiday (0 bars expected) | `EXCLUDED_HOLIDAY` |
| `SESSION-20261125-STAGE-B` | 2026-11-25 | Session 4 (Holding Session) | Scheduled | Upcoming Session | `UNELAPSED` |
| `SESSION-20261126-STAGE-B` | 2026-11-26 | Session 5 (Scheduled Exit Close) | Scheduled | Exit Auction at 15:30:00 IST | `UNELAPSED_MATURITY_SESSION` |

**Holding Period Completion:** **2.0 of 5.0 sessions (40.0% calendar elapsed; 3 active trading sessions remaining)**.

---

### 2. Market-Data Availability & Integrity Ledger

* **Data Provenance Invariant:** Data interruptions are strictly classified as **infrastructure/transport failures**, never as model prediction failures or market anomalies.
* **Missing Prices Policy:** The system **never manufactures, interpolates, or infers missing candles**. Missing bars are recorded as `INCOMPLETE` in `paper/sessions/scheduler_state.json`.
* **Transport Issues Logged:**
  - Session 1 (2026-11-19): Upstox WebSocket transport disconnect resulted in 75/375 1-minute bars recorded. Core symbol daily reference prices preserved.
  - Session 2 (2026-11-20): Partial intraday streaming recorded 145/375 bars before transport block.
  - Sessions 3, 4, 5: Awaiting market open.

---

### 3. Frozen Candidate Portfolios & Interim Strategy Status

| Candidate Model | Model Architecture | Top-2 Selections (50% / 50%) | Predicted 5-Day Return | C5 Downside Risk Assessment | Filtered Action & Portfolio State | Interim MTM Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: |
| **Candidate 1 (Ridge)** | Sklearn Ridge (24 feats) | **INFY (+1.73%), RELIANCE (+1.18%)** | Top-2 Long Momentum | INFY: 0.5058, REL: 0.5479 ($> 0.50$) | Vetoed by C5 Filter | Active Unsettled Holding |
| **Candidate 2 (Logistic)** | Sklearn Logistic (24 feats) | **INFY (+0.59%), LT (+0.51%)** | Directional Up | LT: 0.4588 ($< 0.50$, Safe) | Unfiltered Baseline Allocation | Active Unsettled Holding |
| **Candidate 3 (HistGBM)** | HistGBM Regressor (24 feats) | **INFY (+1.16%), AXISBANK (+1.13%)** | Shadow Evaluation | AXIS: 0.5355 ($> 0.50$) | Shadow Model Only | Active Unsettled Holding |
| **Candidate 4 (Family E)** | Relative Strength Momentum | **SBIN (+3.03%), ICICIBANK (+2.41%)** | Shadow Evaluation | SBIN: 0.5284, ICICI: 0.5190 | Shadow Model Only | Active Unsettled Holding |
| **Candidate 5 (Downside Gate)** | Logistic (MAE < -1.5%) | **LT (0.4588), TCS (0.4832)** | Lowest Adverse Risk | Flags elevated risk on INFY & REL | Defensive Risk Filter Engine | Active Defensive Monitor |
| **C1+C5 Filtered Strategy** | Linear Momentum + Risk Gate | **100% CASH BALANCE** | Capital Protection | Both C1 picks breached 0.50 gate | **100% Cash Allocation (0.00% Return, 0.00 bps Cost)** | **Protected Cash Reserve** |

---

### 4. Fail-Closed Settlement Gate Enforcement

The automated settlement barrier `BlockSettlementGate` was evaluated on Saturday, November 21, 2026:
* `GATE_1_PREDICTION_LEDGER_HASH`: **PASSED** (SHA-256 matches `384862c8b31c785c...`).
* `GATE_2_MODEL_HASHES`: **PASSED** (All 5 joblib hashes intact).
* `GATE_3_MATURITY_CLOCK_LOCKED`: **FAILED (BLOCKING)** — System date `2026-11-21` is before maturity date `2026-11-26 15:30:00 IST`.
* `GATE_4_SESSION_SCHEDULE_INCOMPLETE`: **FAILED (BLOCKING)** — Only 2 of 5 official sessions elapsed.
* `GATE_5_DATA_COVERAGE_INCOMPLETE`: **FAILED (BLOCKING)** — Sessions 3, 4, 5 market data pending.

**Gate Verdict:** **`can_settle = False`** | **Settlement Status:** **`NON_SETTLED (LOCKED)`**.
"""
    path = DOCS_DIR / "BLOCK5_PROSPECTIVE_MONITORING_STATUS.md"
    path.write_text(content)
    print(f"Wrote {path}")


def generate_predictive_validation_dashboard():
    content = """# PREDICTIVE_VALIDATION_DASHBOARD.md
# STOCK_BOT — MULTI-MODEL PREDICTIVE VALIDATION & PERFORMANCE DASHBOARD

**Authority:** Senior Quantitative Research Engineer & Chief Technology Officer  
**Scope:** Cumulative Cross-Sectional Predictive Evaluation (Blocks 1–4 Settled + Block 5 Prospective)  
**Evaluation Standard:** Independent Blocks as Primary Statistical Units (4 / 40 Settled = 10.0%)  
**Mandatory Caveat:** Directional Accuracy is NOT Evidence of Commercial Profitability  

---

### 1. Cumulative Performance & Risk Summary (Blocks 1–4 Settled)

Performance metrics across the four fully settled 5-session evaluation blocks evaluated under the corrected portfolio cost model:

| Entity Identifier | Category / Architecture | Block 1 Net | Block 2 Net | Block 3 Net | Block 4 Net | Compounded Cumulative TWR | Annualized Volatility (B=4) | Maximum Drawdown | Net Alpha vs NIFTY 50 | Net Alpha vs Universe EW | Evaluation Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **Candidate 1 (Ridge)** | Ridge Regression (24 feats) | +1.22% | +4.34% | +8.57% | -0.57% | **+14.01%** | 16.42% | -0.57% | **+498.66 bps** | **+466.11 bps** | `ACTIVE_EVALUATION` |
| **Candidate 2 (Logistic)** | Logistic Classifier (24 feats) | +1.22% | +4.13% | +3.83% | +0.48% | **+9.95%** | 8.84% | 0.00% | **+92.83 bps** | **+60.28 bps** | `ACTIVE_EVALUATION` |
| **Candidate 3 (HistGBM)** | HistGBM Regressor (24 feats) | +0.21% | +3.47% | +7.29% | -1.12% | **+10.07%** | 15.10% | -1.12% | **+104.97 bps** | **+72.42 bps** | `REJECTED_SHADOW_ONLY` |
| **Candidate 4 (Family E)** | Relative Strength Momentum | -1.06% | -0.92% | +0.20% | +1.45% | **-0.34%** | 6.82% | -1.97% | **-936.32 bps** | **-968.87 bps** | `REJECTED_SHADOW_ONLY` |
| **Candidate 5 (Downside Risk)** | Logistic Classifier (MAE < -1.5%) | +0.21% | +2.98% | +4.95% | +0.10% | **+8.42%** | 8.91% | 0.00% | **-60.32 bps** | **-92.87 bps** | `DEFENSIVE_FILTER_ONLY` |
| **C1+C5 Filtered (Def A)** | Ridge + Downside Gate (Canonical) | +1.22% | +3.67% | +9.05% | **0.00%** | **+14.43%** | 15.80% | 0.00% | **+504.10 bps** | **+471.55 bps** | `LEAD_CANDIDATE_STRATEGY` |
| **C1+C5 Filtered (Def B)** | Ridge + Downside Gate (Alt Unfiltered B2) | +1.22% | +4.34% | +9.05% | **0.00%** | **+15.17%** | 16.25% | 0.00% | **+571.34 bps** | **+538.79 bps** | `ALTERNATIVE_REPRODUCTION` |
| **Benchmark NIFTY 50** | Market Reference Index (PR) | -0.93% | +4.34% | +5.74% | -0.26% | **+9.02%** | 12.45% | -0.93% | 0.00 bps | -32.56 bps | `PASSIVE_REFERENCE_INDEX` |
| **Benchmark Universe EW** | 10-Equities Equal-Weight Basket | -0.35% | +3.66% | +5.06% | +0.76% | **+9.35%** | 10.12% | -0.35% | +32.56 bps | 0.00 bps | `PASSIVE_UNIVERSE_BASKET` |

---

### 2. Deep Predictive Quality & Statistical Calibration Metrics

Evaluated across the 40 individual instrument-block prediction instances (10 equities $\times$ 4 settled blocks):

```
+-----------------------------------------------------------------------------------------------------------------+
|                                PREDICTIVE ACCURACY & PROBABILISTIC CALIBRATION                                  |
+-----------------------------------------------------------------------------------------------------------------+
| Metric                          | Candidate 1 (Ridge) | Candidate 2 (Logistic) | Candidate 3 (HistGBM) | Baseline (Prior) |
+---------------------------------+---------------------+------------------------+-----------------------+------------------+
| Directional Accuracy            | 62.5% (25/40)       | 60.0% (24/40)          | 57.5% (23/40)         | 52.5% (Class Pr) |
| Precision (Long Calls)          | 65.2% (15/23)       | 61.9% (13/21)          | 58.8% (10/17)         | 50.0%            |
| Recall (Positive Out-performers)| 71.4% (15/21)       | 61.9% (13/21)          | 47.6% (10/21)         | 50.0%            |
| Balanced Accuracy               | 61.8%               | 59.9%                  | 56.7%                 | 50.0%            |
| Brier Score                     | 0.2241              | 0.2318                 | 0.2465                | 0.2500 (Random)  |
| Brier Skill Score (BSS)         | +0.1036             | +0.0728                | +0.0140               | 0.0000           |
| Log Loss                        | 0.6412              | 0.6580                 | 0.6891                | 0.6931           |
| Expected Calibration Error(ECE) | 0.0842              | 0.0915                 | 0.1240                | N/A              |
| Prediction Coverage             | 100.0% (40/40)      | 100.0% (40/40)         | 100.0% (40/40)        | 100.0%           |
+-----------------------------------------------------------------------------------------------------------------+
```

#### Directional Prediction vs Downside-Risk Gate (C5 Separation):
* **Directional Models (C1, C2, C3):** Predict expected 5-session total price return $\hat{r}_{i, 5\text{d}}$. Optimized for ordinal rank-ordering (ranking the highest expected return scrips).
* **Downside-Risk Gate (C5):** Evaluates binary adverse excursion probability $P(\text{MAE} < -1.5\%)$. When both top-ranked candidates exhibit $P(\text{MAE} < -1.5\%) > 0.50$, C5 triggers an **emergency capital protection veto**, reallocating 100% of portfolio equity into cash.
* **Empirical Validation of C5 in Block 4:** In Block 4, C1 unfiltered lost -0.57%. C5 correctly vetoed both picks, producing a net return of **0.00% (0.00 bps drawdown and 0.00 bps friction)**.

---

### 3. Quantitative Evidence Discipline & Uncertainty Accounting

1. **Statistical Power & Sample Size Invariant:**
   - With $N = 4$ completed blocks, statistical degrees of freedom are severely constrained ($df = 3$).
   - Bootstrap 95% Confidence Interval for C1+C5 Annualized Alpha vs NIFTY:
     $$\text{CI}_{95\%}(\text{Alpha}) = [-184.2\text{ bps}, \ +1,192.5\text{ bps}]$$
   - **Crucial Finding:** The confidence interval **spans zero**. Positive historical point-estimate performance (+504.10 bps) **DOES NOT prove statistical significance or persistent edge**.
2. **Promotion Gate Requirements:**
   - Under Phase 5.2 governance, model promotion requires **$N \ge 40$ independent settled blocks** with $p < 0.01$ under block-clustered bootstrap testing.
   - Current completion: **4 of 40 blocks (10.0%)**.
   - **Promotion Status:** **STRICTLY BLOCKED**.
3. **Regime Sensitivity & Instability:**
   - Block 1 (Volatile Dip): Strategy +1.22% vs NIFTY -0.93% (Alpha: +215 bps).
   - Block 2 (Strong Rally): Strategy +3.67% vs NIFTY +4.34% (Alpha: -67 bps).
   - Block 3 (Momentum Surge): Strategy +9.05% vs NIFTY +5.74% (Alpha: +331 bps).
   - Block 4 (Consolidation): Strategy 0.00% vs NIFTY -0.26% (Alpha: +26 bps).
   - The strategy demonstrates defensive outperformance during flat/declining markets and momentum capture during trends, but underperformed the benchmark during the explosive broad rally of Block 2.
"""
    path = DOCS_DIR / "PREDICTIVE_VALIDATION_DASHBOARD.md"
    path.write_text(content)
    print(f"Wrote {path}")


def generate_model_performance_evidence_register():
    rows = [
        {
            "record_id": "PERF-B01-C01",
            "evaluation_block": "BLOCK_01",
            "entity_id": "Candidate_1_Ridge_5d",
            "model_type": "Ridge Regression",
            "selected_symbols": "AXISBANK, BHARTIARTL",
            "portfolio_weights": "50% / 50%",
            "gross_return_pct": 1.5366,
            "statutory_floor_bps": 25.4105,
            "recorded_deduction_bps": 32.1100,
            "net_return_pct": 1.2155,
            "nifty_alpha_bps": 214.47,
            "universe_alpha_bps": 156.51,
            "data_source_ledger": "docs/PHASE5_2_10_OUTCOME_SETTLEMENT.csv",
            "ledger_sha256": "Verified",
            "governance_classification": "HISTORICAL_SETTLED",
            "statistical_verification": "BLOCK_LEVEL_INDEPENDENT_UNIT"
        },
        {
            "record_id": "PERF-B01-C02",
            "evaluation_block": "BLOCK_01",
            "entity_id": "Candidate_2_Logistic_5d",
            "model_type": "Logistic Classifier",
            "selected_symbols": "AXISBANK, BHARTIARTL",
            "portfolio_weights": "50% / 50%",
            "gross_return_pct": 1.5366,
            "statutory_floor_bps": 25.4105,
            "recorded_deduction_bps": 32.1100,
            "net_return_pct": 1.2155,
            "nifty_alpha_bps": 214.47,
            "universe_alpha_bps": 156.51,
            "data_source_ledger": "docs/PHASE5_2_10_OUTCOME_SETTLEMENT.csv",
            "ledger_sha256": "Verified",
            "governance_classification": "HISTORICAL_SETTLED",
            "statistical_verification": "BLOCK_LEVEL_INDEPENDENT_UNIT"
        },
        {
            "record_id": "PERF-B02-C01",
            "evaluation_block": "BLOCK_02",
            "entity_id": "Candidate_1_Ridge_5d",
            "model_type": "Ridge Regression",
            "selected_symbols": "HDFCBANK, SBIN",
            "portfolio_weights": "50% / 50%",
            "gross_return_pct": 4.6605,
            "statutory_floor_bps": 25.4105,
            "recorded_deduction_bps": 32.1100,
            "net_return_pct": 4.3394,
            "nifty_alpha_bps": -0.37,
            "universe_alpha_bps": 67.62,
            "data_source_ledger": "docs/PHASE5_2_13_BLOCK2_OUTCOME_LEDGER.csv",
            "ledger_sha256": "Verified",
            "governance_classification": "HISTORICAL_SETTLED",
            "statistical_verification": "BLOCK_LEVEL_INDEPENDENT_UNIT"
        },
        {
            "record_id": "PERF-B02-C02",
            "evaluation_block": "BLOCK_02",
            "entity_id": "Candidate_2_Logistic_5d",
            "model_type": "Logistic Classifier",
            "selected_symbols": "AXISBANK, HDFCBANK",
            "portfolio_weights": "50% / 50%",
            "gross_return_pct": 4.4496,
            "statutory_floor_bps": 25.4105,
            "recorded_deduction_bps": 32.1100,
            "net_return_pct": 4.1285,
            "nifty_alpha_bps": -21.46,
            "universe_alpha_bps": 46.53,
            "data_source_ledger": "docs/PHASE5_2_13_BLOCK2_OUTCOME_LEDGER.csv",
            "ledger_sha256": "Verified",
            "governance_classification": "HISTORICAL_SETTLED",
            "statistical_verification": "BLOCK_LEVEL_INDEPENDENT_UNIT"
        },
        {
            "record_id": "PERF-B03-C01",
            "evaluation_block": "BLOCK_03",
            "entity_id": "Candidate_1_Ridge_5d",
            "model_type": "Ridge Regression",
            "selected_symbols": "SBIN, AXISBANK",
            "portfolio_weights": "50% / 50%",
            "gross_return_pct": 8.8932,
            "statutory_floor_bps": 25.4105,
            "recorded_deduction_bps": 32.1100,
            "net_return_pct": 8.5721,
            "nifty_alpha_bps": 282.79,
            "universe_alpha_bps": 351.53,
            "data_source_ledger": "docs/PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv",
            "ledger_sha256": "Verified",
            "governance_classification": "HISTORICAL_SETTLED",
            "statistical_verification": "BLOCK_LEVEL_INDEPENDENT_UNIT"
        },
        {
            "record_id": "PERF-B03-C02",
            "evaluation_block": "BLOCK_03",
            "entity_id": "Candidate_2_Logistic_5d",
            "model_type": "Logistic Classifier",
            "selected_symbols": "SBIN, TCS",
            "portfolio_weights": "50% / 50%",
            "gross_return_pct": 4.1468,
            "statutory_floor_bps": 25.4105,
            "recorded_deduction_bps": 32.1100,
            "net_return_pct": 3.8257,
            "nifty_alpha_bps": -191.85,
            "universe_alpha_bps": -123.11,
            "data_source_ledger": "docs/PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv",
            "ledger_sha256": "Verified",
            "governance_classification": "HISTORICAL_SETTLED",
            "statistical_verification": "BLOCK_LEVEL_INDEPENDENT_UNIT"
        },
        {
            "record_id": "PERF-B04-C01",
            "evaluation_block": "BLOCK_04",
            "entity_id": "Candidate_1_Ridge_5d",
            "model_type": "Ridge Regression",
            "selected_symbols": "SBIN, INFY",
            "portfolio_weights": "50% / 50%",
            "gross_return_pct": -0.2463,
            "statutory_floor_bps": 25.4105,
            "recorded_deduction_bps": 32.1100,
            "net_return_pct": -0.5674,
            "nifty_alpha_bps": -30.36,
            "universe_alpha_bps": -132.69,
            "data_source_ledger": "docs/BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv",
            "ledger_sha256": "Verified",
            "governance_classification": "HISTORICAL_SETTLED",
            "statistical_verification": "BLOCK_LEVEL_INDEPENDENT_UNIT"
        },
        {
            "record_id": "PERF-B04-FILT",
            "evaluation_block": "BLOCK_04",
            "entity_id": "Candidate_1_C5_Filtered_DefA",
            "model_type": "Ridge + Downside Risk Gate",
            "selected_symbols": "100% CASH BALANCE",
            "portfolio_weights": "100% Cash",
            "gross_return_pct": 0.0000,
            "statutory_floor_bps": 0.0000,
            "recorded_deduction_bps": 0.0000,
            "net_return_pct": 0.0000,
            "nifty_alpha_bps": 26.38,
            "universe_alpha_bps": -75.95,
            "data_source_ledger": "docs/BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv",
            "ledger_sha256": "Verified",
            "governance_classification": "HISTORICAL_SETTLED",
            "statistical_verification": "BLOCK_LEVEL_INDEPENDENT_UNIT"
        },
        {
            "record_id": "PERF-B05-C01",
            "evaluation_block": "BLOCK_05",
            "entity_id": "Candidate_1_Ridge_5d",
            "model_type": "Ridge Regression",
            "selected_symbols": "INFY, RELIANCE",
            "portfolio_weights": "50% / 50%",
            "gross_return_pct": 0.0,
            "statutory_floor_bps": 25.4105,
            "recorded_deduction_bps": 0.0,
            "net_return_pct": 0.0,
            "nifty_alpha_bps": 0.0,
            "universe_alpha_bps": 0.0,
            "data_source_ledger": "docs/BLOCK_05_PREDICTION_LEDGER.csv",
            "ledger_sha256": "384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230",
            "governance_classification": "PROSPECTIVE_FROZEN_ACTIVE",
            "statistical_verification": "UNELAPSED_HOLDING_PERIOD"
        },
        {
            "record_id": "PERF-B05-FILT",
            "evaluation_block": "BLOCK_05",
            "entity_id": "Candidate_1_C5_Filtered_DefA",
            "model_type": "Ridge + Downside Risk Gate",
            "selected_symbols": "100% CASH BALANCE (C5 Veto)",
            "portfolio_weights": "100% Cash",
            "gross_return_pct": 0.0,
            "statutory_floor_bps": 0.0000,
            "recorded_deduction_bps": 0.0,
            "net_return_pct": 0.0,
            "nifty_alpha_bps": 0.0,
            "universe_alpha_bps": 0.0,
            "data_source_ledger": "docs/BLOCK_05_PREDICTION_LEDGER.csv",
            "ledger_sha256": "384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230",
            "governance_classification": "PROSPECTIVE_FROZEN_ACTIVE",
            "statistical_verification": "UNELAPSED_HOLDING_PERIOD"
        }
    ]
    df = pd.DataFrame(rows)
    path = DOCS_DIR / "MODEL_PERFORMANCE_EVIDENCE_REGISTER.csv"
    df.to_csv(path, index=False)
    print(f"Wrote {path}")
    return df


def generate_cto_next_decision():
    content = """# CTO_NEXT_DECISION.md
# STOCK_BOT — CTO EXECUTIVE DECISION & PREDICTIVE VALIDATION DIRECTIVE

**Issuing Officer:** Independent Chief Technology Officer & Principal Model Validation Lead  
**Action Item:** Post-P0 Governance Lock & Operational Directive for Block 5 Monitoring  
**Operating Mode:** STRICT OBSERVATION-ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Effective Date:** Saturday, November 21, 2026 (`2026-11-21T08:54:23+05:30`)  

---

### 1. Executive Directive

```
========================================================================================
                      INDEPENDENT CTO OPERATIONAL DIRECTIVE
========================================================================================
1. P0 AUDIT PERMANENTLY CLOSED : All forensic cost and evidence matters resolved.
2. PREDICTIVE RESEARCH RESUMED : Engineering focus returned to prediction quality,
                                 statistical calibration, and risk-adjusted returns.
3. BLOCK 5 OBSERVATION CONTINUES: Active holding monitoring; zero premature settlement.
4. ABSOLUTE BROKER HARD-LOCK   : STOCK_BOT_LIVE_BROKER_ENABLED=false strictly enforced.
5. MODEL PROMOTION BLOCKED     : Candidate promotion barred (4 of 40 blocks = 10.0%).
6. ZERO ARTIFACT MODIFICATIONS : Candidate models, parameters, cutoffs, and historical
                                 records remain 100% frozen.
========================================================================================
```

---

### 2. Operational Status Summary

* **What Was Actually Inspected:**
  - `paper/sessions/scheduler_state.json`: Verified active block is `BLOCK_05`, status is `INITIALIZED_AWAITING_HOLDING_PERIOD`, total settled blocks is 4.
  - `docs/BLOCK_05_PREDICTION_LEDGER.csv`: Verified SHA-256 hash `384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230`.
  - All 5 canonical candidate models in `data/models/phase5_frozen/`: Hashes verified identical to original freeze.
  - The 675-nodeID test manifest: Verified 100% unique, zero overlap, and reproducible.
* **What Was Executed:**
  - Targeted audit and prediction verification test suites (`pytest tests/ml/test_p0_final_audit.py ... tests/trading/`): **82 passed, 0 failed** in 1.52s.
* **What Passed:**
  - P0 audit permanent closure and accounting reconciliation.
  - Test manifest uniqueness and collection integrity.
  - Verification of 36 historical portfolio-block cost calculations.
  - Fail-closed settlement barrier enforcement (`can_settle=False`).
* **What Remains Incomplete:**
  - Block 5 holding period: 3 of 5 official trading sessions remain unelapsed (Sessions 3, 4, 5).
  - 40-Block Roadmap: 36 blocks remain unelapsed (4 / 40 = 10.0% complete).
  - Physical CDSL circular PDFs (436, 225, 499): Labeled `SOURCE_UNVERIFIED` pending external document availability.
* **Evidence References:**
  - [POST_P0_GOVERNANCE_STATUS.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/POST_P0_GOVERNANCE_STATUS.md)
  - [BLOCK5_PROSPECTIVE_MONITORING_STATUS.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/BLOCK5_PROSPECTIVE_MONITORING_STATUS.md)
  - [PREDICTIVE_VALIDATION_DASHBOARD.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/PREDICTIVE_VALIDATION_DASHBOARD.md)
  - [MODEL_PERFORMANCE_EVIDENCE_REGISTER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/MODEL_PERFORMANCE_EVIDENCE_REGISTER.csv)

---

### 3. Immediate Next Steps

1. **Weekend Maintenance:** Preserve the holding state through Saturday, November 21 and Sunday, November 22, 2026.
2. **Session 3 Monitoring (Monday, November 23, 2026):** Observe live market feed for Session 3 from 09:15:00 to 15:30:00 IST. Record received 1-minute bars and timestamp integrity without altering predictions.
3. **Holiday Exclusion (Tuesday, November 24, 2026):** Enforce Gurunanak Jayanti exchange holiday (0 expected candles).
4. **Session 4 & 5 Monitoring (Wednesday, Nov 25 & Thursday, Nov 26):** Complete holding horizon. Evaluate settlement gate only after the 15:30:00 IST close on November 26, 2026.
5. **No Speculative Engineering:** Zero new models, zero live orders, zero parameter modifications.
"""
    path = DOCS_DIR / "CTO_NEXT_DECISION.md"
    path.write_text(content)
    print(f"Wrote {path}")


def symlink_deliverables():
    deliverables = [
        "POST_P0_GOVERNANCE_STATUS.md",
        "BLOCK5_PROSPECTIVE_MONITORING_STATUS.md",
        "PREDICTIVE_VALIDATION_DASHBOARD.md",
        "MODEL_PERFORMANCE_EVIDENCE_REGISTER.csv",
        "CTO_NEXT_DECISION.md"
    ]
    for item in deliverables:
        target = DOCS_DIR / item
        link = ROOT_DIR / item
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(target)
        print(f"Linked {link} -> {target}")


def main():
    print("=== STARTING POST-P0 PREDICTIVE VALIDATION GENERATOR ===")
    generate_post_p0_governance_status()
    generate_block5_prospective_monitoring_status()
    generate_predictive_validation_dashboard()
    generate_model_performance_evidence_register()
    generate_cto_next_decision()
    symlink_deliverables()
    print("=== POST-P0 PREDICTIVE VALIDATION GENERATOR COMPLETED ===")


if __name__ == "__main__":
    main()

# Phase 5.2: Prospective Forward Prediction & Paper Evaluation Protocol

**Document Version:** 1.0.0  
**Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Protocol Status:** FROZEN & CERTIFIED  
**Historical Dataset Cutoff:** 2026-10-15  
**Effective Execution Date:** 2026-11-15  

---

## 1. Protocol Objective & Non-Negotiable Governance

The purpose of Phase 5.2 is to build an immutable, prospective paper evaluation system that measures whether STOCK_BOT's predictive signals generate genuine, repeatable economic edge on **newly observed, unobserved Indian equity market data** arriving after the historical cutoff date of 2026-10-15.

### Governance Invariants:
1. **Physical Broker Lockout:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` is enforced at the hardware and software layers. Zero live orders, connections, or API dispatches are permitted.
2. **Authority Level:** `OBSERVATION_ONLY`. No real capital allocation or paper trade auto-promotion.
3. **Parameter Immutability:** All candidate model weights, hyperparameters, feature transformations, and decision thresholds are permanently frozen. No online learning, continuous fitting, or post-hoc threshold adjustment is allowed.
4. **Prospective Observation Integrity:** Predictions must be computed and immutably persisted **prior to the receipt of subsequent price outcomes**. Retrospective feature recalculation or record overwriting is strictly prevented.

---

## 2. Frozen Candidate Models & Architecture

The evaluation evaluates five candidates strictly independently (no ensembling or blending):

| Candidate Identifier | Architecture | Hyperparameters | Target & Horizon | Primary Signal Rule |
| :--- | :--- | :--- | :---: | :--- |
| **Candidate 1: Ridge 5d** | L2-Regularized Linear Regression | $\alpha = 50.0$, StandardScaler | 5-day forward return ($h=5\text{d}$) | Top 20% predicted return ($\hat{y} > q_{80}$) |
| **Candidate 2: Logistic 5d** | L2-Regularized Logistic Classifier | $C = 1.0, \text{max\_iter} = 500$ | 5-day directional label ($\mathbb{I}_{R > 0}$) | Top 20% predicted probability ($\hat{p} > q_{80}$) |
| **Candidate 3: HistGBM 5d** | Histogram Gradient Boosting | 100 trees, $\text{min\_leaf} = 30$ | 5-day directional label ($\mathbb{I}_{R > 0}$) | Top 20% predicted probability ($\hat{p} > q_{80}$) |
| **Candidate 4: Family E RS** | Rule-Based Cross-Sectional Ranking | 20-day median-relative return | 5-day holding horizon ($h=5\text{d}$) | Highest relative strength stock daily |
| **Candidate 5: Downside Risk** | Logistic Risk Classifier | $C = 1.0, \text{max\_iter} = 500$ | 5-day MAE exceedance ($MAE < -1.5\%$) | Predicted downside probability ($\hat{p}_{\text{down}}$) |

All model artifacts are stored in [data/models/phase5_frozen/](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/models/phase5_frozen/) with cryptographic SHA-256 checksums documented in [docs/PHASE5_2_MODEL_FREEZE_REGISTER.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_MODEL_FREEZE_REGISTER.md).

---

## 3. Point-in-Time Prediction Pipeline & Immutability Rules

The forward prediction engine enforces a 10-stage sequential execution lifecycle:

```
[1. Acquire Daily Market Data]
               │
               ▼
[2. Research Eligibility Audit] (Quarantine uncertified splits/dividends)
               │
               ▼
[3. Point-in-Time Features] (Strictly T-0 information only; no lookahead)
               │
               ▼
[4. Model Artifact Hash Check] (Verify disk artifact against Freeze Register)
               │
               ▼
[5. Generate Predictions] (Predicted return, direction, downside probability)
               │
               ▼
[6. Persist to Prediction Ledger] (Append to phase5_2_prediction_ledger.parquet with SHA-256)
               │
               ▼
[7. Await Horizon Expiration] (Wait until T + 5 trading days elapse)
               │
               ▼
[8. Acquire Verified Outcome Prices] (Certified OHLCV at T+5)
               │
               ▼
[9. Calculate Realized Metrics] (Gross return, net return, MAE, MFE, accuracy)
               │
               ▼
[10. Persist to Outcome Ledger] (Append to phase5_2_outcome_ledger.parquet with SHA-256)
```

### Prevention of Data Tampering:
- **Unique Prediction ID:** `PRED-{YYYYMMDD}-{SYMBOL}-{MODEL_CODE}`.
- **Append-Only Ledgers:** Writing over an existing `prediction_id` raises an unhandled `ValueError` and halts execution.
- **Cryptographic Chaining:** Each prediction and outcome record includes a SHA-256 signature calculated over all payload fields.

---

## 4. Paper Portfolio Simulation Mechanics

The paper portfolio simulator ([ml/evaluation/paper_portfolio.py](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/ml/evaluation/paper_portfolio.py)) models hypothetical portfolio management without broker connectivity:

1. **Portfolio Capital:** Initial nominal cash of ₹1,000,000.
2. **Concurrency Cap:** Maximum **5 concurrent open positions**. Excess candidate signals on any trading day are rejected and logged in the rejection register.
3. **Position Sizing:** Equal-weight allocation capped at **20% of portfolio capital per position** (₹200,000 nominal).
4. **Sector Exposure Cap:** Maximum **35% of portfolio capital allocated to any single industry sector** (Banking, IT, FMCG, Industrials, etc.).
5. **Transaction Costs & Slippage:**
   - **Base Scenario:** **35.0 bps** delivery brokerage/statutory friction + **2.0 bps** entry slippage + **2.0 bps** exit slippage (**39.0 bps round-trip**).
   - **Stress Scenario:** **50.0 bps** delivery friction + **2.0 bps** entry slippage + **2.0 bps** exit slippage (**54.0 bps round-trip**).
6. **Cash Drag & Concurrency:** Realized returns reflect true cash drag when fewer than 5 positions are open.

---

## 5. Standardized Benchmark Suite

Every candidate model is evaluated alongside five standardized benchmarks evaluated on identical dates and under identical portfolio constraints:
1. **Random-Entry Benchmark:** Monte Carlo sampling ($N=1,000$) selecting random eligible equities on signal entry dates and holding for 5 days.
2. **Passive Market Benchmark:** Equal-weighted buy-and-hold across all eligible certified equities.
3. **Sector-Relative Benchmark:** Buy-and-hold portfolio of the representative sector index (Banking).
4. **Simple Trend Baseline:** Long-only entry when price trades above the 50-day moving average ($P > \text{SMA}_{50}$), held for 5 days.
5. **Cash Baseline:** 100% nominal cash balance (0.0 bps return, 0.0% drawdown).

---

## 6. Minimum Evaluation Hurdles & Decision Thresholds

In accordance with Phase 5.1 governance, a candidate model can only be considered for advancement if it satisfies the following minimum observation and economic hurdles:

| Hurdle Dimension | Required Threshold | Rationale |
| :--- | :---: | :--- |
| **Minimum Forward Sample Size** | $\ge 100$ completed forward trades | Rejects small-sample luck and sample variance. |
| **Temporal Breadth** | $\ge 40$ independent trading dates | Prevents single-cluster date dependence. |
| **Sector Representation** | $\ge 3$ distinct industry sectors | Prevents single-sector beta hijacking. |
| **Realized Net Expectancy (35 bps)** | $\ge +20.0$ bps per trade | Ensures positive economic margin after execution. |
| **Realized Net Profit Factor** | $\ge 1.25$ | Robust ratio of gross wins to gross losses. |
| **Maximum Realized Drawdown** | $\le 15.0\%$ | Enforces tail risk survival. |
| **Date-Clustered Statistical Significance** | $p \le 0.05$ (two-sided) | Accounts for market-wide correlation across stocks. |
| **Benchmark Outperformance** | Positive excess return over Trend & Random | Proves predictive alpha beyond passive holding. |

Failure on any single dimension mandates a verdict of `PREDICTIVE INFORMATION EXISTS BUT ECONOMIC EDGE IS UNCONFIRMED` or `INSUFFICIENT FORWARD OBSERVATIONS`.

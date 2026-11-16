# PHASE 5.2.9: FROZEN EVALUATION PROTOCOL RECONSTRUCTION

**Date:** 2026-11-15  
**Auditor:** Senior Quantitative Researcher & Independent Model-Validation Engineer  
**Operational Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Strictly Locked)

---

## 1. Executive Summary & Objective

In accordance with Phase 5.2.9 governance, this document independently reconstructs and certifies the authoritative evaluation protocol established in Phase 5.2 (`scripts/run_phase5_2_paper_evaluation.py`, `ml/evaluation/forward_prediction_engine.py`, `ml/evaluation/paper_portfolio.py`, and `ml/evaluation/daily_observation_orchestrator.py`).

The objective is to ensure that outcome settlement, error calculation, and candidate evaluation for prospective cohorts adhere strictly to frozen historical conventions without parameter drift, threshold tuning, or retrospective revision.

---

## 2. Temporal & Trading Session Conventions

### 2.1 Authoritative Calendar & Session Timing
- **Exchange:** National Stock Exchange of India (NSE) — Capital Market Segment (EQUITY).
- **Authoritative Trading Calendar:** `market.data.historical.nse_calendar.NSETradingCalendar`.
- **Trading Session Hours:** Regular trading hours 09:15:00 to 15:30:00 IST (UTC+05:30).
- **Special Sessions:** Muhurat trading and mock trading sessions are explicitly excluded from holding-session counting. Exchange holidays (such as Dussehra on 2026-10-20) and weekend non-trading days are strictly skipped.

### 2.2 Prediction Generation Timestamp
- **Timestamp:** $T\text{T15:30:00+05:30}$ on trading session $T$.
- **Pre-condition:** All 75 5-minute OHLCV candles (09:15 to 15:25 inclusive) for session $T$ must be fully ingested, schema-validated, and certified by `InputQualityGate`.
- **Causality Enforcement:** Models evaluate inputs strictly available at or before 15:30:00 IST. No post-close or subsequent-session data is accessible during inference.

### 2.3 Trade Entry Convention
- **Entry Timestamp:** $T\text{T15:30:00+05:30}$ (concurrent with prediction generation).
- **Entry Price Source ($P_{\text{entry}}$):** The official session closing price of session $T$ (derived from the final 15:25:00–15:30:00 candle close / official bhavcopy close).
- **Execution Assumption:** Hypothetical paper execution assumes entry at $P_{\text{entry}}$ without look-ahead bias or pre-market positioning.

### 2.4 Five-Session Forward Holding Horizon ($h = 5d$)
- **Horizon Definition:** Exactly 5 completed subsequent active regular trading sessions ($T+1, T+2, T+3, T+4, T+5$).
- **Calendar Progression:**
  - Day 0 (Prediction / Entry): Session $T$
  - Day 1: First subsequent trading session
  - Day 2: Second subsequent trading session
  - Day 3: Third subsequent trading session
  - Day 4: Fourth subsequent trading session
  - Day 5 (Maturity / Exit): Fifth subsequent trading session
- **Non-Negotiable Maturity Rule:** An outcome **cannot** mature or settle until the close of Session $T+5$ has occurred and its authentic market data has been ingested and verified. Premature settlement (< 5 sessions) is strictly prohibited.

### 2.5 Trade Exit Convention
- **Exit Timestamp:** $(T+5)\text{T15:30:00+05:30}$ at the conclusion of the fifth completed trading session.
- **Exit Price Source ($P_{\text{exit}}$):** The official session closing price of session $T+5$.

---

## 3. Financial Return & Risk Formulas

### 3.1 Gross Forward Return ($R_{\text{gross}}$)
$$R_{\text{gross}} = \frac{P_{\text{exit}}}{P_{\text{entry}}} - 1.0$$

### 3.2 Maximum Adverse Excursion ($\text{MAE}_{5d}$) & Downside Risk
- **Intraday Low Trajectory:** Let $L_k$ denote the lowest price recorded across regular trading sessions $k \in \{1, 2, 3, 4, 5\}$.
- **Formula:**
  $$\text{MAE}_{5d} = \frac{\min_{k=1\dots5}(L_k)}{P_{\text{entry}}} - 1.0$$
- **Downside Event Binary Indicator ($Y_{\text{down}}$):**
  $$Y_{\text{down}} = \begin{cases} 1 & \text{if } \text{MAE}_{5d} < -0.015 \; (-1.5\%) \\ 0 & \text{otherwise} \end{cases}$$

### 3.3 Transaction Cost & Net Return Model
Under `ml/evaluation/paper_portfolio.py`, transaction costs represent delivery equity trading friction on Indian exchanges:
- **Baseline Delivery Friction:** 35.0 bps (0.00350) round-trip (covering STT 10 bps per side, exchange turnover fees, SEBI charges, stamp duty, and GST).
- **Execution Slippage:** 2.0 bps (0.00020) per side = 4.0 bps round-trip.
- **Total Baseline Transaction Deduction:**
  $$\text{Friction}_{\text{base}} = \frac{35.0 + 2 \times 2.0}{10\,000} = 39.0 \text{ bps} \; (0.00390)$$
- **Net Forward Return ($R_{\text{net}}$):**
  $$R_{\text{net}} = R_{\text{gross}} - \text{Friction}_{\text{base}} = R_{\text{gross}} - 0.00390$$
- **Stress-Test Friction Tier:** 50.0 bps friction + 4.0 bps slippage = 54.0 bps (0.00540).

---

## 4. Corporate Action Adjustment Rules

1. **Split / Bonus Adjustments:**
   When an ex-date occurs during the holding window $[T, T+5]$, historical entry price $P_{\text{entry}}$ must be adjusted using the official NSE corporate action factor $k$:
   $$P_{\text{adj\_entry}} = P_{\text{entry}} \times k$$
2. **Cash Dividends:**
   Dividends exceeding 2% of market price are cash-adjusted by adding dividend per share $D$ to exit price:
   $$R_{\text{gross}} = \frac{P_{\text{exit}} + D}{P_{\text{entry}}} - 1.0$$
3. **Anomaly Protection Gate:**
   Any overnight price change exceeding $-25\%$ without a matching registered corporate action circular halts settlement and flags the record as `OUTCOME_SETTLEMENT_SUSPENDED_CORPORATE_ACTION_ANOMALY`.

---

## 5. Candidate-Specific Output Interpretation

| Candidate ID | Model Architecture | Frozen Artifact Filename | Output Interpretation | Key Evaluation Metrics |
| :--- | :--- | :--- | :--- | :--- |
| **Candidate 1** | Ridge Regression ($\alpha=50.0$) | `candidate1_ridge_5d.joblib` | Continuous expected 5-day return ($\hat{R} \in \mathbb{R}$) | MSE, MAE, Pearson $r$, Spearman Rank IC |
| **Candidate 2** | Logistic Regression ($C=1.0$) | `candidate2_logistic_5d.joblib` | Probability of positive return $\hat{P}(R_{5d} > 0)$ | Brier Score, Log-Loss, ROC-AUC, Directional Accuracy |
| **Candidate 3** | HistGradientBoosting ($M=100$) | `candidate3_histgbm_5d.joblib` | Probability of positive return $\hat{P}(R_{5d} > 0)$ | Brier Score, Log-Loss, ROC-AUC, Directional Accuracy |
| **Candidate 4** | Family E Relative Strength | `candidate4_family_e_rel_strength.json` | Cross-sectional 20-day momentum ranking; Top stock daily | Spread return, Long vs Universe return, Top stock 5d return |
| **Candidate 5** | Downside Risk Logistic ($C=1.0$) | `candidate5_downside_risk_logistic.joblib` | Probability of downside event $\hat{P}(\text{MAE}_{5d} < -1.5\%)$ | Brier Score, ROC-AUC, Precision, Recall |

---

## 6. Missing Data & Settlement Invariants

- **Non-Fabrication Invariant:** Missing sessions or missing candle bars can **never** be interpolated, synthetic-filled, or assumed to be 0.0 return.
- **Fail-Closed Settlement:** If any required session $k \in \{1, 2, 3, 4, 5\}$ is missing from the market data repository, settlement is blocked with status `BLOCKED_MISSING_DATA`.
- **Referential Integrity:** Every settled outcome must reference an existing `prediction_id` in `phase5_2_prediction_ledger.parquet`.
- **Idempotency Guarantee:** Duplicate settlement executions must produce zero duplicate records in `phase5_2_outcome_ledger.parquet` or `.jsonl`.
- **Quarantined Cohort Isolation:** Records from the contaminated 2026-10-16 session are permanently quarantined and barred from primary prospective settlement.

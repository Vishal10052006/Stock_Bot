# STOCK_BOT — AI Trade Failure Diagnosis & Evidence-Driven Continuous Learning Report
**Autonomous Trading Systems Engineering & Quantitative Model Governance**  
**Repository:** `Vishal10052006/Stock_Bot`  
**Execution Authority:** OBSERVATION_ONLY | **Live Broker Physical Status:** `LOCKED`  
**Date:** November 12, 2026

---

## 1. Executive Summary & Objective

In quantitative trading, encountering an adverse outcome (such as a Stop Loss breach) is inevitable due to irreducible market variance. However, treating every failure as identical or automatically blaming the machine learning prediction model is fundamentally flawed. 

This engineering initiative extends STOCK_BOT's Trade Setup Outcome Detection Engine with an intelligent, evidence-grounded failure diagnosis and continuous learning framework (`trade_intelligence/`). The system does not merely observe *that* a recommendation reached its Stop Loss; it:
1. **Determines what happened** with deterministic, timestamped exchange tick and candle data.
2. **Explains why it happened** by independently evaluating 16 distinct quantitative, structural, and market hypotheses.
3. **Identifies verifiable supporting and contradicting evidence** across price action, indicator telemetry, order-flow proxies, and point-in-time public news.
4. **Isolates the responsible component** across the pipeline (`PREDICTION_ENGINE`, `ANALYSIS_ENGINE`, `STRATEGY_ENGINE`, `RISK_ENGINE`, `EXTERNAL_OR_NORMAL_VARIANCE`) without automatic bias.
5. **Records immutable learning experiences** with SHA-256 cryptographic provenance and strict deduplication.
6. **Detects repeated failure patterns** across market regimes and symbols while penalizing correlated equities (e.g., banking clusters).
7. **Bridges into governed candidate improvements** under SL-26 protocols, strictly preventing automated production weight mutations and enforcing explicit operator approval tokens for promotion.

---

## 2. Package Architecture & Layout

The newly implemented subsystem is located in `trade_intelligence/`:

```
trade_intelligence/
├── __init__.py                # Package exports
├── contracts.py               # Enums, dataclasses, 16 hypotheses, 10-point report schemas
├── failure_diagnosis.py       # AITradeFailureDiagnosisEngine & 16-hypothesis evaluator
├── experience_memory.py       # ExperienceLearningMemory with append-only JSONL & SHA-256
├── pattern_detection.py       # RepeatedMistakeDetector with sector correlation penalties
├── learning_bridge.py         # ControlledModelImprovementBridge connecting to SL-26 LearningStore
└── read_models.py             # ModelIntelligenceWorkspaceView & multi-layer telemetry
```

Integration touchpoints:
- `trading/outcome/engine.py`: Invokes AI diagnosis and records experience memory upon stop-loss breach or target hit events.
- `desktop/server.py`: Exposes REST APIs (`/api/intelligence/*`).
- `desktop/read_models.py`: Mounts `model_intelligence_workspace` onto `MarketDashboardState`.
- `desktop/index.html`: Displays the 10-point standard diagnosis report, component badges, and temporal news in the modal.

---

## 3. Module Details & Implementation Invariants

### Module 1: Automated Outcome Recognition & Deterministic Verification
- **Deterministic Truth:** The market feed engine (`Upstox V3 Feed`), not an LLM or heuristic model, establishes whether an immutable price threshold was reached. Verified tick events cannot be overridden by AI speculation.
- **Unexecuted Recommendation vs Financial Loss:** A recommendation whose Stop Loss was breached is classified strictly as a recommendation-level negative outcome (`is_realized_financial_loss=False`). Only user-accepted, broker-executed positions can generate financial loss records.

### Module 2 & 3: 16-Hypothesis Evaluation & 10-Point Standard Diagnosis Report
The `AITradeFailureDiagnosisEngine` retrieves original decision evidence (never reconstructing features with future data) and evaluates 16 independent hypotheses:
1. `WRONG_DIRECTIONAL_PREDICTION`: Model projected positive return, but price trended opposite from inception.
2. `FALSE_BREAKOUT`: Price initially pierced breakout level before reversing sharply back into range.
3. `FAILED_BREAKOUT_CONFIRMATION`: Setup triggered without volume expansion or candle-close confirmation.
4. `WEAK_ENTRY_TIMING`: Chased extended move (RSI > 70 or < 30) or entered near intraday exhaustion.
5. `MARKET_REGIME_MISMATCH`: Trend-following strategy authorized in choppy, mean-reverting environment.
6. `MOMENTUM_REVERSAL`: Sudden divergence or adverse move in index (NIFTY/BANKNIFTY) dragging stock down.
7. `VOLUME_CONFIRMATION_FAILURE`: Inadequate participation (RVOL < 1.0x).
8. `SUPPORT_RESISTANCE_FAILURE`: Critical pivot level failed to hold under institutional selling/buying.
9. `VOLATILITY_EXPANSION`: Intraday ATR spiked > 1.8x, rendering static stop parameters vulnerable.
10. `NEWS_OR_EXTERNAL_EVENT`: Verified external regulatory action, earnings release, or corporate shock.
11. `INSUFFICIENT_STOP_DISTANCE`: Stop loss placed tighter than 1.0x ATR, exposing trade to random noise.
12. `EXECUTION_SLIPPAGE`: Slippage > 0.5R eroded risk-reward buffer.
13. `DATA_QUALITY_FAILURE`: Stale feed, missing bars, or malformed bid-ask spread.
14. `MODEL_UNCERTAINTY`: Model calibrated confidence was borderline (< 0.52).
15. `NORMAL_ADVERSE_OUTCOME`: Mathematically sound setup that failed due to irreducible stochastic variance within expected win-rate boundaries.
16. `INSUFFICIENT_EVIDENCE`: Telemetry incomplete to definitively establish root cause.

#### Standard 10-Point Diagnosis Format
Every diagnosis produces a standardized summary:
- `EVENT_VERIFICATION`: Deterministic exchange timestamp, breach price, and gap points.
- `PRIMARY_FAILURE_CATEGORY`: Primary hypothesis exhibiting the highest evidence-grounded confidence.
- `CONTRIBUTING_FACTORS`: Secondary factors contributing to the outcome.
- `SUPPORTING_EVIDENCE`: Verifiable quantitative, structural, and news metrics.
- `CONTRADICTING_EVIDENCE`: Metrics that ran counter to the failure hypothesis.
- `ROOT_CAUSE_CONFIDENCE`: Calibrated probability [0.0..1.0] of root-cause attribution.
- `WHAT_WENT_WRONG`: Clear, factual narrative of price action mechanics.
- `WHAT_COULD_HAVE_BEEN_DETECTED`: Early warnings available in telemetry before breach.
- `RECOMMENDED_IMPROVEMENT`: Formulated research experiment or parameter filter.
- `LEARNING_ELIGIBILITY`: Classification (`ELIGIBLE`, `EXCLUDED_BLACK_SWAN`, `NORMAL_VARIANCE`, `DATA_QUALITY_REJECTED`).

### Module 4: Internet Research & Temporal Event Analysis (Lookahead Bias Defense)
External news items are dynamically partitioned by publication timestamp against trade milestones:
- `BEFORE_ENTRY` ($t_{\text{pub}} < t_{\text{entry}}$): News available to the model at decision time; evaluates whether the news was overlooked.
- `DURING_TRADE` ($t_{\text{entry}} \le t_{\text{pub}} \le t_{\text{breach}}$): News emerging while position was active; valid candidate for unexpected external shock.
- `AFTER_OUTCOME` ($t_{\text{pub}} > t_{\text{breach}}$): Post-outcome commentary; strictly excluded from causal attribution to prevent retrospective lookahead bias.

### Module 5: Component Responsibility Attribution
Blame is distributed objectively across pipeline engines:
- `PREDICTION_ENGINE`: Large directional divergence with neutral macro and high model confidence.
- `ANALYSIS_ENGINE`: Misclassified regime, stale support/resistance pivots, or uncalibrated indicators.
- `STRATEGY_ENGINE`: Premature entry trigger, lack of candle-close confirmation, or unhedged strategy rules.
- `RISK_ENGINE`: Insufficient stop distance (< 1.0x ATR), improper position sizing, or unhandled volatility expansion.
- `EXTERNAL_OR_NORMAL_VARIANCE`: Unpredictable macroeconomic shocks or statistical variance within expected win rates.

### Module 6: Immutable Experience Learning Memory
Experiences are persisted in `.stock_bot_runtime/trade_intelligence/learning_experiences.jsonl`:
- Each record receives a unique `experience_id` and SHA-256 fingerprint computed across recommendation parameters, outcome events, and failure report fingerprints.
- Strict deduplication ensures identical `(decision_id, outcome)` tuples are never re-ingested.
- Compatible with `self_learning.contracts.ExperienceBundle` for downstream retraining.

### Module 7: Controlled Model Improvement Bridge & Governance Stages
Candidate model improvements are managed under SL-26 protocols:
- **No Automatic Reweighting:** A single failure or small cluster of losses NEVER mutates active production weights.
- **Mandatory Validation Progression:**
  $$\text{PROPOSED} \longrightarrow \text{RUNNING} \longrightarrow \text{VALIDATING} \longrightarrow \text{OOS} \longrightarrow \text{WALK\_FORWARD} \longrightarrow \text{PAPER} \longrightarrow \text{PROMOTION\_REVIEW}$$
- **Leakage Gate:** Candidates must pass an explicit leakage audit before entering Out-of-Sample (OOS) validation.
- **Operator Approval Token:** Promoting a candidate to Champion strictly requires an authorized operator token (`OPERATOR-AUTH-TOKEN-*`), maintaining human-in-the-loop governance.

### Module 8: Repeated Mistake Detection & Correlation Penalty
The `RepeatedMistakeDetector` scans historical experiences to identify recurring error patterns:
- Groups failures by `(primary_failure_category, market_regime)`.
- **Correlation Penalty Factor:** Simultaneous failures across correlated equities (e.g., HDFCBANK, ICICIBANK, AXISBANK, KOTAKBANK, SBIN) are downweighted (e.g., 0.60x for 3+ correlated symbols) to avoid overcounting a single sector move as independent algorithmic flaws.

### Module 9: Multi-Layer Telemetry & Model Intelligence Workspace
The read model `build_model_intelligence_workspace()` presents four strictly isolated metrics layers:
1. **Recommendation-Level:** Total recommendations, win-rate, false positive rate, targets hit (unexecuted).
2. **Accepted-Level:** User-accepted trade recommendations and their active lifecycle states.
3. **Executed-Trade:** Broker-confirmed executions, realized PnL, slippage, and platform attribution.
4. **Paper-Trading:** Multi-session paper execution benchmark statistics (Sharpe, profit factor).

### Module 10: Mandatory Production Safety Invariants
- `LIVE BROKER: LOCKED`: `STOCK_BOT_LIVE_BROKER_ENABLED=false` remains unconditionally enforced.
- Baseline Champion Model is immutable.

---

## 4. Acceptance Test Results (100% Pass)

The test suite `tests/trading/test_ai_trade_failure_diagnosis_and_learning.py` was executed alongside the existing outcome and acceptance test suites.

```bash
.venv/bin/pytest tests/trading/test_trade_setup_outcome_detection_engine.py \
                 tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py \
                 tests/trading/test_ai_trade_failure_diagnosis_and_learning.py -v
```

### Verification Output:
```
============================= test session starts ==============================
collected 36 items

tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_01_recommendation_registration_and_immutability PASSED [  2%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_02_long_target_crossings_without_premature_termination PASSED [  5%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_03_short_target_and_stop_loss_breach PASSED [  8%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_04_gap_through_stop_loss_detection PASSED [ 11%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_05_stale_feed_protection PASSED [ 13%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_06_out_of_order_exchange_timestamp_rejection PASSED [ 16%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_07_duplicate_event_prevention_and_idempotency PASSED [ 19%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_08_ambiguous_ohlc_candle_detection PASSED [ 22%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_09_historical_candle_reconciliation PASSED [ 25%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_10_automatic_failure_investigation_on_sl_breach PASSED [ 27%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_11_market_dashboard_view_model_integration PASSED [ 30%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_12_separation_of_recommendation_and_actual_trade_state PASSED [ 33%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_13_desktop_rest_api_outcome_endpoints PASSED [ 36%]
tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py::TestTradeAcceptanceAndValidation::test_accept_trade_rejects_unconfirmed_or_stand_aside_setup PASSED [ 38%]
tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py::TestTradeAcceptanceAndValidation::test_accept_trade_rejects_risk_rejected_setup PASSED [ 41%]
tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py::TestTradeAcceptanceAndValidation::test_accept_trade_rejects_missing_levels PASSED [ 44%]
tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py::TestTradeAcceptanceAndValidation::test_accept_eligible_trade_records_immutable_journal PASSED [ 47%]
tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py::TestPriceLifecycleAndEventMechanics::test_target_progress_and_sl_distance_telemetry PASSED [ 50%]
tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py::TestPriceLifecycleAndEventMechanics::test_target_hit_transition PASSED [ 52%]
tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py::TestPriceLifecycleAndEventMechanics::test_ambiguous_ohlc_candle_detection PASSED [ 55%]
tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py::TestPriceLifecycleAndEventMechanics::test_stop_loss_hit_triggers_loss_and_investigation PASSED [ 58%]
tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py::TestPostTradeFailureInvestigation::test_full_16_section_report_contract PASSED [ 61%]
tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py::TestPerformanceSummaryScorecard::test_performance_attribution PASSED [ 63%]
tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py::TestDesktopServerApiIntegration::test_desktop_server_routes_registered PASSED [ 66%]
tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py::TestDesktopServerApiIntegration::test_read_models_has_active_trades_and_performance PASSED [ 69%]
tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py::TestDesktopServerApiIntegration::test_desktop_index_html_has_complete_ui PASSED [ 72%]
tests/trading/test_ai_trade_failure_diagnosis_and_learning.py::TestAITradeFailureDiagnosisAndLearning::test_01_deterministic_market_event_verification_and_unexecuted_loss PASSED [ 75%]
tests/trading/test_ai_trade_failure_diagnosis_and_learning.py::TestAITradeFailureDiagnosisAndLearning::test_02_ai_failure_diagnosis_evaluates_16_hypotheses_and_outputs_10_point_report PASSED [ 77%]
tests/trading/test_ai_trade_failure_diagnosis_and_learning.py::TestAITradeFailureDiagnosisAndLearning::test_03_temporal_news_partitioning_defends_against_lookahead_bias PASSED [ 80%]
tests/trading/test_ai_trade_failure_diagnosis_and_learning.py::TestAITradeFailureDiagnosisAndLearning::test_04_component_responsibility_attribution_without_automatic_prediction_blame PASSED [ 83%]
tests/trading/test_ai_trade_failure_diagnosis_and_learning.py::TestAITradeFailureDiagnosisAndLearning::test_05_experience_memory_persistence_provenance_and_deduplication PASSED [ 86%]
tests/trading/test_ai_trade_failure_diagnosis_and_learning.py::TestAITradeFailureDiagnosisAndLearning::test_06_repeated_mistake_detector_applies_correlation_penalty PASSED [ 88%]
tests/trading/test_ai_trade_failure_diagnosis_and_learning.py::TestAITradeFailureDiagnosisAndLearning::test_07_controlled_model_improvement_bridge_staged_validation_and_operator_token PASSED [ 91%]
tests/trading/test_ai_trade_failure_diagnosis_and_learning.py::TestAITradeFailureDiagnosisAndLearning::test_08_model_intelligence_workspace_telemetry_layer_separation PASSED [ 94%]
tests/trading/test_ai_trade_failure_diagnosis_and_learning.py::TestAITradeFailureDiagnosisAndLearning::test_09_safety_invariants_and_market_dashboard_integration PASSED [ 97%]
tests/trading/test_ai_trade_failure_diagnosis_and_learning.py::TestAITradeFailureDiagnosisAndLearning::test_10_desktop_rest_api_endpoints PASSED [100%]

============================== 36 passed in 4.63s ==============================
```

---

## 5. Summary of REST APIs

The desktop server provides dedicated endpoints for monitoring trade intelligence:

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/api/intelligence/diagnosis?decision_id=<id>` | Retrieves comprehensive 22-section failure report and 10-point diagnosis. |
| `GET` | `/api/intelligence/experiences?symbol=<sym>` | Lists immutable learning experience records with SHA-256 fingerprints. |
| `GET` | `/api/intelligence/patterns` | Returns discovered recurring error patterns with correlation penalties. |
| `GET` | `/api/intelligence/workspace` | Returns multi-layer telemetry (Recommendation, Accepted, Executed, Paper). |
| `GET` | `/api/intelligence/candidates` | Lists proposed, validating, and promoted candidate experiments. |
| `POST` | `/api/intelligence/diagnose` | Triggers on-demand failure diagnosis for a registered decision. |
| `POST` | `/api/intelligence/candidate/register` | Registers an experiment candidate from a recurring error pattern. |
| `POST` | `/api/intelligence/candidate/advance` | Advances candidate through validation stages (e.g. OOS, Walk-Forward). |
| `POST` | `/api/intelligence/candidate/promote` | Promotes candidate to Champion requiring operator authorization token. |

---

## 6. Safety Affirmation

Throughout the implementation, testing, and UI integration:
- `LIVE BROKER: LOCKED` is strictly enforced. No broker dispatch mechanisms are activated.
- Recommendation-level negative outcomes are physically separated from financial losses.
- All candidate improvements require multi-stage validation and explicit operator tokens for promotion.

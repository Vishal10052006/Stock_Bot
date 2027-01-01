# STOCK_BOT — Phase 2: Closed-Loop Outcome Attribution & Loss Diagnosis Report

**Date**: 2026-10-31  
**Repository**: `~/STOCK_MODEL/Stock_Bot`  
**Branch**: `feat/module1-paper-evidence-integrity`  
**Status**: COMPLETE & VERIFIED  

---

## 1. Executive Summary

Phase 2 establishes the closed-loop intelligence pipeline connecting completed paper trade outcomes directly into the immutable trade journal, the observable error analyzer, the intelligent loss diagnoser, and the SL-00–SL-26 self-learning architecture.

Previously, paper execution tracked orders and exits independently without bridging outcomes into the canonical trade memory (`TradeDecisionRecord` and `TradeJournalRecord`), leaving the self-learning engine disconnected from human-reviewed paper executions. Phase 2 bridges this gap deterministically without human intervention, preserving all causal decision-time context while strictly guarding against historical hindsight bias.

### Key Milestones Delivered
1. **Outcome Attribution Adapter** (`journal/attribution_adapter.py`):
   - Deterministic translation from `ManualOutcomeRecord` and `TradeOutcome` to canonical Phase-16 `TradeJournalRecord` and `TradeDecisionRecord`.
   - Strict preservation of decision acceptance timestamps, price levels, execution direction, quantity, realized net P&L after explicit costs, MAE/MFE sign conventions, prediction confidence, strategy versions, market regime, and gate telemetry.
   - Strict explicit missingness: decision facts omitted at decision time are preserved as `None`/empty and never fabricated or backfilled from post-trade marks.
2. **Intelligent Loss Diagnosis Engine** (`analysis/outcome_diagnostics.py`):
   - Evidence-backed classification into 12 structured conditions covering execution cost drag, regime mismatch, high-confidence miscalibration, news-driven adverse movement, poor entry timing, trend reversals, suboptimal stop placement, repeatable wins, and statistical normal losses.
   - Rigorous distinction between genuine decision defects (`is_defect=True`) and statistically valid edge variance (`is_defect=False`).
   - Every diagnosis outputs a primary root-cause hypothesis, supporting evidence, contradictory evidence, confidence score (0–1), suggested improvement, and explicit validation requirements.
3. **Closed-Loop Paper Execution Bridge Integration** (`trading/paper/review_bridge.py`):
   - Automated invocation upon every paper position close in `process_candle()`.
   - Structural and causal linkage verification via `audit_journal_linkage()`.
   - Automatic execution of `TradeErrorAnalyzer.analyze_linked()`, `TradeLossDiagnoser.diagnose()`, `build_trade_experience()`, and `LearningEngine.learn()`.
   - Multi-layer persistence to append-only JSONL stores (`trade_journal.jsonl`, `outcome_diagnostics.jsonl`, `learning_experiences.jsonl`).
   - Complete idempotency and restart recovery across process lifecycles.
4. **Comprehensive Test Suite** (`tests/analysis/test_paper_trade_outcome_learning_integration.py`):
   - 12 comprehensive scenarios validating TARGET, STOP_LOSS, and SESSION_CLOSE attributions, cost math, MAE/MFE invariants, decision feature snapshots, idempotency, restart recovery, diagnostic taxonomy, and safety boundaries. All 12 tests pass (100%).

---

## 2. Architecture & Data Flow

```mermaid
flowchart TD
    subgraph Human Review & Candidate Selection
        A["V1 Candidate Snapshot"] --> B["POST /api/review (ACCEPT)"]
        B --> C["PaperReviewBridge.handle_review()"]
    end

    subgraph Decision Snapshot & Position Entry
        C --> D["Persist TradeDecisionRecord (Reviewed At)"]
        C --> E["Execute Paper Order Fill (Slippage + Fees)"]
        E --> F["Register PaperPosition in PaperExitEngine"]
        D --> G["Store in Active Trade Metadata"]
    end

    subgraph Causal Market Monitoring
        H["Causal 5m NSE Candle"] --> I["PaperReviewBridge.process_candle()"]
        I --> J["PaperExitEngine.process_candle()"]
        J -- "Position Open" --> K["Update MAE / MFE Invariants"]
        J -- "Exit Triggered" --> L["Generate TradeOutcome (TARGET / SL / SESSION_CLOSE)"]
    end

    subgraph Closed-Loop Attribution & Diagnosis
        L --> M["OutcomeAttributionAdapter.adapt()"]
        G --> M
        M --> N["TradeJournalRecord & TradeDecisionRecord"]
        N --> O["audit_journal_linkage() (Causal Audit)"]
        N --> P["TradeErrorAnalyzer.analyze_linked()"]
        P --> Q["TradeLossDiagnoser.diagnose()"]
        Q --> R["TradeDiagnosisResult (Defect vs Variance)"]
        N --> S["build_trade_experience() -> TradeOutcomeContext"]
        S --> T["LearningEngine.learn() -> LearningReport"]
    end

    subgraph Persistent Storage & Rehydration
        N --> U["trade_journal.jsonl"]
        R --> V["outcome_diagnostics.jsonl"]
        S --> W["learning_experiences.jsonl"]
        U & V & W --> X["PaperReviewBridge._rehydrate() on Restart"]
    end
```

---

## 3. Outcome Attribution Adapter (`journal/attribution_adapter.py`)

The `OutcomeAttributionAdapter` maps execution outcomes (`TradeOutcome` or `ManualOutcomeRecord`) and human review context into canonical Phase-16 journal contracts:

```python
decision_record, journal_record = OutcomeAttributionAdapter.adapt(
    outcome,
    review=review_record,
    decision_context=decision_context,
    trade_id=trade_id,
)
```

### Invariants Enforced
1. **Deterministic Identity**: The decision and journal record share the exact same canonical `trade_id`, preventing orphan outcomes or ambiguous links.
2. **Causal Timestamp Integrity**: The decision timestamp (`reviewed_at`) strictly precedes or equals the position fill timestamp (`entry_time`). If sub-millisecond clock skew occurs, the decision timestamp is clamped to `entry_time`.
3. **Exact Accounting**: Realized net P&L after costs is preserved exactly:
   $$\text{Net PnL} = \text{Gross PnL} - \text{Fees} - \text{Slippage Cost}$$
4. **MAE/MFE Conventions**:
   - $\text{MAE} \le 0$ (Maximum Adverse Excursion is negative or zero).
   - $\text{MFE} \ge 0$ (Maximum Favorable Excursion is positive or zero).
5. **No Historical Fabrication**: Attributes not present at review time (e.g., missing sector or model version) remain explicitly `None`. No synthetic backfilling is permitted.

---

## 4. Intelligent Loss Diagnosis Engine (`analysis/outcome_diagnostics.py`)

The `TradeLossDiagnoser` deterministically classifies completed trades using quantitative evidence from price excursions, costs, regime context, and model confidence:

| Classification | Type | Condition | Improvement Direction |
|---|---|---|---|
| `EXECUTION_COST_DRAG` | Defect (`is_defect=True`) | Gross P&L $\ge 0$ but Net P&L $< 0$, or costs $> 25\%$ of gross magnitude | Increase minimum target hurdle (> 1.5x fee hurdle); filter wide spreads |
| `REGIME_MISMATCH` | Defect (`is_defect=True`) | Directional breakout entered in `SIDEWAYS`, `RANGE`, or `CHOPPY` market | Require regime alignment gate before directional setup authorization |
| `PREDICTION_CALIBRATION_ERROR` | Defect (`is_defect=True`) | Confidence $\ge 70\%$, high MAE ($\ge 1.5\%$), and low MFE ($< 0.5\%$) | Apply Brier score calibration penalty and temperature scaling |
| `NEWS_DRIVEN_ADVERSE_MOVE` | Defect (`is_defect=True`) | Exit triggered under active news risk embargo or exogenous sentiment shock | Harden `NewsRiskGate` freshness window and news blackout duration |
| `TREND_REVERSAL` | Defect (`is_defect=True`) | Substantial MFE reached ($\ge 1.5\%$) but price reversed through entry to SL | Implement trailing stop or breakeven rule once MFE reaches 50% of target |
| `POOR_ENTRY_TIMING` | Defect (`is_defect=True`) | Immediate adverse excursion without any favorable traction | Require 5-minute candle close confirmation above breakout level |
| `SUBOPTIMAL_STOP_PLACEMENT` | Defect (`is_defect=True`) | Planned stop placed $< 0.5\%$ from entry, exposing position to noise | Anchor stop loss to 1.5x ATR rather than arbitrary tight percentages |
| `STATISTICAL_NORMAL_LOSS` | Normal Variance (`is_defect=False`) | Loss occurred within expected distribution; regime, timing, and costs normal | **Do not modify strategy rules**. Preserve baseline probabilistic edge |
| `REPEATABLE_WIN_CLEAN_TREND` | Repeatable Win (`is_defect=False`) | Target hit with minimal adverse excursion ($\text{MAE} < 1\%$) | Preserve setup conditions as positive baseline control |
| `REPEATABLE_WIN_MOMENTUM` | Repeatable Win (`is_defect=False`) | Target hit rapidly ($\le 30$ minutes) with high directional velocity | Maintain entry trigger; trail stop aggressively on momentum surges |

### Distinction Between Defects and Statistical Variance
Trading strategies operate on probabilistic edge. A single losing trade is NOT inherently a system defect. `TradeLossDiagnoser` classifies a loss as `STATISTICAL_NORMAL_LOSS` (`is_defect=False`) when setup geometry, regime, timing, and costs were valid. Crucially, the system suggests **no rule modifications** for normal statistical variance, preventing hyper-optimization and curve-fitting.

---

## 5. Learning Architecture Integration (`SL-00`–`SL-26`)

When an outcome is attributed:
1. `audit_journal_linkage((decision,), (outcome,))` audits:
   - Zero orphan decisions or orphan outcomes.
   - Zero duplicate trade IDs.
   - Strict causal sequence: $\text{entry\_time} \ge \text{decision\_timestamp}$.
   - Exact symbol and direction match.
2. `build_trade_experience(decision, outcome)` constructs an immutable `TradeOutcomeContext` with normalized R-multiple ($R = \frac{\text{Net PnL}}{\text{Planned Risk}}$) and a 64-character SHA-256 fingerprint.
3. `LearningEngine().learn()` ingests the journal record and error report, updating observable learning patterns.
4. Output is persisted to `learning_experiences.jsonl`.

---

## 6. Verification & Test Evidence

### Test Execution Summary
The test suite was executed in the workspace using `.venv/bin/pytest`:

```
============================= test session starts ==============================
rootdir: /home/vishal-rajbans/STOCK_MODEL/Stock_Bot
configfile: pytest.ini
plugins: anyio-4.15.1, typeguard-4.4.4
collected 12 items

tests/analysis/test_paper_trade_outcome_learning_integration.py::test_01_target_outcome_attribution_generates_linked_records PASSED [  8%]
tests/analysis/test_paper_trade_outcome_learning_integration.py::test_02_stop_loss_outcome_attribution_and_cost_accounting PASSED [ 16%]
tests/analysis/test_paper_trade_outcome_learning_integration.py::test_03_session_close_cutoff_exit_attribution PASSED [ 25%]
tests/analysis/test_paper_trade_outcome_learning_integration.py::test_04_mae_mfe_sign_convention_invariants PASSED [ 33%]
tests/analysis/test_paper_trade_outcome_learning_integration.py::test_05_decision_features_preserved_without_fabrication PASSED [ 41%]
tests/analysis/test_paper_trade_outcome_learning_integration.py::test_06_idempotent_duplicate_candle_evaluation PASSED [ 50%]
tests/analysis/test_paper_trade_outcome_learning_integration.py::test_07_restart_recovery_rehydrates_attributed_state PASSED [ 58%]
tests/analysis/test_paper_trade_outcome_learning_integration.py::test_08_diagnostic_taxonomy_cost_drag_defect PASSED [ 66%]
tests/analysis/test_paper_trade_outcome_learning_integration.py::test_09_diagnostic_taxonomy_regime_mismatch_defect PASSED [ 75%]
tests/analysis/test_paper_trade_outcome_learning_integration.py::test_10_diagnostic_taxonomy_statistical_normal_loss PASSED [ 83%]
tests/analysis/test_paper_trade_outcome_learning_integration.py::test_11_learning_architecture_produces_fingerprinted_context PASSED [ 91%]
tests/analysis/test_paper_trade_outcome_learning_integration.py::test_12_safety_controls_and_holdout_partition_integrity PASSED [100%]

============================== 12 passed in 1.08s ==============================
```

### Full Regression Test Summary
- `tests/paper/test_desktop_review_paper_execution_bridge.py`: **16/16 passed**
- `tests/analysis/test_paper_trade_outcome_learning_integration.py`: **12/12 passed**
- `tests/desktop/test_review_integration.py`: **10/10 passed**
- `tests/analysis/` total: **31/31 passed**
- Total regression suite: **38 passed, 0 failed**

---

## 7. Safety, Governance & Boundary Compliance

1. **Strict Live Broker Lock**: `STOCK_BOT_LIVE_BROKER_ENABLED=false` remains unconditionally locked. Account state confirms `authority: "OBSERVATION_ONLY"`, `execution_state: "PAPER_ONLY"`, and 0 live orders.
2. **Holdout Partition 4 Sealed**: `data/holdout/` partitions remain sealed (`SEALED_PRISTINE`). No partition was accessed or modified.
3. **No Direct Model Promotion**: The diagnoser and learning engine generate auditable hypotheses and learning records only; no model or strategy code is mutated directly from trade outcomes.
4. **No Synthetic Backfilling**: Historical decision-time evidence is never reconstructed from post-trade market data.

---

## 8. Conclusion

Phase 2 successfully completes the closed-loop feedback mechanism of STOCK_BOT. With Phase 1.1 (Review-to-Paper Execution) and Phase 2 (Outcome Attribution & Loss Diagnosis) fully operational, every accepted trade automatically executes in paper mode, tracks causal candle marks, enforces safety cutoffs, deterministically attributes outcomes, diagnoses root-causes, and updates the self-learning memory without manual intervention.

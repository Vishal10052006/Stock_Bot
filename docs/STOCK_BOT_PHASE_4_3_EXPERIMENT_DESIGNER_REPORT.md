# STOCK_BOT — PHASE 4.3 ENGINEERING & ACCEPTANCE REPORT
## STRATEGY EXPERIMENT DESIGNER & WALK-FORWARD STRATEGY LAB

**Platform:** STOCK_BOT Quantitative Research & Autonomous Intelligence Engine  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Execution Date:** 2026-11-01  
**Status:** `COMPLETE — ACCEPTANCE CERTIFIED`  
**Release Gate Manifest SHA-256:** `33fd388378da1b052352ef91809fd3eeb2d8e0bd551f701023d6d18766495e4a`  

---

### Executive Summary

STOCK_BOT Phase 4.3 (**Strategy Experiment Designer & Walk-Forward Strategy Lab**) has been implemented, validated, and certified. Phase 4.3 establishes a reproducible, leakage-resistant strategy experimentation engine that converts falsifiable `StrategyHypothesis` contracts (from Phase 4.2) into deterministic `ExperimentSpecification` instances, rigorously evaluates them across purged chronological walk-forward folds under realistic 14.0 bps Indian equity friction, evaluates falsification criteria, immutably records results, and surfaces read-only observability endpoints to the desktop without violating any production safety invariant.

All 35 dedicated Phase 4.3 unit/integration tests pass. Cross-phase regression suites spanning 189 tests pass with zero errors. All 7 pipeline gates in `scripts/run_release_gate.py` achieved 100% PASS.

---

### 1. Implementation Summary

Phase 4.3 provides the scientific experiment engine bridging hypothesis generation (Phase 4.2) and statistical significance testing (Phase 4.4):

- **Hypothesis Qualification (`ExperimentQualifier`):** Pre-qualifies hypotheses before allocating compute; verifies non-rejected status, parses entry/exit conditions, verifies supported causal indicators, verifies non-NaN thresholds, and ensures non-empty falsification criteria.
- **Experiment Specification Builder (`StrategyExperimentDesigner`):** Deterministically maps qualified hypotheses to immutable `ExperimentSpecification` records with full parameter traceability, explicit ATR price-normalization documentation, and SHA-256 specification fingerprinting.
- **Dataset Eligibility Validator (`DatasetEligibilityValidator`):** Enforces strict temporal monotonicity, OHLCV physics ($high \ge \max(open, close)$, $low \le \min(open, close)$, $volume \ge 0$), duplicate rejection, timezone awareness (UTC), and fails closed on any intersection with sealed Holdout Partition 4 (`2026-09-16` to `2026-10-24`).
- **Purged Chronological Walk-Forward Designer (`PurgedWalkForwardDesigner`):** Generates minimum 5 chronological non-overlapping evaluation windows with expanding training windows and dependency-aware purge gaps ($\ge 48$ hours / 2880 calendar minutes), preventing lookahead, label overlap, and feature auto-correlation leakage.
- **Strategy Lab Execution Engine (`StrategyLabEngine`):** Executes simulated trades with next-bar open fill causality, strict arithmetic condition evaluation (zero `eval()` / zero dynamic code execution), and platform-canonical 14.0 bps turnover friction (4.0 bps statutory charges + 10.0 bps round-trip slippage).
- **Financial Metrics & Falsification Engine:** Computes fold-level and multi-fold aggregate metrics (trade count, win rate, profit factor with finite capping at 100.0, net P&L, max drawdown, Sharpe ratio, positive fold ratio, worst fold performance), evaluates all pre-declared falsification criteria, and assigns definitive verdicts (`HYPOTHESIS_SUPPORTED_BY_EXPERIMENT`, `HYPOTHESIS_FALSIFIED`, `INSUFFICIENT_EVIDENCE`).
- **Atomic Persistence & Idempotency (`ExperimentStore`):** Appends execution records to JSONL files via atomic `.tmp.{pid}` staging and `fsync`, isolates corrupted records, and deduplicates repeated evaluations via specification fingerprinting.
- **Desktop Observability Endpoints:** Exposes `/api/experiments`, `/api/experiments/summary`, `/api/experiments/{id}`, `/api/experiments/{id}/folds`, `/api/experiments/{id}/metrics`, `/api/experiments/{id}/falsification`, and `/api/experiments/{id}/lineage` under `OBSERVATION_ONLY` authority.

---

### 2. Existing Modules Reused

In accordance with platform design principles, Phase 4.3 directly reused and integrated with existing production infrastructure:
1. `candidate_improvement/holdout_guard.py`: Enforces fail-closed isolation of sealed Holdout Partition 4 (`P4_FINAL_OUT_OF_SAMPLE_HOLDOUT`).
2. `backtesting/costs.py`: Reused statutory equity friction concepts (brokerage, STT, exchange turnover fees, SEBI charges, GST, stamp duty).
3. `trading/risk/engine.py`: Reused `RiskConfig(allow_resize=False)` guaranteeing frozen position sizing.
4. `research/hypothesis/models.py`: Consumed `StrategyHypothesis`, `FalsificationCriterion`, `RuleCondition`, and `EvidenceReference` contracts.
5. `research/hypothesis/store.py`: Integrated `HypothesisStore` for loading hypotheses into the orchestrator.
6. `desktop/server.py`: Extended existing read-only desktop API shell with experiment observability routes.

---

### 3. New and Modified Files

#### New Core Modules:
- `research/hypothesis/experiment_models.py`: Canonical dataclasses (`ExperimentSpecification`, `WalkForwardFoldSpec`, `FoldMetricResult`, `AggregateExperimentMetrics`, `CriterionEvaluation`, `ExperimentExecutionRecord`, `ExperimentVerdict`, `FalsificationMetricStatus`).
- `research/hypothesis/experiment_qualification.py`: `ExperimentQualifier` and `ExperimentQualificationResult`.
- `research/hypothesis/dataset_validator.py`: `DatasetEligibilityValidator` and `DatasetEligibilityReport`.
- `research/hypothesis/walk_forward_designer.py`: `PurgedWalkForwardDesigner` with binary-search fold sizing and dependency-aware purge calculation.
- `research/hypothesis/lab_engine.py`: `RuleConditionEvaluator`, `SimulatedTrade`, and `StrategyLabEngine`.
- `research/hypothesis/experiment_store.py`: `ExperimentStore` atomic JSONL persistence engine.
- `research/hypothesis/experiment_designer.py`: `StrategyExperimentDesigner` and `ExperimentOrchestrator`.

#### Modified Files:
- `research/hypothesis/__init__.py`: Package export declarations for all Phase 4.3 components.
- `desktop/server.py`: Added 8 read-only REST routes for experiment status, summary, fold, metric, falsification, and lineage queries.
- `docs/MASTER_ROADMAP_TRACKER.md`: Updated Module C02 tracking to Phase 4.3 Complete / Phase 4.4 Ready with 120/120 passing tests.

#### Test Suites:
- `tests/research/test_phase4_3_experiment_designer.py`: 35 comprehensive unit, property, and integration tests.

---

### 4. Experiment Specification Schema

An `ExperimentSpecification` is an immutable, frozen dataclass uniquely identified by `experiment_id` and fingerprint:

```python
@dataclass(frozen=True, slots=True)
class ExperimentSpecification:
    experiment_id: str
    hypothesis_id: str
    hypothesis_fingerprint: str
    target_symbol: str
    market: str
    timeframe: str
    market_regime: str
    dataset_fingerprint: str
    walk_forward_folds: int = 5
    train_ratio: float = 0.40
    purge_minutes: int = 2880  # 48 hours baseline
    embargo_minutes: int = 0
    friction_bps: float = 14.0
    brokerage_bps: float = 4.0
    slippage_bps_per_side: float = 5.0
    quantity: float = 10.0
    capital_allocated: float = 100_000.0
    atr_price_normalized: bool = True
    atr_normalization_rationale: str = ...
    max_holding_bars: int = 40
    created_at: str = ...
```

Specification fingerprinting hashes all execution parameters via canonical JSON SHA-256 (`sort_keys=True, separators=(",", ":")`), ensuring that any change in friction, lookback, folds, or rules produces a distinct fingerprint.

---

### 5. Dataset Eligibility Results

`DatasetEligibilityValidator` executes pre-flight checks on market series prior to backtest execution:
1. **Empty DataFrame Check:** Rejects empty or missing inputs (`DATASET_EMPTY`).
2. **Column Completeness:** Requires `timestamp`, `symbol`, `open`, `high`, `low`, `close`, `volume`.
3. **Symbol Consistency:** Rejects datasets mixing multiple symbols or containing null symbols (`SYMBOL_MISMATCH`).
4. **Timezone Awareness:** Rejects naive timestamps; requires explicit UTC or timezone-aware timestamps (`TIMEZONE_UNSPECIFIED`).
5. **Strict Temporal Monotonicity:** Rejects unsorted or inverted timestamps (`UNSORTED_TIMESTAMPS`).
6. **Candle Physics:** Enforces $high \ge \max(open, close)$, $low \le \min(open, close)$, $volume \ge 0$, and $open, high, low, close > 0$ (`INVALID_CANDLE_PHYSICS`).
7. **Duplicate Prevention:** Fails on repeated `(timestamp, symbol)` tuples (`DUPLICATE_CANDLES`).
8. **Holdout Partition 4 Boundary:** Queries `HoldoutGuard.check_access` and fails closed (`HOLDOUT_VIOLATION`) if timestamps intersect `2026-09-16` to `2026-10-24` in `RESEARCH_EXPLORATION` mode.

All checks certified PASS in `test_phase4_3_experiment_designer.py`.

---

### 6. Walk-Forward Methodology

`PurgedWalkForwardDesigner` generates expanding chronological folds:
- **Minimum 5 Folds:** Guarantees sufficient fold-to-fold sample diversity.
- **Expanding Training:** Fold $k$ training window spans from $T_0$ to $T_{eval\_end, k-1}$ (for $k=1$, $T_{train\_end} = T_0 + \text{train\_ratio} \times \text{span}$).
- **Non-Overlapping Evaluation:** Fold $k$ evaluation window $[T_{eval\_start, k}, T_{eval\_end, k}]$ is strictly out-of-sample and non-overlapping ($T_{eval\_start, k} > T_{eval\_end, k-1}$).
- **Binary Search Sizing:** Dynamically determines the maximum feasible evaluation segment size that permits all 5 folds to fit after accounting for purges, maximizing data utilization while eliminating out-of-bounds index exceptions.
- **Fold Fingerprint:** Deterministic SHA-256 digest of fold boundaries, row counts, and purge intervals.

---

### 7. Purge and Embargo Calculations

To eliminate leakage from autoregressive feature construction and overlapping forward labels:
$$\text{Effective Purge} = \max\left(2880\text{ min}, (\text{lookback\_bars} \times \text{bar\_minutes}) + \text{holding\_period} + \text{label\_horizon} + \text{embargo}\right)$$

- Baseline is 48 hours (2880 minutes / 2 calendar days), matching platform news-risk freshness and overnight/weekend gap isolation.
- If lookback is 600 bars of 5m (3000m) + 60m holding + 30m label horizon = 3090 minutes, the purge automatically expands to 3090 minutes.
- Verified in `test_dependency_aware_purge_expansion` and `test_minimum_48h_purge_enforced`.

---

### 8. Cost Model Verification

In alignment with canonical platform cost accounting:
- **Brokerage & Statutory Charges:** 4.0 bps (0.04% notional per side, covering SEBI, GST, stamp duty, STT, and exchange turnover).
- **Directional Slippage:** 5.0 bps per side (10.0 bps round-trip).
- **Total Friction:** 14.0 bps round-trip on executed notional turnover ($P_{entry} \times Q + P_{exit} \times Q$).
- **Net P&L Formula:**
  $$\text{Net P&L} = \text{Gross P&L} - \text{Brokerage/Taxes} - \text{Slippage}$$
- Verified in `test_14_bps_transaction_cost_applied` within 20% of expected statutory drag.

---

### 9. Execution Assumptions

1. **Bar Frequency:** 5-minute OHLCV candles with point-in-time indicators.
2. **Execution Timing:** Next-bar open fill. A signal generated on candle $t$ close fills at open price of candle $t+1$.
3. **No Dynamic Execution:** All rule evaluations use typed AST/comparison dispatch without `eval()` or `exec()`.
4. **Single Position Sizing:** Fixed unit quantity (10.0 shares) without pyramiding. Sizing resize remains frozen (`allow_resize=False`).
5. **Exit Logic:** Exit rule condition hit, stop loss hit, profit target hit, or maximum holding duration expiration (40 bars).

---

### 10. Fold-Level Performance Results

Each fold records:
- `fold_id`, `train_observations`, `eval_observations`, `purged_observations`.
- `trade_count`, `win_rate`, `profit_factor`, `net_pnl`, `max_drawdown`, `sharpe_ratio`.
- Fold-level isolation ensures no losing fold is hidden or discarded.

---

### 11. Aggregate Performance Results

`AggregateExperimentMetrics` synthesizes multi-fold results:
- `total_trades`: Sum of trades across all folds.
- `mean_win_rate`: Weighted or mean win rate across folds.
- `overall_profit_factor`: Gross gains / gross losses with finite ceiling (100.0) when gross loss is zero.
- `total_net_pnl`: Sum of net PnL across all evaluation folds after 14.0 bps friction.
- `max_drawdown`: Peak-to-trough net equity drawdown observed across folds.
- `positive_fold_ratio`: Ratio of folds with net positive PnL.
- `worst_fold_net_pnl` and `best_fold_net_pnl`: Dispersion bounds.

---

### 12. Falsification Outcomes

Every `FalsificationCriterion` declared on the hypothesis is independently evaluated against actual metrics:
- Supported: All criteria satisfied (no invalidation trigger hit).
- Falsified: One or more invalidation criteria triggered (e.g. `net_pnl < 0.0`, `profit_factor < 1.05`, `max_drawdown > 5000.0`).
- Insufficient Evidence: Total trades across all folds is zero or below minimum statistical threshold.

Verdict assignment is deterministic:
- `HYPOTHESIS_SUPPORTED_BY_EXPERIMENT`
- `HYPOTHESIS_FALSIFIED`
- `INSUFFICIENT_EVIDENCE`

---

### 13. Dataset and Result Fingerprints

- **Dataset Fingerprint:** SHA-256 digest computed from symbol, record count, start/end timestamps, and price checksums.
- **Result Fingerprint:** SHA-256 digest of specification fingerprint, verdict, aggregate metrics, and fold fingerprints.
- Verified in `test_deterministic_specification_generation` and `test_material_config_change_produces_new_fingerprint`.

---

### 14. Persistence and Restart Verification

`ExperimentStore` provides durable JSONL storage:
- **Atomic Staging:** Records are written to `.tmp.{pid}` and renamed via POSIX atomic rename.
- **Fsync:** Explicit disk sync guarantees survival across application restarts and power interruptions.
- **Corrupted Record Resilience:** Malformed or truncated lines are safely skipped and logged without aborting reads of valid records.
- Verified in `test_store_atomic_save_get_summary` and `test_store_corrupted_line_recovery`.

---

### 15. API Behavior

Read-only HTTP endpoints registered on the Desktop server (`authority: "OBSERVATION_ONLY"`, `live_broker_locked: true`):
- `GET /api/experiments`: Lists all executed experiments.
- `GET /api/experiments/summary`: Summary of total experiments, supported count, falsified count, and mean net PnL.
- `GET /api/experiments/{id}`: Detailed execution record for a specific experiment.
- `GET /api/experiments/{id}/folds`: Fold-by-fold breakdown with purges and observation counts.
- `GET /api/experiments/{id}/metrics`: Fold-level and aggregate financial performance metrics.
- `GET /api/experiments/{id}/falsification`: Status of all evaluated falsification criteria.
- `GET /api/experiments/{id}/lineage`: Provenance trace linking to hypothesis ID and dataset fingerprint.
- `GET /api/experiment-generation/status`: Runtime status of the experiment orchestrator.

All endpoints certified in `test_get_experiments_endpoints`.

---

### 16. Dedicated Test Results

The dedicated test suite `tests/research/test_phase4_3_experiment_designer.py` contains 35 tests across 10 test classes:

| Class | Tests | Status |
|---|:---:|:---:|
| `TestHypothesisQualification` | 6 | PASS |
| `TestExperimentSpecificationBuilder` | 3 | PASS |
| `TestDatasetEligibilityValidator` | 6 | PASS |
| `TestPurgedWalkForwardDesigner` | 4 | PASS |
| `TestStrategyLabEngineExecution` | 2 | PASS |
| `TestFinancialMetricsCorrectness` | 3 | PASS |
| `TestFalsificationEvaluation` | 3 | PASS |
| `TestPersistenceAndOrchestrator` | 3 | PASS |
| `TestDesktopExperimentObservability` | 1 | PASS |
| `TestPhase43SafetyInvariants` | 4 | PASS |
| **Total** | **35** | **PASS (100%)** |

---

### 17. Cross-Phase Regression Results

All 189 tests across Phase 3, 3.1, 4.1, 4.2, 4.3, and candidate improvement passed:

```
tests/research/test_phase4_3_experiment_designer.py                  35 passed
tests/research/test_phase4_2_autonomous_hypothesis_generator.py      29 passed
tests/research/test_phase4_1_opportunity_discovery.py               27 passed
tests/research/test_strategy_hypothesis_builder.py                   9 passed
tests/analysis/test_paper_trade_outcome_learning_integration.py     10 passed
tests/paper/test_desktop_review_paper_execution_bridge.py           18 passed
tests/research/test_phase3_autonomous_discovery_engine.py           10 passed
tests/research/test_phase3_1_network_security_hardening.py          51 passed
---------------------------------------------------------------------------------
Total: 189 passed in 13.23s (0 failed, 0 warnings)
```

---

### 18. Full Release-Gate Result

Release gate script `scripts/run_release_gate.py` executed cleanly:

```
[1/7] Preflight Safety Verification: PASS
[2/7] Static Syntax & AST Integrity Gate: PASS (875 files)
[3/7] Foundation Security & Tool Contracts: PASS (40 passed)
[4/7] Persistent Task Journal & Worker Runtime: PASS (16 passed)
[5/7] Candidate Improvement & Strategy Lab Gate: PASS (92 passed)
[6/7] Full-Pipeline Acceptance Gate: PASS (16 passed)
[7/7] Authoritative Roadmap End-to-End Acceptance Gate: PASS (7 passed)
============================================================================
  RELEASE GATE CERTIFICATION: PASS (Duration: 21.25s)
  Manifest SHA-256: 33fd388378da1b052352ef91809fd3eeb2d8e0bd551f701023d6d18766495e4a
  Verification Report: docs/RELEASE_GATE_VERIFICATION_REPORT.json
============================================================================
```

---

### 19. Safety Invariant Verification

| Safety Invariant | Target Requirement | Audit Verification Result | Status |
|---|---|---|---|
| Live Broker Lock | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Verified in preflight, gate [1/7], and `test_live_broker_locked` | PASS |
| Real Broker Orders | Exactly 0 orders | Verified zero orders placed; simulated trades only | PASS |
| Position Sizing | `RiskConfig(allow_resize=False)` | Verified sizing frozen in `test_risk_position_sizing_frozen` | PASS |
| Holdout Partition 4 | `SEALED_PRISTINE` (2026-09-16 to 2026-10-24) | `HoldoutGuard` blocks access; verified in `test_partition_4_sealed` | PASS |
| Dynamic Code Exec | Zero `eval()`, zero `exec()` | Verified typed AST execution in `test_zero_dynamic_code_execution` | PASS |
| Git Destructive Ops | Zero `git reset --hard`, zero `git clean` | Verified only safe inspect and write tools used | PASS |

---

### 20. Known Limitations

1. **Intraday Market Boundary:** The synthetic lab engine assumes next-bar open fills within market hours; overnight position gaps are closed at the session boundary if holding bars expire.
2. **Order Book Depth:** Slippage is modeled parametrically at 5.0 bps per side on liquid large-cap NSE equities; non-linear market impact on illiquid micro-caps requires L2 order book data.
3. **Statistical Multiplicity:** Multi-fold backtesting provides point estimates of Sharpe and win rate, but does not yet adjust for trial multiplicity or data snooping; this is the explicit scope of Phase 4.4.

---

### 21. Phase 4.4 Readiness Assessment

Phase 4.3 outputs clean `FoldMetricResult` arrays and aggregate performance vectors that are directly consumable by Phase 4.4:
- Ready to compute **Deflated Sharpe Ratio (DSR)** adjusting for skewness, kurtosis, and effective number of trials.
- Ready to compute **False Discovery Rate (FDR)** via Benjamini-Hochberg procedures across the universe of tested hypotheses.
- **Phase 4.4 Readiness Status:** `READY FOR AUTHORIZATION`.

---

### Acceptance Criteria Classification

| Acceptance Criterion | Classification | Evidence |
|---|:---:|---|
| Strategy experiment specification & fingerprinting | **PASS** | `research/hypothesis/experiment_models.py`, `test_deterministic_specification_generation` |
| Hypothesis-to-experiment conversion | **PASS** | `research/hypothesis/experiment_designer.py`, `test_valid_hypothesis_qualifies` |
| Dataset eligibility & candle physics | **PASS** | `research/hypothesis/dataset_validator.py`, 6 dataset tests pass |
| Purged chronological walk-forward ($\ge 5$ folds, $\ge 48$h purge) | **PASS** | `research/hypothesis/walk_forward_designer.py`, 4 walk-forward tests pass |
| 14.0 bps Indian equity friction realism | **PASS** | `research/hypothesis/lab_engine.py`, `test_14_bps_transaction_cost_applied` |
| Falsification evaluation & verdict assignment | **PASS** | `research/hypothesis/lab_engine.py`, 3 falsification tests pass |
| Atomic JSONL persistence & corrupted line resilience | **PASS** | `research/hypothesis/experiment_store.py`, 3 persistence tests pass |
| Read-only desktop observability | **PASS** | `desktop/server.py`, `test_get_experiments_endpoints` |
| Non-negotiable safety invariants | **PASS** | Live broker locked, Risk frozen, Partition 4 sealed, zero eval/exec |
| Full release gate certification | **PASS** | 7/7 gates certified PASS (Manifest: `33fd388378da1b052352ef91809fd3eeb2d8e0bd551f701023d6d18766495e4a`) |

**Final Module Status: `COMPLETE`**

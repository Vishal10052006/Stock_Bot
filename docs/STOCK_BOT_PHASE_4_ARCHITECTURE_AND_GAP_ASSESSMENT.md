# STOCK_BOT — Phase 4: Autonomous Strategy Hypothesis Generator & Strategy Lab
## Complete Implementation Architecture & Gap Assessment

**Author:** Principal Quantitative Research Architect, AI Agent Architect & Senior Python Engineer  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Date:** 2026-10-31  
**Mode:** ARCHITECTURE & GAP AUDIT ONLY (No feature implementation)  
**Status:** COMPLETE  

---

## Executive Summary

Phase 4 transforms **STOCK_BOT** from an evidence-gathering and diagnostic engine into an **autonomous quantitative research and strategy lab**. 

In Phase 1, the desktop review-to-paper execution bridge was established. In Phase 2, completed trade outcomes were linked to closed-loop diagnostics and learning attribution. In Phase 3 and Phase 3.1, autonomous internet discovery, arXiv quantitative preprint harvesting, regulatory circular ingestion, causal semantic RAG, and hardened network transport were certified.

**Phase 4 Objective:** Enable STOCK_BOT to autonomously:
1. Scan Phase 2 trade diagnostics, Phase 3 research knowledge, and market regime shifts to uncover ranked **strategy opportunities**.
2. Formulate testable, falsifiable **StrategyHypotheses** with mathematical entry/exit conditions and strict invalidation criteria.
3. Validate causal point-in-time evidence and cross-examine supporting versus contradictory research.
4. Design controlled **Strategy Experiments** spanning chronological walk-forward windows and out-of-sample partitions (strictly respecting sealed Holdout Partition 4).
5. Execute backtests under retail **14.0 bps round-trip friction** and penalize data-mining selection bias via **Deflated Sharpe Ratio (DSR)** and **False Discovery Rate (FDR)** corrections.
6. Submit qualified, unfalsified candidate strategies to the existing **PromotionGate** for attributable dual-human authorization (`LEAD_RESEARCHER` & `RISK_OFFICER`).
7. Expose the entire discovery, hypothesis, experiment, and governance lifecycle in the **Desktop Intelligence Workspace**.

---

## 1. Existing Implementations & Capability Audit (18 Areas)

A detailed audit of the existing codebase was conducted across `research/hypothesis/`, `candidate_improvement/`, `backtesting/`, `learning/`, `analysis/`, and `desktop/`.

| # | Capability Area | Existing Implementation | Audit Status | Detailed Findings & Technical Assessment |
| :-: | :--- | :--- | :---: | :--- |
| **1** | **Strategy Opportunity Discovery** | `analysis/outcome_diagnostics.py`<br>`research/discovery/synthesizer.py` | **MISSING** | Phase 2 outputs `TradeDiagnosisResult` and Phase 3 outputs `ResearchSynthesisReport`, but no automated engine clusters diagnostic defects, regime decay, or research findings into ranked strategy improvement opportunities. |
| **2** | **Hypothesis Generation** | `research/hypothesis/builder.py`<br>`desktop/server.py:POST /api/hypotheses` | **PARTIAL** | `StrategyHypothesisBuilder.create_hypothesis()` exists, but relies on manual parameter specification. No autonomous agent synthesizes a valid, rule-conditioned hypothesis from an identified opportunity. |
| **3** | **Falsifiable Hypothesis Contracts** | `research/hypothesis/models.py` | **COMPLETE** | `StrategyHypothesis` defines discrete `RuleCondition` objects, `FalsificationCriterion` (`metric`, `operator`, `threshold`, `rationale`), and strictly rejects `UNFALSIFIABLE_PATTERNS` ("always profitable", "never loses", etc.). |
| **4** | **Supporting & Contradictory Evidence** | `research/hypothesis/models.py` | **PARTIAL** | Contract supports `evidence_references: tuple[EvidenceReference, ...]` and `rejected_evidence: tuple[Mapping[str, str], ...]`. However, automated extraction and classification of conflicting vs supporting literature from Phase 3 knowledge base is missing. |
| **5** | **Point-in-Time Evidence Validation** | `research/hypothesis/validator.py` | **COMPLETE** | `HypothesisValidator.validate()` enforces strict causal temporal boundaries: `available_at <= decision_timestamp`, rejects future evidence, and verifies 64-char SHA-256 provenance hashes. |
| **6** | **SHA-256 Evidence Lineage** | `research/hypothesis/models.py`<br>`experiments/lineage.py` | **COMPLETE** | `StrategyHypothesis.fingerprint()` computes deterministic 64-char SHA-256 hash across hypothesis ID, version, target symbol, conditions, criteria, and evidence hashes. |
| **7** | **Hypothesis Versioning** | `research/hypothesis/models.py` | **COMPLETE** | Implements `HypothesisRevision` tracking `version`, `timestamp`, `author`, `summary_of_changes`, and `fingerprint`. Maintains immutable audit history. |
| **8** | **Experiment Design** | `experiments/definition.py`<br>`research/hypothesis/backtest_bridge.py` | **PARTIAL** | `ExperimentDefinition` exists, and `HypothesisBacktestBridge` generates `EXP-{id}-{version}` with parameters and failure criteria. However, automated design of control baselines, multi-window walk-forward splits, and parameter grid boundaries is missing. |
| **9** | **Controlled Historical Backtesting** | `backtesting/engine.py`<br>`research/hypothesis/backtest_bridge.py` | **COMPLETE** | `HistoricalBacktestEngine` executes historical replay against real 5m parquet bars, enforcing next-bar open execution without lookahead leakage. |
| **10**| **Walk-Forward Validation** | `backtesting/walk_forward.py` | **PARTIAL** | `WalkForwardTradingReport` and chronological purged expanding window splits exist in `backtesting/walk_forward.py`, but are not autonomously wired into `HypothesisBacktestBridge` or the hypothesis evaluation workflow. |
| **11**| **Out-of-Sample Evaluation** | `candidate_improvement/holdout_guard.py`<br>`data/holdout_policy.py` | **COMPLETE** | Partitions P1 (Train), P2 (Validation), P3 (OOS) are supported. Partition 4 (`P4_FINAL_OUT_OF_SAMPLE_HOLDOUT`) is strictly sealed and protected by `HoldoutGuard`. |
| **12**| **Transaction-Cost & Slippage Modelling** | `backtesting/costs.py` | **COMPLETE** | `CostConfig` models retail friction: 14.0 bps round-trip friction, STT (0.025% on sell), exchange turnover fees (0.00345%), SEBI charges, GST (18%), and stamp duty (0.003% on buy). |
| **13**| **Statistical Significance Testing** | `backtesting/metrics.py` | **PARTIAL** | Basic metrics (`win_rate`, `profit_factor`, `max_drawdown`, `sharpe_ratio`, sample size `>= 10`) exist. Formal hypothesis testing (t-tests of Sharpe, bootstrap confidence intervals) is not integrated into invalidation criteria. |
| **14**| **Multiple-Testing & Selection-Bias Protection** | None | **MISSING** | No Deflated Sharpe Ratio (Bailey & López de Prado), White's Reality Check, or False Discovery Rate (Benjamini-Hochberg) adjustment exists to penalize repeated trial mining. |
| **15**| **Candidate Strategy Creation** | `candidate_improvement/engine.py` | **PARTIAL** | `CandidateImprovementEngine.propose()` creates `CandidateImprovementProposal` from `LearningExperience`, but there is no automated adapter linking an unfalsified `StrategyHypothesis` to a candidate proposal. |
| **16**| **Candidate Evaluation & Comparison** | `candidate_improvement/evaluator.py`<br>`candidate_improvement/ranking.py` | **COMPLETE** | `CandidateEvaluator` evaluates candidates against baseline champion metrics; `CandidateRanker` ranks candidates by net PnL, profit factor, win rate, and drawdown. |
| **17**| **Governance Approval & Dual-Signoff** | `candidate_improvement/promotion_gate.py`<br>`candidate_improvement/champion_controller.py` | **COMPLETE** | `PromotionGate` evaluates proposals for `PENDING_APPROVAL`. Dual attributable authorization (`LEAD_RESEARCHER` & `RISK_OFFICER`) is strictly enforced; live broker execution is never enabled. |
| **18**| **Desktop Visibility & Auditability** | `desktop/server.py`<br>`desktop/index.html` | **PARTIAL** | Desktop server exposes `/api/hypotheses` and `/api/experiments`, and UI renders basic tables. Lacks views for strategy opportunities, automated hypothesis generation logs, walk-forward performance curves, and candidate promotion workflow progress. |

---

## 2. Target Architecture Specification

Phase 4 introduces an end-to-end, autonomous research loop organized into seven modular capabilities:

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                        PHASE 4 AUTONOMOUS STRATEGY LAB ARCHITECTURE                    │
└────────────────────────────────────────────────────────────────────────────────────────┘

    [Phase 2 Trade Diagnostics]         [Phase 3 Research Corpus]       [Market Feed / Regimes]
                │                                    │                              │
                └───────────────────┬────────────────┴──────────────────────────────┘
                                    │
                                    ▼
       ┌─────────────────────────────────────────────────────────┐
       │   A. Strategy Opportunity Discovery Engine               │
       │      - Cluster trade loss defects (regime, cost, SL)    │
       │      - Rank alpha opportunities by expected impact       │
       │      - Formulate targeted research mandates             │
       └────────────────────────────┬────────────────────────────┘
                                    │
                                    ▼
       ┌─────────────────────────────────────────────────────────┐
       │   B. Autonomous Hypothesis Generator                    │
       │      - Synthesize StrategyHypothesis contracts          │
       │      - Discrete entry & exit RuleConditions             │
       │      - Multi-metric FalsificationCriteria               │
       │      - Query Phase 3 RAG for supporting / contradictory │
       └────────────────────────────┬────────────────────────────┘
                                    │
                                    ▼
       ┌─────────────────────────────────────────────────────────┐
       │   C. Causal Evidence Validator                          │
       │      - Verify available_at <= decision_timestamp        │
       │      - Validate SHA-256 provenance hashes               │
       │      - Reject future-data lookahead leakage             │
       └────────────────────────────┬────────────────────────────┘
                                    │
                                    ▼
       ┌─────────────────────────────────────────────────────────┐
       │   D. Strategy Experiment Designer                       │
       │      - Bind baseline champion strategy                  │
       │      - Construct chronological walk-forward windows     │
       │      - Set 14.0 bps friction & slippage models          │
       │      - Compute deterministic experiment configuration   │
       └────────────────────────────┬────────────────────────────┘
                                    │
                                    ▼
       ┌─────────────────────────────────────────────────────────┐
       │   E. Strategy Lab Engine (Backtest + Walk-Forward + DSR)│
       │      - Historical Replay on 5m Parquet bars             │
       │      - Purged Walk-Forward cross-validation             │
       │      - Evaluate empirical falsification criteria        │
       │      - Deflated Sharpe Ratio (selection-bias penalty)   │
       │      - False Discovery Rate (FDR) multiple-testing test │
       └────────────────────────────┬────────────────────────────┘
                                    │
                   ┌────────────────┴────────────────┐
                   │                                 │
           [If Falsified]                     [If Unfalsified]
                   │                                 │
                   ▼                                 ▼
       ┌──────────────────────┐        ┌──────────────────────────────────────────┐
       │ Mark REJECTED        │        │ F. Candidate Governance Adapter          │
       │ Log failure rationale│        │    - Adapt StrategyHypothesis to         │
       │ Update opportunity   │        │      CandidateImprovementProposal        │
       └──────────────────────┘        │    - Register LineageRecord in registry  │
                                       │    - Submit to PromotionGate             │
                                       │    - Await Dual Attributable Signoff     │
                                       └─────────────────────┬────────────────────┘
                                                             │
                                                             ▼
                                       ┌──────────────────────────────────────────┐
                                       │ G. Desktop Strategy Lab Workspace        │
                                       │    - Discovered Opportunities View       │
                                       │    - Hypothesis Pipeline & Status View   │
                                       │    - Walk-Forward Equity Curves          │
                                       │    - Candidate Governance Signoff Desk   │
                                       └──────────────────────────────────────────┘
```

---

## 3. Detailed Component Designs

### Component A: Strategy Opportunity Discovery Engine (`research/hypothesis/opportunity.py`)
- **Inputs:**
  - `TradeDiagnosisResult` records from `outcome_diagnostics.jsonl` (Phase 2): Identifies systematic loss conditions (`REGIME_MISMATCH`, `STOP_TOO_TIGHT`, `COST_DRAG_DEFEAT`, `PREDICTION_CALIBRATION_ERROR`).
  - `ResearchSynthesisReport` records from `research_syntheses.jsonl` (Phase 3): Provides external market microstructure evidence, volatility regime signals, and corporate events.
  - Active market regime metrics from `multi_stock/scanner.py`.
- **Output Contract:** `StrategyOpportunity`
  - `opportunity_id: str` (e.g. `OPP-REGIME-RELIANCE-001`)
  - `symbol: str`
  - `trigger_defect: DiagnosticClassification`
  - `priority_score: float` (0.0 to 1.0, weighted by financial loss magnitude and frequency)
  - `target_regime: str` (e.g. `SIDEWAYS_CONSOLIDATION`, `HIGH_VOLATILITY`)
  - `recommended_research_topics: tuple[str, ...]`
  - `status: OpportunityStatus` (`OPEN`, `INVESTIGATING`, `HYPOTHESIS_FORMULATED`, `CLOSED`)

### Component B: Autonomous Hypothesis Generator (`research/hypothesis/generator.py`)
- **Mechanism:** Takes a prioritized `StrategyOpportunity` and relevant `ResearchDocument` / `ResearchSynthesisReport` items from `ResearchKnowledgeBase` via `SemanticRAGRetriever`.
- **Logic:**
  - Generates discrete, deterministic `RuleCondition` objects (e.g. `IndicatorCondition(indicator="ADX", operator="<", threshold=25.0)` for sideways filter; `IndicatorCondition(indicator="ATR_14", operator=">", threshold=1.5)` for dynamic stop loss).
  - Automatically extracts and cites `EvidenceReference` entries from Phase 3 documents with SHA-256 provenance hashes.
  - Generates opposing/contradictory evidence references into `rejected_evidence` to prevent confirmation bias.
  - Attaches standard and custom `FalsificationCriterion` metrics.
  - Computes deterministic SHA-256 `fingerprint()`.

### Component C: Causal Evidence Validator (`research/hypothesis/validator.py`)
- Reuses existing `HypothesisValidator`.
- Verifies:
  1. `available_at <= decision_timestamp` across all cited evidence.
  2. Provenance hash is exactly 64-char hex SHA-256.
  3. Rejects unfalsifiable assertions via `UNFALSIFIABLE_PATTERNS`.
  4. Requires at least one supporting and records all contradictory evidence.

### Component D: Strategy Experiment Designer (`research/hypothesis/experiment_designer.py`)
- Converts validated `StrategyHypothesis` into structured `ExperimentPlan`:
  - `experiment_id: str` (e.g. `EXP-HYP-REGIME-001-v1.0.0`)
  - `baseline_strategy_id: str` (`STRAT-CHAMPION-v1.0`)
  - `target_symbol: str`
  - `train_window: tuple[str, str]` (Partition 1: e.g. 2026-08-03 to 2026-08-25)
  - `validation_window: tuple[str, str]` (Partition 2: e.g. 2026-08-26 to 2026-09-05)
  - `oos_window: tuple[str, str]` (Partition 3: e.g. 2026-09-06 to 2026-09-15)
  - `walk_forward_folds: int` (default 5 chronological folds with 2-day purging)
  - `cost_config: CostConfig` (enforcing 14.0 bps friction)
  - `experiment_config_hash: str` (SHA-256 of all parameters)

### Component E: Strategy Lab Execution Engine (`research/hypothesis/lab_engine.py`)
- Evaluates candidate experiments across 3 stages:
  1. **Historical Backtest Replay:** Evaluates primary metrics against baseline champion on Partition 1 & 2.
  2. **Purged Walk-Forward Cross-Validation:** Runs `WalkForwardEngine` with purged boundaries between expanding training and test windows.
  3. **Multiple-Testing & Statistical Significance Audit:**
     - **Deflated Sharpe Ratio (DSR):** Computes variance of trial Sharpe ratios, skewness, and kurtosis to calculate the probability that the observed Sharpe ratio is a statistical fluke resulting from data mining:
       $$DSR = \Phi\left(\frac{(SR - SR^*)\sqrt{T-1}}{\sqrt{1 - \gamma_3 SR + \frac{\gamma_4 - 1}{4} SR^2}}\right)$$
     - **False Discovery Rate (FDR):** Implements Benjamini-Hochberg procedure across all active experiments to control family-wise error rate.
- Automatically marks hypothesis as `BACKTESTED` (if all falsification criteria pass and $DSR \ge 0.95$) or `REJECTED` (if any criterion triggered).

### Component F: Candidate Governance Bridge (`research/hypothesis/governance_bridge.py`)
- Adapts unfalsified `StrategyHypothesis` and `HypothesisEvaluationResult` into `CandidateImprovementProposal`:
  - Maps rule changes into permitted `ALLOWED_CHANGE_FIELDS` in `CandidateChangeField`.
  - Attaches `LineageRecord` linking back to the hypothesis fingerprint and research evidence hashes.
  - Submits proposal to `PromotionGate.evaluate_for_promotion()`.
  - Produces `PromotionDecisionRecord` with state `PENDING_APPROVAL`.
  - Requires attributable signoffs (`LEAD_RESEARCHER` and `RISK_OFFICER`) via `ChampionController`.
  - Zero live broker orders; `live_broker_locked=True` invariant maintained.

### Component G: Desktop Intelligence Workspace Integration (`desktop/server.py` & `desktop/index.html`)
- Extends existing desktop server with endpoints:
  - `GET /api/strategy-lab/opportunities`: Returns ranked strategy opportunities.
  - `GET /api/strategy-lab/pipeline`: Returns status of active hypotheses (DRAFT, VALIDATING, LAB_TESTING, FALSIFIED, PENDING_APPROVAL).
  - `GET /api/strategy-lab/experiments/{id}/walk-forward`: Returns fold-by-fold equity curves and purge telemetry.
  - `POST /api/strategy-lab/governance/signoff`: Attributable dual-auth signoff endpoint.
- UI enhancements inside `desktop/index.html`:
  - **Strategy Lab Tab**: Unified view displaying opportunity discovery, hypothesis builder, backtest/walk-forward performance metrics, and governance signoffs.

---

## 4. Required Architecture Diagrams

### Diagram 1: Existing Architecture
```mermaid
flowchart TD
    subgraph Phase1["Phase 1: Paper Review Bridge"]
        UI[Desktop Review UI] -->|POST /api/review| BRIDGE[PaperReviewBridge]
        BRIDGE --> PEE[PaperExitEngine]
        PEE --> POS[Open Positions]
    end

    subgraph Phase2["Phase 2: Closed-Loop Attribution"]
        POS --> OUT[TradeOutcome]
        OUT --> ATTR[AttributionAdapter]
        ATTR --> DIAG[TradeErrorAnalyzer & Diagnostics]
        DIAG --> EXP[LearningExperience]
    end

    subgraph Phase3["Phase 3: Autonomous Discovery"]
        DIAG --> ATGEN[AutonomousTaskGenerator]
        ATGEN --> ENG[AutonomousResearchEngine]
        ENG --> SEC[ResearchSecurityGate & DNS Pinning]
        SEC --> KB[(ResearchKnowledgeBase JSONL)]
        KB --> RAG[SemanticRAGRetriever]
        RAG --> SYN[ResearchSynthesizer]
    end

    subgraph ExistingHypothesis["Existing Manual Hypothesis Lab (C02/C06)"]
        SYN -.->|MANUAL GAP| SHB[StrategyHypothesisBuilder]
        SHB --> STORE[(registered_hypotheses.jsonl)]
        STORE --> HBB[HypothesisBacktestBridge]
        HBB --> HBE[HistoricalBacktestEngine]
        HBE -.->|MANUAL GAP| CIE[CandidateImprovementEngine]
        CIE --> PG[PromotionGate]
        PG --> CHMP[(champion_state.jsonl)]
    end
```

### Diagram 2: Proposed Phase 4 Architecture
```mermaid
flowchart TD
    subgraph DataInputs["Evidence & Trigger Sources"]
        D1[Phase 2 Trade Diagnostics]
        D2[Phase 3 Research Knowledge Base]
        D3[Market Regime Scanner]
    end

    subgraph Phase4["Phase 4: Autonomous Strategy Lab Engine"]
        OPP[A. Strategy Opportunity Discovery]
        HYP[B. Autonomous Hypothesis Generator]
        VAL[C. Causal Evidence Validator]
        EXP[D. Strategy Experiment Designer]
        LAB[E. Strategy Lab Engine]
        DSR[Deflated Sharpe Ratio & FDR Auditor]
        BRG[F. Candidate Governance Bridge]
    end

    subgraph Governance["Production Governance & Storage"]
        PG[PromotionGate]
        CC[ChampionController Dual-Signoff]
        CHMP[(champion_state.jsonl)]
    end

    subgraph UI["Desktop Intelligence Workspace"]
        DESK[Desktop Server & UI Strategy Lab View]
    end

    DataInputs --> OPP
    OPP --> HYP
    HYP --> VAL
    VAL --> EXP
    EXP --> LAB
    LAB --> DSR
    DSR -->|Unfalsified & DSR >= 0.95| BRG
    DSR -->|Falsified or DSR < 0.95| REJ[Mark Hypothesis REJECTED]
    BRG --> PG
    PG --> CC
    CC --> CHMP
    Phase4 --> DESK
```

### Diagram 3: End-to-End Data Flow
```mermaid
sequenceDiagram
    participant D as Phase 2 Diagnostics
    participant R as Phase 3 Knowledge Base
    participant O as Opportunity Engine
    participant H as Hypothesis Generator
    participant V as Evidence Validator
    participant E as Experiment Designer
    participant L as Strategy Lab Engine
    participant G as Governance Bridge
    participant P as Promotion Gate

    D->>O: Push TradeDiagnosisResult (e.g. REGIME_MISMATCH)
    R->>O: Push ResearchSynthesisReport
    O->>H: StrategyOpportunity (ranked & prioritized)
    H->>R: Semantic RAG query for literature & models
    R->>H: Supporting & contradictory evidence
    H->>V: Draft StrategyHypothesis with RuleConditions & FalsificationCriteria
    V->>V: Validate point-in-time causality & SHA-256 hashes
    V->>E: Validated StrategyHypothesis
    E->>L: ExperimentPlan (Walk-Forward windows, 14 bps friction)
    L->>L: Run Backtest Replay + Purged Walk-Forward
    L->>L: Compute Deflated Sharpe Ratio (DSR) & FDR
    alt Falsified or Low DSR
        L->>H: Update status=REJECTED with failure rationale
    else Unfalsified & Statistically Significant
        L->>G: HypothesisEvaluationResult + LineageRecord
        G->>P: Submit CandidateImprovementProposal
        P-->>G: PENDING_APPROVAL (Awaiting Lead Researcher & Risk Officer)
    end
```

### Diagram 4: Hypothesis Lifecycle
```mermaid
stateDiagram-v2
    [*] --> DRAFT: Autonomous Generator Formulates
    DRAFT --> VALIDATED: Passes Causal Point-in-Time Validator
    DRAFT --> REJECTED: Fails Causal Integrity or Unfalsifiable
    VALIDATED --> LAB_TESTING: Experiment Designer Builds Plan
    LAB_TESTING --> FALSIFIED: Invalidation Criteria Triggered (<50% WR, Negative Net PnL)
    LAB_TESTING --> OVERFIT_REJECTED: Fails Deflated Sharpe Ratio (DSR < 0.95)
    LAB_TESTING --> BACKTESTED: Passes Historical Replay + Walk-Forward + DSR
    BACKTESTED --> AWAITING_REVIEW: Submitted to Promotion Gate
    AWAITING_REVIEW --> REJECTED: Rejected by Governance Review
    AWAITING_REVIEW --> APPROVED_CHAMPION: Dual Attributable Signoff Granted
    FALSIFIED --> [*]
    REJECTED --> [*]
    OVERFIT_REJECTED --> [*]
    APPROVED_CHAMPION --> [*]
```

### Diagram 5: Experiment Lifecycle
```mermaid
stateDiagram-v2
    [*] --> DESIGNED: Hypotheses mapped to Folds & Costs
    DESIGNED --> BACKTESTING: Historical Replay on P1/P2
    BACKTESTING --> WALK_FORWARD: Chronological Expanding Windows (P1..P3)
    WALK_FORWARD --> STAT_AUDIT: Deflated Sharpe Ratio & FDR Calculation
    STAT_AUDIT --> FALSIFIED_AUDIT: PnL <= 0, DD > Ceiling, or DSR < 0.95
    STAT_AUDIT --> PASSED_AUDIT: All Criteria Passed & Statistically Significant
    PASSED_AUDIT --> PROPOSAL_GENERATED: CandidateImprovementProposal Emitted
    FALSIFIED_AUDIT --> [*]
    PROPOSAL_GENERATED --> [*]
```

### Diagram 6: Candidate Governance Workflow
```mermaid
flowchart LR
    P[Candidate Proposal] --> V1[Holdout Sealing Check]
    V1 -->|Partition 4 Sealed| V2[Friction Check: 14 bps]
    V2 -->|Covered| V3[Lineage Verification]
    V3 -->|SHA-256 Valid| PA[State: PENDING_APPROVAL]
    PA --> S1[Lead Researcher Signoff]
    S1 --> S2[Risk Officer Signoff]
    S2 --> CH[Approved Champion State Update]
```

### Diagram 7: Failure and Recovery Flow
```mermaid
flowchart TD
    CRASH[Process Crash / Restart / Power Loss] --> REC[Process Recovery Lifecycle]
    REC --> R1[Rehydrate HypothesisStore JSONL]
    REC --> R2[Rehydrate ExperimentRegistry JSONL]
    REC --> R3[Verify Holdout Partition 4 Sealing]
    R3 -->|Sealed| R4[Scan Active Experiment State]
    R3 -->|Corrupted/Tampered| PANIC[Halt System & Emit Security Alert]
    R4 --> RESUME[Resume Strategy Lab Sweeps Safely]
```

---

## 5. Security and Quantitative Integrity Invariants

The following invariants are hard constraints embedded into every Phase 4 module:

1. **Live Broker Locked:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly frozen in code and environment.
2. **Zero Live Orders:** Exactly 0 real broker orders may be emitted. All testing occurs in simulation/paper harnesses.
3. **Risk Sizing Frozen:** `RiskConfig(allow_resize=False)` strictly enforced. No autonomous adjustment of leverage or risk ceilings.
4. **Holdout Partition 4 Pristine:** Partition 4 (`P4_FINAL_OUT_OF_SAMPLE_HOLDOUT`) is never touched, read, or trained upon during hypothesis generation or lab backtesting.
5. **No Lookahead Leakage:** Point-in-time checks enforce `available_at <= decision_timestamp` on all research evidence and candle data.
6. **No Arbitrary Code Execution:** Generated hypotheses are represented strictly as structured data (`RuleCondition` with whitelist of approved indicators and operators). No dynamic `eval()`, `exec()`, or unverified script execution.
7. **Multiple-Testing Correction:** No strategy candidate is advanced without passing the Deflated Sharpe Ratio ($DSR \ge 0.95$) and False Discovery Rate (FDR) filters.
8. **Reproducibility:** Every experiment must produce identical metrics when executed with the same configuration hash and dataset version.

---

## 6. Gap Assessment Table

| Capability | Existing Implementation | Gap | Required Work | Dependencies | Priority | Status |
| :--- | :--- | :--- | :--- | :--- | :---: | :---: |
| **Strategy Opportunity Discovery** | `outcome_diagnostics.py`<br>`synthesizer.py` | No automated engine detects or ranks opportunities from error clusters and research. | Build `StrategyOpportunityDiscoveryEngine` clustering trade loss defects and research findings. | Phase 2 & 3 | P1 | **MISSING** |
| **Hypothesis Generation Engine** | `builder.py` | Requires manual argument passing; no automated synthesis of rule conditions. | Implement `AutonomousHypothesisGenerator` mapping opportunities into structured `StrategyHypothesis`. | Opportunity Engine | P1 | **MISSING** |
| **Falsifiable Hypothesis Contracts** | `models.py` | None; contract exists and enforces criteria and unfalsifiable pattern rejection. | Reuse existing `StrategyHypothesis`, `FalsificationCriterion`, `RuleCondition`. | None | P1 | **COMPLETE** |
| **Supporting / Contradictory Evidence** | `models.py` | Hypotheses accept evidence, but automated extraction of contradictory literature is absent. | Wire `SemanticRAGRetriever` to extract both supporting and opposing evidence. | Phase 3 RAG | P2 | **PARTIAL** |
| **Point-in-Time Evidence Validator** | `validator.py` | None; causal cutoff and provenance hashing are verified and tested. | Reuse existing `HypothesisValidator`. | None | P1 | **COMPLETE** |
| **Cryptographic Evidence Lineage** | `models.py`<br>`experiments/lineage.py` | None; SHA-256 fingerprinting is verified. | Reuse `fingerprint()` and `LineageRecord`. | None | P1 | **COMPLETE** |
| **Hypothesis Versioning** | `models.py` | None; `HypothesisRevision` records full audit trail. | Reuse existing revision schema. | None | P2 | **COMPLETE** |
| **Strategy Experiment Designer** | `experiments/definition.py` | No automated mapping from hypothesis to multi-window walk-forward splits. | Implement `StrategyExperimentDesigner` creating standardized `ExperimentPlan`. | Hypothesis Generator | P1 | **PARTIAL** |
| **Controlled Historical Backtesting** | `backtesting/engine.py` | None; 14 bps friction and next-bar execution are verified. | Reuse `HistoricalBacktestEngine` and `HypothesisBacktestBridge`. | None | P1 | **COMPLETE** |
| **Purged Walk-Forward Validation** | `backtesting/walk_forward.py` | Engine exists but not wired to autonomous hypothesis evaluation. | Wire `WalkForwardTradingReport` into `StrategyLabEngine`. | Backtesting Engine | P1 | **PARTIAL** |
| **Out-of-Sample Holdout Guard** | `candidate_improvement/holdout_guard.py` | None; Partition 4 sealing is enforced. | Reuse `HoldoutGuard`. | None | P1 | **COMPLETE** |
| **Cost & Slippage Modeling** | `backtesting/costs.py` | None; 14 bps retail friction model is verified. | Reuse `CostConfig`. | None | P1 | **COMPLETE** |
| **Statistical Significance Testing** | `backtesting/metrics.py` | Formal hypothesis tests (t-tests, bootstrap confidence intervals) missing. | Implement statistical significance tests in `metrics.py`. | Backtesting Metrics | P2 | **PARTIAL** |
| **Multiple-Testing / Selection Bias** | `research/hypothesis/dsr.py`<br>`fdr.py`<br>`correlation.py`<br>`statistical_assessment.py` | Fully implemented and verified in Phase 4.4. Closed-form DSR, PSR, Frobenius effective rank ($M_{eff}$), and BH/BY False Discovery Rate controls. | Verified via `tests/research/test_phase4_4_multiple_testing_defense.py` (32/32 passing). | Backtesting / Statistics | P1 | **COMPLETE** |
| **Candidate Proposal Creation** | `candidate_improvement/engine.py` | No automated bridge from unfalsified hypothesis to candidate proposal. | Implement `CandidateGovernanceBridge` converting hypothesis to `CandidateImprovementProposal`. | Candidate Engine | P1 | **PARTIAL** |
| **Candidate Evaluation & Ranking** | `candidate_improvement/evaluator.py`<br>`ranking.py` | None; candidate evaluation and ranking exist. | Reuse `CandidateEvaluator` and `CandidateRanker`. | None | P2 | **COMPLETE** |
| **Governance Approval & Dual-Signoff** | `candidate_improvement/promotion_gate.py`<br>`champion_controller.py` | None; dual-key signoff and safety gates exist. | Reuse `PromotionGate` and `ChampionController`. | None | P1 | **COMPLETE** |
| **Desktop Workspace Integration** | `desktop/server.py`<br>`desktop/index.html` | Lacks views for opportunities, automated lab progress, and walk-forward charts. | Extend desktop server routes and index.html UI with Strategy Lab view. | Desktop Server | P2 | **PARTIAL** |

---

## 7. Modular Implementation Roadmap for Phase 4

Phase 4 is broken into six dependency-ordered, independently testable engineering modules:

### Module 4.1: Opportunity Discovery & Evidence Ingestion Engine
- **Objective:** Detect and prioritize strategy improvement opportunities from Phase 2 diagnostics and Phase 3 research synthesis.
- **Files to Reuse:** `analysis/outcome_diagnostics.py`, `research/discovery/synthesizer.py`, `research/discovery/knowledge_base.py`.
- **New Files:** `research/hypothesis/opportunity.py`, `tests/research/test_opportunity_discovery.py`.
- **Contracts:** `StrategyOpportunity`, `OpportunityCluster`, `OpportunityStatus`.
- **Acceptance Criteria:** Successfully clusters repeated trade loss defects, scores priority, and emits structured opportunities without human input.

### Module 4.2: Autonomous Hypothesis Generator & Falsification Contracts [COMPLETED & VERIFIED]
- **Status:** COMPLETE (`research/hypothesis/generator.py`, `research/hypothesis/regime_resolver.py`, `research/hypothesis/qualification.py`, `tests/research/test_phase4_2_autonomous_hypothesis_generator.py`).
- **Objective:** Autonomously generate testable `StrategyHypothesis` instances from ranked opportunities and literature.
- **Files Reused:** `research/hypothesis/models.py`, `research/hypothesis/builder.py`, `research/hypothesis/validator.py`, `research/hypothesis/opportunity.py`, `research/hypothesis/store.py`.
- **New Files:** `research/hypothesis/generator.py`, `research/hypothesis/regime_resolver.py`, `research/hypothesis/qualification.py`, `tests/research/test_phase4_2_autonomous_hypothesis_generator.py`, `docs/STOCK_BOT_PHASE_4_2_HYPOTHESIS_GENERATOR_REPORT.md`.
- **Contracts:** `OpportunityQualifier`, `CausalRegimeResolver`, `AutonomousHypothesisGenerator`, `RuleConditionBuilder`, `FalsificationCriterionBuilder`, `HypothesisOrchestrator`.
- **Acceptance Criteria:** Automatically synthesizes valid, rule-conditioned hypotheses with discrete indicators, 14 bps friction criteria, and SHA-256 fingerprints. Verified with 29/29 dedicated tests and release gate certified.

### Module 4.3: Experiment Designer & Walk-Forward Strategy Lab
- **Objective:** Convert hypotheses into controlled multi-window walk-forward experiments and execute backtest replays.
- **Files to Reuse:** `research/hypothesis/backtest_bridge.py`, `backtesting/engine.py`, `backtesting/walk_forward.py`, `backtesting/costs.py`.
- **New Files:** `research/hypothesis/experiment_designer.py`, `research/hypothesis/lab_engine.py`, `tests/research/test_strategy_lab_engine.py`.
- **Contracts:** `ExperimentPlan`, `StrategyLabExecutionResult`.
- **Acceptance Criteria:** Executes chronological expanding walk-forward windows with 2-day purging; evaluates falsification criteria strictly against 14 bps friction.

### Module 4.4: Statistical Significance & Multiple-Testing Bias Defense
- **Objective:** Protect against data mining and p-hacking through Deflated Sharpe Ratio (DSR) and False Discovery Rate (FDR) penalties.
- **Files to Reuse:** `backtesting/metrics.py`.
- **New Files:** `research/hypothesis/statistical_tests.py`, `tests/research/test_multiple_testing_defense.py`.
- **Contracts:** `DeflatedSharpeResult`, `FdrCorrectionResult`.
- **Acceptance Criteria:** Accurately penalizes trial counts; rejects candidate strategies that have high nominal Sharpe ratios but fail $DSR \ge 0.95$.

### Module 4.5: Candidate Governance Bridge & Promotion Adapter
- **Objective:** Connect unfalsified, statistically verified hypotheses to the existing candidate improvement and promotion governance pipeline.
- **Files to Reuse:** `candidate_improvement/engine.py`, `candidate_improvement/promotion_gate.py`, `candidate_improvement/champion_controller.py`, `experiments/lineage.py`.
- **New Files:** `research/hypothesis/governance_bridge.py`, `tests/research/test_candidate_governance_bridge.py`.
- **Contracts:** `CandidateImprovementProposal` emission from `StrategyHypothesis`.
- **Acceptance Criteria:** Generates immutable `LineageRecord`, submits candidate to `PromotionGate`, transitions state to `PENDING_APPROVAL`, and requires dual human signoff.

### Module 4.6: Desktop Strategy Lab Intelligence Workspace
- **Objective:** Provide operator visibility into discovered opportunities, active hypotheses, walk-forward performance, and governance reviews.
- **Files to Reuse:** `desktop/server.py`, `desktop/read_models.py`, `desktop/index.html`.
- **New Files:** None (extend existing desktop modules).
- **API & UI Impact:** Adds `/api/strategy-lab/*` endpoints; adds dedicated Strategy Lab tab with interactive modals and lineage inspection.
- **Acceptance Criteria:** Desktop renders opportunities, hypotheses, walk-forward results, and governance signoff controls without creating a separate application.

---

## 8. Summary of Findings & Next Steps

1. **What already exists:** Foundational hypothesis data contracts, falsifiability assertion validators, point-in-time causality checks, SHA-256 fingerprinting, 14 bps friction backtesting, purged walk-forward splitting, holdout partitioning, and dual-auth promotion governance.
2. **What is genuinely missing:** Autonomous opportunity discovery from trade diagnostics, autonomous hypothesis synthesis from literature, multiple-testing selection bias protection (Deflated Sharpe Ratio / FDR), and the automated adapter bridge to `PromotionGate`.
3. **What must be extended instead of rebuilt:** `research/hypothesis/models.py` (reuse contracts), `research/hypothesis/validator.py` (reuse causal validator), `backtesting/walk_forward.py` (wire into lab), and `desktop/server.py` / `desktop/index.html` (extend existing UI).
4. **Current Invariants:** Live broker locked (`STOCK_BOT_LIVE_BROKER_ENABLED=false`), zero real orders, risk frozen (`allow_resize=False`), Partition 4 sealed (`SEALED_PRISTINE`), 48-hour news freshness policy preserved.

*Awaiting explicit user authorization before beginning implementation of Module 4.1.*


# Phase 19: Candidate Improvement Engine

## 1. Overview & Objective

The **Candidate Improvement Engine** translates validated empirical trading evidence from **Phase 17 (Error Analysis)** and **Phase 18 (Learning Engine)** into explicit, versioned, and immutable candidate improvement proposals.

It evaluates those proposals across rigorous, multi-stage validation systems (causal backtesting, leakage & lookahead audits, out-of-sample data, and chronological walk-forward analysis) and preserves a non-negotiable separation between research candidates and production/champion trading behavior.

> [!IMPORTANT]
> The engine is designed to improve the **quality of the strategy-development process**; it does not assume that every candidate improves profitability, nor does it ever automatically promote candidates or execute live orders.

---

## 2. Architecture & Subsystems

```mermaid
flowchart TD
    subgraph Evidence Sources
        P17["Phase 17 Error Analysis<br/>(PatternFinding / Loss Clusters)"]
        P18["Phase 18 Learning Engine<br/>(LearningExperience / LearningEvidence)"]
    end

    subgraph Phase 19 Engine
        CIE["CandidateImprovementEngine"]
        PROP["CandidateImprovementProposal<br/>(Immutable, Lineage-Tracked)"]
        MAT["materialize_strategy_config()<br/>(Pure Research StrategyConfig)"]
        EVAL["CandidateEvaluator"]
        STORE["CandidateImprovementStore<br/>(Append-Only Ledger)"]
    end

    subgraph Validation Gates
        LEAK["Leakage & Bias Audit<br/>(backtesting.leakage_audit)"]
        CUTOFF["Causal Cutoff & Chronology Screen"]
        OOS["Out-of-Sample Comparative Evaluation<br/>(Net PnL after costs, drawdown, win rate)"]
        WF["Walk-Forward Validation<br/>(backtesting.walk_forward)"]
    end

    subgraph Decisions & Governance
        DEC{"Validation Outcome"}
        BLOCKED["BLOCKED<br/>(Leakage, Lookahead, Post-Cutoff)"]
        REJ["REJECTED<br/>(Deteriorated Net PnL, Max DD, Small N)"]
        ELIG["ELIGIBLE_FOR_REVIEW<br/>(Superior Net Risk-Adjusted Profile)"]
        GATE["Phase 20 Promotion Gate<br/>(Controlled Governance Only)"]
    end

    P17 -->|propose_from_error_analysis| CIE
    P18 -->|propose_from_learning_evidence| CIE
    CIE --> PROP
    PROP --> MAT
    MAT --> EVAL
    PROP --> EVAL

    EVAL --> CUTOFF
    EVAL --> LEAK
    EVAL --> OOS
    EVAL --> WF

    CUTOFF & LEAK & OOS & WF --> DEC
    DEC -->|Violations| BLOCKED
    DEC -->|Underperformance| REJ
    DEC -->|All Gates Pass| ELIG
    ELIG -.->|Requires Explicit Approval| GATE
    EVAL --> STORE
```

---

## 3. Core Contracts & Data Models

### 3.1 `CandidateStatus`
- `PROPOSED`: Initial immutable research proposal.
- `EVALUATING`: Active execution in validation sandbox.
- `VALIDATED`: Intermediate validation completed.
- `ELIGIBLE_FOR_REVIEW`: All validation gates passed; ready for human/governance review.
- `REJECTED`: Fails performance, drawdown, or sample size thresholds.
- `BLOCKED`: Fail-closed on leakage, temporal lookahead, or schema corruption.

### 3.2 `CandidateImprovementProposal`
Immutable data contract containing:
- `candidate_id`: Unique proposal identifier.
- `parent_version`: Baseline/champion strategy version (e.g., `STRAT-v1.0`).
- `status`: Current lifecycle state (`CandidateStatus`).
- `hypothesis` & `rationale`: Evidence-backed reasoning linking the proposed change to the observed failure pattern.
- `parameter_changes`: Exact whitelisted key-value parameter mutations (from `CandidateChangeField`).
- `baseline_strategy_fingerprint`: SHA-256 fingerprint of the baseline configuration.
- `experiment_definition_fingerprint`: SHA-256 fingerprint of the frozen experiment spec.
- `source_evidence_ids` & `source_trade_ids`: Full provenance linking back to Phase 17/18 findings.
- `created_at` & `causal_cutoff`: Temporal boundary timestamps preventing look-ahead.
- `validation_fingerprints` & `rejection_reasons`: Full audit trail of evaluation results.

### 3.3 `CandidateComparisonReport`
Contains comparative metrics between baseline and candidate:
- `net_pnl`: Net cumulative PnL after transaction costs and commissions.
- `expectancy`: Average trade return.
- `max_drawdown`: Peak-to-trough equity drawdown.
- `win_rate`: Percentage of profitable trades.
- `profit_factor`: Gross profit / gross loss.
- `regime_breakdown`: Performance partitioned by market regime (`TREND_UP`, `RANGE`, etc.).
- `leakage_passed`, `oos_passed`, `walk_forward_passed`, `sample_size_passed`.
- `decision`: Final status classification (`ELIGIBLE_FOR_REVIEW`, `REJECTED`, or `BLOCKED`).

---

## 4. Strict Safety & Boundary Enforcements

1. **Zero Strategy Mutation**: Production/champion strategy objects are strictly immutable. Candidates are materialized into detached research-only configurations.
2. **Zero Broker/Execution Access**: No broker order routing, placement, modification, or BUY/SELL execution.
3. **No Automatic Promotion**: Passing validation stages marks a candidate as `ELIGIBLE_FOR_REVIEW`, never `PROMOTED`.
4. **Fail-Closed Gatekeeper**: If leakage is detected or dataset timestamps exceed `causal_cutoff`, the candidate is immediately `BLOCKED`.
5. **Net Cost Awareness**: Raw predictive accuracy is never accepted as proof of trading profitability; all trade metrics deduct slippage and commissions.

---

## 5. Verification & Test Suite

All 54 tests in `tests/candidate_improvement/` pass:
- Extended contracts, immutability, and lineage validation.
- Ingestion of Phase 17 `PatternFinding` and Phase 18 `LearningEvidence`.
- Store append-only integrity, JSONL persistence, and duplicate conflict rejection.
- Fail-closed blocking on causal boundary and leakage violations.
- Rejection on insufficient sample size, deteriorated net PnL, or excessive drawdown.
- Approval of superior candidates as `ELIGIBLE_FOR_REVIEW` without promoting.
- Proof of zero broker execution authority and unmutated baseline.


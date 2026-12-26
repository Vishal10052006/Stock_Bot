# STOCK_BOT — PHASE 20: PROMOTION GOVERNANCE & CHAMPION/CHALLENGER CONTROLLER

**Module Scope:** C06 (Strategy Comparison and Promotion Gate) & E05 (Safe Model/Strategy Release Gate)  
**Status:** IMPLEMENTED AND VERIFIED  
**Repository Branch:** `feat/module1-paper-evidence-integrity`  
**Live Broker Order Execution:** `LOCKED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  

---

## 1. Overview & Objective

Phase 20 introduces the formal promotion governance layer for Phase 19 candidate strategy improvements. It bridges research experimentation and operational paper trading under strict, fail-closed governance.

### Core Principles
1. **Research Eligibility is Not Approval**: A candidate passing comparative evaluation (`ELIGIBLE_FOR_REVIEW`) only earns the right to enter promotion review; it is never automatically released.
2. **Deterministic Promotion Gate**: The `PromotionGate` produces an immutable `PromotionDecisionRecord` strictly distinguishing `BLOCKED`, `REJECTED`, and `PENDING_APPROVAL`.
3. **Attributable Dual-Authorization Governance**: Prior subsystems relied on a single textual `evaluator`. Phase 20 formalizes a multi-role dual-authorization contract requiring distinct human sign-offs (e.g., `LEAD_RESEARCHER` and `RISK_OFFICER`) cryptographically bound to the candidate and evaluation fingerprints.
4. **Append-Only Champion Lineage**: The existing champion is never overwritten. Each release appends a new `ChampionRecord` pointing back to its parent and rollback target.
5. **Controlled Paper Release & Safe Rollback**: Promotion activates candidates strictly in paper/shadow execution. Observed regressions automatically trigger rollback to the last verified champion.
6. **Live Broker Safety Lock**: Live broker execution remains disabled (`assert_live_broker_locked()`). No broker order placement APIs are imported or called.

---

## 2. Architecture & Data Contracts

### 2.1 Extended Lifecycle States (`CandidateStatus`)
```text
PROPOSED ──> EVALUATING ──> VALIDATED ──> ELIGIBLE_FOR_REVIEW
                                                 │
                   ┌─────────────────────────────┴─────────────────────────────┐
                   ▼                                                           ▼
       [PromotionGate Fails]                                        [PromotionGate Passes]
             BLOCKED                                                    PENDING_APPROVAL
           or REJECTED                                                         │
                                                                   [Human Dual Authorization]
                                                                               │
                                                                               ▼
                                                               APPROVED_FOR_CONTROLLED_RELEASE
                                                                               │
                                                                  [Controlled Paper Release]
                                                                               │
                                                                               ▼
                                                                            RELEASED
                                                                               │
                                                                  [Health Regression Detected]
                                                                               │
                                                                               ▼
                                                                          ROLLED_BACK
```

### 2.2 Primary Data Structures

#### `HumanApproval`
- `approval_id: str`
- `reviewer_id: str` (Unique reviewer identifier)
- `reviewer_role: str` (`LEAD_RESEARCHER`, `RISK_OFFICER`, `SYSTEM_OPERATOR`)
- `candidate_id: str`
- `candidate_fingerprint: str` (SHA-256 bound to exact candidate proposal)
- `evaluation_fingerprint: str` (SHA-256 bound to exact comparative evaluation report)
- `release_intent: str` (`"CONTROLLED_PAPER_RELEASE"`)
- `approved_at: str` (Timezone-aware ISO-8601)
- `signature: str` (SHA-256 hash of all canonical approval fields)

#### `PromotionDecisionRecord`
- `decision_id: str`
- `candidate_id: str`
- `proposed_champion_version: str`
- `baseline_version: str`
- `baseline_fingerprint: str`
- `candidate_fingerprint: str`
- `evaluation_fingerprint: str`
- `decision_state: PromotionDecisionState` (`BLOCKED`, `REJECTED`, `PENDING_APPROVAL`, `APPROVED_FOR_CONTROLLED_RELEASE`)
- `validation_outcomes: Mapping[str, bool]`
- `blocking_reasons: tuple[str, ...]`
- `required_approval_roles: tuple[str, ...]`
- `approvals: tuple[HumanApproval, ...]`
- `gate_policy_version: str`
- `audit_evidence_references: tuple[str, ...]`
- `created_at: str`
- `decided_by: str`
- `fingerprint: str` (Immutable SHA-256 identity)

#### `ChampionRecord`
- `champion_id: str`
- `champion_version: str` (e.g. `STRAT-v1.1`)
- `parent_lineage: str | None` (e.g. `STRAT-v1.0`)
- `candidate_id: str | None`
- `candidate_fingerprint: str | None`
- `promotion_decision_id: str | None`
- `promotion_decision_fingerprint: str | None`
- `release_status: str` (`"ACTIVE"`, `"PAPER_CONTROLLED"`, `"ROLLED_BACK"`, `"SUPERSEDED"`)
- `strategy_config_fingerprint: str`
- `parameter_changes: tuple[tuple[str, str], ...]`
- `regression_evidence: tuple[str, ...]`
- `rollback_target: str | None`
- `rollback_reason: str | None`
- `created_at: str`
- `fingerprint: str` (Immutable SHA-256 identity)

---

## 3. Governance Policies & Promotion Rules

### 3.1 Policy Gap Reconciliation
In earlier modules (`self_learning/promotion.py`, `ml/model_registry.py`), promotion checks accepted a single textual `evaluator` and `approval_reference`. Phase 20 establishes a formal policy contract:
- `PromotionPolicy(required_roles=("LEAD_RESEARCHER", "RISK_OFFICER"), min_distinct_reviewers=2, max_approval_age_hours=24.0)`
- Dual authorization is mandatory by default: a single person signing both roles is rejected with `GovernanceApprovalError`.
- Missing, duplicated, stale, or fingerprint-mismatched approvals fail closed.

### 3.2 Evaluation Gate Preconditions
A candidate is evaluated by `PromotionGate` against the following requirements:
1. `lifecycle_status_eligible`: Must be `ELIGIBLE_FOR_REVIEW`.
2. `parent_champion_matched`: Must match the active champion version.
3. `lineage_complete`: Complete dataset, feature, model, strategy, experiment, and evidence IDs.
4. `evidence_fingerprints_bound`: Report candidate and baseline fingerprints must match proposal and champion.
5. `validation_gates`:
   - `leakage_audit_passed == True`
   - `out_of_sample_passed == True`
   - `walk_forward_passed == True`
   - `sample_size_passed == True`
6. `quantitative_performance`:
   - Net PnL must be superior to baseline.
   - Max drawdown must remain within `max_paper_drawdown_limit` (default 0.25).
   - Drawdown degradation must remain within `max_drawdown_degradation_tolerance` (default 0.05).

---

## 4. Controlled Release & Safe Rollback

1. **Controlled Paper Release**:
   - `ChampionController.controlled_release_to_paper()` creates a `ChampionRecord` in `PAPER_CONTROLLED` status.
   - Live broker execution is locked (`assert_live_broker_locked()`).
   - The candidate proposal status advances to `RELEASED`.

2. **Health Monitoring & Regression Detection**:
   - `ChampionController.evaluate_release_health()` monitors paper trades for:
     - Paper max drawdown breach (> 0.25)
     - Drawdown degradation breach (> 0.05)
     - Negative expectancy after 10+ paper trades

3. **Deterministic Rollback**:
   - `ChampionController.rollback()` restores the `rollback_target` champion as `ACTIVE`.
   - Records the rollback reason, timestamp, and regression evidence.
   - Marks the candidate proposal as `ROLLED_BACK`.
   - Preserves complete lineage history without destructive state mutations.

---

## 5. Verification & Test Evidence

All 71 candidate improvement and promotion governance tests pass with 0 warnings:
```bash
.venv/bin/python -m pytest tests/candidate_improvement/ -v
# 71 passed in 1.37s
```

All 433 broader regression tests across all related subsystems pass:
```bash
.venv/bin/python -m pytest tests/candidate_improvement tests/jarvis tests/desktop tests/backtesting tests/strategy tests/trading tests/risk tests/journal -q
# 433 passed in 7.29s
```


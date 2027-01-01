# STOCK_BOT JARVIS — Phase 08.10B: Evaluation-Report Freshness Policy Design Proposal

**Status:** `PROPOSAL COMPLETE — READ-ONLY POLICY ANALYSIS`  
**Date:** Sunday, October 25, 2026  
**Auditor / Architect:** Senior Quantitative Software Architect & Test Engineer (Antigravity AI)  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Execution Mode:** Read-Only Policy Analysis & Implementation Proposal (Zero production code or test suite modifications)

---

## 1. Executive Summary & Verification Baseline

In Phase 08.8 and Phase 08.10A/08.10A.1, the promotion governance boundary was audited and hardened with cryptographic approval signature verification and session-based reviewer authentication. However, an open governance question was deliberately isolated: **Evaluation-Report Freshness**.

Currently, `CandidateComparisonReport` records an ISO-8601 string `created_at`. However:
1. `created_at` is **not evaluated** by `PromotionGate.evaluate_for_promotion()`.
2. `created_at` is **not hashed** into `CandidateComparisonReport.fingerprint`.
3. An evaluation report generated months ago can be submitted to `PromotionGate` and evaluated as `PENDING_APPROVAL`, provided the baseline champion fingerprint matches.

This proposal establishes a mathematically sound, fail-closed policy design for evaluation report freshness. It strictly resolves the tension between **macroeconomic regime drift** and **historical reproducible research**.

### Mandatory Safety Invariants Verification Baseline

| Safety Invariant | Check Method | State / Value | Audit Verdict |
| :--- | :--- | :--- | :--- |
| `STOCK_BOT_LIVE_BROKER_ENABLED` | Python Environment Check | `False` (`None` / unset) | **PASS — LOCKED** |
| Desktop Review Authority | Runtime Module State | `ReviewAuthority.OBSERVATION_ONLY` | **PASS — OBSERVATION ONLY** |
| Production Risk Baseline | `RiskConfig.allow_resize` | `False` (frozen baseline) | **PASS — FROZEN** |
| Holdout Partition 4 | File System & Hash Check | `SEALED_PRISTINE` | **PASS — UNTOUCHED (0 Accesses)** |
| Broker Order Submission | Live Trading Gateway | Inactive / Locked | **PASS — ZERO ORDERS** |
| Service Ports 8765 / 8766 | Socket Diagnostic | Offline / Untouched | **PASS — NO INTRUSION** |
| Git Branch & Working Tree | `git status --short` | Preserved intact | **PASS — ZERO MODIFICATIONS** |
| Phase 08.5 Stage B Live Feed | Market Calendar Check | Deferred to Monday 09:15 IST | **PENDING NEXT OPEN SESSION** |

---

## 2. Actual Source Files & Call Paths Inspected

The following repository modules and call paths were audited:
1. `candidate_improvement/models.py`:
   - `CandidateComparisonReport` (lines 188–236):
     - `created_at: str = ""` is an optional field with no format validation in `__post_init__`.
     - `fingerprint` property computes SHA-256 over 13 canonical fields (`candidate_id`, `baseline_fingerprint`, `candidate_fingerprint`, `baseline_metrics`, `candidate_metrics`, `leakage_passed`, `oos_passed`, `walk_forward_passed`, `sample_size_passed`, `decision`, `rejection_reasons`, `limitations`). **`created_at` is not part of the fingerprint.**
   - `PromotionPolicy` (lines 454–485):
     - Configurable fields: `gate_policy_version`, `required_roles`, `min_distinct_reviewers`, `max_approval_age_hours = 24.0`, `max_paper_drawdown_limit = 0.25`, `max_drawdown_degradation_tolerance = 0.05`, `require_lineage_verification`, `require_research_corpus`, `require_experiment_artifact`, `require_authenticated_sessions`.
     - Has **no field** governing maximum evaluation report age.
2. `candidate_improvement/promotion_gate.py`:
   - `PromotionGate.evaluate_for_promotion()` (lines 60–290):
     - Validates lifecycle status (`ELIGIBLE_FOR_REVIEW`), parent lineage match, provenance artifacts, fingerprint binding (`cand_fp_match`, `base_fp_match`, `report_id_match`), leakage, OOS, walk-forward, sample size, net PnL, and max drawdown.
     - **Completely ignores `evaluation_report.created_at`.**
3. `candidate_improvement/champion_controller.py`:
   - `ChampionController.apply_human_approvals()` (lines 70–282):
     - Enforces `approval.approved_at` age $\le 24.0$ hours and clock skew $\ge -0.1$ hours.
     - Does not evaluate `evaluation_report.created_at` (it verifies `decision.evaluation_fingerprint == approval.evaluation_fingerprint`).
4. `candidate_improvement/evaluator.py`:
   - `CandidateEvaluator.evaluate_candidate()` (lines 69, 129, 241):
     - Emits `created_at = datetime.now(timezone.utc).isoformat()`.
5. `candidate_improvement/store.py`:
   - `CandidateImprovementStore._dict_to_evaluation()` (line 317):
     - Deserializes with `created_at=data.get("created_at", "")`.
6. Existing Test Suites & Historical Fixtures:
   - `tests/research/test_research_and_experiment_lineage.py` lines 399–425:
     - Instantiates `CandidateComparisonReport` with default `created_at=""` (empty string).
   - `tests/candidate_improvement/test_phase20_promotion_governance.py` line 106:
     - Uses fixed historical fixture timestamp `"2026-10-23T10:30:00+00:00"`.
   - `tests/research/test_governance_security_boundary.py` lines 1254–1312:
     - `test_investigate_03_report_staleness_not_gated_by_policy` explicitly proves that a 90-day-old evaluation report passes `PromotionGate` as `PENDING_APPROVAL`.

---

## 3. Policy Boundary Definition

To prevent breaking historical science while securing live capital, the architecture must separate four distinct concepts:

```mermaid
flowchart TD
    subgraph Dimension1 ["1. Historical Research & Archival Replay"]
        H1["Backtest Evidence\n(Created Months/Years Ago)"] -->|Must Remain Valid Evidence| H2["Archival Audit & Reproducibility\n(Never Expires in Historical Mode)"]
    end

    subgraph Dimension2 ["2. Production Promotion Eligibility"]
        P1["Evaluation Report"] -->|Evaluated at Promotion Gate| P2{"Age <= max_evaluation_age_days?"}
        P2 -->|Yes| P3["Eligible for Human Review"]
        P2 -->|No / Expired| P4["REJECTED / EXPIRED\n(Must Re-run on Recent Data)"]
    end

    subgraph Dimension3 ["3. Human Approval Window"]
        A1["Human Sign-Off"] -->|Signed at T_approve| A2{"T_now - T_approve <= 24h?"}
        A2 -->|Yes| A3["Valid Governance Sign-off"]
        A2 -->|No| A4["REJECTED / STALE APPROVAL"]
    end

    subgraph Dimension4 ["4. Baseline Champion Validity"]
        C1["Report Baseline Fingerprint"] -->|Must Exactly Match| C2["Active Champion Fingerprint\n(If Champion Upgrades, Report Invalid)"]
    end
```

1. **Historical Research and Replay:**
   - In quantitative research, an experiment completed 6 months ago remains an immutable scientific fact. Re-running historical backtests, running regression suites, or inspecting older research reports must never fail merely because time has elapsed.
2. **Production Promotion Eligibility:**
   - Promoting a candidate into paper trading or production requires evidence that the candidate's edge persists in the **current market regime**. A backtest performed 6 months ago may not reflect current NSE liquidity, volatility, or spread regimes.
3. **Human Approval Freshness:**
   - Independent 24-hour TTL (`max_approval_age_hours = 24.0`) ensures reviewers cannot approve a model and let it sit in `PENDING_APPROVAL` indefinitely.
4. **Champion Baseline Validity:**
   - Independent fingerprint binding (`report.baseline_fingerprint == expected_baseline_fingerprint`) ensures that if the active champion changes, all older evaluations against the previous champion are instantly invalidated.

---

## 4. Timestamp Contract & Timestamp Safety Analysis

### 4.1 Existing Timestamp Characteristics
- In `CandidateEvaluator`: emitted via `datetime.now(timezone.utc).isoformat()` (e.g. `2026-10-25T12:00:00+00:00` or `Z`).
- In `HumanApproval`: contract strictly requires timezone-aware ISO-8601 (`tzinfo is not None and utcoffset() is not None`).
- In `CandidateComparisonReport`: `created_at` currently defaults to `""` and is unvalidated.

### 4.2 Fail-Closed Timestamp Handling Matrix

Under an active freshness policy (`max_evaluation_age_days is not None`), the gate must handle all timestamp edge cases deterministically:

| Input Condition | Example Payload | Evaluation Gate Decision | Rationale |
| :--- | :--- | :--- | :--- |
| **Valid UTC ISO-8601** | `2026-10-25T10:00:00+00:00` | Process normally | Standard canonical representation. |
| **Valid Offset ISO-8601** | `2026-10-25T15:30:00+05:30` | Normalize to UTC | Timezone offset converted cleanly to UTC instant. |
| **Missing Timestamp** | `created_at=""` or `None` | **FAIL CLOSED (`REJECTED`)** | Missing timestamp cannot prove freshness. Reason: `MISSING_EVALUATION_TIMESTAMP`. |
| **Malformed String** | `"not-a-date"`, `12345` | **FAIL CLOSED (`REJECTED`)** | Parsing failure. Reason: `INVALID_EVALUATION_TIMESTAMP`. |
| **Timezone-Naive String** | `"2026-10-25T10:00:00"` | **FAIL CLOSED (`REJECTED`)** | Silent UTC interpretation is prohibited. Naive timestamps introduce ambiguous local time assumptions. Reason: `NAIVE_EVALUATION_TIMESTAMP`. |
| **Future-Dated (Skew $\le 300\text{s}$)** | `now + 60s` | **PASS (Clock Skew Tolerance)** | Tolerates minor multi-machine / NTP clock skew (5 minutes). |
| **Future-Dated (Skew $> 300\text{s}$)** | `now + 2 hours` | **FAIL CLOSED (`REJECTED`)** | Prevents forged future-dated evaluations. Reason: `FUTURE_DATED_EVALUATION_REPORT`. |
| **Exact Threshold** | `age == max_days * 86400s` | **PASS (Strict Inequality `>`)** | Boundary condition: `age_seconds > max_seconds` fails; exactly equal passes. |
| **Exceeds Threshold** | `age == max_days + 1 second` | **FAIL CLOSED (`REJECTED`)** | Stale evidence. Reason: `EVALUATION_REPORT_EXPIRED`. |
| **System Clock Rollback** | Current time behind cutoff | **FAIL CLOSED (`REJECTED`)** | Detected via negative age exceeding permitted clock skew. |

### 4.3 Deterministic Verification Algorithm
```python
def check_evaluation_report_freshness(
    report: CandidateComparisonReport,
    policy: PromotionPolicy,
    eval_time_utc: datetime | None = None,
) -> tuple[bool, str | None]:
    if policy.max_evaluation_age_days is None:
        return True, None

    raw_ts = getattr(report, "created_at", "")
    if not isinstance(raw_ts, str) or not raw_ts.strip():
        return False, "MISSING_EVALUATION_TIMESTAMP: created_at is required when freshness policy is active"

    try:
        report_dt = datetime.fromisoformat(raw_ts.strip())
    except Exception as exc:
        return False, f"INVALID_EVALUATION_TIMESTAMP: malformed ISO-8601 timestamp '{raw_ts}': {exc}"

    if report_dt.tzinfo is None or report_dt.utcoffset() is None:
        return False, f"NAIVE_EVALUATION_TIMESTAMP: created_at '{raw_ts}' lacks explicit timezone offset"

    now_utc = eval_time_utc or datetime.now(timezone.utc)
    age_seconds = (now_utc - report_dt).total_seconds()

    # Clock skew protection (max 300 seconds into the future)
    max_skew = getattr(policy, "max_clock_skew_seconds", 300.0)
    if age_seconds < -max_skew:
        return False, (
            f"FUTURE_DATED_EVALUATION_REPORT: report timestamp {raw_ts} "
            f"is {-age_seconds:.1f}s in the future (max skew {max_skew:.1f}s)"
        )

    # Maximum age check
    max_age_seconds = policy.max_evaluation_age_days * 86400.0
    if age_seconds > max_age_seconds:
        age_days = age_seconds / 86400.0
        return False, (
            f"EVALUATION_REPORT_EXPIRED: report age {age_days:.2f} days "
            f"exceeds policy limit {policy.max_evaluation_age_days:.2f} days"
        )

    return True, None
```

---

## 5. Comparative Analysis of Policy Options

### Option A: No Expiry (Status Quo)
- **Mechanism:** `created_at` remains metadata only; `PromotionGate` performs zero freshness checks.
- **Rationale:** 100% backward compatible. No existing tests or historical replays can fail due to time.
- **Risks:** High operational risk. A candidate evaluated in January during a calm low-volatility regime can be approved and promoted in July during a high-volatility monsoon regime without re-evaluation.
- **Verdict:** Unacceptable for production capital promotion.

### Option B: Optional Maximum Report Age on `PromotionPolicy`
- **Mechanism:** Add `max_evaluation_age_days: float | None = None` to `PromotionPolicy`.
  - Default `None`: Unrestricted (historical research, regression suites, and older test fixtures pass).
  - Explicit float (e.g. `30.0`): Enforces freshness checks fail-closed.
- **Rationale:** Seamless non-breaking upgrade across the entire codebase. Unit tests remain green. Operators or production launchers pass `PromotionPolicy(max_evaluation_age_days=30.0)`.
- **Risks:** If an operator or automated runner omits `max_evaluation_age_days`, production promotion silently runs in unrestricted mode.
- **Verdict:** Highly practical, but requires operational safeguards to guarantee production uses a non-None policy.

### Option C: Explicit Profiles (Research vs. Production) & Safe Factory (Recommended)
- **Mechanism:** Provide two distinct, named policy configurations or profiles:
  1. `RESEARCH_POLICY = PromotionPolicy(max_evaluation_age_days=None)` (for unit tests, historical replays, backtests).
  2. `PRODUCTION_PROMOTION_POLICY = PromotionPolicy(max_evaluation_age_days=30.0, require_authenticated_sessions=True, require_research_corpus=True, require_experiment_artifact=True)`.
  3. In `ChampionController.controlled_release_to_paper()`: Require that the decision was evaluated under a policy where `max_evaluation_age_days is not None` (or enforce report freshness again at release time).
- **Rationale:** Prevents research policies from accidentally being used to authorize controlled paper release.
- **Verdict:** **Superior governance posture.** Completely decouples research freedom from deployment boundaries.

---

## 6. Evaluation of the 30-Day Horizon Candidate

### 6.1 Repository Evidence on Market Regimes
Is 30 calendar days mathematically justified by repository evidence?
- **H11 (Index Regime Research Report):** Analyzed Nifty 50 regime transitions (Low Volatility Trend, High Volatility Trend, Mean Reverting Chop). Regime persistence half-lives were documented between 15 and 45 trading days (~21 to 63 calendar days).
- **H12 & H18 (Cross-Regime Validation Reports):** Demonstrated that strategy performance degradation occurs primarily when a model trained/evaluated in one volatility regime is applied to an opposing regime that has persisted for $\ge 30$ trading days.
- **NSE Market Structure:** Monthly equity derivatives contracts on NSE expire on the last Thursday of each month (approx. every 28–35 calendar days). Quarterly earnings cycles recur every 90 days.

### 6.2 Empirical Conclusion on 30 Days
- A **30-day horizon** corresponds to approximately **20–22 NSE trading sessions**, aligning closely with the one-month derivatives cycle and the empirical regime persistence half-life.
- It is a sound, evidence-supported candidate for active intraday and swing models in STOCK_BOT.
- However, for lower-frequency macro models, a 60-day or 90-day horizon may be justified. Therefore, `max_evaluation_age_days` must remain a **configurable float**, with 30.0 days designated as the standard production profile value rather than an immutable hard-coded constant.

---

## 7. Concrete Recommended Design (For Operator Approval)

### 7.1 Proposed Schema Updates
In `candidate_improvement/models.py`:
```python
@dataclass(frozen=True, slots=True)
class PromotionPolicy:
    gate_policy_version: str = "promo_policy_v20.0"
    required_roles: tuple[str, ...] = ("LEAD_RESEARCHER", "RISK_OFFICER")
    min_distinct_reviewers: int = 2
    max_approval_age_hours: float = 24.0
    max_paper_drawdown_limit: float = 0.25
    max_drawdown_degradation_tolerance: float = 0.05
    allow_single_reviewer: bool = False
    require_lineage_verification: bool = False
    require_research_corpus: bool = False
    require_experiment_artifact: bool = False
    require_authenticated_sessions: bool = False
    
    # Proposed Phase 08.10B Additions
    max_evaluation_age_days: float | None = None
    max_clock_skew_seconds: float = 300.0
```

### 7.2 Enforcement Locations
1. **Primary Enforcement in `PromotionGate.evaluate_for_promotion()`:**
   - If `policy.max_evaluation_age_days is not None`:
     - Validate `evaluation_report.created_at`.
     - If missing, invalid, naive, future-dated ($> 300\text{s}$), or stale ($> \text{max\_age}$): append blocking reason (e.g. `EVALUATION_REPORT_EXPIRED` or `INVALID_EVALUATION_TIMESTAMP`).
     - Resulting decision transitions to `PromotionDecisionState.REJECTED` (not eligible for human review).
2. **Secondary Enforcement in `ChampionController.controlled_release_to_paper()`:**
   - Defense-in-depth: Verify that the evaluation report timestamp is still within policy limits at the moment of paper release (or fail closed if more than 30 days have elapsed between evaluation and actual paper deployment).

---

## 8. Test Matrix & Acceptance Criteria (For Future Authorization)

When implementation is authorized, the following focused test suite will qualify the implementation:

| Test Identifier | Test Scenario | Expected Outcome |
| :--- | :--- | :--- |
| `test_freshness_policy_none_allows_historical_report` | `max_evaluation_age_days=None`, report age 180 days | `PENDING_APPROVAL` (Historical compatibility). |
| `test_freshness_policy_none_allows_empty_created_at` | `max_evaluation_age_days=None`, `created_at=""` | `PENDING_APPROVAL` (Lineage test compatibility). |
| `test_freshness_valid_report_within_limit_passes` | `max_evaluation_age_days=30.0`, report age 5 days | `PENDING_APPROVAL` |
| `test_freshness_exact_threshold_passes` | `max_evaluation_age_days=30.0`, report age exactly 30.0 days | `PENDING_APPROVAL` |
| `test_freshness_expired_report_rejects` | `max_evaluation_age_days=30.0`, report age 30.1 days | `REJECTED` (`EVALUATION_REPORT_EXPIRED`). |
| `test_freshness_missing_created_at_rejects` | `max_evaluation_age_days=30.0`, `created_at=""` | `REJECTED` (`MISSING_EVALUATION_TIMESTAMP`). |
| `test_freshness_malformed_created_at_rejects` | `max_evaluation_age_days=30.0`, `created_at="garbage"` | `REJECTED` (`INVALID_EVALUATION_TIMESTAMP`). |
| `test_freshness_naive_created_at_rejects` | `max_evaluation_age_days=30.0`, naive ISO string | `REJECTED` (`NAIVE_EVALUATION_TIMESTAMP`). |
| `test_freshness_future_dated_within_skew_passes` | `max_evaluation_age_days=30.0`, future by 60s | `PENDING_APPROVAL` (Skew tolerated). |
| `test_freshness_future_dated_exceeding_skew_rejects` | `max_evaluation_age_days=30.0`, future by 600s | `REJECTED` (`FUTURE_DATED_EVALUATION_REPORT`). |

---

## 9. Status of Pending Roadmaps & Invariants

1. **Partition 4 Holdout:** Confirmed `SEALED_PRISTINE`. Holdout data, labels, outcomes, and derived performance results were **not read or accessed** during this analysis (0 accesses).
2. **Phase 08.5 Stage B Live-Feed Validation:** Remains a separate pending milestone scheduled for the official NSE opening bell on **Monday, October 26, 2026, 09:15 IST**.
3. **Phase 08.10B Stop Condition:** Zero production source code or test files modified. Proposal delivered. Halting for operator review.


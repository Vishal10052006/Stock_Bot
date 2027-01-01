# STOCK_BOT — Phase 08.10C: Evaluation Freshness Enforcement & Provenance Integrity Report

**Execution Date:** 2026-10-25T18:38:00+05:30  
**Status:** COMPLETE — QUALIFIED WITH EVIDENCE  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Pipeline State:** All 441 automated tests passing across governance security, candidate improvement, lineage, jarvis resilience, desktop shell, and integration suites.

---

## 1. Executive Summary & Mandatory Safety Invariants

Phase 08.10C implements the formal evaluation-report freshness policy and provenance integrity binding at the promotion boundary in `candidate_improvement/`. This enforcement eliminates the risk that stale candidate evaluation evidence or in-memory timestamp tampering could deceive governance gates or reviewers into approving and deploying outdated strategy models.

All mandatory safety invariants were maintained throughout implementation and qualification:

| Safety Invariant | Required State | Verified State | Audit Evidence |
| :--- | :--- | :--- | :--- |
| Live Broker Execution | Strictly Disabled (`false`) | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Verified in environment; `assert_live_broker_locked()` active |
| Review Authority | `OBSERVATION_ONLY` | `OBSERVATION_ONLY` | Verified across all test harnesses and runtime configurations |
| Risk Configuration | `allow_resize=False` | `RiskConfig(allow_resize=False)` | Frozen production risk model invariant |
| Partition 4 Holdout | `SEALED_PRISTINE` | 0 holdout accesses | Sealed partition never accessed, queried, or referenced |
| Git Tree Integrity | Branch Preserved | `feat/module1-paper-evidence-integrity` | Zero destructive commands; all pre-existing changes preserved intact |
| Local Services | Undisturbed | Ports 8765/8766 untouched | No daemons or web servers interrupted or restarted |

---

## 2. Policy Semantics & Configuration Interface

The promotion policy model (`candidate_improvement.models.PromotionPolicy`) was upgraded with three explicit, fail-closed configuration attributes:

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
    require_persisted_evaluation: bool = False
    max_evaluation_age_days: float | None = None
    max_clock_skew_seconds: float = 300.0
```

### Configuration Validation
In `PromotionPolicy.__post_init__()`, values are strictly validated:
- `max_evaluation_age_days`: If not `None`, must be a finite, non-negative `float` or `int`. Rejects `NaN`, `inf`, and negative values with `ValueError`.
- `max_clock_skew_seconds`: Must be a finite, non-negative `float` or `int`. Rejects `NaN`, `inf`, and negative values with `ValueError`.
- Backward Compatibility: When `max_evaluation_age_days is None` (the default), evaluation freshness checks are bypassed, ensuring 100% backward compatibility with existing historical research replays and test fixtures where `created_at=""`.

---

## 3. Provenance Integrity & Anti-Tampering Architecture

### The Fingerprint Exemption & Provenance Binding
In `CandidateComparisonReport`, the cryptographic `fingerprint` property computes a SHA-256 digest over quantitative metrics and validation gate outcomes (`candidate_id`, `baseline_fingerprint`, `candidate_fingerprint`, metrics, and gates), but intentionally **excludes `created_at`** to maintain deterministic metric identity regardless of report re-serialization.

Consequently, an adversary could modify `evaluation_report.created_at` in-memory without changing `evaluation_report.fingerprint`.

To defeat this attack vector, `PromotionGate.evaluate_for_promotion()` connects to the append-only `CandidateImprovementStore`:
1. **Authoritative Persistence Check**: If `store` is provided (or if `require_persisted_evaluation=True`), the gate fetches `persisted_report = store.get_evaluation(candidate.candidate_id)`.
2. **Fingerprint Verification**: Asserts `persisted_report.fingerprint == evaluation_report.fingerprint`. Discrepancies fail closed with `EVALUATION_FINGERPRINT_MISMATCH`.
3. **In-Memory Tampering Detection**: Compares `persisted_report.created_at == evaluation_report.created_at`. If the submitted report's timestamp differs from the persisted record, the gate records `validation_outcomes["evaluation_provenance_verified"] = False` and blocks promotion with `TIMESTAMP_TAMPERING`.
4. **Authoritative Timestamp Source**: The persisted report's `created_at` timestamp is designated as the authoritative timestamp for all freshness calculations.

---

## 4. Freshness Gate Logic & Exact-Boundary Verification

When `policy.max_evaluation_age_days is not None`, `PromotionGate.evaluate_for_promotion()` executes fail-closed timestamp validation:

1. **Missing or Empty**: If `created_at` is missing or whitespace, blocks with `MISSING_EVALUATION_TIMESTAMP`.
2. **Malformed ISO String**: If `datetime.fromisoformat()` fails, blocks with `INVALID_EVALUATION_TIMESTAMP`.
3. **Timezone-Naive Rejection**: If `dt.tzinfo` is `None` or has no UTC offset, blocks with `NAIVE_EVALUATION_TIMESTAMP`. Silent assumption of UTC is strictly prohibited.
4. **Clock Skew Enforcement**:
   - Compares evaluation time against current UTC time: $\Delta = T_{\text{now}} - T_{\text{eval}}$.
   - If $\Delta < - \text{max\_clock\_skew\_seconds}$ ($T_{\text{eval}}$ is $> 300\text{s}$ in the future), blocks with `FUTURE_DATED_EVALUATION_REPORT`.
   - If $-300\text{s} \le \Delta < 0$, permitted clock skew is accepted and effective age is clamped to $0.0\text{s}$.
5. **Exact Boundary Semantics**:
   $$\text{effective\_age\_seconds} = \max(0.0, T_{\text{now}} - T_{\text{eval}})$$
   $$\text{max\_age\_seconds} = \text{max\_evaluation\_age\_days} \times 86400.0$$
   - If $\text{effective\_age\_seconds} > \text{max\_age\_seconds}$: blocks with `EVALUATION_REPORT_EXPIRED`.
   - If $\text{effective\_age\_seconds} \le \text{max\_age\_seconds}$: passes with `validation_outcomes["evaluation_freshness_verified"] = True`.

---

## 5. Defense-in-Depth at Release Gate

In addition to gate evaluation, `ChampionController.controlled_release_to_paper()` enforces defense-in-depth re-verification:
- Between initial review sign-off and scheduled release to paper, an evaluation report could become stale.
- `controlled_release_to_paper()` checks `self.policy.max_evaluation_age_days`. If set, it re-fetches the evaluation report from `self.store.get_evaluation(decision.candidate_id)` (or uses an explicit argument).
- It verifies timezone awareness, clock skew, and checks $(T_{\text{now}} - T_{\text{eval}}) \le \text{max\_age\_seconds}$.
- If expired at release time, release is aborted immediately by raising `GovernanceApprovalError("Evaluation report expired prior to release...")`.

---

## 6. Adversarial Security Qualification Test Suite

14 focused adversarial test cases were designed and added to `tests/research/test_governance_security_boundary.py`:

| Test ID | Test Name | Target Vulnerability / Boundary | Result |
| :--- | :--- | :--- | :--- |
| `10C-01` | `test_sec_10c_01_fresh_report_accepted_under_strict_policy` | Fresh report (5 days old vs 30 days limit) passes gate with `PENDING_APPROVAL` | PASS |
| `10C-02` | `test_sec_10c_02_expired_report_rejected` | Stale evaluation (35 days old vs 30 days limit) blocked with `EVALUATION_REPORT_EXPIRED` | PASS |
| `10C-03` | `test_sec_10c_03_exact_age_boundary_passes_and_exceeding_rejects` | Boundary check: $T_{\text{eval}} = T_{\text{now}} - 30\text{d}$ passes; $T_{\text{now}} - 30\text{d} - 1\text{s}$ blocked | PASS |
| `10C-04` | `test_sec_10c_04_missing_timestamp_rejected` | Empty `created_at=""` fails closed with `MISSING_EVALUATION_TIMESTAMP` | PASS |
| `10C-05` | `test_sec_10c_05_malformed_timestamp_rejected` | Invalid ISO string fails closed with `INVALID_EVALUATION_TIMESTAMP` | PASS |
| `10C-06` | `test_sec_10c_06_timezone_naive_timestamp_rejected` | Naive ISO string fails closed with `NAIVE_EVALUATION_TIMESTAMP` (no silent UTC) | PASS |
| `10C-07` | `test_sec_10c_07_excessively_future_dated_timestamp_rejected` | Future timestamp (+600s vs 300s skew) blocked with `FUTURE_DATED_EVALUATION_REPORT` | PASS |
| `10C-08` | `test_sec_10c_08_permitted_clock_skew_handled_correctly` | Timestamp +120s in future within 300s skew passes with clamped age 0.0s | PASS |
| `10C-09` | `test_sec_10c_09_timestamp_tampering_cannot_refresh_stale_persisted_report` | In-memory modification of timestamp vs persisted store record blocked with `TIMESTAMP_TAMPERING` | PASS |
| `10C-10` | `test_sec_10c_10_fingerprint_mismatch_remains_rejected_even_if_fresh` | Fresh timestamp cannot mask report metric alteration; blocked with `EVALUATION_FINGERPRINT_MISMATCH` | PASS |
| `10C-11` | `test_sec_10c_11_policy_none_preserves_historical_compatibility` | Default `max_evaluation_age_days=None` allows empty timestamps, preserving replay compatibility | PASS |
| `10C-12` | `test_sec_10c_12_strict_freshness_cannot_be_bypassed_through_legacy_paths` | `controlled_release_to_paper` re-evaluates freshness and raises `GovernanceApprovalError` if expired | PASS |
| `10C-13` | `test_sec_10c_13_invalid_policy_configuration_rejected` | Construction with negative age, negative skew, NaN, or inf raises `ValueError` | PASS |
| `10C-14` | `test_sec_10c_14_human_approval_freshness_independently_enforced` | Human approval expiry (hours) and evaluation report expiry (days) operate independently | PASS |

---

## 7. Evidence Analysis: Empirical Horizon vs 30-Day Policy Horizon

An empirical literature and evidence audit was performed across `H11_INDEX_REGIME_RESEARCH_REPORT.md`, `H12_CROSS_REGIME_VALIDATION_REPORT.md`, and `H18_CROSS_REGIME_VALIDATION_REPORT.md`:

1. **Market Cycle Dynamics**:
   - In H11/H12, the P3 bear crash persisted for 31 trading days (approx. 45 calendar days).
   - Mean regime duration across trending and volatile phases was observed to span between 15 and 45 trading days.
2. **Provisional Nature of the 30-Day Parameter**:
   - None of the empirical research reports establish 30 calendar days as a mathematically derived or optimal physical decay horizon.
   - The 30-day value represents an operator-selected, calendar-aligned governance heuristic (mirroring monthly equity derivatives expiry cycles on NSE/BSE).
3. **Conclusion & Policy Decision**:
   - The 30-day parameter must remain strictly **configurable** (`max_evaluation_age_days: float | None`) rather than hardcoded in engine logic.
   - Any future tightening or loosening of this threshold must be grounded in empirical walk-forward performance degradation audits under regime change.

---

## 8. Full Suite Regression Audit Summary

```
tests/research/test_governance_security_boundary.py ............ [45/45 PASSED]
tests/research/test_research_and_experiment_lineage.py ......... [23/23 PASSED]
tests/jarvis/test_security_and_resilience.py ................... [ 8/8  PASSED]
tests/candidate_improvement/ ................................... [219/219 PASSED]
tests/desktop/ & tests/integration/ ............................ [146/146 PASSED]
---------------------------------------------------------------------------------
TOTAL QUALIFIED TESTS: 441 PASSED, 0 FAILED, 0 REGRESSIONS
```

---

## 9. Conclusion & Next Steps

Phase 08.10C is successfully qualified and ready for merge into milestone tracking.
- The governance evaluation boundary is cryptographically secured against stale evidence and timestamp tampering.
- Historical research replay remains 100% functional.
- The 30-day horizon is verified as provisional and fully configurable.
- Live-feed validation for Phase 08.5 Stage B remains pending for the market opening bell on Monday at 09:15 IST.
- Next scheduled task: Conservative roadmap tracker update in `docs/MASTER_ROADMAP_TRACKER.md`.


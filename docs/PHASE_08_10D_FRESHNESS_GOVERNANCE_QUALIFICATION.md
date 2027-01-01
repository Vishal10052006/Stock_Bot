# STOCK_BOT — Phase 08.10D: Freshness Governance Qualification Report

**Execution Date:** 2026-10-25T18:48:00+05:30  
**Status:** PASS WITH LIMITATIONS  
**Scope:** Read-Only Source Audit & Existing Test Qualification Suite Execution  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Test Suite Regression Pass:** 441/441 automated tests passing across boundary security, lineage, candidate improvement, jarvis security, desktop shell, and integration suites.

---

## 1. Executive Summary & Verdict

### Formal Verdict: **`PASS WITH LIMITATIONS`**

A rigorous, read-only architectural source audit and test qualification of the evaluation freshness and provenance integrity controls implemented in Phase 08.10C was conducted.

#### Core Verification Findings:
1. **Freshness & Boundary Security:** The implementation in [`PromotionGate.evaluate_for_promotion()`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/promotion_gate.py) and [`ChampionController.controlled_release_to_paper()`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/champion_controller.py) successfully enforces fail-closed handling on missing, malformed, timezone-naive, future-skewed, and expired timestamps. Exact-boundary conditions ($T_{\text{age}} \le T_{\text{max}}$ passes; $T_{\text{age}} > T_{\text{max}}$ blocks) are verified with zero defect.
2. **Anti-Tampering Enforcement:** Binding the authoritative evaluation timestamp to the persisted record in [`CandidateImprovementStore`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/store.py) successfully prevents in-memory `created_at` timestamp alteration from refreshing stale evaluations.
3. **Historical Compatibility:** Setting `max_evaluation_age_days = None` preserves 100% backward compatibility for archival research, backtests, and legacy replay suites without requiring synthetic timestamps.

#### Architectural Limitations Identified:
1. **Store Evaluation Mutability Gap:** [`CandidateImprovementStore.save_evaluation()`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/store.py) does not enforce immutability on duplicate candidate IDs. Unlike `save_proposal()` (which raises `DuplicateCandidateError`), calling `save_evaluation()` multiple times with the same `candidate_id` silently overwrites in-memory state and appends additional lines to disk. Consequently, an adversary with store write access could overwrite an evaluation record prior to gate evaluation.
2. **Policy Default Bypass Risk:** The default value of `PromotionPolicy.max_evaluation_age_days` is `None`. While necessary for historical research compatibility, any production-facing deployment pipeline that instantiates `PromotionGate()` or `ChampionController()` with default parameters will silently bypass freshness enforcement. There is currently no hardcoded or profile-enforced requirement forcing production promotion callers to use finite age limits.

---

## 2. Mandatory Safety Invariants Verification

| Safety Invariant | Required State | Verified Actual State | Status | Evidence / Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Live Broker Execution** | Strictly Disabled (`false`) | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | **VERIFIED** | Verified via environment and runtime check; `assert_live_broker_locked()` active. |
| **Review Authority** | `OBSERVATION_ONLY` | `OBSERVATION_ONLY` | **VERIFIED** | Enforced across `desktop.read_models`, `monitoring.operator_snapshot`, and all test fixtures. |
| **Risk Configuration** | `allow_resize=False` | `RiskConfig(allow_resize=False)` | **VERIFIED** | Verified production baseline remains frozen. |
| **Partition 4 Holdout** | `SEALED_PRISTINE` | 0 holdout accesses | **VERIFIED** | `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT` completely untouched; 0 data reads, 0 metric lookups. |
| **Git Working Tree** | Branch Preserved | `feat/module1-paper-evidence-integrity` | **VERIFIED** | Preserved intact; no commits, no branch switches, no resets. |
| **Loopback Ports** | 8765 / 8766 Undisturbed | Not listening / untouched | **VERIFIED** | No services interrupted or restarted. |

---

## 3. Actual Promotion & Release Call Paths

The complete lifecycle handoff from evaluation generation to paper deployment was traced through the codebase:

```mermaid
flowchart TD
    A["1. Candidate Improvement Proposal<br>(CandidateStatus.PROPOSED)"] --> B["2. CandidateEvaluator.evaluate()<br>Sets created_at = datetime.now(timezone.utc).isoformat()"]
    B --> C["3. CandidateImprovementEngine.evaluate_proposal()<br>Saves proposal and evaluation to CandidateImprovementStore<br>Transitions candidate to ELIGIBLE_FOR_REVIEW"]
    C --> D["4. PromotionGate.evaluate_for_promotion()<br>Enforces lineage, metrics, anti-tampering, and freshness<br>Produces PromotionDecisionRecord(PENDING_APPROVAL)"]
    D --> E["5. ChampionController.apply_human_approvals()<br>Verifies dual authorized human reviewer signatures & sessions<br>Produces APPROVED_FOR_CONTROLLED_RELEASE"]
    E --> F["6. ChampionController.controlled_release_to_paper()<br>Re-verifies evaluation freshness (defense-in-depth)<br>Asserts live broker locked<br>Creates ChampionRecord(PAPER_CONTROLLED)"]
```

### Call Site Audit:
1. **Evaluation Generation:** [`CandidateEvaluator.evaluate()`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/evaluator.py#L69):
   - Sets `now_iso = datetime.now(timezone.utc).isoformat()`.
   - Populates `CandidateComparisonReport(..., created_at=now_iso)`.
2. **Persistence Entry Point:** [`CandidateImprovementEngine.evaluate_proposal()`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/engine.py#L301):
   - When `store` is passed, invokes `store.save_proposal(candidate)` and `store.save_evaluation(report)`.
3. **Promotion Gating Entry Point:** [`PromotionGate.evaluate_for_promotion()`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/promotion_gate.py#L45):
   - Evaluates proposal, lineage, evidence fingerprints, persisted provenance, and freshness.
   - Accepts optional `store` (or uses `self.store`) and `eval_time_utc`.
4. **Human Governance Sign-off:** [`ChampionController.apply_human_approvals()`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/champion_controller.py#L72):
   - Strictly enforces dual-authorization and cryptographic signature verification.
5. **Controlled Release Entry Point:** [`ChampionController.controlled_release_to_paper()`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/champion_controller.py#L284):
   - Enforces `assert_live_broker_locked()`, checks decision state is `APPROVED_FOR_CONTROLLED_RELEASE`, and re-verifies report freshness against `store.get_evaluation()`.

---

## 4. Deep Qualification Findings

### A. Strict Policy Coverage
- **Entry Points & Policy Assignment:** Both `PromotionGate` and `ChampionController` hold an internal `self.policy: PromotionPolicy`.
- **Default Policy State:** If not supplied, `PromotionPolicy()` is used, where `max_evaluation_age_days = None`.
- **Bypass Vulnerability:** Under `max_evaluation_age_days = None`, freshness validation is completely disabled (`validation_outcomes["evaluation_freshness_enforced"] = False`). An evaluation performed 6 months ago can pass gate evaluation and controlled release without error if caller-injected policy does not configure a finite threshold.
- **Production vs. Research Paths:** In unit tests and historical backtests, `max_evaluation_age_days = None` is necessary and intentional. However, the system currently lacks a production-only wrapper or environment-level assertion ensuring that non-research entry points reject `max_evaluation_age_days = None`.

### B. Persisted Provenance Integrity
- **Creation & Storage:** Evaluation reports are created by `CandidateEvaluator` and stored via `CandidateImprovementStore.save_evaluation()`.
- **Ordinary Store API Vulnerability:**
  - In `CandidateImprovementStore`, `save_proposal()` prevents duplicate IDs:
    ```python
    existing = self._proposals.get(proposal.candidate_id)
    if existing is not None and existing.fingerprint != proposal.fingerprint:
        raise DuplicateCandidateError(...)
    ```
  - In contrast, `save_evaluation()` does not check if an evaluation already exists:
    ```python
    with self._lock:
        self._evaluations[report.candidate_id] = report
        if self.path is not None:
            self._append_to_disk("evaluation", ...)
    ```
  - Any caller with access to the store can call `store.save_evaluation(new_report)` for an existing `candidate_id`. In-memory state is silently replaced, and disk replay (`_load_from_disk()`) takes the last entry in the file.
- **Timestamp Fabrication Prior to Gate Evaluation:**
  - `CandidateComparisonReport` does not cryptographically bind its `created_at` field into its SHA-256 `fingerprint` property.
  - If a rogue caller creates a synthetic report with `created_at = datetime.now(timezone.utc).isoformat()` and saves it to `store` *before* `PromotionGate` is called, `PromotionGate` will see `persisted.fingerprint == report.fingerprint` and `persisted.created_at == report.created_at`.
  - **Verdict:** Persistence alone does not make an evaluation report trustworthy. Trustworthiness is only guaranteed if write access to `CandidateImprovementStore` is strictly confined to `CandidateImprovementEngine`.

### C. Promotion & Release Consistency
- **Candidate & Report Alignment:** `PromotionDecisionRecord` contains `candidate_fingerprint` and `evaluation_fingerprint`. When `controlled_release_to_paper()` is called, it verifies `candidate_proposal.fingerprint == decision.candidate_fingerprint`.
- **Release Freshness Re-Verification:** When `self.policy.max_evaluation_age_days is not None`, `controlled_release_to_paper()` fetches the evaluation from `self.store.get_evaluation(decision.candidate_id)`.
- **Fail-Closed on Release:**
  - If the evaluation report expired between human review and paper release, it raises `GovernanceApprovalError`.
  - If the evaluation report is missing from `store`, it raises `GovernanceApprovalError`.
  - If the evaluation timestamp is missing, naive, or future-skewed, it raises `GovernanceApprovalError`.
  - Consistency between gate evaluation and paper release is maintained.

### D. Historical Compatibility
- **Backward Compatibility:** All existing tests and replay fixtures that do not supply `created_at` (or provide `created_at=""`) execute under `max_evaluation_age_days = None` and pass cleanly.
- **Isolation:** Historical compatibility does not weaken strict promotion paths *provided* the strict promotion caller explicitly sets `PromotionPolicy(max_evaluation_age_days=30.0)`.

---

## 5. Test Suite Execution & Qualification Evidence

All tests were executed using the virtual environment `.venv/bin/pytest` with exact commands and real outputs recorded:

### Test Suite 1: Freshness Governance Security Boundary
- **Command:** `.venv/bin/pytest tests/research/test_governance_security_boundary.py -k "test_sec_10c_" -v`
- **Output:** 14 passed, 31 deselected in 1.11s.
- **Cases:** 10C-01 through 10C-14 (fresh acceptance, stale rejection, exact boundary, missing timestamp, malformed timestamp, timezone-naive rejection, future-dated clock skew rejection, clock skew tolerance, anti-tampering persisted binding, fingerprint mismatch, historical compatibility, paper release defense-in-depth, invalid policy rejection, human approval TTL independence).

### Test Suite 2: Full Governance Security Boundary Suite
- **Command:** `.venv/bin/pytest tests/research/test_governance_security_boundary.py`
- **Output:** 45 passed in 1.18s.
- **Coverage:** Adversarial tests for candidate parameter tampering, cross-candidate report substitution, rejected status mutation, approval signature verification, authenticated session tokens, dual-authorization separation, and report freshness.

### Test Suite 3: Research & Experiment Lineage Suite
- **Command:** `.venv/bin/pytest tests/research/test_research_and_experiment_lineage.py`
- **Output:** 23 passed in 1.12s.
- **Coverage:** Lineage record generation, causal cutoffs, experiment registry binding, corpus integrity, artifact binding, and promotion gate lineage auditing.

### Test Suite 4: Jarvis Security & Local Access Control Suite
- **Command:** `.venv/bin/pytest tests/jarvis/test_security_and_resilience.py`
- **Output:** 8 passed in 0.60s.
- **Coverage:** Local session token lifecycle, role-based access control, cryptographic token generation, and tamper-evident audit logging.

### Test Suite 5: Candidate Improvement Suite
- **Command:** `.venv/bin/pytest tests/candidate_improvement/`
- **Output:** 219 passed in 9.67s.
- **Coverage:** Candidate generation, comparative evaluation, walk-forward reconciliation, cross-regime validation, holdout sealing, and Phase 20 promotion governance.

### Test Suite 6: Desktop & Full Pipeline Integration Suite
- **Command:** `.venv/bin/pytest tests/desktop/ tests/integration/`
- **Output:** 146 passed in 25.26s.
- **Coverage:** Single-pane desktop shell, snapshot bridge, review integration, timeline replay, and end-to-end acceptance.

```
=================================================================================
QUALIFICATION SUMMARY: 441 PASSED, 0 FAILED, 0 REGRESSIONS (Total Runtime: ~39s)
=================================================================================
```

---

## 6. Confirmed Defects vs. Unverified Risks

### Confirmed Architectural Deficiencies:
1. **`CandidateImprovementStore.save_evaluation()` Mutability:**
   - *Impact:* Lack of duplicate evaluation checks allows overwriting an evaluation report for a given candidate ID.
   - *Classification:* Medium (governance store integrity gap).
2. **Permissive Default Policy Profile:**
   - *Impact:* `PromotionPolicy()` defaults to `max_evaluation_age_days = None`. An operator or script deploying to production that forgets to inject a strict policy will experience silent freshness bypass.
   - *Classification:* Medium (operational configuration risk).

### Unverified Operational Risks:
1. **Clock Drift Between Distributed Nodes:** If evaluation occurs on a research node and gate review occurs on an operator workstation, unsynchronized clocks exceeding 300 seconds will trigger false-positive `FUTURE_DATED_EVALUATION_REPORT` blocks.
2. **Direct SQLite/JSONL File Manipulation:** If an attacker has direct filesystem access to `CandidateImprovementStore`'s disk path, JSONL log lines can be edited directly without going through store APIs.

---

## 7. Recommended Minimal Remediation

To elevate the status from `PASS WITH LIMITATIONS` to full `PASS`, the following minimal remediations are recommended for future milestones:

1. **Remediation 1 (Store Immutability):**
   In `CandidateImprovementStore.save_evaluation()`, enforce first-write immutability:
   ```python
   existing = self._evaluations.get(report.candidate_id)
   if existing is not None:
       if existing.fingerprint == report.fingerprint and existing.created_at == report.created_at:
           return existing
       raise DuplicateEvaluationError(f"Evaluation for candidate '{report.candidate_id}' already exists and cannot be modified.")
   ```
2. **Remediation 2 (Named Production Policy Profiles):**
   Define authoritative policy factory profiles in `candidate_improvement/models.py`:
   - `RESEARCH_POLICY`: `PromotionPolicy(max_evaluation_age_days=None)`
   - `PRODUCTION_POLICY`: `PromotionPolicy(max_evaluation_age_days=30.0, require_persisted_evaluation=True, require_authenticated_sessions=True)`
   In `ChampionController.controlled_release_to_paper()`, enforce that `self.policy.max_evaluation_age_days is not None` when target release environment is production paper trading.

---

## 8. Milestone Dependencies & Holdout Certification

1. **Partition 4 Holdout Stewardship:**
   - Partition 4 (`P4_FINAL_OUT_OF_SAMPLE_HOLDOUT`, 2026-09-16 to 2026-10-24, 26 trading sessions, 1,950 5m bars) remained strictly `SEALED_PRISTINE` throughout Phase 08.10D.
   - Zero holdout files, labels, features, or metrics were read, queried, or processed.
2. **Phase 08.5 Stage B Live-Feed Dependency:**
   - Phase 08.5 Stage B live-market validation remains a **separate pending dependency** scheduled for execution during live market hours upon the Monday opening bell (October 26, 2026, at 09:15 IST).


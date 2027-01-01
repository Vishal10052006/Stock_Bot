# STOCK_BOT — Phase 08.10F Final Governance Security Qualification
## Independent Verification of Phase 08.10E Immutability & Production Policy

**Date:** 2026-10-25T19:38:45+05:30  
**Auditor:** Antigravity Autonomous Security Subsystem  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Verdict:** **PASS WITH LIMITATIONS**

---

### 1. Executive Summary & Verdict

Phase 08.10F conducted an independent, read-only qualification audit of the evaluation immutability and strict production governance controls introduced in Phase 08.10E. The audit evaluated source implementations, caller boundaries, persistence semantics, identity mapping, and test coverage across:
- `candidate_improvement/champion_controller.py`
- `candidate_improvement/promotion_gate.py`
- `candidate_improvement/models.py`
- `candidate_improvement/store.py`
- `jarvis/security/access_control.py`
- `desktop/server.py`
- `scripts/walkthrough_operator.py`

**Verdict Rationale (`PASS WITH LIMITATIONS`):**
The core governance invariants, fail-closed paper release gates, session authentication validations, and store overwrite protections function as designed and pass 100% of automated tests (452/452 passed). However, this audit identified:
1. **One Confirmed Runtime Defect:** `desktop/server.py:374` instantiates `ChampionController()` without arguments in `/api/strategy_lab`, which raises `TypeError` due to missing `store`.
2. **One Documentation vs Code Role Nomenclature Discrepancy:** The prompt referenced `RISK_MANAGER` and `RESEARCH_HEAD`. The actual codebase strictly defines and enforces `LEAD_RESEARCHER` and `RISK_OFFICER`.
3. **One Incomplete Fingerprint Metric Coverage Gap:** `CandidateComparisonReport.fingerprint` serializes `net_pnl` and `max_drawdown`, but omits auxiliary metrics (`trade_count`, `win_rate`, `expectancy`, `profit_factor`, `regime_breakdown`).
4. **Filesystem Concurrency & Tamper Limitations:** JSONL storage relies on in-process `RLock` (no cross-process `flock`) and lacks HMAC file signatures against out-of-band disk truncation.

---

### 2. Audit A — Strict Production Policy Analysis

#### A.1 Constructor and Call Site Mapping
The codebase exposes two tiers of constructors across `PromotionGate` and `ChampionController`:

| Component | Strict Production Path | Research / Replay Path |
|---|---|---|
| `PromotionGate` | `PromotionGate.create_production_gate(store=store, policy=...)`<br>or `PromotionGate(policy=..., require_strict_production=True)` | `PromotionGate()`<br>or `PromotionGate(policy=RESEARCH_PROMOTION_POLICY)` |
| `ChampionController` | `ChampionController.create_production_controller(store=store, policy=...)`<br>or `ChampionController(store=store, require_strict_production=True)` | `ChampionController(store=store)`<br>or `ChampionController(store=store, policy=RESEARCH_PROMOTION_POLICY)` |

#### A.2 Policy Enforcement at the Release Boundary
In `ChampionController.controlled_release_to_paper()`, strict production policy is activated if any of three conditions hold:
```python
strict_required = (
    require_strict_policy
    if require_strict_policy is not None
    else (
        self.require_strict_production
        or decision.gate_policy_version == "promo_policy_v20.0_production"
    )
)
```
- **Automatic Forward Enforcement:** If a decision was generated using `create_production_promotion_policy()` or `create_production_gate()`, `decision.gate_policy_version` is permanently tagged `"promo_policy_v20.0_production"`. Even if a caller subsequently instantiates a default `ChampionController(store=store)`, `controlled_release_to_paper()` detects the tag and enforces strict rules.
- **Fail-Closed Preconditions:** If `strict_required` is `True`, the controller enforces:
  - `self.policy.max_evaluation_age_days is not None` (rejects permissive research policies)
  - `self.policy.require_persisted_evaluation == True`
  - `self.policy.require_authenticated_sessions == True`
  - `len(decision.approvals) > 0`
  - All approvals must have valid `session_token`
- **Non-Production Preservation:** Research suites and historical backtests that omit `require_strict_production` and use research policies continue operating without requiring live session tokens or report persistence.
- **Safety Invariant:** Regardless of whether research or production policy is used, `assert_live_broker_locked()` is unconditionally evaluated on line 329, preventing any live broker submission under all circumstances.

---

### 3. Audit B — Evaluation Ledger Integrity

#### B.1 Idempotency & Conflicting Save Semantics
In `CandidateImprovementStore.save_evaluation()` (`candidate_improvement/store.py:86-139`):
```python
with self._lock:
    existing = self._evaluations.get(report.candidate_id)
    if existing is not None:
        if existing.fingerprint == report.fingerprint and existing.created_at == report.created_at:
            return existing
        raise DuplicateEvaluationError(
            f"Evaluation for candidate ID '{report.candidate_id}' already exists with different fingerprint or timestamp"
        )
```
- **First Write:** Succeeds and serializes to disk.
- **Idempotent Re-write:** If `fingerprint` and `created_at` match, returns existing record without writing duplicate disk lines.
- **Conflicting Write:** Raises `DuplicateEvaluationError`.

#### B.2 Atomic Disk Ordering
- Disk write (`self._append_to_disk("evaluation", ...)`) occurs **strictly before** `self._evaluations[report.candidate_id] = report`.
- If disk I/O raises an exception, in-memory cache remains unmodified.

#### B.3 Store Recovery & Append-Only Behavior
- In `_load_from_disk()` (`candidate_improvement/store.py:245-249`), if multiple evaluation records exist for the same `candidate_id`, the store retains the **first** authoritative record:
  ```python
  existing_eval = self._evaluations.get(rep.candidate_id)
  if existing_eval is None:
      self._evaluations[rep.candidate_id] = rep
  ```
- Subsequent lines appended maliciously or accidentally to the JSONL log are ignored by the store parser.

#### B.4 Identified Gaps & Limitations
1. **Partial Metric Serialization in `CandidateComparisonReport.fingerprint`:**
   In `candidate_improvement/models.py:214-235`, `CandidateComparisonReport.fingerprint` serializes:
   - `candidate_id`, `baseline_fingerprint`, `candidate_fingerprint`
   - `baseline_net_pnl`, `candidate_net_pnl`
   - `baseline_max_drawdown`, `candidate_max_drawdown`
   - `leakage_passed`, `oos_passed`, `walk_forward_passed`, `sample_size_passed`
   - `decision`, `rejection_reasons`, `limitations`
   
   It **omits**: `expectancy`, `trade_count`, `win_rate`, `profit_factor`, and `regime_breakdown`. Two reports with different `trade_count` or `win_rate` but identical `net_pnl` and `max_drawdown` yield identical fingerprints and are treated as idempotent duplicates.
2. **Tamper-Resistance Boundary:**
   JSONL persistence is append-only by software convention, but not cryptographically tamper-evident (unlike `jarvis/security/audit_trail.py` which uses hash-chaining). Modifying existing lines on disk directly is not detected unless an external checksum exists.
3. **Multi-Process Concurrency:**
   The store uses `threading.RLock()` for thread safety within a single Python process. Cross-process concurrent writers to the same JSONL file lack OS file locking (`fcntl.flock`).

---

### 4. Audit C — Authentication & Release Authority

#### C.1 Role Nomenclature Verification
The qualification prompt requested verification of `RISK_MANAGER` and `RESEARCH_HEAD`.
- **Actual Code Verification:**
  - In `jarvis/security/access_control.py:20-28`:
    ```python
    class UserRole(str, Enum):
        OPERATOR = "OPERATOR"
        VIEWER = "VIEWER"
        SYSTEM = "SYSTEM"
        LEAD_RESEARCHER = "LEAD_RESEARCHER"
        RISK_OFFICER = "RISK_OFFICER"
        SYSTEM_OPERATOR = "SYSTEM_OPERATOR"
    ```
  - In `candidate_improvement/models.py:349-354`:
    ```python
    class HumanApprovalRole(str, Enum):
        LEAD_RESEARCHER = "LEAD_RESEARCHER"
        RISK_OFFICER = "RISK_OFFICER"
        SYSTEM_OPERATOR = "SYSTEM_OPERATOR"
    ```
  - In `candidate_improvement/models.py:515`:
    `required_roles=("LEAD_RESEARCHER", "RISK_OFFICER")`
- **Result:** `RISK_MANAGER` and `RESEARCH_HEAD` **do not exist** in the codebase. The authoritative governance roles are `LEAD_RESEARCHER` and `RISK_OFFICER`. If a caller attempts to create a session or approval claiming `RISK_MANAGER` or `RESEARCH_HEAD`, access control creation fails (`ValueError`) and approval gates fail closed (`GovernanceApprovalError`).

#### C.2 Session-Bound Identity & Roles
In `ChampionController.apply_human_approvals()` (`candidate_improvement/champion_controller.py:241-268`):
- Caller strings in `approval.reviewer_id` and `approval.reviewer_role` are verified against the validated session decision:
  ```python
  if auth_decision.user_id != approval.reviewer_id:
      raise GovernanceApprovalError(...)
  if session_role != approval.reviewer_role:
      raise GovernanceApprovalError(...)
  observed_roles.add(session_role)
  observed_reviewers.add(auth_decision.user_id)
  ```
- Reviewer identity and role added to the governance record are derived directly from the server-side session, completely preventing caller spoofing.
- **Session Expiry & Revocation:** Rejected by `auth.validate_session()`.
- **Dual Authorization:** Distinct user IDs and distinct session tokens are strictly enforced (`min_distinct_reviewers = 2`). Reusing a session token across two approvals raises `GovernanceApprovalError`.
- **Approval Freshness:** Enforces `age_hours <= 24.0` and clock skew `> -0.1h`.
- **Broker Lock Enforcement:** `assert_live_broker_locked()` is unconditionally evaluated.

---

### 5. Audit D — Adversarial Regression Evidence

All test suites were executed without code modifications. Results:

#### Test Execution Table
| Suite Path | Command | Execution Time | Passed | Failed |
|---|---|---|---|---|
| Governance Security Boundary | `.venv/bin/pytest tests/research/test_governance_security_boundary.py -v` | 1.18s | 56 | 0 |
| Research & Experiment Lineage | `.venv/bin/pytest tests/research/test_research_and_experiment_lineage.py -v` | 1.11s | 23 | 0 |
| Candidate Improvement Engine | `.venv/bin/pytest tests/candidate_improvement/` | 9.71s | 219 | 0 |
| Jarvis Security & Resilience | `.venv/bin/pytest tests/jarvis/test_security_and_resilience.py` | 0.59s | 8 | 0 |
| Desktop & Integration Suites | `.venv/bin/pytest tests/desktop/ tests/integration/` | 25.38s | 146 | 0 |
| **Total Test Execution** | — | **37.97s** | **452** | **0** |

All 452 tests passed cleanly with 0 failures and 0 skips.

---

### 6. Defect & Risk Classification

#### Confirmed Defects
1. **Desktop Server Strategy Lab Endpoint Instantiation Error:**
   - **Location:** `desktop/server.py:374`
   - **Code:** `controller = ChampionController()`
   - **Defect:** `ChampionController.__init__() missing 1 required positional argument: 'store'`
   - **Remediation Needed:** Update endpoint to instantiate with persistent `store` (e.g. `CandidateImprovementStore(store_path)`), or provide default store fallback in `server.py`.

#### Unverified Risks & Known Limitations
1. **Incomplete Metric Fingerprinting:**
   - **Location:** `candidate_improvement/models.py:214-235`
   - **Risk:** Auxiliary metrics (`trade_count`, `win_rate`, `expectancy`, `profit_factor`, `regime_breakdown`) are excluded from `CandidateComparisonReport.fingerprint`.
   - **Recommendation:** Include all numeric metric fields in canonical JSON serialization of `fingerprint`.
2. **Documentation Role Discrepancy:**
   - **Location:** Documentation and prompt references to `RISK_MANAGER` / `RESEARCH_HEAD`.
   - **Resolution:** Harmonize all operational runbooks to use authoritative names `LEAD_RESEARCHER` and `RISK_OFFICER`.
3. **JSONL Storage File Tamper Detection:**
   - **Location:** `candidate_improvement/store.py`
   - **Risk:** Out-of-band disk file modification cannot be detected without external hash verification.

---

### 7. Safety Invariant Verification

- `STOCK_BOT_LIVE_BROKER_ENABLED=false`: Strictly verified. Live broker order execution is locked.
- `ReviewAuthority.OBSERVATION_ONLY`: Strictly verified. No autonomous trade placement.
- `RiskConfig(allow_resize=False)`: Strictly frozen baseline.
- `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT`: Confirmed strictly **SEALED_PRISTINE** (0 accesses, 0 evaluations, 0 label reads, 0 derived metrics).
- Ports 8765/8766: Offline and unperturbed; no service restarts.
- Working Tree & Branch: Branch `feat/module1-paper-evidence-integrity` preserved intact. Zero Git commits, pushes, resets, or stashes.
- Phase 08.5 Stage B Live-Feed Validation: Confirmed **PENDING** for Monday 09:15 IST opening bell (October 26, 2026).
- Zero production code or test changes made during Phase 08.10F.


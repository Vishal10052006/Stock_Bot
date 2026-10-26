"""Champion/Challenger promotion controller and controlled release manager.

Module: C06 / E05 — Strategy Comparison & Promotion Gate / Safe Release Gate
Phase: 20 — Promotion Governance & Champion/Challenger Controller

Enforces:
- Attributable multi-role human governance sign-off.
- Champion version lineage and non-destructive version history.
- Controlled paper release with health monitoring.
- Deterministic, auditable rollback to last known-good champion.
- Complete lock on live broker execution.
"""

from __future__ import annotations

from datetime import datetime, timezone
import os
import uuid
from typing import TYPE_CHECKING, Any, Mapping, Sequence

if TYPE_CHECKING:
    from jarvis.security.access_control import LocalAccessControl

from .models import (
    CandidateComparisonReport,
    CandidateImprovementProposal,
    CandidateStatus,
    ChampionRecord,
    HumanApproval,
    PromotionDecisionRecord,
    PromotionDecisionState,
    PromotionPolicy,
    ReleaseHealthMetrics,
)
from .store import CandidateImprovementStore


class GovernanceApprovalError(ValueError):
    """Raised when human approvals fail validation or role criteria."""


class PromotionStateError(ValueError):
    """Raised when an illegal lifecycle transition is attempted."""


class LiveTradingLockedError(PermissionError):
    """Raised if any execution path attempts to enable live trading."""


def assert_live_broker_locked() -> None:
    """Fail closed if live broker execution is enabled anywhere in the environment."""
    val = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower()
    if val in ("true", "1", "yes", "on"):
        raise LiveTradingLockedError(
            "CRITICAL GOVERNANCE VIOLATION: STOCK_BOT_LIVE_BROKER_ENABLED is true. "
            "Live broker execution is strictly locked during candidate promotion and controlled release."
        )


class ChampionController:
    """Manages champion/challenger lifecycle, human authorization, release, and rollback."""

    def __init__(
        self,
        store: CandidateImprovementStore,
        policy: PromotionPolicy | None = None,
        access_control: Any | None = None,
        *,
        require_strict_production: bool = False,
    ) -> None:
        self.store = store
        self.policy = policy or PromotionPolicy()
        self.access_control = access_control
        self.require_strict_production = require_strict_production

    @classmethod
    def create_production_controller(
        cls,
        store: CandidateImprovementStore,
        *,
        policy: PromotionPolicy | None = None,
        access_control: Any | None = None,
        max_evaluation_age_days: float = 30.0,
        **kwargs: Any,
    ) -> ChampionController:
        """Create a ChampionController preconfigured for strict production release."""
        from .models import create_production_promotion_policy
        prod_policy = policy or create_production_promotion_policy(
            max_evaluation_age_days=max_evaluation_age_days,
            **kwargs,
        )
        return cls(
            store=store,
            policy=prod_policy,
            access_control=access_control,
            require_strict_production=True,
        )

    def get_active_policy(self) -> PromotionPolicy:
        """Return the active promotion policy configured on this controller."""
        return self.policy

    def apply_human_approvals(
        self,
        decision: PromotionDecisionRecord,
        approvals: Sequence[HumanApproval],
        *,
        session_tokens: Sequence[str] | Mapping[str, str] | None = None,
        access_control: Any | None = None,
    ) -> PromotionDecisionRecord:
        """Apply and validate human authorization on a PENDING_APPROVAL decision.

        Enforces:
        - Decision state must be PENDING_APPROVAL.
        - Approvals must match exact candidate and evaluation fingerprints.
        - Cryptographic signature integrity is strictly verified.
        - When session authentication is active, validates session via LocalAccessControl.
        - Reviewer identity and role are derived and verified from the active session.
        - Reject expired, revoked, malformed, or unauthorized sessions.
        - Fail-closed if authentication infrastructure is unavailable.
        - All required roles must be present.
        - Reviewers must be distinct individuals (dual-authorization rule).
        - Each reviewer must supply a distinct session token.
        - Approvals must not be stale (within max_approval_age_hours).
        - Any change to candidate/evidence invalidates approvals.
        """
        if not isinstance(decision, PromotionDecisionRecord):
            raise TypeError("decision must be a PromotionDecisionRecord")
        if decision.decision_state is not PromotionDecisionState.PENDING_APPROVAL:
            raise PromotionStateError(
                f"Cannot approve decision in state {decision.decision_state.value}. "
                f"Only {PromotionDecisionState.PENDING_APPROVAL.value} decisions can be approved."
            )
        if not approvals:
            raise GovernanceApprovalError("At least one human approval is required.")

        now_utc = datetime.now(timezone.utc)
        observed_roles: set[str] = set()
        observed_reviewers: set[str] = set()
        observed_approval_ids: set[str] = set()
        observed_session_tokens: set[str] = set()

        # Determine if authenticated session validation is active
        auth = access_control if access_control is not None else self.access_control
        requires_auth = (
            getattr(self.policy, "require_authenticated_sessions", False)
            or auth is not None
            or any(getattr(a, "session_token", None) is not None for a in approvals)
            or session_tokens is not None
        )

        # Fail closed if authentication is required but authentication infrastructure is unavailable
        if requires_auth and auth is None:
            raise GovernanceApprovalError(
                "CRITICAL GOVERNANCE ERROR: Authentication infrastructure is unavailable. "
                "A valid LocalAccessControl component is required to authenticate reviewer sessions."
            )

        for idx, approval in enumerate(approvals):
            if not isinstance(approval, HumanApproval):
                raise TypeError("approvals must contain HumanApproval instances")

            # Check duplicate approval ID
            if approval.approval_id in observed_approval_ids:
                raise GovernanceApprovalError(
                    f"Duplicate approval ID '{approval.approval_id}' detected in approval sequence. "
                    "Each approval must be unique."
                )
            observed_approval_ids.add(approval.approval_id)

            # Verify cryptographic signature integrity against canonical approval payload
            if not approval.signature or len(approval.signature) != 64 or any(c not in "0123456789abcdef" for c in approval.signature):
                raise GovernanceApprovalError(
                    f"Approval '{approval.approval_id}' has a missing or malformed cryptographic signature."
                )
            if hasattr(approval, "is_signature_valid") and not approval.is_signature_valid():
                raise GovernanceApprovalError(
                    f"Approval '{approval.approval_id}' signature verification failed: "
                    "Cryptographic signature does not match approval payload."
                )
            elif hasattr(approval, "compute_signature") and approval.signature != approval.compute_signature():
                raise GovernanceApprovalError(
                    f"Approval '{approval.approval_id}' signature verification failed: "
                    "Cryptographic signature does not match approval payload."
                )

            # Verify candidate fingerprint binding
            if approval.candidate_fingerprint != decision.candidate_fingerprint:
                raise GovernanceApprovalError(
                    f"Approval '{approval.approval_id}' candidate fingerprint mismatch. "
                    "Approval was signed for a different candidate version or modified proposal."
                )

            # Verify evaluation report binding
            if approval.evaluation_fingerprint != decision.evaluation_fingerprint:
                raise GovernanceApprovalError(
                    f"Approval '{approval.approval_id}' evaluation fingerprint mismatch. "
                    "Evaluation evidence was altered after approval was granted."
                )

            # Verify candidate ID
            if approval.candidate_id != decision.candidate_id:
                raise GovernanceApprovalError(
                    f"Approval candidate ID '{approval.candidate_id}' does not match decision '{decision.candidate_id}'"
                )

            # Check staleness
            try:
                approved_at_dt = datetime.fromisoformat(approval.approved_at)
                age_hours = (now_utc - approved_at_dt).total_seconds() / 3600.0
                if age_hours > self.policy.max_approval_age_hours:
                    raise GovernanceApprovalError(
                        f"Approval '{approval.approval_id}' is stale ({age_hours:.1f}h > {self.policy.max_approval_age_hours}h limit)."
                    )
                if age_hours < -0.1:  # Allow 6 minutes clock skew
                    raise GovernanceApprovalError(f"Approval '{approval.approval_id}' has a future timestamp.")
            except Exception as exc:
                if isinstance(exc, GovernanceApprovalError):
                    raise
                raise GovernanceApprovalError(f"Invalid approval timestamp: {exc}") from exc

            # Session-token authentication and reviewer identity verification
            if requires_auth:
                token = getattr(approval, "session_token", None)
                if token is None and session_tokens is not None:
                    if isinstance(session_tokens, Mapping):
                        token = session_tokens.get(approval.approval_id) or session_tokens.get(approval.reviewer_id)
                    elif isinstance(session_tokens, Sequence) and idx < len(session_tokens):
                        token = session_tokens[idx]

                if not token or not isinstance(token, str) or not token.strip():
                    raise GovernanceApprovalError(
                        f"Approval '{approval.approval_id}' has a missing or empty session token."
                    )
                token_clean = token.strip()

                # Reject duplicate session tokens across different approvals (each reviewer must have their own session)
                if token_clean in observed_session_tokens:
                    raise GovernanceApprovalError(
                        f"Dual authorization violation: Session token for approval '{approval.approval_id}' "
                        "was already used by another approval in this submission. Each reviewer must authenticate with a distinct session."
                    )
                observed_session_tokens.add(token_clean)

                # Validate session with trusted access control
                auth_decision = auth.validate_session(token_clean)
                if not auth_decision.authorized:
                    status_str = auth_decision.status.value if hasattr(auth_decision.status, "value") else str(auth_decision.status)
                    raise GovernanceApprovalError(
                        f"Approval '{approval.approval_id}' session validation failed: "
                        f"{auth_decision.reason} (status={status_str})"
                    )

                # Verify reviewer identity matches authenticated session
                if auth_decision.user_id != approval.reviewer_id:
                    raise GovernanceApprovalError(
                        f"Approval '{approval.approval_id}' reviewer identity verification failed: "
                        f"Authenticated session user '{auth_decision.user_id}' does not match "
                        f"claimed approval reviewer_id '{approval.reviewer_id}'."
                    )

                # Verify reviewer role matches authenticated session
                session_role = auth_decision.role.value if hasattr(auth_decision.role, "value") else str(auth_decision.role)
                if session_role != approval.reviewer_role:
                    raise GovernanceApprovalError(
                        f"Approval '{approval.approval_id}' reviewer role verification failed: "
                        f"Authenticated session role '{session_role}' does not match "
                        f"claimed approval reviewer_role '{approval.reviewer_role}'."
                    )

                observed_roles.add(session_role)
                observed_reviewers.add(auth_decision.user_id)
            else:
                observed_roles.add(approval.reviewer_role)
                observed_reviewers.add(approval.reviewer_id)

        # Check distinct reviewer count
        if len(observed_reviewers) < self.policy.min_distinct_reviewers:
            raise GovernanceApprovalError(
                f"Dual authorization violation: Requires at least {self.policy.min_distinct_reviewers} "
                f"distinct reviewers, but only {len(observed_reviewers)} provided."
            )

        # Check required roles coverage
        missing_roles = [r for r in decision.required_approval_roles if r not in observed_roles]
        if missing_roles:
            raise GovernanceApprovalError(
                f"Missing mandatory governance approval roles: {', '.join(missing_roles)}"
            )

        # Transition decision state
        approved_decision = PromotionDecisionRecord(
            decision_id=decision.decision_id,
            candidate_id=decision.candidate_id,
            proposed_champion_version=decision.proposed_champion_version,
            baseline_version=decision.baseline_version,
            baseline_fingerprint=decision.baseline_fingerprint,
            candidate_fingerprint=decision.candidate_fingerprint,
            evaluation_fingerprint=decision.evaluation_fingerprint,
            decision_state=PromotionDecisionState.APPROVED_FOR_CONTROLLED_RELEASE,
            validation_outcomes=decision.validation_outcomes,
            blocking_reasons=(),
            required_approval_roles=decision.required_approval_roles,
            approvals=tuple(approvals),
            gate_policy_version=decision.gate_policy_version,
            audit_evidence_references=decision.audit_evidence_references + tuple(a.signature for a in approvals),
            created_at=now_utc.isoformat(),
            decided_by=f"HumanGovernance({', '.join(sorted(observed_reviewers))})",
        )

        self.store.save_promotion_decision(approved_decision)
        return approved_decision

    def controlled_release_to_paper(
        self,
        decision: PromotionDecisionRecord,
        candidate_proposal: CandidateImprovementProposal,
        *,
        evaluation_report: CandidateComparisonReport | None = None,
        release_time_utc: datetime | None = None,
        require_strict_policy: bool | None = None,
    ) -> ChampionRecord:
        """Promote an approved candidate into a versioned paper-controlled release.

        Strict constraints:
        - Live broker execution MUST be locked.
        - Decision state must be APPROVED_FOR_CONTROLLED_RELEASE.
        - Candidate proposal must match decision candidate_fingerprint.
        - Current champion must not be overwritten (append-only history).
        - Evaluation report freshness and provenance re-verified if policy requires.
        - Fails closed if strict production policy is required but absent or permissive.
        """
        assert_live_broker_locked()

        if not isinstance(decision, PromotionDecisionRecord):
            raise TypeError("decision must be a PromotionDecisionRecord")
        if not isinstance(candidate_proposal, CandidateImprovementProposal):
            raise TypeError("candidate_proposal must be a CandidateImprovementProposal")

        if decision.decision_state is not PromotionDecisionState.APPROVED_FOR_CONTROLLED_RELEASE:
            raise PromotionStateError(
                f"Cannot release decision in state {decision.decision_state.value}. "
                f"Must be {PromotionDecisionState.APPROVED_FOR_CONTROLLED_RELEASE.value}."
            )

        if candidate_proposal.fingerprint != decision.candidate_fingerprint:
            raise GovernanceApprovalError(
                "Candidate proposal fingerprint does not match approved promotion decision."
            )

        # Determine if strict production policy is required
        strict_required = (
            require_strict_policy
            if require_strict_policy is not None
            else (
                self.require_strict_production
                or decision.gate_policy_version == "promo_policy_v20.0_production"
            )
        )

        if strict_required:
            if self.policy.max_evaluation_age_days is None:
                raise GovernanceApprovalError(
                    "Production release rejected: strict production policy required, but max_evaluation_age_days is None (permissive)."
                )
            if not self.policy.require_persisted_evaluation:
                raise GovernanceApprovalError(
                    "Production release rejected: strict production policy requires require_persisted_evaluation=True."
                )
            if not self.policy.require_authenticated_sessions:
                raise GovernanceApprovalError(
                    "Production release rejected: strict production policy requires require_authenticated_sessions=True."
                )
            if not decision.approvals:
                raise GovernanceApprovalError(
                    "Production release rejected: No human approvals attached to decision."
                )
            if any(not getattr(app, "session_token", None) for app in decision.approvals):
                raise GovernanceApprovalError(
                    "Production release rejected: Approvals lack authenticated reviewer session tokens."
                )

        # Verify evaluation freshness and provenance at release gate (defense-in-depth)
        if self.policy.max_evaluation_age_days is not None or strict_required:
            eval_report = evaluation_report
            if eval_report is None and self.store is not None:
                eval_report = self.store.get_evaluation(decision.candidate_id)

            if eval_report is None:
                raise GovernanceApprovalError(
                    f"Evaluation report for candidate '{decision.candidate_id}' not found in store to verify freshness prior to release."
                )

            # Provenance consistency: verify fingerprint matches approved decision
            if eval_report.fingerprint != decision.evaluation_fingerprint:
                raise GovernanceApprovalError(
                    f"Evaluation report fingerprint '{eval_report.fingerprint}' does not match approved decision '{decision.evaluation_fingerprint}'."
                )

            ts_str = eval_report.created_at
            if not isinstance(ts_str, str) or not ts_str.strip():
                raise GovernanceApprovalError(
                    f"Evaluation report for candidate '{decision.candidate_id}' missing created_at timestamp required for release freshness verification."
                )

            try:
                eval_dt = datetime.fromisoformat(ts_str.strip())
            except Exception as exc:
                raise GovernanceApprovalError(
                    f"Evaluation report created_at '{ts_str}' is invalid ISO-8601: {exc}"
                ) from exc

            if eval_dt.tzinfo is None or eval_dt.utcoffset() is None:
                raise GovernanceApprovalError(
                    f"Evaluation report created_at '{ts_str}' is timezone-naive; timezone-aware ISO-8601 required for release."
                )

            now_release_utc = (
                release_time_utc.astimezone(timezone.utc)
                if release_time_utc is not None
                else datetime.now(timezone.utc)
            )
            eval_dt_utc = eval_dt.astimezone(timezone.utc)
            delta_seconds = (now_release_utc - eval_dt_utc).total_seconds()
            max_skew = self.policy.max_clock_skew_seconds

            if delta_seconds < -max_skew:
                raise GovernanceApprovalError(
                    f"Evaluation report future-dated ({ts_str}) beyond clock skew tolerance ({max_skew:.1f}s) at release time."
                )

            effective_age_seconds = max(0.0, delta_seconds)
            max_age_days = self.policy.max_evaluation_age_days if self.policy.max_evaluation_age_days is not None else 30.0
            max_age_seconds = max_age_days * 86400.0
            if effective_age_seconds > max_age_seconds:
                raise GovernanceApprovalError(
                    f"Evaluation report expired prior to release: age {effective_age_seconds:.1f}s exceeds maximum allowed age {max_age_seconds:.1f}s ({max_age_days} days)."
                )

        now_utc = datetime.now(timezone.utc).isoformat()
        champion_id = f"CHAMP-{decision.proposed_champion_version}-{uuid.uuid4().hex[:8]}"

        # Record new champion version pointing back to previous champion as parent & rollback target
        new_champion = ChampionRecord(
            champion_id=champion_id,
            champion_version=decision.proposed_champion_version,
            parent_lineage=decision.baseline_version,
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            promotion_decision_id=decision.decision_id,
            promotion_decision_fingerprint=decision.fingerprint,
            release_status="PAPER_CONTROLLED",
            strategy_config_fingerprint=candidate_proposal.candidate_strategy_fingerprint,
            parameter_changes=candidate_proposal.parameter_changes,
            regression_evidence=(),
            rollback_target=decision.baseline_version,
            rollback_reason=None,
            created_at=now_utc,
        )

        # Save champion transition in store
        self.store.save_champion_record(new_champion)

        # Update candidate proposal status to RELEASED via append-only transition
        if self.store.get_proposal(candidate_proposal.candidate_id) is not None:
            self.store.update_proposal_status(
                candidate_proposal.candidate_id,
                CandidateStatus.RELEASED,
                validation_fingerprints=candidate_proposal.validation_fingerprints + (new_champion.fingerprint,),
            )

        return new_champion

    def evaluate_release_health(
        self,
        candidate_id: str,
        champion_version: str,
        paper_trade_count: int,
        paper_net_pnl: float,
        paper_max_drawdown: float,
        paper_win_rate: float,
        baseline_max_drawdown: float,
    ) -> ReleaseHealthMetrics:
        """Monitor paper release performance and detect regressions."""
        regression_reasons: list[str] = []
        dd_degradation = paper_max_drawdown - baseline_max_drawdown

        if paper_max_drawdown > self.policy.max_paper_drawdown_limit:
            regression_reasons.append(
                f"PAPER_MAX_DRAWDOWN_BREACH: Drawdown {paper_max_drawdown:.4f} > limit {self.policy.max_paper_drawdown_limit:.4f}"
            )

        if dd_degradation > self.policy.max_drawdown_degradation_tolerance:
            regression_reasons.append(
                f"PAPER_DRAWDOWN_DEGRADATION: Degradation {dd_degradation:.4f} > tolerance {self.policy.max_drawdown_degradation_tolerance:.4f}"
            )

        if paper_trade_count >= 10 and paper_net_pnl < 0.0:
            regression_reasons.append(
                f"PAPER_NEGATIVE_EXPECTANCY: Net PnL {paper_net_pnl:.4f} after {paper_trade_count} paper trades"
            )

        regression_detected = bool(regression_reasons)
        return ReleaseHealthMetrics(
            candidate_id=candidate_id,
            champion_version=champion_version,
            paper_trade_count=paper_trade_count,
            paper_net_pnl=paper_net_pnl,
            paper_max_drawdown=paper_max_drawdown,
            paper_win_rate=paper_win_rate,
            drawdown_degradation=dd_degradation,
            regression_detected=regression_detected,
            regression_reasons=tuple(regression_reasons),
        )

    def rollback(
        self,
        candidate_id: str,
        reason: str,
        regression_evidence: Sequence[str] = (),
    ) -> ChampionRecord:
        """Roll back an active or regressed release to its verified rollback target."""
        assert_live_broker_locked()

        if not reason.strip():
            raise ValueError("Rollback reason is mandatory.")

        current_champ = self.store.get_current_champion()
        if current_champ is None:
            raise PromotionStateError("Cannot perform rollback: No champion record exists in store.")

        if not current_champ.rollback_target:
            raise PromotionStateError(
                f"Current champion '{current_champ.champion_version}' has no defined rollback target."
            )

        now_utc = datetime.now(timezone.utc).isoformat()
        rollback_champ_id = f"ROLLBACK-{current_champ.rollback_target}-{uuid.uuid4().hex[:8]}"

        # Create restored champion record
        restored_champion = ChampionRecord(
            champion_id=rollback_champ_id,
            champion_version=current_champ.rollback_target,
            parent_lineage=current_champ.champion_version,
            candidate_id=candidate_id,
            candidate_fingerprint=current_champ.candidate_fingerprint,
            promotion_decision_id=current_champ.promotion_decision_id,
            promotion_decision_fingerprint=current_champ.promotion_decision_fingerprint,
            release_status="ACTIVE",
            strategy_config_fingerprint="",
            parameter_changes=(),
            regression_evidence=tuple(regression_evidence),
            rollback_target=None,
            rollback_reason=reason.strip(),
            created_at=now_utc,
        )

        self.store.save_champion_record(restored_champion)

        # Mark candidate proposal as ROLLED_BACK via append-only transition
        proposal = self.store.get_proposal(candidate_id)
        if proposal is not None:
            self.store.update_proposal_status(
                candidate_id,
                CandidateStatus.ROLLED_BACK,
                rejection_reasons=proposal.rejection_reasons + (f"ROLLED_BACK: {reason.strip()}",),
            )

        return restored_champion

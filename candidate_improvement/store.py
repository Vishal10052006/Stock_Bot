"""Append-only audit store for Phase 19 candidate improvement artifacts.

Maintains an immutable record of candidate proposals, comparative evaluations,
and lifecycle state transitions. Does not touch live production files or
broker execution state.
"""

from __future__ import annotations

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
from threading import RLock
from typing import Any, Sequence

from .lifecycle import validate_lifecycle_transition
from .models import (
    CandidateComparisonMetrics,
    CandidateComparisonReport,
    CandidateImprovementProposal,
    CandidateStatus,
    CandidateValidationStage,
    ChampionRecord,
    HumanApproval,
    PromotionDecisionRecord,
    PromotionDecisionState,
    StageValidationResult,
)


class DuplicateCandidateError(ValueError):
    """Raised when an identical or conflicting candidate proposal is registered."""


class DuplicateEvaluationError(ValueError):
    """Raised when a conflicting evaluation report is registered for an existing candidate."""


class CandidateNotFoundError(KeyError):
    """Raised when an unknown candidate ID is queried."""


class CandidateImprovementStore:
    """Thread-safe append-only store for candidate proposals and validation reports."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if (path is not None and str(path) != ":memory:") else None
        self._lock = RLock()
        self._proposals: dict[str, CandidateImprovementProposal] = {}
        self._evaluations: dict[str, CandidateComparisonReport] = {}
        self._promotion_decisions: dict[str, PromotionDecisionRecord] = {}
        self._champions: list[ChampionRecord] = []
        if self.path is not None and self.path.exists():
            self._load_from_disk()

    @contextmanager
    def _file_lock(self):
        """Cross-process advisory lock using POSIX fcntl.flock on companion lockfile."""
        if self.path is None:
            yield
            return
        lock_path = self.path.with_name(f"{self.path.name}.lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+", encoding="utf-8") as lock_handle:
            try:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
                yield
            finally:
                try:
                    fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass

    def save_proposal(self, proposal: CandidateImprovementProposal) -> CandidateImprovementProposal:
        """Save a proposal, rejecting conflicting candidate IDs across processes."""
        if not isinstance(proposal, CandidateImprovementProposal):
            raise TypeError("proposal must be a CandidateImprovementProposal")

        with self._lock:
            existing = self._proposals.get(proposal.candidate_id)
            if existing is not None:
                if existing.fingerprint == proposal.fingerprint:
                    return existing
                raise DuplicateCandidateError(
                    f"Candidate ID '{proposal.candidate_id}' already exists with different fingerprint"
                )

            if self.path is not None:
                with self._file_lock():
                    self._load_from_disk()
                    existing = self._proposals.get(proposal.candidate_id)
                    if existing is not None:
                        if existing.fingerprint == proposal.fingerprint:
                            return existing
                        raise DuplicateCandidateError(
                            f"Candidate ID '{proposal.candidate_id}' already exists with different fingerprint"
                        )
                    self._append_to_disk("proposal", proposal.to_dict())
            self._proposals[proposal.candidate_id] = proposal
            return proposal

    def get_proposal(self, candidate_id: str) -> CandidateImprovementProposal | None:
        """Retrieve a candidate proposal by ID, refreshing from disk if needed."""
        with self._lock:
            res = self._proposals.get(candidate_id)
            if res is None and self.path is not None and self.path.exists():
                with self._file_lock():
                    self._load_from_disk()
                    res = self._proposals.get(candidate_id)
            return res

    def list_proposals(
        self, status: CandidateStatus | None = None
    ) -> Sequence[CandidateImprovementProposal]:
        """List proposals, optionally filtered by status."""
        with self._lock:
            if self.path is not None and self.path.exists():
                with self._file_lock():
                    self._load_from_disk()
            proposals = list(self._proposals.values())
            if status is not None:
                proposals = [p for p in proposals if p.status is status]
            return tuple(proposals)

    def save_evaluation(self, report: CandidateComparisonReport) -> CandidateComparisonReport:
        """Save a comparative evaluation report with strict immutability.

        Idempotent saves of an identical report (matching fingerprint and created_at)
        succeed and return the existing record. Conflicting writes for an already-evaluated
        candidate raise DuplicateEvaluationError. Disk writes occur before in-memory state
        mutation to prevent store/disk disagreement on failure. Cross-process coordination
        is guaranteed via advisory file locking and pre-write disk synchronization.
        """
        if not isinstance(report, CandidateComparisonReport):
            raise TypeError("report must be a CandidateComparisonReport")

        with self._lock:
            existing = self._evaluations.get(report.candidate_id)
            if existing is not None:
                if existing.fingerprint == report.fingerprint and existing.created_at == report.created_at:
                    return existing
                raise DuplicateEvaluationError(
                    f"Evaluation for candidate ID '{report.candidate_id}' already exists with different fingerprint or timestamp"
                )

            if self.path is not None:
                with self._file_lock():
                    self._load_from_disk()
                    existing = self._evaluations.get(report.candidate_id)
                    if existing is not None:
                        if existing.fingerprint == report.fingerprint and existing.created_at == report.created_at:
                            return existing
                        raise DuplicateEvaluationError(
                            f"Evaluation for candidate ID '{report.candidate_id}' already exists with different fingerprint or timestamp"
                        )
                    self._append_to_disk("evaluation", {
                        "candidate_id": report.candidate_id,
                        "baseline_fingerprint": report.baseline_fingerprint,
                        "candidate_fingerprint": report.candidate_fingerprint,
                        "baseline_metrics": {
                            "net_pnl": report.baseline_metrics.net_pnl,
                            "expectancy": report.baseline_metrics.expectancy,
                            "max_drawdown": report.baseline_metrics.max_drawdown,
                            "trade_count": report.baseline_metrics.trade_count,
                            "win_rate": report.baseline_metrics.win_rate,
                            "profit_factor": report.baseline_metrics.profit_factor,
                            "regime_breakdown": dict(report.baseline_metrics.regime_breakdown),
                        },
                        "candidate_metrics": {
                            "net_pnl": report.candidate_metrics.net_pnl,
                            "expectancy": report.candidate_metrics.expectancy,
                            "max_drawdown": report.candidate_metrics.max_drawdown,
                            "trade_count": report.candidate_metrics.trade_count,
                            "win_rate": report.candidate_metrics.win_rate,
                            "profit_factor": report.candidate_metrics.profit_factor,
                            "regime_breakdown": dict(report.candidate_metrics.regime_breakdown),
                        },
                        "leakage_passed": report.leakage_passed,
                        "oos_passed": report.oos_passed,
                        "walk_forward_passed": report.walk_forward_passed,
                        "sample_size_passed": report.sample_size_passed,
                        "decision": report.decision.value,
                        "rejection_reasons": list(report.rejection_reasons),
                        "limitations": list(report.limitations),
                        "created_at": report.created_at,
                    })
            self._evaluations[report.candidate_id] = report
            return report

    def get_evaluation(self, candidate_id: str) -> CandidateComparisonReport | None:
        """Retrieve an evaluation report by candidate ID, refreshing from disk if needed."""
        with self._lock:
            res = self._evaluations.get(candidate_id)
            if res is None and self.path is not None and self.path.exists():
                with self._file_lock():
                    self._load_from_disk()
                    res = self._evaluations.get(candidate_id)
            return res

    def update_proposal_status(
        self,
        candidate_id: str,
        new_status: CandidateStatus,
        *,
        rejection_reasons: tuple[str, ...] | None = None,
        validation_fingerprints: tuple[str, ...] | None = None,
    ) -> CandidateImprovementProposal:
        """Update the status of an existing proposal immutably after validating lifecycle transition."""
        with self._lock:
            if self.path is not None:
                with self._file_lock():
                    self._load_from_disk()
                    existing = self._proposals.get(candidate_id)
                    if existing is None:
                        raise CandidateNotFoundError(f"Candidate ID '{candidate_id}' not found")

                    validate_lifecycle_transition(existing.status, new_status)
                    updated = existing.with_status(
                        new_status,
                        rejection_reasons=rejection_reasons,
                        validation_fingerprints=validation_fingerprints,
                    )
                    self._append_to_disk("status_transition", {
                        "candidate_id": candidate_id,
                        "previous_status": existing.status.value,
                        "new_status": new_status.value,
                        "rejection_reasons": list(updated.rejection_reasons),
                        "validation_fingerprints": list(updated.validation_fingerprints),
                    })
                    self._proposals[candidate_id] = updated
                    return updated
            else:
                existing = self._proposals.get(candidate_id)
                if existing is None:
                    raise CandidateNotFoundError(f"Candidate ID '{candidate_id}' not found")

                validate_lifecycle_transition(existing.status, new_status)
                updated = existing.with_status(
                    new_status,
                    rejection_reasons=rejection_reasons,
                    validation_fingerprints=validation_fingerprints,
                )
                self._proposals[candidate_id] = updated
                return updated

    def count(self, status: CandidateStatus | None = None) -> int:
        """Return the count of proposals, optionally filtered by status."""
        return len(self.list_proposals(status=status))

    def save_promotion_decision(self, decision: PromotionDecisionRecord) -> PromotionDecisionRecord:
        """Persist a promotion decision record."""
        if not isinstance(decision, PromotionDecisionRecord):
            raise TypeError("decision must be a PromotionDecisionRecord")
        with self._lock:
            if self.path is not None:
                with self._file_lock():
                    self._append_to_disk("promotion_decision", decision.to_dict())
            self._promotion_decisions[decision.candidate_id] = decision
            return decision

    def get_promotion_decision(self, candidate_id: str) -> PromotionDecisionRecord | None:
        """Retrieve the latest promotion decision for a candidate."""
        with self._lock:
            res = self._promotion_decisions.get(candidate_id)
            if res is None and self.path is not None and self.path.exists():
                with self._file_lock():
                    self._load_from_disk()
                    res = self._promotion_decisions.get(candidate_id)
            return res

    def list_promotion_decisions(self) -> Sequence[PromotionDecisionRecord]:
        """List all recorded promotion decisions."""
        with self._lock:
            if self.path is not None and self.path.exists():
                with self._file_lock():
                    self._load_from_disk()
            return tuple(self._promotion_decisions.values())

    def save_champion_record(self, record: ChampionRecord) -> ChampionRecord:
        """Append a new versioned champion transition record."""
        if not isinstance(record, ChampionRecord):
            raise TypeError("record must be a ChampionRecord")
        with self._lock:
            if self.path is not None:
                with self._file_lock():
                    self._append_to_disk("champion_record", record.to_dict())
            self._champions.append(record)
            return record

    def get_current_champion(self) -> ChampionRecord | None:
        """Return the most recently recorded champion state."""
        with self._lock:
            if not self._champions and self.path is not None and self.path.exists():
                with self._file_lock():
                    self._load_from_disk()
            if not self._champions:
                return None
            return self._champions[-1]

    def list_champion_records(self) -> Sequence[ChampionRecord]:
        """Return the immutable lineage history of champion records."""
        with self._lock:
            if self.path is not None and self.path.exists():
                with self._file_lock():
                    self._load_from_disk()
            return tuple(self._champions)

    def _append_to_disk(self, record_type: str, data: dict[str, Any]) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"type": record_type, "data": data}
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n")
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass

    def _load_from_disk(self) -> None:
        if self.path is None or not self.path.exists():
            return
        with self.path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    payload = json.loads(line)
                    record_type = payload.get("type")
                    data = payload.get("data", {})
                    if record_type == "proposal":
                        p = self._dict_to_proposal(data)
                        if p.candidate_id not in self._proposals:
                            self._proposals[p.candidate_id] = p
                    elif record_type == "evaluation":
                        rep = self._dict_to_evaluation(data)
                        existing_eval = self._evaluations.get(rep.candidate_id)
                        if existing_eval is None:
                            self._evaluations[rep.candidate_id] = rep
                    elif record_type == "promotion_decision":
                        dec = self._dict_to_promotion_decision(data)
                        self._promotion_decisions[dec.candidate_id] = dec
                    elif record_type == "champion_record":
                        champ = self._dict_to_champion_record(data)
                        if not any(c.champion_id == champ.champion_id for c in self._champions):
                            self._champions.append(champ)
                    elif record_type == "status_transition":
                        cid = data.get("candidate_id")
                        if cid in self._proposals:
                            new_st = CandidateStatus(data["new_status"])
                            reasons = tuple(data.get("rejection_reasons", ()))
                            fps = tuple(data.get("validation_fingerprints", ()))
                            self._proposals[cid] = self._proposals[cid].with_status(
                                new_st,
                                rejection_reasons=reasons,
                                validation_fingerprints=fps,
                            )
                except Exception:
                    pass

    @staticmethod
    def _dict_to_proposal(data: dict[str, Any]) -> CandidateImprovementProposal:
        param_changes = tuple(
            sorted((str(k), str(v)) for k, v in data.get("parameter_changes", {}).items())
        )
        return CandidateImprovementProposal(
            candidate_id=data["candidate_id"],
            status=CandidateStatus(data["status"]),
            hypothesis=data["hypothesis"],
            rationale=data["rationale"],
            source_learning_fingerprint=data["source_learning_fingerprint"],
            source_trade_ids=tuple(data.get("source_trade_ids", ())),
            baseline_strategy_fingerprint=data["baseline_strategy_fingerprint"],
            parameter_changes=param_changes,
            experiment_definition_fingerprint=data["experiment_definition_fingerprint"],
            evidence_confidence=float(data.get("evidence_confidence", 0.0)),
            evidence_count=int(data.get("evidence_count", 1)),
            parent_version=data.get("parent_version", "STRAT-v1.0"),
            candidate_strategy_fingerprint=data.get("candidate_strategy_fingerprint", ""),
            source_evidence_ids=tuple(data.get("source_evidence_ids", ())),
            dataset_version=data.get("dataset_version", ""),
            feature_version=data.get("feature_version", ""),
            model_version=data.get("model_version", ""),
            strategy_version=data.get("strategy_version", ""),
            experiment_id=data.get("experiment_id", ""),
            created_at=data.get("created_at", ""),
            causal_cutoff=data.get("causal_cutoff", ""),
            validation_fingerprints=tuple(data.get("validation_fingerprints", ())),
            rejection_reasons=tuple(data.get("rejection_reasons", ())),
            known_limitations=tuple(data.get("known_limitations", ())),
            expected_benefit=data.get("expected_benefit", ""),
            failure_conditions=tuple(data.get("failure_conditions", ())),
            acceptance_criteria=tuple(data.get("acceptance_criteria", ())),
        )

    @staticmethod
    def _dict_to_evaluation(data: dict[str, Any]) -> CandidateComparisonReport:
        b_m = data.get("baseline_metrics", {})
        c_m = data.get("candidate_metrics", {})
        baseline_metrics = CandidateComparisonMetrics(
            net_pnl=float(b_m.get("net_pnl", 0.0)),
            expectancy=float(b_m.get("expectancy", 0.0)),
            max_drawdown=float(b_m.get("max_drawdown", 0.0)),
            trade_count=int(b_m.get("trade_count", 0)),
            win_rate=float(b_m.get("win_rate", 0.0)),
            profit_factor=float(b_m.get("profit_factor", 1.0)),
            regime_breakdown=b_m.get("regime_breakdown", {}),
        )
        candidate_metrics = CandidateComparisonMetrics(
            net_pnl=float(c_m.get("net_pnl", 0.0)),
            expectancy=float(c_m.get("expectancy", 0.0)),
            max_drawdown=float(c_m.get("max_drawdown", 0.0)),
            trade_count=int(c_m.get("trade_count", 0)),
            win_rate=float(c_m.get("win_rate", 0.0)),
            profit_factor=float(c_m.get("profit_factor", 1.0)),
            regime_breakdown=c_m.get("regime_breakdown", {}),
        )
        stages_data = data.get("stage_results", {})
        stage_results: dict[str, StageValidationResult] = {}
        for st_name, st_val in stages_data.items():
            if isinstance(st_val, dict):
                stage_results[st_name] = StageValidationResult(
                    stage=CandidateValidationStage(st_val.get("stage", st_name)),
                    passed=bool(st_val.get("passed", False)),
                    status=str(st_val.get("status", "UNKNOWN")),
                    metrics=dict(st_val.get("metrics", {})),
                    failures=tuple(st_val.get("failures", ())),
                    limitations=tuple(st_val.get("limitations", ())),
                    artifact_fingerprint=str(st_val.get("artifact_fingerprint", "")),
                    reproducibility_metadata=dict(st_val.get("reproducibility_metadata", {})),
                    created_at=str(st_val.get("created_at", "")),
                )

        return CandidateComparisonReport(
            candidate_id=data["candidate_id"],
            baseline_fingerprint=data["baseline_fingerprint"],
            candidate_fingerprint=data["candidate_fingerprint"],
            baseline_metrics=baseline_metrics,
            candidate_metrics=candidate_metrics,
            leakage_passed=bool(data.get("leakage_passed", True)),
            oos_passed=bool(data.get("oos_passed", True)),
            walk_forward_passed=bool(data.get("walk_forward_passed", True)),
            sample_size_passed=bool(data.get("sample_size_passed", True)),
            decision=CandidateStatus(data["decision"]),
            rejection_reasons=tuple(data.get("rejection_reasons", ())),
            limitations=tuple(data.get("limitations", ())),
            created_at=data.get("created_at", ""),
            stage_results=stage_results,
        )

    @staticmethod
    def _dict_to_promotion_decision(data: dict[str, Any]) -> PromotionDecisionRecord:
        approvals = tuple(
            HumanApproval(
                approval_id=a["approval_id"],
                reviewer_id=a["reviewer_id"],
                reviewer_role=a["reviewer_role"],
                candidate_id=a["candidate_id"],
                candidate_fingerprint=a["candidate_fingerprint"],
                evaluation_fingerprint=a["evaluation_fingerprint"],
                release_intent=a["release_intent"],
                approved_at=a["approved_at"],
                notes=a.get("notes", ""),
                signature=a.get("signature", ""),
            )
            for a in data.get("approvals", [])
        )
        return PromotionDecisionRecord(
            decision_id=data["decision_id"],
            candidate_id=data["candidate_id"],
            proposed_champion_version=data["proposed_champion_version"],
            baseline_version=data["baseline_version"],
            baseline_fingerprint=data["baseline_fingerprint"],
            candidate_fingerprint=data["candidate_fingerprint"],
            evaluation_fingerprint=data["evaluation_fingerprint"],
            decision_state=PromotionDecisionState(data["decision_state"]),
            validation_outcomes=dict(data.get("validation_outcomes", {})),
            blocking_reasons=tuple(data.get("blocking_reasons", ())),
            required_approval_roles=tuple(data.get("required_approval_roles", ())),
            approvals=approvals,
            gate_policy_version=data.get("gate_policy_version", "promo_policy_v20.0"),
            audit_evidence_references=tuple(data.get("audit_evidence_references", ())),
            created_at=data.get("created_at", ""),
            decided_by=data.get("decided_by", "PromotionGate"),
        )

    @staticmethod
    def _dict_to_champion_record(data: dict[str, Any]) -> ChampionRecord:
        param_changes = tuple(
            sorted((str(k), str(v)) for k, v in data.get("parameter_changes", {}).items())
        )
        return ChampionRecord(
            champion_id=data["champion_id"],
            champion_version=data["champion_version"],
            parent_lineage=data.get("parent_lineage"),
            candidate_id=data.get("candidate_id"),
            candidate_fingerprint=data.get("candidate_fingerprint"),
            promotion_decision_id=data.get("promotion_decision_id"),
            promotion_decision_fingerprint=data.get("promotion_decision_fingerprint"),
            release_status=data.get("release_status", "ACTIVE"),
            strategy_config_fingerprint=data.get("strategy_config_fingerprint", ""),
            parameter_changes=param_changes,
            regression_evidence=tuple(data.get("regression_evidence", ())),
            rollback_target=data.get("rollback_target"),
            rollback_reason=data.get("rollback_reason"),
            created_at=data.get("created_at", ""),
        )


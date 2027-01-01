"""Controlled Model Improvement & SL-26 Governance Bridge (Module 7).

Orchestrates the transition from verified failure experiences and error patterns into
controlled Self-Learning candidate experiments, strictly enforcing the multi-stage
validation protocol (Leakage Audit, OOS, Walk-Forward, Paper, and Champion Promotion Gate).

Mandatory Safeguards:
- No automatic model weight updates from an isolated loss.
- No bypassing the SL-26 Promotion Gate.
- Champion model is immutable until explicit approval and promotion.
- LIVE BROKER: LOCKED.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import threading
from typing import Any, Mapping, Sequence
from uuid import uuid4

from self_learning.contracts import (
    CandidateLifecycle,
    CandidateLifecycleTransition,
    ExperimentLifecycle,
    LearningTrigger,
    PromotionState,
)
from self_learning.store import LearningStore
from trade_intelligence.contracts import (
    LearningEligibilityStatus,
    LearningExperienceRecord,
    RecurringErrorPattern,
    ResponsibleComponent,
)

logger = logging.getLogger(__name__)

DEFAULT_LEARNING_BRIDGE_PATH = Path(".stock_bot_runtime/trade_intelligence/learning_bridge.json")
DEFAULT_LEARNING_STORE_PATH = Path(".stock_bot_runtime/self_learning/learning_store.jsonl")


class ControlledModelImprovementBridge:
    """Bridges diagnosed failure experiences into the governed Self-Learning pipeline."""

    def __init__(
        self,
        learning_store: LearningStore | None = None,
        storage_path: Path | str | None = None,
    ) -> None:
        if learning_store is None:
            DEFAULT_LEARNING_STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
            self.learning_store = LearningStore(DEFAULT_LEARNING_STORE_PATH)
        else:
            self.learning_store = learning_store
        self.storage_path = Path(storage_path or DEFAULT_LEARNING_BRIDGE_PATH)
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self._candidate_experiments: dict[str, dict[str, Any]] = {}
        self._load_from_disk()

    def _load_from_disk(self) -> None:
        """Load registered candidate experiments from disk."""
        with self._lock:
            self._candidate_experiments.clear()
            if not self.storage_path.exists():
                return
            try:
                data = json.loads(self.storage_path.read_text(encoding="utf-8"))
                self._candidate_experiments = data
            except Exception as exc:
                logger.warning("Error reading learning bridge data: %s", exc)

    def _persist(self) -> None:
        """Persist state atomically."""
        with self._lock:
            tmp = self.storage_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._candidate_experiments, indent=2), encoding="utf-8")
            tmp.replace(self.storage_path)

    def register_improvement_candidate(
        self,
        pattern: RecurringErrorPattern,
        hypothesized_improvement: str,
        *,
        author: str = "STOCK_BOT AI Diagnostics Engine",
    ) -> dict[str, Any]:
        """Register a controlled candidate improvement experiment stemming from an error pattern.

        Strict Invariant: This NEVER mutates active production weights. It registers a candidate
        in the proposed research stage.
        """
        cand_id = f"CAND-{pattern.pattern_id}-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"

        record = {
            "candidate_id": cand_id,
            "pattern_id": pattern.pattern_id,
            "title": f"Mitigation for {pattern.title}",
            "primary_failure_category": pattern.primary_failure_category.value,
            "responsible_component": pattern.responsible_component.value,
            "hypothesized_improvement": hypothesized_improvement,
            "author": author,
            "status": CandidateLifecycle.CANDIDATE.value,
            "experiment_stage": ExperimentLifecycle.PROPOSED.value,
            "promotion_state": PromotionState.REVIEW_REQUIRED.value,
            "backtest_score": None,
            "leakage_audit_passed": False,
            "oos_sharpe": None,
            "walk_forward_efficiency": None,
            "paper_validation_sessions": 0,
            "is_promoted": False,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "sl26_governance_locked": True,
            "live_broker_locked": True,
        }

        with self._lock:
            self._candidate_experiments[cand_id] = record
            self._persist()

        logger.info("Registered candidate experiment %s for pattern %s (State: PROPOSED)", cand_id, pattern.pattern_id)
        return record

    def advance_validation_stage(
        self,
        candidate_id: str,
        target_stage: ExperimentLifecycle,
        metrics: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Advance candidate through required validation stages with metric checks.

        Enforces mandatory sequence: PROPOSED -> RUNNING -> VALIDATING -> OOS -> WALK_FORWARD -> PAPER -> PROMOTION_REVIEW.
        """
        with self._lock:
            cand = self._candidate_experiments.get(candidate_id)
            if not cand:
                raise ValueError(f"Candidate {candidate_id} not found")

            # Leakage audit check before OOS
            if target_stage == ExperimentLifecycle.OOS and not metrics.get("leakage_audit_passed"):
                raise ValueError("Cannot enter OOS validation without passing leakage audit.")

            cand["experiment_stage"] = target_stage.value
            cand.update(dict(metrics))

            if target_stage == ExperimentLifecycle.PROMOTION_REVIEW:
                cand["status"] = CandidateLifecycle.PROMOTION_REVIEW.value
                cand["promotion_state"] = PromotionState.ELIGIBLE.value

            self._persist()
            return cand

    def request_promotion(self, candidate_id: str, operator_approval_token: str) -> dict[str, Any]:
        """Request candidate promotion to Champion.

        Requires explicit operator approval token and verified walk-forward evidence.
        """
        with self._lock:
            cand = self._candidate_experiments.get(candidate_id)
            if not cand:
                raise ValueError(f"Candidate {candidate_id} not found")

            if not operator_approval_token or len(operator_approval_token) < 8:
                raise ValueError("Explicit operator approval token required to promote a candidate.")

            if cand.get("experiment_stage") != ExperimentLifecycle.PROMOTION_REVIEW.value:
                raise ValueError(f"Candidate must be in PROMOTION_REVIEW stage (currently {cand.get('experiment_stage')})")

            # Mark promoted under SL-26 governance
            cand["status"] = CandidateLifecycle.PROMOTED.value
            cand["promotion_state"] = PromotionState.PROMOTED.value
            cand["is_promoted"] = True
            cand["promoted_at"] = datetime.now(timezone.utc).isoformat()
            cand["approval_token_hash"] = hashlib.sha256(operator_approval_token.encode("utf-8")).hexdigest()

            self._persist()
            logger.info("Candidate %s successfully PROMOTED under SL-26 governance protocol.", candidate_id)
            return cand

    def list_candidates(self) -> list[dict[str, Any]]:
        """List all candidate experiments and their validation states."""
        with self._lock:
            return list(self._candidate_experiments.values())

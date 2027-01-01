"""Structured Learning Experience Memory & Self-Learning Bridge (Module 6).

Stores verified trade and recommendation outcomes as immutable experience records
with complete SHA-256 cryptographic provenance and strict duplicate prevention.

Integrates with the existing Self-Learning engine (self_learning/contracts.py, self_learning/store.py).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
from typing import Any, Mapping, Sequence
from uuid import uuid4

from self_learning.contracts import ExperienceBundle, LearningEvidence, LearningTrigger
from trade_intelligence.contracts import (
    AuthoritativeOutcomeEventType,
    FailureHypothesis,
    LearningEligibilityStatus,
    LearningExperienceRecord,
    ResponsibleComponent,
    TradeFailureReport,
)
from trading.outcome.contracts import OutcomeEventRecord, RegisteredRecommendation

logger = logging.getLogger(__name__)

DEFAULT_EXPERIENCES_PATH = Path(".stock_bot_runtime/trade_intelligence/learning_experiences.jsonl")


class ExperienceLearningMemory:
    """Thread-safe, append-only experience memory with deduplication and Self-Learning bridge."""

    def __init__(self, storage_path: Path | str | None = None) -> None:
        self.storage_path = Path(storage_path or DEFAULT_EXPERIENCES_PATH)
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        if not self.storage_path.exists():
            self.storage_path.touch()

        self._lock = threading.RLock()
        self._experiences_by_id: dict[str, LearningExperienceRecord] = {}
        self._seen_decision_outcomes: set[str] = set()
        self._load_from_disk()

    def _load_from_disk(self) -> None:
        """Load experiences from disk to enforce idempotency and deduplication across restarts."""
        with self._lock:
            self._experiences_by_id.clear()
            self._seen_decision_outcomes.clear()

            if not self.storage_path.exists():
                return

            with self.storage_path.open("r", encoding="utf-8") as f:
                for line in f:
                    clean = line.strip()
                    if not clean:
                        continue
                    try:
                        d = json.loads(clean)
                        rec = LearningExperienceRecord(
                            experience_id=d["experience_id"],
                            decision_id=d["decision_id"],
                            trade_id=d.get("trade_id"),
                            symbol=d["symbol"],
                            market_regime=d["market_regime"],
                            prediction_reference=d["prediction_reference"],
                            strategy_reference=d["strategy_reference"],
                            risk_reference=d["risk_reference"],
                            outcome=AuthoritativeOutcomeEventType(d["outcome"]),
                            actual_market_movement=d["actual_market_movement"],
                            original_prediction_error=d["original_prediction_error"],
                            failure_categories=tuple(FailureHypothesis(f) for f in d["failure_categories"]),
                            responsible_component=ResponsibleComponent(d["responsible_component"]),
                            verified_evidence=tuple(d["verified_evidence"]),
                            investigation_report_fingerprint=d["investigation_report_fingerprint"],
                            dataset_version=d["dataset_version"],
                            model_version=d["model_version"],
                            strategy_version=d["strategy_version"],
                            timestamp=d["timestamp"],
                            learning_eligibility=LearningEligibilityStatus(d["learning_eligibility"]),
                            experience_fingerprint=d.get("experience_fingerprint", ""),
                        )
                        self._experiences_by_id[rec.experience_id] = rec
                        self._seen_decision_outcomes.add(f"{rec.decision_id}:{rec.outcome.value}")
                    except Exception as exc:
                        logger.warning("Error reading learning experience: %s", exc)

    def record_experience(
        self,
        recommendation: RegisteredRecommendation,
        outcome_event: OutcomeEventRecord,
        failure_report: TradeFailureReport | None = None,
        *,
        model_version: str = "v2.5-prod-champion",
        dataset_version: str = "ds-nse-cash-2026-v1",
    ) -> LearningExperienceRecord | None:
        """Record verified outcome as an immutable learning experience.

        Prevents duplicate entries if this decision + outcome combination has already been recorded.
        """
        outcome_key = f"{recommendation.decision_id}:{outcome_event.event_type.value}"

        with self._lock:
            if outcome_key in self._seen_decision_outcomes:
                logger.info("Experience already recorded for %s. Skipping duplicate.", outcome_key)
                return None

            now_iso = datetime.now(timezone.utc).isoformat()
            exp_id = f"EXP-{recommendation.symbol}-{now_iso[:10]}-{uuid4().hex[:6]}"

            # Determine failure categories and responsible component
            if failure_report:
                categories = (failure_report.primary_failure_category,) + failure_report.contributing_factors
                resp_comp = failure_report.responsible_component
                eligibility = failure_report.learning_eligibility
                rep_fp = failure_report.report_fingerprint
                evidence = failure_report.supporting_evidence
                pred_error = {
                    "mae_pts": failure_report.market_conditions_during_failure.get("adverse_excursion_pts", 0.0),
                    "mfe_pts": failure_report.market_conditions_during_failure.get("favorable_excursion_pts", 0.0),
                    "what_went_wrong": failure_report.what_went_wrong,
                }
            else:
                categories = (FailureHypothesis.NORMAL_ADVERSE_OUTCOME,)
                resp_comp = ResponsibleComponent.EXTERNAL_OR_NORMAL_VARIANCE
                eligibility = LearningEligibilityStatus.NORMAL_VARIANCE_IGNORE
                rep_fp = "0000000000000000000000000000000000000000000000000000000000000000"
                evidence = ("Target or outcome reached normally without defect investigation.",)
                pred_error = {"mae_pts": 0.0, "mfe_pts": 0.0}

            # Map outcome event type
            try:
                norm_outcome = AuthoritativeOutcomeEventType(outcome_event.event_type.value)
            except Exception:
                norm_outcome = AuthoritativeOutcomeEventType.OUTCOME_INCONCLUSIVE

            exp = LearningExperienceRecord(
                experience_id=exp_id,
                decision_id=recommendation.decision_id,
                trade_id=outcome_event.trade_id,
                symbol=recommendation.symbol,
                market_regime=str(failure_report.market_conditions_before_entry.get("regime", "RANGE_BOUND") if failure_report else "RANGE_BOUND"),
                prediction_reference=recommendation.prediction_reference,
                strategy_reference=recommendation.strategy_version,
                risk_reference=recommendation.risk_reference,
                outcome=norm_outcome,
                actual_market_movement={
                    "entry_reference": recommendation.entry_reference,
                    "observed_price": outcome_event.observed_market_price,
                    "trigger_level": outcome_event.original_trigger_level,
                    "gap_pts": outcome_event.metadata.get("gap_pts", 0.0),
                },
                original_prediction_error=pred_error,
                failure_categories=categories,
                responsible_component=resp_comp,
                verified_evidence=evidence,
                investigation_report_fingerprint=rep_fp,
                dataset_version=dataset_version,
                model_version=model_version,
                strategy_version=recommendation.strategy_version,
                timestamp=now_iso,
                learning_eligibility=eligibility,
            )

            # Persist append-only
            with self.storage_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(exp.to_dict()) + "\n")

            self._experiences_by_id[exp.experience_id] = exp
            self._seen_decision_outcomes.add(outcome_key)
            logger.info("Recorded learning experience %s for %s (%s)", exp_id, recommendation.symbol, norm_outcome.value)
            return exp

    def list_experiences(
        self,
        symbol: str | None = None,
        eligibility: LearningEligibilityStatus | None = None,
    ) -> list[LearningExperienceRecord]:
        """List experiences matching criteria."""
        with self._lock:
            items = list(self._experiences_by_id.values())
            if symbol:
                sym_clean = symbol.strip().upper()
                items = [x for x in items if x.symbol == sym_clean]
            if eligibility:
                items = [x for x in items if x.learning_eligibility == eligibility]
            return items

    def get_by_decision_id(self, decision_id: str) -> LearningExperienceRecord | None:
        """Lookup an experience by its decision ID."""
        with self._lock:
            for exp in self._experiences_by_id.values():
                if exp.decision_id == decision_id:
                    return exp
            return None

    def export_to_self_learning_bundle(self) -> ExperienceBundle | None:
        """Bridge verified experiences into self_learning.contracts.ExperienceBundle."""
        with self._lock:
            eligible = [x for x in self._experiences_by_id.values() if x.learning_eligibility == LearningEligibilityStatus.ELIGIBLE]
            if not eligible:
                return None

            trade_ids = tuple(x.trade_id or x.decision_id for x in eligible)
            exp_fps = tuple(x.experience_fingerprint for x in eligible)
            learn_fps = tuple(x.investigation_report_fingerprint for x in eligible)

            now_iso = datetime.now(timezone.utc).isoformat()
            journal_fp = hashlib.sha256(("JOURNAL:" + ":".join(sorted(trade_ids))).encode("utf-8")).hexdigest()
            analysis_fp = hashlib.sha256(("ANALYSIS:" + ":".join(sorted(learn_fps))).encode("utf-8")).hexdigest()

            return ExperienceBundle(
                trade_ids=trade_ids,
                experience_fingerprints=exp_fps,
                learning_fingerprints=learn_fps,
                outcome_count=len(eligible),
                linked_decision_count=len(eligible),
                source_journal_fingerprint=journal_fp,
                source_analysis_fingerprint=analysis_fp,
                created_at=now_iso,
            )

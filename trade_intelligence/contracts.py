"""Contracts and Data Models for AI Trade Failure Diagnosis & Continuous Learning.

Defines immutable schemas for:
- 16 Root-Cause Failure Hypotheses
- Authoritative Outcome Event Types
- Component Responsibility Categories (Prediction, Analysis, Strategy, Risk)
- Trade Failure Investigation Reports (22 fields + 10-point standard format)
- Learning Experience Records (Module 6)
- Error Pattern Database Models (Module 8)
- Model Intelligence Workspace View Models (Module 9)

Strict Governance Invariants:
1. Deterministic market events override speculative AI assumptions.
2. Unexecuted recommendation losses are NEVER classified as realized financial losses.
3. No Lookahead Bias: News and indicators strictly separated by point-in-time publication timestamps.
4. No automatic production model weight mutations from isolated trade losses.
5. LIVE BROKER PHYSICALLY LOCKED.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any, Mapping, Sequence


class AuthoritativeOutcomeEventType(str, Enum):
    """Authoritative outcome events established deterministically by the feed engine."""

    STOP_LOSS_BREACHED = "STOP_LOSS_BREACHED"
    TARGET_1_REACHED = "TARGET_1_REACHED"
    TARGET_2_REACHED = "TARGET_2_REACHED"
    TARGET_3_REACHED = "TARGET_3_REACHED"
    SETUP_INVALIDATED = "SETUP_INVALIDATED"
    SETUP_EXPIRED = "SETUP_EXPIRED"
    TRADE_CLOSED = "TRADE_CLOSED"
    OUTCOME_INCONCLUSIVE = "OUTCOME_INCONCLUSIVE"


class FailureHypothesis(str, Enum):
    """The 16 canonical failure hypotheses evaluated independently."""

    WRONG_DIRECTIONAL_PREDICTION = "WRONG_DIRECTIONAL_PREDICTION"
    FALSE_BREAKOUT = "FALSE_BREAKOUT"
    FAILED_BREAKOUT_CONFIRMATION = "FAILED_BREAKOUT_CONFIRMATION"
    WEAK_ENTRY_TIMING = "WEAK_ENTRY_TIMING"
    MARKET_REGIME_MISMATCH = "MARKET_REGIME_MISMATCH"
    MOMENTUM_REVERSAL = "MOMENTUM_REVERSAL"
    VOLUME_CONFIRMATION_FAILURE = "VOLUME_CONFIRMATION_FAILURE"
    SUPPORT_RESISTANCE_FAILURE = "SUPPORT_RESISTANCE_FAILURE"
    VOLATILITY_EXPANSION = "VOLATILITY_EXPANSION"
    NEWS_OR_EXTERNAL_EVENT = "NEWS_OR_EXTERNAL_EVENT"
    INSUFFICIENT_STOP_DISTANCE = "INSUFFICIENT_STOP_DISTANCE"
    EXECUTION_SLIPPAGE = "EXECUTION_SLIPPAGE"
    DATA_QUALITY_FAILURE = "DATA_QUALITY_FAILURE"
    MODEL_UNCERTAINTY = "MODEL_UNCERTAINTY"
    NORMAL_ADVERSE_OUTCOME = "NORMAL_ADVERSE_OUTCOME"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class ResponsibleComponent(str, Enum):
    """Component responsibility breakdown for model error analysis."""

    PREDICTION_ENGINE = "PREDICTION_ENGINE"
    ANALYSIS_ENGINE = "ANALYSIS_ENGINE"
    STRATEGY_ENGINE = "STRATEGY_ENGINE"
    RISK_ENGINE = "RISK_ENGINE"
    EXTERNAL_OR_NORMAL_VARIANCE = "EXTERNAL_OR_NORMAL_VARIANCE"


class LearningEligibilityStatus(str, Enum):
    """Eligibility classification for Self-Learning Engine ingestion."""

    ELIGIBLE = "ELIGIBLE"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    NORMAL_VARIANCE_IGNORE = "NORMAL_VARIANCE_IGNORE"
    DATA_QUALITY_REJECTED = "DATA_QUALITY_REJECTED"
    DUPLICATE_EXPERIENCE = "DUPLICATE_EXPERIENCE"


@dataclass(frozen=True, slots=True)
class HypothesisEvaluation:
    """Evaluation result for one of the 16 independent hypotheses."""

    hypothesis: FailureHypothesis
    is_plausible: bool
    confidence_score: float
    supporting_evidence: tuple[str, ...]
    contradicting_evidence: tuple[str, ...]
    key_metrics: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["hypothesis"] = self.hypothesis.value
        d["key_metrics"] = dict(self.key_metrics)
        return d


@dataclass(frozen=True, slots=True)
class ExternalNewsItem:
    """Verified external news evidence with temporal provenance."""

    headline: str
    source: str
    url: str
    published_at: str
    retrieved_at: str
    snippet: str
    is_causal_candidate: bool
    source_reliability_score: float
    publication_phase: str  # "BEFORE_ENTRY", "DURING_TRADE", "AFTER_OUTCOME"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class TradeFailureReport:
    """Comprehensive 22-item readable failure diagnosis report with 10-point standard format."""

    # 1-7: Identification & Trigger Evidence
    symbol: str
    original_recommendation: Mapping[str, Any]
    original_prediction: Mapping[str, Any]
    original_entry_conditions: str
    original_stop_loss: float
    actual_observed_breach_price: float
    exact_breach_timestamp: str

    # 8-12: Context & Indicators
    market_conditions_before_entry: Mapping[str, Any]
    market_conditions_during_failure: Mapping[str, Any]
    technical_indicator_evidence: Mapping[str, Any]
    volume_and_volatility_evidence: Mapping[str, Any]
    market_and_sector_evidence: Mapping[str, Any]

    # 13: External News Intelligence
    relevant_news_and_announcements: tuple[ExternalNewsItem, ...]

    # 14-17: Comparative Evaluation
    prediction_vs_actual_movement: str
    strategy_decision_evaluation: str
    risk_assessment_evaluation: str
    execution_analysis: Mapping[str, Any]

    # 18-22: Hypotheses, Improvements & Lessons
    root_cause_hypotheses_evaluated: tuple[HypothesisEvaluation, ...]
    evidence_supporting_each_hypothesis: Mapping[str, tuple[str, ...]]
    confidence_and_limitations: str
    recommended_investigation_or_experiment: str
    lessons_for_future_model_evaluation: str

    # Standard Final Diagnosis 10-Point Format (Module 3)
    event_verification: str
    primary_failure_category: FailureHypothesis
    contributing_factors: tuple[FailureHypothesis, ...]
    supporting_evidence: tuple[str, ...]
    contradicting_evidence: tuple[str, ...]
    root_cause_confidence: float
    what_went_wrong: str
    what_could_have_been_detected: str
    recommended_improvement: str
    learning_eligibility: LearningEligibilityStatus

    # Attribution & Safety Provenance
    responsible_component: ResponsibleComponent
    decision_id: str
    trade_id: str | None = None
    is_realized_financial_loss: bool = False
    live_broker_locked: bool = True
    report_fingerprint: str = ""

    def __post_init__(self) -> None:
        if not self.live_broker_locked:
            raise ValueError("CRITICAL: live_broker_locked must ALWAYS be True.")
        if not self.report_fingerprint:
            payload = {
                "decision_id": self.decision_id,
                "symbol": self.symbol,
                "primary": self.primary_failure_category.value,
                "breach_price": round(self.actual_observed_breach_price, 4),
                "breach_time": self.exact_breach_timestamp,
                "responsible_component": self.responsible_component.value,
            }
            calc_hash = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
            object.__setattr__(self, "report_fingerprint", calc_hash)

    @property
    def ten_point_diagnosis(self) -> dict[str, Any]:
        """Convenience property returning the 10-point standard diagnosis dictionary."""
        return {
            "EVENT_VERIFICATION": self.event_verification,
            "PRIMARY_FAILURE_CATEGORY": self.primary_failure_category.value,
            "CONTRIBUTING_FACTORS": [c.value for c in self.contributing_factors],
            "SUPPORTING_EVIDENCE": list(self.supporting_evidence),
            "CONTRADICTING_EVIDENCE": list(self.contradicting_evidence),
            "ROOT_CAUSE_CONFIDENCE": self.root_cause_confidence,
            "WHAT_WENT_WRONG": self.what_went_wrong,
            "WHAT_COULD_HAVE_BEEN_DETECTED": self.what_could_have_been_detected,
            "RECOMMENDED_IMPROVEMENT": self.recommended_improvement,
            "LEARNING_ELIGIBILITY": self.learning_eligibility.value,
        }

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["primary_failure_category"] = self.primary_failure_category.value
        d["contributing_factors"] = [f.value for f in self.contributing_factors]
        d["learning_eligibility"] = self.learning_eligibility.value
        d["responsible_component"] = self.responsible_component.value
        d["relevant_news_and_announcements"] = [n.to_dict() for n in self.relevant_news_and_announcements]
        d["root_cause_hypotheses_evaluated"] = [h.to_dict() for h in self.root_cause_hypotheses_evaluated]
        return d


@dataclass(frozen=True, slots=True)
class LearningExperienceRecord:
    """Structured learning experience record ingested into the Self-Learning memory (Module 6)."""

    experience_id: str
    decision_id: str
    trade_id: str | None
    symbol: str
    market_regime: str
    prediction_reference: str
    strategy_reference: str
    risk_reference: str
    outcome: AuthoritativeOutcomeEventType
    actual_market_movement: Mapping[str, Any]
    original_prediction_error: Mapping[str, Any]
    failure_categories: tuple[FailureHypothesis, ...]
    responsible_component: ResponsibleComponent
    verified_evidence: tuple[str, ...]
    investigation_report_fingerprint: str
    dataset_version: str
    model_version: str
    strategy_version: str
    timestamp: str
    learning_eligibility: LearningEligibilityStatus
    experience_fingerprint: str = ""

    def __post_init__(self) -> None:
        if not self.experience_fingerprint:
            payload = {
                "experience_id": self.experience_id,
                "decision_id": self.decision_id,
                "symbol": self.symbol,
                "outcome": self.outcome.value,
                "report_fingerprint": self.investigation_report_fingerprint,
                "timestamp": self.timestamp,
            }
            calc_hash = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
            object.__setattr__(self, "experience_fingerprint", calc_hash)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["outcome"] = self.outcome.value
        d["failure_categories"] = [f.value for f in self.failure_categories]
        d["responsible_component"] = self.responsible_component.value
        d["learning_eligibility"] = self.learning_eligibility.value
        d["actual_market_movement"] = dict(self.actual_market_movement)
        d["original_prediction_error"] = dict(self.original_prediction_error)
        return d


@dataclass(frozen=True, slots=True)
class RecurringErrorPattern:
    """Recurring failure pattern identified across multiple historical experiences (Module 8)."""

    pattern_id: str
    title: str
    primary_failure_category: FailureHypothesis
    responsible_component: ResponsibleComponent
    observation_count: int
    relevant_symbols: tuple[str, ...]
    market_regimes: tuple[str, ...]
    historical_period: str
    failure_frequency: float
    supporting_evidence: tuple[str, ...]
    statistical_significance_p_value: float | None
    correlation_penalty_factor: float
    confidence_and_limitations: str
    proposed_experiment: str
    status: str = "ACTIVE"
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["primary_failure_category"] = self.primary_failure_category.value
        d["responsible_component"] = self.responsible_component.value
        return d

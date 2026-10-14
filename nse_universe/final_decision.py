"""Deterministic final candidate eligibility and ranking for whole-NSE review.

This layer orchestrates existing Strategy, Risk and U07 portfolio authorities.
It never creates a prediction, changes StrategyConfig, overrides Risk, sizes a
position, or authorizes broker execution.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Mapping

import pandas as pd

from datetime import time
from zoneinfo import ZoneInfo

from trading.risk.gate import RiskDecisionStatus
from trading.strategy.models import StrategyDecision, StrategyDirection

from .models import Candidate
from .v1_gates import V1HardGateReport


class FinalEligibility(str, Enum):
    ELIGIBLE = "ELIGIBLE"
    REJECTED = "REJECTED"


class FinalRejectReason(str, Enum):
    STRATEGY_NO_TRADE = "STRATEGY_NO_TRADE"
    RISK_REJECTED = "RISK_REJECTED"
    PORTFOLIO_REJECTED = "PORTFOLIO_REJECTED"
    PREDICTION_EVIDENCE_MISSING = "PREDICTION_EVIDENCE_MISSING"
    TIMESTAMP_MISMATCH = "TIMESTAMP_MISMATCH"
    SYMBOL_MISMATCH = "SYMBOL_MISMATCH"
    EVIDENCE_INCOMPLETE = "EVIDENCE_INCOMPLETE"
    ENTRY_INVALID = "ENTRY_INVALID"
    STOP_INVALID = "STOP_INVALID"
    TARGET_INVALID = "TARGET_INVALID"
    RISK_REWARD_INVALID = "RISK_REWARD_INVALID"
    CUTOFF_TIME_EXCEEDED = "CUTOFF_TIME_EXCEEDED"
    PORTFOLIO_SECTOR_LIMIT_EXCEEDED = "PORTFOLIO_SECTOR_LIMIT_EXCEEDED"


DEFAULT_10AM_IST_CUTOFF = time(10, 0, 0)
IST_TZ = ZoneInfo("Asia/Kolkata")


@dataclass(frozen=True, slots=True)
class FinalRankingWeights:
    """Deterministic ranking weights for already-eligible candidates."""

    scanner: float = 0.15
    prediction: float = 0.20
    market_sector: float = 0.10
    evidence: float = 0.10
    liquidity: float = 0.15
    risk_reward: float = 0.20
    risk_quality: float = 0.10

    def __post_init__(self) -> None:
        values = (
            self.scanner,
            self.prediction,
            self.market_sector,
            self.evidence,
            self.liquidity,
            self.risk_reward,
            self.risk_quality,
        )
        if any(value < 0.0 for value in values):
            raise ValueError("ranking weights must be non-negative")
        if sum(values) <= 0.0:
            raise ValueError("ranking weights must have positive total")


@dataclass(frozen=True, slots=True)
class FinalCandidateInput:
    candidate: Candidate
    strategy: StrategyDecision
    risk: object
    portfolio_approved: bool
    evidence_complete: bool = True
    prediction_probability: float | None = None
    prediction_edge: float | None = None
    prediction_timestamp: pd.Timestamp | None = None
    market_score: float | None = None
    sector_score: float | None = None
    gate_report: V1HardGateReport | None = None
    provenance: Mapping[str, str] = field(default_factory=dict)

    @property
    def entry_reference(self) -> float | None:
        return getattr(self.strategy, "entry_reference", None)

    @property
    def stop_reference(self) -> float | None:
        return getattr(self.strategy, "stop_reference", None)

    @property
    def target_reference(self) -> float | None:
        return getattr(self.strategy, "target_reference", None)

    def __post_init__(self) -> None:
        if not isinstance(self.strategy, StrategyDecision):
            raise TypeError("strategy must be StrategyDecision")
        if self.prediction_probability is not None and not 0.0 <= self.prediction_probability <= 1.0:
            raise ValueError("prediction_probability must be in [0, 1]")
        if self.prediction_edge is not None and not 0.0 <= self.prediction_edge <= 1.0:
            raise ValueError("prediction_edge must be in [0, 1]")
        if self.prediction_timestamp is not None:
            ts = pd.Timestamp(self.prediction_timestamp)
            if ts.tzinfo is None:
                raise ValueError("prediction_timestamp must be timezone-aware")
            object.__setattr__(self, "prediction_timestamp", ts)
        object.__setattr__(
            self,
            "provenance",
            {str(key): str(value) for key, value in self.provenance.items()},
        )
        for name in ("market_score", "sector_score"):
            value = getattr(self, name)
            if value is not None and not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be in [0, 1]")


@dataclass(frozen=True, slots=True)
class FinalCandidateEvaluation:
    candidate: Candidate
    eligibility: FinalEligibility
    final_score: float | None
    reject_reasons: tuple[FinalRejectReason, ...]
    strategy_version: str
    risk_version: str
    portfolio_approved: bool
    provenance: Mapping[str, str]
    direction: str = "NO_TRADE"
    strategy_reason: str = ""
    prediction_probability: float | None = None
    prediction_edge: float | None = None
    risk_status: str = ""
    entry: float | None = None
    stop_loss: float | None = None
    target: float | None = None
    risk_reward: float | None = None
    gates: Mapping[str, object] = field(default_factory=dict)

    @property
    def is_eligible(self) -> bool:
        return self.eligibility is FinalEligibility.ELIGIBLE

    def as_dict(self) -> dict:
        return {
            "symbol": self.candidate.symbol,
            "rank": self.candidate.rank,
            "eligibility": self.eligibility.value,
            "final_score": self.final_score,
            "reject_reasons": [reason.value for reason in self.reject_reasons],
            "strategy_version": self.strategy_version,
            "risk_version": self.risk_version,
            "portfolio_approved": self.portfolio_approved,
            "provenance": dict(self.provenance),
            "direction": self.direction,
            "strategy_reason": self.strategy_reason,
            "prediction_probability": self.prediction_probability,
            "prediction_edge": self.prediction_edge,
            "risk_status": self.risk_status,
            "entry": self.entry,
            "stop_loss": self.stop_loss,
            "target": self.target,
            "risk_reward": self.risk_reward,
            "gates": dict(getattr(self, "gates", {}) or {}),
        }


@dataclass(frozen=True, slots=True)
class FinalCandidateResult:
    evaluations: tuple[FinalCandidateEvaluation, ...]
    eligible: tuple[FinalCandidateEvaluation, ...]
    selected_candidates: tuple[FinalCandidateEvaluation, ...] = ()
    selected: FinalCandidateEvaluation | None = None

    def __post_init__(self) -> None:
        cands = tuple(self.selected_candidates)
        if len(cands) > 2:
            raise ValueError("selected_candidates must contain at most 2 candidates")
        object.__setattr__(self, "selected_candidates", cands)
        if self.selected is None and cands:
            object.__setattr__(self, "selected", cands[0])
        elif self.selected is not None and not cands:
            object.__setattr__(self, "selected_candidates", (self.selected,))

    @property
    def status(self) -> str:
        return "VALID_SETUP" if (self.selected is not None or bool(self.selected_candidates)) else "WAIT"

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "selected": self.selected.as_dict() if self.selected else None,
            "selected_candidates": [cand.as_dict() for cand in self.selected_candidates],
            "eligible": [item.as_dict() for item in self.eligible],
            "evaluations": [item.as_dict() for item in self.evaluations],
        }


class FinalCandidateEngine:
    """Apply hard gates, then rank the surviving candidates deterministically."""

    def __init__(self, weights: FinalRankingWeights | None = None):
        self.weights = weights or FinalRankingWeights()

    @staticmethod
    def _prediction_score(item: FinalCandidateInput) -> float | None:
        if item.prediction_probability is not None:
            return item.prediction_probability
        if item.strategy.prediction_probability is not None:
            return item.strategy.prediction_probability
        return None

    @staticmethod
    def _prediction_edge(item: FinalCandidateInput) -> float | None:
        if item.prediction_edge is not None:
            return item.prediction_edge
        if item.strategy.prediction_margin is not None:
            return abs(float(item.strategy.prediction_margin))
        return None

    def evaluate(self, item: FinalCandidateInput) -> FinalCandidateEvaluation:
        reasons: list[FinalRejectReason] = []
        strategy = item.strategy
        risk = item.risk

        if item.gate_report is None:
            return FinalCandidateEvaluation(
                candidate=item.candidate,
                eligibility=FinalEligibility.REJECTED,
                final_score=None,
                reject_reasons=(FinalRejectReason.EVIDENCE_INCOMPLETE,),
                strategy_version=strategy.strategy_version,
                risk_version=getattr(risk, "risk_version", "UNKNOWN"),
                portfolio_approved=item.portfolio_approved,
                provenance=dict(item.provenance)
                | {
                    "strategy_version": strategy.strategy_version,
                    "risk_version": getattr(risk, "risk_version", "UNKNOWN"),
                },
                direction=getattr(strategy.direction, "value", str(strategy.direction)),
                strategy_reason=str(getattr(strategy, "rationale", "")),
                prediction_probability=self._prediction_score(item),
                prediction_edge=self._prediction_edge(item),
                risk_status=getattr(
                    getattr(risk, "status", None),
                    "value",
                    str(getattr(risk, "status", "UNKNOWN")),
                ),
                entry=item.entry_reference,
                stop_loss=item.stop_reference,
                target=item.target_reference,
                gates={},
            )

        if strategy.symbol != item.candidate.symbol:
            reasons.append(FinalRejectReason.SYMBOL_MISMATCH)

        if strategy.timestamp.tzinfo is None:
            reasons.append(FinalRejectReason.TIMESTAMP_MISMATCH)

        prediction_score = self._prediction_score(item)
        prediction_edge = self._prediction_edge(item)
        if prediction_score is None or prediction_edge is None:
            reasons.append(FinalRejectReason.PREDICTION_EVIDENCE_MISSING)

        if item.prediction_timestamp is not None:
            if item.prediction_timestamp > strategy.timestamp:
                reasons.append(FinalRejectReason.TIMESTAMP_MISMATCH)

        if strategy.direction is StrategyDirection.NO_TRADE:
            reasons.append(FinalRejectReason.STRATEGY_NO_TRADE)

        if getattr(risk, "status", None) is not RiskDecisionStatus.APPROVED:
            reasons.append(FinalRejectReason.RISK_REJECTED)

        if not item.portfolio_approved:
            reasons.append(FinalRejectReason.PORTFOLIO_REJECTED)

        if not item.evidence_complete:
            reasons.append(FinalRejectReason.EVIDENCE_INCOMPLETE)

        if item.gate_report is not None and not item.gate_report.approved:
            failed = set(item.gate_report.failed)
            if "tradable" in failed:
                reasons.append(FinalRejectReason.EVIDENCE_INCOMPLETE)
            if "data_fresh" in failed or "causal" in failed:
                reasons.append(FinalRejectReason.TIMESTAMP_MISMATCH)
            if "research_valid" in failed or "analysis_valid" in failed:
                reasons.append(FinalRejectReason.EVIDENCE_INCOMPLETE)
            if "prediction_valid" in failed:
                reasons.append(FinalRejectReason.PREDICTION_EVIDENCE_MISSING)
            if "strategy_approved" in failed:
                reasons.append(FinalRejectReason.STRATEGY_NO_TRADE)
            if "risk_approved" in failed:
                reasons.append(FinalRejectReason.RISK_REJECTED)
            if "portfolio_approved" in failed:
                reasons.append(FinalRejectReason.PORTFOLIO_REJECTED)
            if "entry_sl_target_valid" in failed:
                reasons.append(FinalRejectReason.ENTRY_INVALID)
            if "rr_valid" in failed:
                reasons.append(FinalRejectReason.RISK_REWARD_INVALID)

        entry = item.entry_reference
        stop = item.stop_reference
        target = item.target_reference
        if entry is None or not pd.notna(entry) or float(entry) <= 0:
            reasons.append(FinalRejectReason.ENTRY_INVALID)
        if stop is None or not pd.notna(stop) or float(stop) <= 0:
            reasons.append(FinalRejectReason.STOP_INVALID)
        if target is None or not pd.notna(target) or float(target) <= 0:
            reasons.append(FinalRejectReason.TARGET_INVALID)

        risk_reward = None
        if not any(reason in reasons for reason in (
            FinalRejectReason.ENTRY_INVALID,
            FinalRejectReason.STOP_INVALID,
            FinalRejectReason.TARGET_INVALID,
        )):
            entry_value = float(entry)
            stop_value = float(stop)
            target_value = float(target)
            if strategy.direction is StrategyDirection.LONG:
                geometry_valid = stop_value < entry_value < target_value
            elif strategy.direction is StrategyDirection.SHORT:
                geometry_valid = target_value < entry_value < stop_value
            else:
                geometry_valid = False
            if not geometry_valid:
                reasons.append(FinalRejectReason.RISK_REWARD_INVALID)
            else:
                risk_distance = abs(entry_value - stop_value)
                reward_distance = abs(target_value - entry_value)
                if risk_distance <= 0.0 or reward_distance <= 0.0:
                    reasons.append(FinalRejectReason.RISK_REWARD_INVALID)
                else:
                    risk_reward = reward_distance / risk_distance
                    if not pd.notna(risk_reward) or risk_reward <= 0.0:
                        reasons.append(FinalRejectReason.RISK_REWARD_INVALID)

        if reasons:
            return FinalCandidateEvaluation(
                candidate=item.candidate,
                eligibility=FinalEligibility.REJECTED,
                final_score=None,
                reject_reasons=tuple(dict.fromkeys(reasons)),
                strategy_version=strategy.strategy_version,
                risk_version=getattr(risk, "risk_version", "UNKNOWN"),
                portfolio_approved=item.portfolio_approved,
                provenance=dict(item.provenance)
                | {
                    "strategy_version": strategy.strategy_version,
                    "risk_version": getattr(risk, "risk_version", "UNKNOWN"),
                },
                direction=getattr(strategy.direction, "value", str(strategy.direction)),
                strategy_reason=str(getattr(strategy, "rationale", "")),
                prediction_probability=prediction_score,
                prediction_edge=prediction_edge,
                risk_status=getattr(getattr(risk, "status", None), "value", str(getattr(risk, "status", "UNKNOWN"))),
                entry=None if entry is None else float(entry),
                stop_loss=None if stop is None else float(stop),
                target=None if target is None else float(target),
                risk_reward=risk_reward,
                gates=item.gate_report.as_dict() if item.gate_report is not None else {},
            )

        prediction = float(prediction_score)
        edge = float(prediction_edge)
        market = (
            item.market_score
            if item.market_score is not None
            else item.candidate.market_score
        )
        sector = (
            item.sector_score
            if item.sector_score is not None
            else item.candidate.sector_score
        )
        if market is None or sector is None:
            return FinalCandidateEvaluation(
                candidate=item.candidate,
                eligibility=FinalEligibility.REJECTED,
                final_score=None,
                reject_reasons=(FinalRejectReason.EVIDENCE_INCOMPLETE,),
                strategy_version=strategy.strategy_version,
                risk_version=getattr(risk, "risk_version", "UNKNOWN"),
                portfolio_approved=item.portfolio_approved,
                provenance={
                    "strategy_version": strategy.strategy_version,
                    "risk_version": getattr(risk, "risk_version", "UNKNOWN"),
                },
                direction=getattr(strategy.direction, "value", str(strategy.direction)),
                strategy_reason=str(getattr(strategy, "rationale", "")),
                prediction_probability=prediction,
                prediction_edge=edge,
                risk_status=getattr(getattr(risk, "status", None), "value", str(getattr(risk, "status", "UNKNOWN"))),
                entry=float(entry),
                stop_loss=float(stop),
                target=float(target),
                risk_reward=float(risk_reward),
                gates=item.gate_report.as_dict() if item.gate_report is not None else {},
            )

        # Hard Risk approval is already enforced above. Risk quality is a
        # normalized post-gate quality signal: an approved risk result scores 1.
        if risk.status is not RiskDecisionStatus.APPROVED:
            risk_score = 0.0
        elif bool(getattr(risk, "resized", False)):
            approved = float(getattr(risk, "approved_quantity", 0.0) or 0.0)
            requested = float(getattr(risk, "requested_position_size", approved) or approved)
            risk_score = max(0.0, min(1.0, approved / requested)) if requested > 0 else 0.0
        else:
            risk_score = 1.0
        evidence_score = 1.0 if item.evidence_complete else 0.0
        liquidity_score = float(item.candidate.liquidity_score)
        rr_score = min(float(risk_reward) / 3.0, 1.0) if risk_reward is not None else 0.0
        total_weight = sum(
            (
                self.weights.scanner,
                self.weights.prediction,
                self.weights.market_sector,
                self.weights.evidence,
                self.weights.liquidity,
                self.weights.risk_reward,
                self.weights.risk_quality,
            )
        )
        final_score = (
            self.weights.scanner * item.candidate.opportunity_score
            + self.weights.prediction * ((prediction + edge) / 2.0)
            + self.weights.market_sector * ((market + sector) / 2.0)
            + self.weights.evidence * evidence_score
            + self.weights.liquidity * liquidity_score
            + self.weights.risk_reward * rr_score
            + self.weights.risk_quality * risk_score
        ) / total_weight

        return FinalCandidateEvaluation(
            candidate=item.candidate,
            eligibility=FinalEligibility.ELIGIBLE,
            final_score=final_score,
            reject_reasons=(),
            strategy_version=strategy.strategy_version,
            risk_version=risk.risk_version,
            portfolio_approved=True,
            provenance={
                "strategy_version": strategy.strategy_version,
                "risk_version": risk.risk_version,
                "prediction_model_version": strategy.prediction_model_version or "UNKNOWN",
                "feature_version": strategy.feature_version or "UNKNOWN",
            },
            direction=getattr(strategy.direction, "value", str(strategy.direction)),
            strategy_reason=str(getattr(strategy, "rationale", "")),
            prediction_probability=prediction,
            prediction_edge=edge,
            risk_status=getattr(getattr(risk, "status", None), "value", str(getattr(risk, "status", "UNKNOWN"))),
            entry=float(entry),
            stop_loss=float(stop),
            target=float(target),
            risk_reward=float(risk_reward),
            gates=item.gate_report.as_dict() if item.gate_report is not None else {},
        )

    def rank(
        self,
        items: tuple[FinalCandidateInput, ...] | list[FinalCandidateInput],
        *,
        max_selected: int = 2,
        decision_time: pd.Timestamp | None = None,
        cutoff_time: time | None = None,
        allow_same_sector: bool = True,
    ) -> FinalCandidateResult:
        if max_selected < 0:
            raise ValueError("max_selected must be non-negative")
        evaluations = tuple(self.evaluate(item) for item in items)

        # Check cutoff if explicit cutoff_time or decision_time is provided
        effective_time = decision_time
        effective_cutoff = cutoff_time
        if effective_time is not None and effective_cutoff is None:
            effective_cutoff = DEFAULT_10AM_IST_CUTOFF

        cutoff_exceeded = False
        if effective_time is not None and effective_cutoff is not None:
            ts_aware = effective_time.tz_convert(IST_TZ) if effective_time.tzinfo else effective_time.tz_localize(IST_TZ)
            if ts_aware.time() >= effective_cutoff:
                cutoff_exceeded = True

        eligible = tuple(
            sorted(
                (item for item in evaluations if item.is_eligible),
                key=lambda item: (-float(item.final_score), item.candidate.rank, item.candidate.symbol),
            )
        )

        if cutoff_exceeded or max_selected == 0 or not eligible:
            return FinalCandidateResult(
                evaluations=evaluations,
                eligible=eligible,
                selected_candidates=(),
                selected=None,
            )

        # Select up to max_selected (default 2)
        selected_list: list[FinalCandidateEvaluation] = [eligible[0]]
        selected_sectors: set[str] = set()
        first_sector = (eligible[0].candidate.sector or "").strip().upper()
        if first_sector:
            selected_sectors.add(first_sector)

        if max_selected >= 2:
            first_candidate = eligible[0].candidate

            for second in eligible[1:]:
                second_candidate = second.candidate
                if second_candidate.symbol == first_candidate.symbol:
                    continue

                second_sector = (second_candidate.sector or "").strip().upper()
                if not allow_same_sector and second_sector and second_sector in selected_sectors:
                    # Same sector rejected under sector concentration limit
                    continue

                selected_list.append(second)
                if second_sector:
                    selected_sectors.add(second_sector)
                if len(selected_list) >= max_selected:
                    break

        selected_tuple = tuple(selected_list[:max_selected])
        return FinalCandidateResult(
            evaluations=evaluations,
            eligible=eligible,
            selected_candidates=selected_tuple,
            selected=selected_tuple[0] if selected_tuple else None,
        )


__all__ = [
    "DEFAULT_10AM_IST_CUTOFF",
    "FinalCandidateEngine",
    "FinalCandidateEvaluation",
    "FinalCandidateInput",
    "FinalCandidateResult",
    "FinalEligibility",
    "FinalRankingWeights",
    "FinalRejectReason",
    "IST_TZ",
]

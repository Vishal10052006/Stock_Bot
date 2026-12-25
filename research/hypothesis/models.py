"""Canonical Strategy Hypothesis Data Models for Module C02.

References:
    STOCK_BOT Strategy Lab Roadmap: Group C (C01 -> C02 -> C03 -> C04 -> C05 -> C06).
    Master Architecture: Falsifiable hypothesis generation from C01 Research Workbench evidence.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any, Mapping


class HypothesisStatus(str, Enum):
    """Lifecycle status of a quantitative strategy hypothesis."""

    DRAFT = "DRAFT"
    VALIDATED = "VALIDATED"
    BACKTESTED = "BACKTESTED"
    REJECTED = "REJECTED"
    AWAITING_REVIEW = "AWAITING_REVIEW"


UNFALSIFIABLE_PATTERNS: tuple[str, ...] = (
    "always profitable",
    "never loses",
    "guaranteed profit",
    "cannot fail",
    "unfalsifiable",
    "100% win rate",
    "risk-free profit",
    "infinite alpha",
)


@dataclass(frozen=True, slots=True)
class EvidenceReference:
    """Attributed research evidence cited by a hypothesis, originating from C01."""

    evidence_id: str
    source_id: str
    title: str
    available_at: str
    provenance_hash: str
    claim_type: str = "SOURCE_REPORTED"  # "VERIFIED_FACT", "SOURCE_REPORTED", "MODEL_INTERPRETATION"
    credibility_score: float = 0.80
    published_at: str | None = None
    url: str | None = None
    causality_note: str = "Temporal correlation only; no direct price causality demonstrated."

    def __post_init__(self) -> None:
        if not self.evidence_id.strip():
            raise ValueError("evidence_id must not be empty")
        if not self.source_id.strip():
            raise ValueError("source_id must not be empty")
        if not self.title.strip():
            raise ValueError("title must not be empty")
        if not self.available_at.strip():
            raise ValueError("available_at must not be empty")
        if len(self.provenance_hash) != 64:
            raise ValueError("provenance_hash must be a 64-character SHA-256 hexadecimal string")
        if self.claim_type not in {"VERIFIED_FACT", "SOURCE_REPORTED", "MODEL_INTERPRETATION"}:
            raise ValueError(f"invalid claim_type: {self.claim_type}")
        if not 0.0 <= self.credibility_score <= 1.0:
            raise ValueError("credibility_score must be between 0.0 and 1.0")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> EvidenceReference:
        return cls(
            evidence_id=str(data["evidence_id"]),
            source_id=str(data["source_id"]),
            title=str(data["title"]),
            available_at=str(data["available_at"]),
            provenance_hash=str(data["provenance_hash"]),
            claim_type=str(data.get("claim_type", "SOURCE_REPORTED")),
            credibility_score=float(data.get("credibility_score", 0.80)),
            published_at=str(data["published_at"]) if data.get("published_at") else None,
            url=str(data["url"]) if data.get("url") else None,
            causality_note=str(data.get("causality_note", "Temporal correlation only; no direct price causality demonstrated.")),
        )


@dataclass(frozen=True, slots=True)
class RuleCondition:
    """Discrete condition for strategy entry or exit."""

    indicator: str
    operator: str
    threshold: float | str

    def __post_init__(self) -> None:
        if not self.indicator.strip():
            raise ValueError("indicator must not be empty")
        if self.operator not in {">", "<", ">=", "<=", "==", "!=", "CROSSES_ABOVE", "CROSSES_BELOW"}:
            raise ValueError(f"invalid operator: {self.operator}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "indicator": self.indicator,
            "operator": self.operator,
            "threshold": self.threshold,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RuleCondition:
        return cls(
            indicator=str(data["indicator"]),
            operator=str(data["operator"]),
            threshold=data["threshold"],
        )


@dataclass(frozen=True, slots=True)
class FalsificationCriterion:
    """Measurable failure condition that falsifies a hypothesis."""

    metric: str
    operator: str
    threshold: float
    rationale: str

    def __post_init__(self) -> None:
        if not self.metric.strip():
            raise ValueError("metric must not be empty")
        if self.operator not in {">", "<", ">=", "<=", "=="}:
            raise ValueError(f"invalid operator: {self.operator}")
        if not self.rationale.strip():
            raise ValueError("rationale must not be empty")

    def evaluates_to_falsified(self, actual_value: float) -> bool:
        """Return True if the failure condition is triggered."""
        if self.operator == "<":
            return actual_value < self.threshold
        elif self.operator == "<=":
            return actual_value <= self.threshold
        elif self.operator == ">":
            return actual_value > self.threshold
        elif self.operator == ">=":
            return actual_value >= self.threshold
        elif self.operator == "==":
            return abs(actual_value - self.threshold) < 1e-6
        return False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> FalsificationCriterion:
        return cls(
            metric=str(data["metric"]),
            operator=str(data["operator"]),
            threshold=float(data["threshold"]),
            rationale=str(data["rationale"]),
        )


@dataclass(frozen=True, slots=True)
class HypothesisRevision:
    """Immutable audit entry recording a revision of a strategy hypothesis."""

    version: str
    timestamp: str
    status: str
    author: str
    summary_of_changes: str
    fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> HypothesisRevision:
        return cls(
            version=str(data["version"]),
            timestamp=str(data["timestamp"]),
            status=str(data["status"]),
            author=str(data["author"]),
            summary_of_changes=str(data["summary_of_changes"]),
            fingerprint=str(data["fingerprint"]),
        )


@dataclass(frozen=True, slots=True)
class HypothesisEvaluationResult:
    """Empirical backtest measurement of a strategy hypothesis."""

    experiment_id: str
    definition_fingerprint: str
    dataset_version: str
    code_version: str
    evaluation_timestamp: str
    total_trades: int
    win_rate: float
    profit_factor: float
    gross_pnl: float
    net_pnl: float
    total_transaction_costs: float
    max_drawdown: float
    is_falsified: bool
    falsification_reasons: tuple[str, ...] = ()
    sharpe_ratio: float | None = None
    lineage_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["falsification_reasons"] = list(self.falsification_reasons)
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> HypothesisEvaluationResult:
        return cls(
            experiment_id=str(data["experiment_id"]),
            definition_fingerprint=str(data["definition_fingerprint"]),
            dataset_version=str(data["dataset_version"]),
            code_version=str(data["code_version"]),
            evaluation_timestamp=str(data["evaluation_timestamp"]),
            total_trades=int(data["total_trades"]),
            win_rate=float(data["win_rate"]),
            profit_factor=float(data["profit_factor"]),
            gross_pnl=float(data["gross_pnl"]),
            net_pnl=float(data["net_pnl"]),
            total_transaction_costs=float(data["total_transaction_costs"]),
            max_drawdown=float(data["max_drawdown"]),
            is_falsified=bool(data["is_falsified"]),
            falsification_reasons=tuple(str(r) for r in data.get("falsification_reasons", ())),
            sharpe_ratio=float(data["sharpe_ratio"]) if data.get("sharpe_ratio") is not None else None,
            lineage_id=str(data["lineage_id"]) if data.get("lineage_id") else None,
        )


@dataclass(frozen=True, slots=True)
class StrategyHypothesis:
    """Falsifiable strategy hypothesis formulated from C01 Research evidence."""

    hypothesis_id: str
    title: str
    research_question: str
    target_symbol: str
    hypothesis_statement: str
    rationale: str
    expected_edge: str
    invalidation_criteria: tuple[FalsificationCriterion, ...]
    version: str = "1.0.0"
    market: str = "NSE_CASH"
    timeframe: str = "5m"
    market_regime: str = "ANY"
    evidence_references: tuple[EvidenceReference, ...] = ()
    rejected_evidence: tuple[Mapping[str, str], ...] = ()
    entry_conditions: tuple[RuleCondition, ...] = ()
    exit_conditions: tuple[RuleCondition, ...] = ()
    required_features: tuple[str, ...] = ("close", "volume", "vwap")
    known_assumptions: tuple[str, ...] = (
        "14.0 bps round-trip transaction costs apply on cash equity",
        "Execution on next 5m bar open without lookahead leakage",
    )
    known_limitations: tuple[str, ...] = ()
    status: HypothesisStatus = HypothesisStatus.DRAFT
    decision_timestamp: str | None = None
    created_at: str = ""
    updated_at: str = ""
    evaluation_result: HypothesisEvaluationResult | None = None
    revision_history: tuple[HypothesisRevision, ...] = ()
    universe: tuple[str, ...] = ()
    cost_preset: str = "navia_intraday_equity"
    slippage_tier: str = "high"
    signal_spec: dict[str, Any] = field(default_factory=dict)
    pass_thresholds: dict[str, Any] = field(default_factory=dict)
    experiment_family: str = "ohlcv_v1"

    def __post_init__(self) -> None:
        for req in (
            "hypothesis_id",
            "title",
            "research_question",
            "target_symbol",
            "hypothesis_statement",
            "rationale",
            "expected_edge",
        ):
            val = getattr(self, req)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"{req} must be a non-empty string")

        if not self.invalidation_criteria:
            raise ValueError("hypothesis must define at least one measurable invalidation criterion to be falsifiable")

        # Falsifiability assertion check
        statement_lower = self.hypothesis_statement.lower()
        if any(term in statement_lower for term in UNFALSIFIABLE_PATTERNS):
            raise ValueError(
                "hypothesis statement contains unfalsifiable assertion; "
                "hypotheses must be empirically testable and disprovable"
            )

        if not self.created_at:
            object.__setattr__(
                self,
                "created_at",
                datetime.now(timezone.utc).isoformat(),
            )
        if not self.updated_at:
            object.__setattr__(
                self,
                "updated_at",
                self.created_at,
            )

    def fingerprint(self) -> str:
        """Deterministic 64-character SHA-256 fingerprint of the hypothesis specification."""
        payload = {
            "hypothesis_id": self.hypothesis_id,
            "version": self.version,
            "target_symbol": self.target_symbol.upper(),
            "market": self.market,
            "timeframe": self.timeframe,
            "market_regime": self.market_regime,
            "hypothesis_statement": self.hypothesis_statement.strip(),
            "expected_edge": self.expected_edge.strip(),
            "evidence_hashes": sorted(e.provenance_hash for e in self.evidence_references),
            "entry_conditions": [c.to_dict() for c in self.entry_conditions],
            "exit_conditions": [c.to_dict() for c in self.exit_conditions],
            "invalidation_criteria": [c.to_dict() for c in self.invalidation_criteria],
            "required_features": sorted(self.required_features),
            "decision_timestamp": self.decision_timestamp,
        }
        if self.signal_spec:
            payload["signal_spec"] = dict(self.signal_spec)
        if self.universe:
            payload["universe"] = list(self.universe)
        if self.pass_thresholds:
            payload["pass_thresholds"] = dict(self.pass_thresholds)
        if self.cost_preset != "navia_intraday_equity":
            payload["cost_preset"] = self.cost_preset
        if self.slippage_tier != "high":
            payload["slippage_tier"] = self.slippage_tier
        if self.experiment_family != "ohlcv_v1":
            payload["experiment_family"] = self.experiment_family
        encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        data = {
            "hypothesis_id": self.hypothesis_id,
            "version": self.version,
            "title": self.title,
            "research_question": self.research_question,
            "target_symbol": self.target_symbol,
            "market": self.market,
            "timeframe": self.timeframe,
            "market_regime": self.market_regime,
            "hypothesis_statement": self.hypothesis_statement,
            "rationale": self.rationale,
            "expected_edge": self.expected_edge,
            "evidence_references": [e.to_dict() for e in self.evidence_references],
            "rejected_evidence": [dict(r) for r in self.rejected_evidence],
            "entry_conditions": [c.to_dict() for c in self.entry_conditions],
            "exit_conditions": [c.to_dict() for c in self.exit_conditions],
            "invalidation_criteria": [c.to_dict() for c in self.invalidation_criteria],
            "required_features": list(self.required_features),
            "known_assumptions": list(self.known_assumptions),
            "known_limitations": list(self.known_limitations),
            "status": self.status.value,
            "decision_timestamp": self.decision_timestamp,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "evaluation_result": self.evaluation_result.to_dict() if self.evaluation_result else None,
            "revision_history": [r.to_dict() for r in self.revision_history],
            "fingerprint": self.fingerprint(),
        }
        if self.universe:
            data["universe"] = list(self.universe)
        if self.cost_preset != "navia_intraday_equity" or self.signal_spec or self.pass_thresholds:
            data["cost_preset"] = self.cost_preset
            data["slippage_tier"] = self.slippage_tier
            data["signal_spec"] = dict(self.signal_spec)
            data["pass_thresholds"] = dict(self.pass_thresholds)
            data["experiment_family"] = self.experiment_family
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> StrategyHypothesis:
        ev_refs = tuple(EvidenceReference.from_dict(d) for d in data.get("evidence_references", ()))
        rejected_ev = tuple(dict(d) for d in data.get("rejected_evidence", ()))
        entry_conds = tuple(RuleCondition.from_dict(d) for d in data.get("entry_conditions", ()))
        exit_conds = tuple(RuleCondition.from_dict(d) for d in data.get("exit_conditions", ()))
        invalidation = tuple(FalsificationCriterion.from_dict(d) for d in data.get("invalidation_criteria", ()))
        eval_res = (
            HypothesisEvaluationResult.from_dict(data["evaluation_result"])
            if data.get("evaluation_result")
            else None
        )
        revisions = tuple(HypothesisRevision.from_dict(d) for d in data.get("revision_history", ()))

        return cls(
            hypothesis_id=str(data["hypothesis_id"]),
            version=str(data.get("version", "1.0.0")),
            title=str(data["title"]),
            research_question=str(data["research_question"]),
            target_symbol=str(data["target_symbol"]),
            market=str(data.get("market", "NSE_CASH")),
            timeframe=str(data.get("timeframe", "5m")),
            market_regime=str(data.get("market_regime", "ANY")),
            hypothesis_statement=str(data["hypothesis_statement"]),
            rationale=str(data["rationale"]),
            expected_edge=str(data["expected_edge"]),
            evidence_references=ev_refs,
            rejected_evidence=rejected_ev,
            entry_conditions=entry_conds,
            exit_conditions=exit_conds,
            invalidation_criteria=invalidation,
            required_features=tuple(str(f) for f in data.get("required_features", ("close", "volume", "vwap"))),
            known_assumptions=tuple(str(a) for a in data.get("known_assumptions", ())),
            known_limitations=tuple(str(l) for l in data.get("known_limitations", ())),
            status=HypothesisStatus(data.get("status", HypothesisStatus.DRAFT.value)),
            decision_timestamp=str(data["decision_timestamp"]) if data.get("decision_timestamp") else None,
            created_at=str(data.get("created_at", "")),
            updated_at=str(data.get("updated_at", "")),
            evaluation_result=eval_res,
            revision_history=revisions,
            universe=tuple(str(u).strip().upper() for u in data.get("universe", ()) if str(u).strip()),
            cost_preset=str(data.get("cost_preset", "navia_intraday_equity")),
            slippage_tier=str(data.get("slippage_tier", "high")),
            signal_spec=dict(data.get("signal_spec") or {}),
            pass_thresholds=dict(data.get("pass_thresholds") or {}),
            experiment_family=str(data.get("experiment_family", "ohlcv_v1")),
        )

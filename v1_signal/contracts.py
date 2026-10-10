"""Canonical Version-1 human-review signal contract.

References:
- VERSION-1-TARGET.txt
- VERSION-01-ROADMAP-DEFINITION-OF-DONE.txt
- live_signal/models.py
- trading/strategy/models.py
- trading/risk/gate.py

The contract is the single presentation boundary for V1. It contains the
authoritative BUY/SELL/WAIT decision, trade levels, evidence, risk conditions,
and provenance needed by the dashboard and human reviewer.

It is deliberately broker-free: the system produces the BUY/SELL/WAIT decision and
trade levels for manual real-money execution; constructing or serializing this
contract cannot place, submit, modify, or cancel a broker order.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import hashlib
import json
import math
from typing import Any, Mapping

import pandas as pd

from live_signal.models import LiveSignal, LiveSignalStatus
from trading.strategy.models import StrategyDirection
from nse_universe.v1_gates import V1_HARD_GATE_NAMES


class V1Signal(str, Enum):
    """Human-review action vocabulary required by Version 1."""

    BUY = "BUY"
    SELL = "SELL"
    WAIT = "WAIT"


@dataclass(frozen=True, slots=True)
class V1Evidence:
    """One piece of decision-time evidence with explicit provenance."""

    category: str
    source: str
    timestamp: pd.Timestamp
    status: str
    reason: str
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        ts = pd.Timestamp(self.timestamp)
        if ts.tzinfo is None:
            raise ValueError("V1 evidence timestamp must be timezone-aware")
        if not self.category.strip():
            raise ValueError("V1 evidence category must not be empty")
        if not self.source.strip():
            raise ValueError("V1 evidence source must not be empty")
        if not self.status.strip():
            raise ValueError("V1 evidence status must not be empty")
        if not self.reason.strip():
            raise ValueError("V1 evidence reason must not be empty")
        if not isinstance(self.details, Mapping):
            raise TypeError("V1 evidence details must be a mapping")
        object.__setattr__(self, "timestamp", ts)
        object.__setattr__(self, "details", dict(self.details))


@dataclass(frozen=True, slots=True)
class V1SignalContract:
    """Immutable canonical signal presented to the human reviewer."""

    signal_id: str
    timestamp: pd.Timestamp
    symbol: str
    signal: V1Signal
    entry: float | None
    stop_loss: float | None
    target: float | None
    risk_reward: float | None
    confidence: float | None
    prediction_evidence: Mapping[str, Any]
    valid_until: pd.Timestamp
    news_research_evidence: tuple[V1Evidence, ...] = ()
    technical_evidence: tuple[V1Evidence, ...] = ()
    fundamental_evidence: tuple[V1Evidence, ...] = ()
    market_sector_evidence: tuple[V1Evidence, ...] = ()
    supporting_factors: tuple[str, ...] = ()
    contradicting_factors: tuple[str, ...] = ()
    risk_conditions: tuple[str, ...] = ()
    level_reasons: Mapping[str, str] = field(default_factory=dict)
    provenance: Mapping[str, str] = field(default_factory=dict)
    gates: Mapping[str, Any] = field(default_factory=dict)
    authority: str = "MANUAL_REAL_MONEY_REVIEW"
    broker_execution: bool = False

    def __post_init__(self) -> None:
        ts = pd.Timestamp(self.timestamp)
        valid_until = pd.Timestamp(self.valid_until)
        if ts.tzinfo is None or valid_until.tzinfo is None:
            raise ValueError("V1 timestamps must be timezone-aware")
        if valid_until < ts:
            raise ValueError("valid_until must not precede signal timestamp")
        if not self.signal_id.strip():
            raise ValueError("signal_id must not be empty")
        symbol = self.symbol.strip().upper()
        if not symbol:
            raise ValueError("symbol must not be empty")
        if self.entry is not None and not _finite(self.entry, "entry"):
            raise ValueError("entry must be finite")
        if self.stop_loss is not None and not _finite(self.stop_loss, "stop_loss"):
            raise ValueError("stop_loss must be finite")
        if self.target is not None and not _finite(self.target, "target"):
            raise ValueError("target must be finite")
        if self.confidence is not None and not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be in [0, 1]")
        if self.signal is V1Signal.WAIT:
            # WAIT may omit levels; it must never authorize broker execution.
            if self.broker_execution:
                raise ValueError("WAIT signal cannot enable broker execution")
        else:
            # BUY/SELL are actionable only when the complete trade geometry is
            # present and directionally coherent.
            if self.entry is None or self.stop_loss is None or self.target is None:
                raise ValueError("BUY/SELL V1 signal requires entry, stop_loss, and target")
            if self.signal is V1Signal.BUY:
                if not self.stop_loss < self.entry < self.target:
                    raise ValueError("BUY V1 levels must satisfy stop_loss < entry < target")
            elif self.signal is V1Signal.SELL:
                if not self.target < self.entry < self.stop_loss:
                    raise ValueError("SELL V1 levels must satisfy target < entry < stop_loss")
            computed_rr = _rr(
                StrategyDirection.LONG if self.signal is V1Signal.BUY else StrategyDirection.SHORT,
                self.entry,
                self.stop_loss,
                self.target,
            )
            if computed_rr is None or not math.isfinite(computed_rr) or computed_rr <= 0:
                raise ValueError("BUY/SELL V1 signal requires a positive finite R:R")
            if self.risk_reward is None or not math.isfinite(float(self.risk_reward)):
                raise ValueError("BUY/SELL V1 signal requires a finite risk_reward")
            level_reasons = {str(k): str(v).strip() for k, v in dict(self.level_reasons).items()}
            required_level_reasons = {"entry", "stop_loss", "target"}
            if required_level_reasons - set(level_reasons):
                raise ValueError("BUY/SELL V1 signal requires reasons for Entry, Stop Loss and Target")
            if any(not level_reasons[key] for key in required_level_reasons):
                raise ValueError("BUY/SELL V1 level reasons must not be empty")
            if not math.isclose(float(self.risk_reward), computed_rr, rel_tol=1e-9, abs_tol=1e-9):
                raise ValueError("risk_reward does not match Entry/Stop/Target geometry")
            if not isinstance(self.gates, Mapping) or self.gates.get("approved") is not True:
                raise ValueError("BUY/SELL V1 signal requires an approved hard-gate report")
        if self.authority != "MANUAL_REAL_MONEY_REVIEW":
            raise ValueError("V1 signal authority must remain MANUAL_REAL_MONEY_REVIEW")
        if self.broker_execution:
            raise ValueError("V1 contract must never authorize broker execution")
        if not isinstance(self.prediction_evidence, Mapping):
            raise TypeError("prediction_evidence must be a mapping")

        evidence_groups = (
            self.news_research_evidence,
            self.technical_evidence,
            self.fundamental_evidence,
            self.market_sector_evidence,
        )
        for group in evidence_groups:
            for item in group:
                if item.timestamp > ts:
                    raise ValueError("future V1 evidence rejected")

        if self.risk_reward is not None and self.risk_reward < 0:
            raise ValueError("risk_reward must be non-negative")
        if not isinstance(self.gates, Mapping):
            raise TypeError("gates must be a mapping")
        object.__setattr__(self, "gates", dict(self.gates))

        object.__setattr__(self, "timestamp", ts)
        object.__setattr__(self, "valid_until", valid_until)
        object.__setattr__(self, "symbol", symbol)
        object.__setattr__(self, "prediction_evidence", dict(self.prediction_evidence))
        object.__setattr__(self, "provenance", dict(self.provenance))
        object.__setattr__(self, "supporting_factors", tuple(self.supporting_factors))
        object.__setattr__(self, "contradicting_factors", tuple(self.contradicting_factors))
        object.__setattr__(self, "risk_conditions", tuple(self.risk_conditions))
        object.__setattr__(
            self,
            "level_reasons",
            {str(k): str(v) for k, v in dict(self.level_reasons).items()},
        )

    @property
    def is_expired(self) -> bool:
        """Return whether the contract has passed its explicit validity boundary."""
        return pd.Timestamp.now(tz="UTC") > self.valid_until

    def evidence_view(self) -> dict[str, list[dict[str, Any]]]:
        """Return one normalized evidence view for the V1 dashboard."""
        groups = {
            "research": self.news_research_evidence,
            "technical": self.technical_evidence,
            "fundamental": self.fundamental_evidence,
            "market_sector": self.market_sector_evidence,
        }
        return {
            name: [
                {
                    "category": item.category,
                    "source": item.source,
                    "timestamp": item.timestamp.isoformat(),
                    "status": item.status,
                    "reason": item.reason,
                    "details": dict(item.details),
                }
                for item in items
            ]
            for name, items in groups.items()
        }

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-safe dashboard/API representation."""
        payload = asdict(self)
        payload["timestamp"] = self.timestamp.isoformat()
        payload["valid_until"] = self.valid_until.isoformat()
        payload["signal"] = self.signal.value

        for key in (
            "news_research_evidence",
            "technical_evidence",
            "fundamental_evidence",
            "market_sector_evidence",
        ):
            payload[key] = [
                {
                    **item,
                    "timestamp": item["timestamp"].isoformat(),
                }
                for item in payload[key]
            ]

        payload["gates"] = dict(self.gates)
        payload["level_reasons"] = dict(self.level_reasons)
        payload["evidence_view"] = self.evidence_view()
        payload["risk_reward"] = self.risk_reward
        payload["is_expired"] = self.is_expired
        payload["broker_execution"] = False
        payload["authority"] = "MANUAL_REAL_MONEY_REVIEW"

        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
        payload["fingerprint"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return payload

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "V1SignalContract":
        """Rehydrate a canonical signal from an already-published JSON snapshot.

        The snapshot is treated as an untrusted transport representation. The
        contract constructor re-runs all invariants, including timestamps,
        evidence causality, authority, and broker-execution locking.
        """
        if not isinstance(data, Mapping):
            raise TypeError("V1 signal payload must be a mapping")

        def evidence_group(key: str) -> tuple[V1Evidence, ...]:
            raw = data.get(key, ())
            if not isinstance(raw, (list, tuple)):
                raise ValueError(f"{key} must be a sequence")
            return tuple(
                V1Evidence(
                    category=str(item["category"]),
                    source=str(item["source"]),
                    timestamp=pd.Timestamp(item["timestamp"]),
                    status=str(item["status"]),
                    reason=str(item["reason"]),
                    details=dict(item.get("details", {})),
                )
                for item in raw
            )

        return cls(
            signal_id=str(data["signal_id"]),
            timestamp=pd.Timestamp(data["timestamp"]),
            symbol=str(data["symbol"]),
            signal=V1Signal(str(data["signal"])),
            entry=None if data.get("entry") is None else float(data["entry"]),
            stop_loss=None if data.get("stop_loss") is None else float(data["stop_loss"]),
            target=None if data.get("target") is None else float(data["target"]),
            risk_reward=None if data.get("risk_reward") is None else float(data["risk_reward"]),
            confidence=None if data.get("confidence") is None else float(data["confidence"]),
            prediction_evidence=dict(data.get("prediction_evidence", {})),
            valid_until=pd.Timestamp(data["valid_until"]),
            news_research_evidence=evidence_group("news_research_evidence"),
            technical_evidence=evidence_group("technical_evidence"),
            fundamental_evidence=evidence_group("fundamental_evidence"),
            market_sector_evidence=evidence_group("market_sector_evidence"),
            supporting_factors=tuple(data.get("supporting_factors", ())),
            contradicting_factors=tuple(data.get("contradicting_factors", ())),
            risk_conditions=tuple(data.get("risk_conditions", ())),
            level_reasons={str(k): str(v) for k, v in dict(data.get("level_reasons", {})).items()},
            provenance={str(k): str(v) for k, v in dict(data.get("provenance", {})).items()},
            gates=dict(data.get("gates", {})),
            authority=str(data.get("authority", "MANUAL_REAL_MONEY_REVIEW")),
            broker_execution=bool(data.get("broker_execution", False)),
        )


def _finite(value: float, field_name: str) -> bool:
    """Return True only for finite numeric values."""
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be numeric") from exc
    if not math.isfinite(result):
        raise ValueError(f"{field_name} must be finite")
    return True


def _rr(direction: StrategyDirection, entry: float | None, stop: float | None, target: float | None) -> float | None:
    """Calculate reward/risk from authoritative trade references."""
    if entry is None or stop is None or target is None:
        return None
    risk = abs(float(entry) - float(stop))
    reward = abs(float(target) - float(entry))
    if risk == 0:
        return None
    return reward / risk


def _prediction_evidence(signal: LiveSignal) -> dict[str, Any]:
    """Expose existing prediction fields without creating new predictions."""
    strategy = signal.strategy
    return {
        "class": strategy.prediction_class,
        "probability": strategy.prediction_probability,
        "margin": strategy.prediction_margin,
        "model_version": strategy.prediction_model_version,
        "feature_version": strategy.feature_version,
    }


def _deterministic_signal_id(
    *,
    timestamp: pd.Timestamp,
    symbol: str,
    direction: StrategyDirection,
    strategy_version: str,
    entry: float | None,
    stop: float | None,
    target: float | None,
) -> str:
    """Create a stable ID when adapting a canonical paper decision."""
    material = "|".join(
        (
            timestamp.isoformat(),
            symbol.strip().upper(),
            direction.value,
            strategy_version,
            str(entry),
            str(stop),
            str(target),
        )
    )
    return "V1-" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:24]


def _risk_levels_from_decision(decision: Any) -> tuple[float | None, float | None, float | None]:
    """Prefer authoritative RiskAssessment levels over Strategy placeholders."""
    assessment = getattr(decision, "risk_assessment", None)
    if assessment is not None:
        return (
            getattr(assessment, "entry_price", None),
            getattr(assessment, "stop_price", None),
            getattr(assessment, "target_price", None),
        )
    strategy = getattr(decision, "strategy", None)
    return (
        getattr(strategy, "entry_reference", None),
        getattr(strategy, "stop_reference", None),
        getattr(strategy, "target_reference", None),
    )


def build_v1_signal_from_decision(
    decision: Any,
    *,
    valid_until: pd.Timestamp,
    research_context: Any | None = None,
    market_context: Any | None = None,
    sector_context: Any | None = None,
    fundamental_context: Any | None = None,
    gates: Mapping[str, Any] | None = None,
) -> V1SignalContract:
    """Adapt the canonical live-paper Strategy/Risk result into V1.

    This is a presentation adapter only. It reuses the already-authoritative
    Prediction/Strategy/Risk outputs and cannot submit or authorize a broker
    order.
    """
    if decision is None or not hasattr(decision, "prediction") or not hasattr(decision, "strategy"):
        raise TypeError("decision must expose prediction and strategy")

    prediction = decision.prediction
    strategy = decision.strategy
    research_context = (
        getattr(decision, "research_context", None)
        if research_context is None
        else research_context
    )
    market_context = (
        getattr(decision, "market_context", None)
        if market_context is None
        else market_context
    )
    sector_context = (
        getattr(decision, "sector_context", None)
        if sector_context is None
        else sector_context
    )
    fundamental_context = (
        getattr(decision, "fundamental_context", None)
        if fundamental_context is None
        else fundamental_context
    )
    timestamp = pd.Timestamp(strategy.timestamp)
    if timestamp.tzinfo is None:
        raise ValueError("decision timestamp must be timezone-aware")

    direction = strategy.direction
    gate_payload = dict(gates or {})
    gate_states = gate_payload.get("states", {})
    gate_approved = bool(gate_payload.get("approved", False))
    if gate_approved:
        gate_approved = (
            isinstance(gate_states, Mapping)
            and all(gate_states.get(name) is True for name in V1_HARD_GATE_NAMES)
        )
    # V1 hard gates are authoritative: without an explicit approved gate
    # report the presentation boundary must fail closed to WAIT.
    if gate_approved:
        signal = (
            V1Signal.BUY
            if direction is StrategyDirection.LONG
            else V1Signal.SELL
            if direction is StrategyDirection.SHORT
            else V1Signal.WAIT
        )
        entry, stop_loss, target = _risk_levels_from_decision(decision)
    else:
        signal = V1Signal.WAIT
        entry = stop_loss = target = None

    if signal is V1Signal.WAIT:
        entry = stop_loss = target = None

    # Calibration check: verify calibration status before treating scores as validated calibrated probabilities
    cal_version = str(getattr(prediction, "calibration_version", "") or "").strip()
    is_calibrated = bool(cal_version and cal_version.lower() not in {"none", "uncalibrated", "raw"})

    prediction_evidence = {
        "class": getattr(prediction, "predicted_class", None),
        "probabilities": _prediction_probabilities(prediction),
        "probability": strategy.prediction_probability,
        "margin": strategy.prediction_margin,
        "is_calibrated": is_calibrated,
        "model_version": getattr(prediction, "model_version", None),
        "feature_version": getattr(prediction, "feature_version", None),
        "calibration_version": getattr(prediction, "calibration_version", None),
        "analysis_version": getattr(prediction, "analysis_version", None),
        "target_version": getattr(prediction, "target_version", None),
    }


    technical = (
        V1Evidence(
            category="technical",
            source="strategy-engine",
            timestamp=timestamp,
            status="SUPPORTING" if direction is not StrategyDirection.NO_TRADE else "NEUTRAL",
            reason=strategy.rationale,
            details={
                "regime": strategy.regime,
                "regime_probability": strategy.regime_probability,
                "features": dict(strategy.features),
            },
        ),
    )

    research = ()
    if research_context is not None:
        research_as_of = _context_value(research_context, "as_of")
        if research_as_of is None:
            raise ValueError("research context must provide as_of")
        research_ts = pd.Timestamp(research_as_of)
        if research_ts.tzinfo is None:
            raise ValueError("research context timestamp must be timezone-aware")
        research_stance = str(
            _context_value(research_context, "research_stance", "UNKNOWN")
        )
        research = (
            V1Evidence(
                category="news_research",
                source="research-runtime",
                timestamp=research_ts,
                status=(
                    "SUPPORTING"
                    if research_stance not in {"NEGATIVE", "BEARISH"}
                    else "CONTRADICTING"
                ),
                reason=f"Research stance={research_stance}",
                details={
                    "research_score": _context_value(
                        research_context, "research_score"
                    ),
                    "research_confidence": _context_value(
                        research_context, "research_confidence"
                    ),
                    "evidence_count": _context_value(
                        research_context, "evidence_count"
                    ),
                    "source_count": _context_value(
                        research_context, "source_count"
                    ),
                    "conflict_score": _context_value(
                        research_context, "conflict_score"
                    ),
                    "research_version": _context_value(
                        research_context, "research_version"
                    ),
                },
            ),
        )

    market = ()
    if market_context is not None:
        market_ts = pd.Timestamp(getattr(market_context, "timestamp", timestamp))
        if market_ts.tzinfo is None:
            raise ValueError("market context timestamp must be timezone-aware")
        market = (
            V1Evidence(
                category="market_sector",
                source="market-bot",
                timestamp=market_ts,
                status="OBSERVED",
                reason="Market context used by the canonical analysis path.",
                details={"market_context": _safe_mapping(market_context)},
            ),
        )
    else:
        market = (
            V1Evidence(
                category="market_sector",
                source="market-analysis",
                timestamp=timestamp,
                status="UNAVAILABLE",
                reason="Market context was not supplied to the V1 presentation boundary.",
                details={"available": False},
            ),
        )

    sector_mapping = _safe_mapping(sector_context)
    if not sector_mapping and market_context is not None:
        sector_mapping = _safe_mapping(getattr(market_context, "sectors", {}))
    sector = (
        V1Evidence(
            category="sector",
            source="analysis-bot",
            timestamp=timestamp,
            status="OBSERVED" if sector_mapping else "UNAVAILABLE",
            reason=(
                "Point-in-time sector context was supplied by Analysis Bot."
                if sector_mapping
                else "Point-in-time sector context was unavailable."
            ),
            details={"context": sector_mapping, "available": bool(sector_mapping)},
        ),
    )

    fundamental_mapping = _safe_mapping(fundamental_context)
    fundamental = (
        V1Evidence(
            category="fundamental",
            source="analysis-bot",
            timestamp=timestamp,
            status="OBSERVED" if fundamental_mapping else "UNAVAILABLE",
            reason=(
                "Point-in-time fundamental context was supplied by Analysis Bot."
                if fundamental_mapping
                else "Point-in-time fundamental context was unavailable."
            ),
            details={
                "context": fundamental_mapping,
                "available": bool(fundamental_mapping),
            },
        ),
    )

    market_sector = market + sector

    supporting = []
    contradicting = []
    if strategy.prediction_class and direction.value in {"LONG", "SHORT"}:
        supporting.append(f"Prediction class {strategy.prediction_class} passed strategy evaluation.")
    if strategy.regime:
        supporting.append(f"Regime={strategy.regime} with probability={strategy.regime_probability}.")
    if strategy.primary_reason is not None:
        contradicting.append(strategy.primary_reason.value)

    risk_conditions = [
        f"Risk status={getattr(decision, 'risk_status', 'UNKNOWN')}.",
    ]
    if getattr(decision, "risk_reason", ""):
        risk_conditions.append(str(decision.risk_reason))

    return V1SignalContract(
        signal_id=_deterministic_signal_id(
            timestamp=timestamp,
            symbol=strategy.symbol,
            direction=direction,
            strategy_version=strategy.strategy_version,
            entry=entry,
            stop=stop_loss,
            target=target,
        ),
        timestamp=timestamp,
        symbol=strategy.symbol,
        signal=signal,
        entry=entry,
        stop_loss=stop_loss,
        target=target,
        risk_reward=_rr(direction, entry, stop_loss, target),
        confidence=strategy.prediction_probability,
        prediction_evidence=prediction_evidence,
        valid_until=valid_until,
        news_research_evidence=research,
        technical_evidence=technical,
        fundamental_evidence=fundamental,
        market_sector_evidence=market_sector,
        supporting_factors=tuple(supporting),
        contradicting_factors=tuple(contradicting),
        risk_conditions=tuple(risk_conditions),
        level_reasons=(
            {
                "entry": f"Strategy entry reference; rationale: {strategy.rationale}",
                "stop_loss": f"Risk/strategy invalidation reference at {stop_loss}.",
                "target": f"Risk/strategy target reference at {target}.",
            }
            if signal is not V1Signal.WAIT
            else {}
        ),
        gates=gate_payload,
        provenance={
            "strategy_version": strategy.strategy_version,
            "prediction_model_version": str(getattr(prediction, "model_version", "")),
            "prediction_target_version": str(getattr(prediction, "target_version", "")),
            "prediction_calibration_version": str(
                getattr(prediction, "calibration_version", "")
            ),
            "analysis_version": str(getattr(prediction, "analysis_version", "")),
            "feature_version": str(getattr(prediction, "feature_version", "")),
            "data_version": str(strategy.provenance.get("data_version", "")),
            "market_version": str(
                getattr(getattr(market_context, "metadata", None), "market_version", "")
            ),
            "research_version": str(
                getattr(research_context, "research_version", "")
            ),
            "risk_version": str(getattr(decision, "risk_version", "")),
        },
        authority="MANUAL_REAL_MONEY_REVIEW",
        broker_execution=False,
    )


def _prediction_probabilities(prediction: Any) -> dict[str, float]:
    """Return the real model probabilities without synthesizing a distribution."""
    table = getattr(prediction, "probabilities", None)
    if table is None or not hasattr(table, "iloc") or len(table) != 1:
        raise ValueError("prediction probabilities must contain exactly one row")
    row = table.iloc[0]
    keys = ("LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE")
    values = {key: float(row[key]) for key in keys}
    if any(not math.isfinite(value) or value < 0.0 or value > 1.0 for value in values.values()):
        raise ValueError("prediction probabilities must be finite and in [0, 1]")
    if abs(sum(values.values()) - 1.0) > 1e-6:
        raise ValueError("prediction probabilities must sum to 1")
    return values


def _context_value(value: Any, key: str, default: Any = None) -> Any:
    """Read a context field from either a typed object or a mapping."""
    if isinstance(value, Mapping):
        return value.get(key, default)
    return getattr(value, key, default)


def _safe_mapping(value: Any) -> dict[str, Any]:
    """Serialize simple context fields without inventing market semantics."""
    if isinstance(value, Mapping):
        return {str(key): value_item for key, value_item in value.items()}
    result = {}
    for key in ("benchmark", "regime", "regime_probability", "trend", "breadth", "volatility"):
        if hasattr(value, key):
            result[key] = getattr(value, key)
    return result


def build_v1_signal(
    live_signal: LiveSignal,
    *,
    valid_until: pd.Timestamp,
    news_research_evidence: tuple[V1Evidence, ...] = (),
    technical_evidence: tuple[V1Evidence, ...] = (),
    fundamental_evidence: tuple[V1Evidence, ...] = (),
    market_sector_evidence: tuple[V1Evidence, ...] = (),
    supporting_factors: tuple[str, ...] = (),
    contradicting_factors: tuple[str, ...] = (),
    risk_conditions: tuple[str, ...] = (),
) -> V1SignalContract:
    """Adapt the existing LiveSignal into the canonical V1 review contract."""
    if not isinstance(live_signal, LiveSignal):
        raise TypeError("live_signal must be a LiveSignal")

    if live_signal.status is LiveSignalStatus.ACTIONABLE:
        signal = (
            V1Signal.BUY
            if live_signal.direction is StrategyDirection.LONG
            else V1Signal.SELL
        )
    else:
        signal = V1Signal.WAIT

    entry = live_signal.entry_price
    stop = live_signal.stop_price
    target = live_signal.target_price

    return V1SignalContract(
        signal_id=live_signal.signal_id,
        timestamp=live_signal.timestamp,
        symbol=live_signal.symbol,
        signal=signal,
        entry=entry,
        stop_loss=stop,
        target=target,
        risk_reward=_rr(live_signal.direction, entry, stop, target),
        confidence=live_signal.strategy.prediction_probability,
        prediction_evidence=_prediction_evidence(live_signal),
        valid_until=valid_until,
        news_research_evidence=news_research_evidence,
        technical_evidence=technical_evidence,
        fundamental_evidence=fundamental_evidence,
        market_sector_evidence=market_sector_evidence,
        supporting_factors=supporting_factors,
        contradicting_factors=contradicting_factors,
        risk_conditions=tuple(
            list(risk_conditions)
            + ([live_signal.risk_reason] if live_signal.risk_reason else [])
        ),
        level_reasons=(
            {
                "entry": "Live Strategy/Risk entry reference.",
                "stop_loss": "Live Strategy/Risk invalidation reference.",
                "target": "Live Strategy/Risk target reference.",
            }
            if signal is not V1Signal.WAIT
            else {}
        ),
        gates={"approved": signal is not V1Signal.WAIT},
        provenance=live_signal.provenance,
        authority="MANUAL_REAL_MONEY_REVIEW",
        broker_execution=False,
    )


__all__ = ["V1Evidence", "V1Signal", "V1SignalContract", "build_v1_signal", "build_v1_signal_from_decision"]

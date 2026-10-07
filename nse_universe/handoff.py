"""U08: whole-NSE candidate -> canonical STOCK_BOT final decision handoff.

This module only adapts already-produced canonical decisions into the existing
FinalCandidateEngine. It never predicts, changes Strategy/Risk policy, sizes
positions, or authorizes execution.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import pandas as pd

from trading.risk.gate import RiskDecisionStatus
from trading.strategy.models import StrategyDirection

from .final_decision import FinalCandidateEngine, FinalCandidateInput, FinalCandidateResult
from .models import Candidate
from .v1_gates import build_v1_hard_gate_report


@dataclass(frozen=True, slots=True)
class CanonicalRiskResult:
    """Minimal adapter around the authoritative canonical risk outcome."""

    status: RiskDecisionStatus
    risk_version: str
    reason: str = ""


def _coerce_candidate(item: Candidate | Mapping[str, object]) -> Candidate:
    """Rehydrate serialized Candidate.as_dict() payloads at the runtime boundary."""
    if isinstance(item, Candidate):
        return item
    if not isinstance(item, Mapping):
        raise TypeError(
            "NSE handoff candidates must be Candidate objects or mappings"
        )

    required = {
        "rank",
        "symbol",
        "instrument_key",
        "sector",
        "price",
        "change_pct",
        "turnover",
        "liquidity_score",
        "market_score",
        "sector_score",
        "opportunity_score",
        "direction_hint",
    }
    missing = sorted(required - set(item))
    if missing:
        raise ValueError(
            f"serialized NSE candidate is missing required fields: {missing}"
        )

    reasons = item.get("reasons", ())
    if isinstance(reasons, str):
        reasons = (reasons,)
    else:
        reasons = tuple(str(reason) for reason in (reasons or ()))

    return Candidate(
        rank=int(item["rank"]),
        symbol=str(item["symbol"]),
        instrument_key=str(item["instrument_key"]),
        sector=None if item.get("sector") is None else str(item["sector"]),
        price=float(item["price"]),
        change_pct=float(item["change_pct"]),
        turnover=float(item["turnover"]),
        liquidity_score=float(item["liquidity_score"]),
        market_score=float(item["market_score"]),
        sector_score=float(item["sector_score"]),
        opportunity_score=float(item["opportunity_score"]),
        direction_hint=str(item["direction_hint"]),
        reasons=reasons,
        sector_status=str(item.get("sector_status", "UNAVAILABLE")),
    )


class NSEFinalHandoff:
    """Collect canonical decisions and rank only candidates that pass all gates."""

    def __init__(
        self,
        candidates: tuple[Candidate | Mapping[str, object], ...] | list[Candidate | Mapping[str, object]],
        *,
        portfolio_approved: Mapping[str, bool] | None = None,
        engine: FinalCandidateEngine | None = None,
    ) -> None:
        normalized = tuple(_coerce_candidate(item) for item in candidates)
        self.candidates = {item.symbol.upper(): item for item in normalized}
        if not self.candidates:
            raise ValueError("at least one NSE candidate is required")
        self.portfolio_approved = {
            symbol.strip().upper(): bool(value)
            for symbol, value in (portfolio_approved or {}).items()
        }
        self.engine = engine or FinalCandidateEngine()
        self._inputs: dict[str, FinalCandidateInput] = {}

    @property
    def inputs(self) -> tuple[FinalCandidateInput, ...]:
        return tuple(self._inputs.values())

    def observe(self, decision: object, candle: object) -> FinalCandidateResult:
        symbol = str(getattr(candle, "symbol", "")).strip().upper()
        candidate = self.candidates.get(symbol)
        if candidate is None:
            raise ValueError(f"decision symbol is not an NSE handoff candidate: {symbol}")

        prediction = decision.prediction
        strategy = decision.strategy
        prediction_timestamp = pd.Timestamp(prediction.timestamp)
        candle_timestamp = pd.Timestamp(getattr(candle, "timestamp", None))
        if prediction_timestamp != candle_timestamp:
            raise ValueError("prediction and candle timestamps must match")

        try:
            risk_status = RiskDecisionStatus(str(decision.risk_status))
        except ValueError as exc:
            raise ValueError(
                f"unknown canonical risk status: {decision.risk_status!r}"
            ) from exc

        risk = CanonicalRiskResult(
            status=risk_status,
            risk_version=str(getattr(decision, "risk_version", "UNKNOWN")),
            reason=str(getattr(decision, "risk_reason", "")),
        )
        prediction_probabilities = getattr(prediction, "probabilities", None)
        probability = None
        edge = None
        if prediction_probabilities is not None:
            row = prediction_probabilities.iloc[0]
            long_p = float(row["LONG_SUCCESS"])
            short_p = float(row["SHORT_SUCCESS"])
            no_edge = float(row["NO_EDGE"])
            if strategy.direction is StrategyDirection.LONG:
                probability = long_p
            elif strategy.direction is StrategyDirection.SHORT:
                probability = short_p
            edge = max(long_p, short_p) - no_edge

        gate_report = build_v1_hard_gate_report(
            candidate=candidate,
            strategy=strategy,
            risk=risk,
            portfolio_approved=self.portfolio_approved.get(symbol, False),
            decision=decision,
            candle_timestamp=candle_timestamp,
        )
        evidence_complete = gate_report.approved

        provenance = {
            "data_version": str(getattr(getattr(decision, "market_context", None), "data_version", "UNKNOWN")),
            "research_version": str(getattr(getattr(decision, "research_context", None), "version", "UNKNOWN")),
            "research_source": str(getattr(getattr(decision, "research_context", None), "source", "UNKNOWN")),
            "analysis_version": str(getattr(prediction, "analysis_version", "UNKNOWN")),
            "feature_version": str(getattr(prediction, "feature_version", "UNKNOWN")),
            "market_context_version": str(getattr(getattr(decision, "market_context", None), "version", "UNKNOWN")),
            "sector_context_version": str(getattr(getattr(decision, "sector_context", None), "version", "UNKNOWN")),
            "fundamental_context_version": str(getattr(getattr(decision, "fundamental_context", None), "version", "UNKNOWN")),
            "prediction_model_version": str(getattr(prediction, "model_version", "UNKNOWN")),
            "prediction_feature_version": str(getattr(prediction, "feature_version", "UNKNOWN")),
            "prediction_analysis_version": str(getattr(prediction, "analysis_version", "UNKNOWN")),
            "prediction_target_version": str(getattr(prediction, "target_version", "UNKNOWN")),
            "prediction_calibration_version": str(getattr(prediction, "calibration_version", "UNKNOWN")),
            "prediction_timestamp": prediction_timestamp.isoformat(),
            "strategy_version": str(getattr(strategy, "strategy_version", "UNKNOWN")),
            "strategy_timestamp": pd.Timestamp(strategy.timestamp).isoformat(),
            "risk_version": str(getattr(decision, "risk_version", "UNKNOWN")),
            "risk_observation_timestamp": pd.Timestamp(
                getattr(getattr(decision, "risk_context", None), "as_of", pd.NaT)
            ).isoformat(),
            "candle_timestamp": candle_timestamp.isoformat(),
        }

        self._inputs[symbol] = FinalCandidateInput(
            candidate=candidate,
            strategy=strategy,
            risk=risk,
            portfolio_approved=self.portfolio_approved.get(symbol, False),
            evidence_complete=evidence_complete,
            prediction_probability=probability,
            prediction_edge=edge,
            prediction_timestamp=prediction_timestamp,
            market_score=candidate.market_score,
            sector_score=candidate.sector_score,
            gate_report=gate_report,
            provenance=provenance,
        )
        return self.engine.rank(self.inputs)

    def result(self) -> FinalCandidateResult:
        return self.engine.rank(self.inputs)


__all__ = ["CanonicalRiskResult", "NSEFinalHandoff"]

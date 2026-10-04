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


@dataclass(frozen=True, slots=True)
class CanonicalRiskResult:
    """Minimal adapter around the authoritative canonical risk outcome."""

    status: RiskDecisionStatus
    risk_version: str
    reason: str = ""


def _candidate_from_mapping(payload: Mapping[str, object]) -> Candidate:
    """Materialize the persisted U01-U05 candidate contract into Candidate.

    Runtime snapshots intentionally serialize candidates as dictionaries.
    U08 operates on the typed Candidate contract, so the boundary must
    normalize serialized candidates before attribute access.
    """
    required = (
        "rank",
        "symbol",
        "instrument_key",
        "price",
        "change_pct",
        "turnover",
        "liquidity_score",
        "market_score",
        "sector_score",
        "opportunity_score",
        "direction_hint",
    )
    missing = [name for name in required if name not in payload]
    if missing:
        raise ValueError(f"NSE candidate mapping missing fields: {missing}")

    reasons = payload.get("reasons", ())
    if isinstance(reasons, str):
        reasons = (reasons,)
    elif reasons is None:
        reasons = ()
    else:
        reasons = tuple(str(item) for item in reasons)

    return Candidate(
        rank=int(payload["rank"]),
        symbol=str(payload["symbol"]),
        instrument_key=str(payload["instrument_key"]),
        sector=None if payload.get("sector") is None else str(payload["sector"]),
        price=float(payload["price"]),
        change_pct=float(payload["change_pct"]),
        turnover=float(payload["turnover"]),
        liquidity_score=float(payload["liquidity_score"]),
        market_score=float(payload["market_score"]),
        sector_score=float(payload["sector_score"]),
        opportunity_score=float(payload["opportunity_score"]),
        direction_hint=str(payload["direction_hint"]),
        reasons=reasons,
        sector_status=str(payload.get("sector_status", "UNAVAILABLE")),
    )


class NSEFinalHandoff:
    """Collect canonical decisions and rank only candidates that pass all gates."""

    def __init__(
        self,
        candidates: tuple[Candidate | Mapping[str, object], ...]
        | list[Candidate | Mapping[str, object]],
        *,
        portfolio_approved: Mapping[str, bool] | None = None,
        engine: FinalCandidateEngine | None = None,
    ) -> None:
        normalized = []
        for item in candidates:
            if isinstance(item, Candidate):
                normalized.append(item)
            elif isinstance(item, Mapping):
                normalized.append(_candidate_from_mapping(item))
            else:
                raise TypeError(
                    "NSE handoff candidates must be Candidate objects or mappings"
                )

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

        evidence_complete = (
            getattr(decision, "risk_context", None) is not None
            and strategy.timestamp == prediction_timestamp
            and bool(getattr(decision, "risk_status", None))
        )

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
        )
        return self.engine.rank(self.inputs)

    def result(self) -> FinalCandidateResult:
        return self.engine.rank(self.inputs)


__all__ = ["CanonicalRiskResult", "NSEFinalHandoff"]

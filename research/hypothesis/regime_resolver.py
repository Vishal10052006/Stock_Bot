"""Causal Market Regime Context Resolution Adapter (Phase 4.2 Module B).

Resolves the point-in-time market regime context for trade diagnostics and strategy
opportunities by joining linked decision records (TradeDecisionRecord) or parsing
verified diagnostic evidence, strictly without lookahead leakage or fabricated labels.

Classifies resolution into:
- OBSERVED_REGIME: Authoritatively observed regime from decision records or verified diagnostics.
- UNKNOWN_REGIME: Regime was unobserved or inconclusive; explicitly preserved as UNKNOWN.
- CONFLICTING_REGIME_EVIDENCE: Disparate regimes observed across clustered decisions.
- UNAVAILABLE_REGIME_DATA: No decision records or diagnostic text available at observation time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import re
from typing import Any, Mapping, Sequence

from journal.models import TradeDecisionRecord


class RegimeResolutionStatus(str, Enum):
    """Explicit status of a market regime context resolution."""

    OBSERVED_REGIME = "OBSERVED_REGIME"
    UNKNOWN_REGIME = "UNKNOWN_REGIME"
    CONFLICTING_REGIME_EVIDENCE = "CONFLICTING_REGIME_EVIDENCE"
    UNAVAILABLE_REGIME_DATA = "UNAVAILABLE_REGIME_DATA"


VALID_MARKET_REGIMES: tuple[str, ...] = (
    "BULLISH_TREND",
    "BEARISH_TREND",
    "HIGH_VOLATILITY",
    "LOW_VOLATILITY",
    "SIDEWAYS_CONSOLIDATION",
    "BREAKOUT_EXPANSION",
    "MEAN_REVERTING",
    "UNKNOWN",
    "ANY",
)


@dataclass(frozen=True, slots=True)
class ResolvedRegimeContext:
    """Immutable causal market regime context resolved for an opportunity."""

    regime: str
    status: RegimeResolutionStatus
    source: str
    confidence: float
    observation_timestamp: datetime | None
    details: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.regime.strip():
            raise ValueError("regime must not be empty")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError(f"confidence must be in [0.0, 1.0], got {self.confidence}")
        if self.observation_timestamp is not None and self.observation_timestamp.tzinfo is None:
            raise ValueError("observation_timestamp must be timezone-aware")

    def to_dict(self) -> dict[str, Any]:
        return {
            "regime": self.regime,
            "status": self.status.value,
            "source": self.source,
            "confidence": self.confidence,
            "observation_timestamp": (
                self.observation_timestamp.isoformat()
                if self.observation_timestamp is not None
                else None
            ),
            "details": dict(self.details),
        }


class CausalRegimeResolver:
    """Resolves causal market regime context using linked decisions and verified diagnostic evidence."""

    @classmethod
    def resolve_from_decisions(
        cls,
        trade_ids: Sequence[str],
        decision_records: Mapping[str, TradeDecisionRecord] | Sequence[TradeDecisionRecord],
        *,
        as_of: datetime | None = None,
    ) -> ResolvedRegimeContext:
        """Resolve market regime by joining diagnostic trade IDs to linked TradeDecisionRecords.

        Enforces strict point-in-time availability (record.timestamp <= as_of).
        Detects conflicts if multiple decision records provide differing non-UNKNOWN regimes.
        """
        if not trade_ids:
            return ResolvedRegimeContext(
                regime="UNKNOWN",
                status=RegimeResolutionStatus.UNAVAILABLE_REGIME_DATA,
                source="EMPTY_TRADE_IDS",
                confidence=0.0,
                observation_timestamp=None,
                details={"reason": "No trade IDs provided for decision lookup"},
            )

        cutoff = as_of or datetime.now(timezone.utc)
        if cutoff.tzinfo is None:
            cutoff = cutoff.replace(tzinfo=timezone.utc)

        # Build trade_id lookup map
        if isinstance(decision_records, Mapping):
            decision_map = decision_records
        else:
            decision_map = {d.trade_id: d for d in decision_records}

        matched_decisions: list[TradeDecisionRecord] = []
        for tid in trade_ids:
            dec = decision_map.get(tid)
            if dec is not None:
                # Anti-lookahead temporal check
                dec_ts = dec.timestamp
                if dec_ts.tzinfo is None:
                    dec_ts = dec_ts.replace(tzinfo=timezone.utc)
                if dec_ts <= cutoff:
                    matched_decisions.append(dec)

        if not matched_decisions:
            return ResolvedRegimeContext(
                regime="UNKNOWN",
                status=RegimeResolutionStatus.UNAVAILABLE_REGIME_DATA,
                source="DECISION_LOOKUP_NO_MATCH",
                confidence=0.0,
                observation_timestamp=None,
                details={"trade_ids_queried": list(trade_ids)},
            )

        # Extract regimes from matched decisions
        extracted_regimes: set[str] = set()
        timestamps: list[datetime] = []
        for dec in matched_decisions:
            timestamps.append(dec.timestamp)
            reg = dec.market_regime
            if not reg and dec.provenance:
                reg = dec.provenance.get("market_regime")
            if reg and str(reg).strip().upper() not in {"", "UNKNOWN", "NONE"}:
                extracted_regimes.add(str(reg).strip().upper())

        latest_ts = max(timestamps) if timestamps else None

        if not extracted_regimes:
            return ResolvedRegimeContext(
                regime="UNKNOWN",
                status=RegimeResolutionStatus.UNKNOWN_REGIME,
                source="TRADE_DECISION_RECORD",
                confidence=0.50,
                observation_timestamp=latest_ts,
                details={"matched_count": len(matched_decisions), "note": "All decisions reported UNKNOWN or None"},
            )

        if len(extracted_regimes) > 1:
            return ResolvedRegimeContext(
                regime="UNKNOWN",
                status=RegimeResolutionStatus.CONFLICTING_REGIME_EVIDENCE,
                source="TRADE_DECISION_RECORD",
                confidence=0.30,
                observation_timestamp=latest_ts,
                details={"conflicting_regimes": sorted(extracted_regimes), "matched_count": len(matched_decisions)},
            )

        resolved_regime = next(iter(extracted_regimes))
        return ResolvedRegimeContext(
            regime=resolved_regime,
            status=RegimeResolutionStatus.OBSERVED_REGIME,
            source="TRADE_DECISION_RECORD",
            confidence=0.95,
            observation_timestamp=latest_ts,
            details={"matched_count": len(matched_decisions)},
        )

    @classmethod
    def resolve_from_diagnostic_text(
        cls,
        evidence_texts: Sequence[str],
        *,
        as_of: datetime | None = None,
    ) -> ResolvedRegimeContext:
        """Parse structured regime patterns from diagnostic root causes or supporting evidence.

        Accepts patterns such as:
        - "Regime was 'SIDEWAYS_CONSOLIDATION'"
        - "Regime sideways consolidation"
        - "executed in choppy sideways market regime"
        - "high volatility environment"
        """
        if not evidence_texts:
            return ResolvedRegimeContext(
                regime="UNKNOWN",
                status=RegimeResolutionStatus.UNAVAILABLE_REGIME_DATA,
                source="EMPTY_EVIDENCE_TEXT",
                confidence=0.0,
                observation_timestamp=None,
            )

        found_regimes: set[str] = set()
        for text in evidence_texts:
            if not text:
                continue
            t_lower = text.lower()

            # Quoted regime pattern: regime was '...'
            quoted = re.findall(r"regime(?:\s+was)?\s+['\"]([a-z0-9_]+)['\"]", t_lower)
            for m in quoted:
                m_clean = m.strip().upper()
                if m_clean in VALID_MARKET_REGIMES:
                    found_regimes.add(m_clean)

            # Keyword patterns
            if "sideways" in t_lower or "choppy" in t_lower or "consolidation" in t_lower:
                found_regimes.add("SIDEWAYS_CONSOLIDATION")
            elif "bullish" in t_lower or "clean uptrend" in t_lower:
                found_regimes.add("BULLISH_TREND")
            elif "bearish" in t_lower or "downtrend" in t_lower:
                found_regimes.add("BEARISH_TREND")
            elif "high volatility" in t_lower or "wide bar" in t_lower:
                found_regimes.add("HIGH_VOLATILITY")

        if not found_regimes:
            return ResolvedRegimeContext(
                regime="UNKNOWN",
                status=RegimeResolutionStatus.UNKNOWN_REGIME,
                source="DIAGNOSTIC_TEXT",
                confidence=0.40,
                observation_timestamp=None,
            )

        if len(found_regimes) > 1:
            return ResolvedRegimeContext(
                regime="UNKNOWN",
                status=RegimeResolutionStatus.CONFLICTING_REGIME_EVIDENCE,
                source="DIAGNOSTIC_TEXT",
                confidence=0.30,
                observation_timestamp=None,
                details={"conflicting_regimes": sorted(found_regimes)},
            )

        resolved = next(iter(found_regimes))
        return ResolvedRegimeContext(
            regime=resolved,
            status=RegimeResolutionStatus.OBSERVED_REGIME,
            source="DIAGNOSTIC_TEXT",
            confidence=0.75,
            observation_timestamp=None,
        )

    @classmethod
    def resolve_context(
        cls,
        *,
        trade_ids: Sequence[str] = (),
        decision_records: Mapping[str, TradeDecisionRecord] | Sequence[TradeDecisionRecord] | None = None,
        diagnostic_evidence: Sequence[str] = (),
        as_of: datetime | None = None,
    ) -> ResolvedRegimeContext:
        """Unified resolution prioritizing structured decision records over text parsing."""
        if decision_records and trade_ids:
            res = cls.resolve_from_decisions(trade_ids, decision_records, as_of=as_of)
            if res.status == RegimeResolutionStatus.OBSERVED_REGIME:
                return res

        if diagnostic_evidence:
            res = cls.resolve_from_diagnostic_text(diagnostic_evidence, as_of=as_of)
            if res.status == RegimeResolutionStatus.OBSERVED_REGIME:
                return res

        return ResolvedRegimeContext(
            regime="UNKNOWN",
            status=RegimeResolutionStatus.UNKNOWN_REGIME,
            source="FALLBACK_UNKNOWN",
            confidence=0.0,
            observation_timestamp=None,
            details={"trade_ids_count": len(trade_ids), "evidence_items_count": len(diagnostic_evidence)},
        )


__all__ = [
    "CausalRegimeResolver",
    "RegimeResolutionStatus",
    "ResolvedRegimeContext",
    "VALID_MARKET_REGIMES",
]


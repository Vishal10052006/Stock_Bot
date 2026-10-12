"""Point-in-time causality validation and research state reconstruction for Module M5.

Enforces strict temporal non-leakage invariants:
- A future candle cannot enter a past decision.
- An event or research document unavailable at decision time T is excluded.
- Predictions and model parameters cannot incorporate future observations.
"""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Iterable, Sequence
import pandas as pd

from market.candles.models import Candle
from ml.integration.analysis_prediction import PredictionContext
from research.contracts import ResearchDocument
from research.contracts.models import ResearchEvent
from trading.replay.contracts import CausalityViolation, LookaheadProtectionMode


def _require_aware(dt: datetime | pd.Timestamp, name: str) -> datetime:
    if isinstance(dt, pd.Timestamp):
        if dt.tzinfo is None:
            raise ValueError(f"{name} must be timezone-aware")
        return dt.to_pydatetime().astimezone(timezone.utc)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return dt.astimezone(timezone.utc)


class PointInTimeValidator:
    """Enforces causal invariants on all pipeline inputs evaluated at historical time T."""

    def __init__(self, mode: LookaheadProtectionMode = LookaheadProtectionMode.STRICT) -> None:
        self.mode = mode
        self._violations: list[CausalityViolation] = []

    @property
    def violations(self) -> tuple[CausalityViolation, ...]:
        return tuple(self._violations)

    def validate_candle(self, candle: Candle, current_time: datetime) -> bool:
        """Validate candle does not represent future uncompleted market data."""
        c_time = _require_aware(candle.timestamp, "candle.timestamp")
        cur_utc = _require_aware(current_time, "current_time")

        if c_time > cur_utc:
            lead = (c_time - cur_utc).total_seconds()
            viol = CausalityViolation(
                timestamp=cur_utc,
                data_type="CANDLE",
                target_identifier=f"{candle.symbol}-{candle.timestamp}",
                item_timestamp=c_time,
                lead_time_seconds=lead,
                description=f"Future candle leak: candle time {c_time} is after replay time {cur_utc}",
            )
            self._violations.append(viol)
            if self.mode == LookaheadProtectionMode.STRICT:
                raise ValueError(viol.description)
            return False
        return True

    def validate_research_event(self, event: ResearchEvent, current_time: datetime) -> bool:
        """Validate event was available to the system by historical time T."""
        avail_time = _require_aware(event.available_at, "event.available_at")
        cur_utc = _require_aware(current_time, "current_time")

        if avail_time > cur_utc:
            lead = (avail_time - cur_utc).total_seconds()
            viol = CausalityViolation(
                timestamp=cur_utc,
                data_type="RESEARCH_EVENT",
                target_identifier=event.event_id,
                item_timestamp=avail_time,
                lead_time_seconds=lead,
                description=f"Future event leak: available_at {avail_time} is after replay time {cur_utc}",
            )
            self._violations.append(viol)
            if self.mode == LookaheadProtectionMode.STRICT:
                raise ValueError(viol.description)
            return False
        return True

    def validate_research_document(self, doc: ResearchDocument, current_time: datetime) -> bool:
        """Validate document was available by historical time T."""
        avail_time = _require_aware(doc.available_at, "doc.available_at")
        cur_utc = _require_aware(current_time, "current_time")

        if avail_time > cur_utc:
            lead = (avail_time - cur_utc).total_seconds()
            viol = CausalityViolation(
                timestamp=cur_utc,
                data_type="RESEARCH_DOCUMENT",
                target_identifier=doc.document_id,
                item_timestamp=avail_time,
                lead_time_seconds=lead,
                description=f"Future document leak: available_at {avail_time} is after replay time {cur_utc}",
            )
            self._violations.append(viol)
            if self.mode == LookaheadProtectionMode.STRICT:
                raise ValueError(viol.description)
            return False
        return True

    def validate_prediction(self, prediction: PredictionContext, current_time: datetime) -> bool:
        """Validate prediction timestamp does not leak future model inference."""
        pred_time = _require_aware(prediction.timestamp, "prediction.timestamp")
        cur_utc = _require_aware(current_time, "current_time")

        if pred_time > cur_utc:
            lead = (pred_time - cur_utc).total_seconds()
            viol = CausalityViolation(
                timestamp=cur_utc,
                data_type="PREDICTION",
                target_identifier=f"{prediction.symbol}-{prediction.timestamp}",
                item_timestamp=pred_time,
                lead_time_seconds=lead,
                description=f"Future prediction leak: prediction timestamp {pred_time} is after replay time {cur_utc}",
            )
            self._violations.append(viol)
            if self.mode == LookaheadProtectionMode.STRICT:
                raise ValueError(viol.description)
            return False
        return True


class PointInTimeResearchReconstructor:
    """Reconstructs the research context known at historical timestamp T."""

    def __init__(
        self,
        documents: Sequence[ResearchDocument] = (),
        events: Sequence[ResearchEvent] = (),
        validator: PointInTimeValidator | None = None,
    ) -> None:
        self.documents = tuple(documents)
        self.events = tuple(events)
        self.validator = validator or PointInTimeValidator()

    def reconstruct_for_symbol(
        self,
        symbol: str,
        as_of: datetime,
    ) -> Any:
        """Reconstruct point-in-time ResearchContext for a specific symbol at cutoff as_of."""
        as_of_utc = _require_aware(as_of, "as_of")
        norm_sym = symbol.strip().upper()

        causal_docs: list[ResearchDocument] = []
        for d in self.documents:
            if norm_sym in [s.upper() for s in getattr(d, "symbols", ())]:
                d_avail = _require_aware(d.available_at, "doc.available_at")
                if d_avail <= as_of_utc:
                    causal_docs.append(d)

        causal_events: list[ResearchEvent] = []
        for e in self.events:
            if e.symbol.upper() == norm_sym:
                e_avail = _require_aware(e.available_at, "event.available_at")
                if e_avail <= as_of_utc:
                    causal_events.append(e)

        return SimpleNamespace(
            symbol=norm_sym,
            as_of=as_of_utc,
            events=tuple(causal_events),
            documents=tuple(causal_docs),
        )

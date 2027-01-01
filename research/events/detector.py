"""RB-6 deterministic event detector; updated for M2 FinancialEventExtractor."""
from __future__ import annotations

from research.contracts import ResearchDocument, ResearchEvent
from research.events.extractor import FinancialEventExtractor


class EventDetector:
    """Deterministic event detector delegating to canonical M2 FinancialEventExtractor."""

    def __init__(self, extractor: FinancialEventExtractor | None = None) -> None:
        self.extractor = extractor or FinancialEventExtractor()

    def detect(self, document: ResearchDocument) -> tuple[ResearchEvent, ...]:
        return self.extractor.extract(document)

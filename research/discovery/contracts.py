"""Canonical Contracts for Autonomous Internet Discovery & Research Engine (Phase 3).

Establishes:
1. ResearchSourceType: Categorical identification for web, YouTube, arXiv, regulatory, news, and synthesis.
2. AutonomousResearchTask: Typed autonomous research requests generated from trading defects or knowledge gaps.
3. ResearchSynthesisReport: Multi-source research synthesis document with falsifiable conclusions and provenance.
4. Typed evidence structures adhering strictly to causal timestamps and cryptographic hashing.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any, Mapping, Sequence

from research.contracts.models import ResearchDocument, EventType


class ResearchSourceType(str, Enum):
    """Supported discovery source categories."""
    WEB_SEARCH = "WEB_SEARCH"
    YOUTUBE = "YOUTUBE"
    ARXIV = "ARXIV"
    REGULATORY = "REGULATORY"
    FINANCIAL_NEWS = "FINANCIAL_NEWS"
    SYNTHESIS = "SYNTHESIS"


class ResearchTaskTrigger(str, Enum):
    """Trigger conditions that originate autonomous research tasks."""
    TRADING_ERROR = "TRADING_ERROR"
    REGIME_MISMATCH = "REGIME_MISMATCH"
    CALIBRATION_ERROR = "CALIBRATION_ERROR"
    COST_DRAG = "COST_DRAG"
    NEWS_SHOCK = "NEWS_SHOCK"
    KNOWLEDGE_GAP = "KNOWLEDGE_GAP"
    STRATEGY_HYPOTHESIS = "STRATEGY_HYPOTHESIS"
    MANUAL_OPERATOR = "MANUAL_OPERATOR"


class ResearchTaskStatus(str, Enum):
    """Lifecycle status for autonomous research tasks."""
    PENDING = "PENDING"
    EXECUTING = "EXECUTING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True)
class AutonomousResearchTask:
    """An autonomous research query task dispatched to address a specific trading defect or knowledge gap."""
    task_id: str
    trigger_type: ResearchTaskTrigger
    topic: str
    query: str
    symbols: tuple[str, ...]
    target_source_types: tuple[ResearchSourceType, ...]
    rationale: str
    status: ResearchTaskStatus
    created_at: datetime
    completed_at: datetime | None = None
    result_document_ids: tuple[str, ...] = ()
    error_message: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.task_id.strip():
            raise ValueError("task_id must not be empty")
        if not self.query.strip():
            raise ValueError("query must not be empty")
        if self.created_at.tzinfo is None:
            raise ValueError("created_at must be timezone-aware")
        if self.completed_at is not None and self.completed_at.tzinfo is None:
            raise ValueError("completed_at must be timezone-aware")

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "trigger_type": self.trigger_type.value,
            "topic": self.topic,
            "query": self.query,
            "symbols": list(self.symbols),
            "target_source_types": [st.value for st in self.target_source_types],
            "rationale": self.rationale,
            "status": self.status.value,
            "created_at": self.created_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "result_document_ids": list(self.result_document_ids),
            "error_message": self.error_message,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> AutonomousResearchTask:
        return cls(
            task_id=str(data["task_id"]),
            trigger_type=ResearchTaskTrigger(data["trigger_type"]),
            topic=str(data["topic"]),
            query=str(data["query"]),
            symbols=tuple(str(s) for s in data.get("symbols", ())),
            target_source_types=tuple(ResearchSourceType(st) for st in data.get("target_source_types", ())),
            rationale=str(data.get("rationale", "")),
            status=ResearchTaskStatus(data.get("status", "PENDING")),
            created_at=datetime.fromisoformat(str(data["created_at"])),
            completed_at=datetime.fromisoformat(str(data["completed_at"])) if data.get("completed_at") else None,
            result_document_ids=tuple(str(did) for did in data.get("result_document_ids", ())),
            error_message=data.get("error_message"),
            metadata=dict(data.get("metadata", {})),
        )


@dataclass(frozen=True, slots=True)
class ResearchSynthesisReport:
    """Structured synthesis consolidating findings across heterogeneous sources into actionable quantitative insight."""
    synthesis_id: str
    topic: str
    symbols: tuple[str, ...]
    summary: str
    key_findings: tuple[str, ...]
    regime_implications: str
    risk_factors: tuple[str, ...]
    falsifiable_conclusions: tuple[str, ...]
    source_document_ids: tuple[str, ...]
    source_urls: tuple[str, ...]
    synthesized_at: datetime
    provenance_hash: str = ""

    def __post_init__(self) -> None:
        if not self.synthesis_id.strip():
            raise ValueError("synthesis_id must not be empty")
        if self.synthesized_at.tzinfo is None:
            raise ValueError("synthesized_at must be timezone-aware")
        if not self.provenance_hash:
            canonical = json.dumps(
                {
                    "synthesis_id": self.synthesis_id,
                    "topic": self.topic,
                    "symbols": sorted(self.symbols),
                    "summary": self.summary,
                    "key_findings": sorted(self.key_findings),
                    "source_document_ids": sorted(self.source_document_ids),
                    "synthesized_at": self.synthesized_at.isoformat(),
                },
                sort_keys=True,
                separators=(",", ":"),
            )
            object.__setattr__(self, "provenance_hash", hashlib.sha256(canonical.encode("utf-8")).hexdigest())

    def to_dict(self) -> dict[str, Any]:
        return {
            "synthesis_id": self.synthesis_id,
            "topic": self.topic,
            "symbols": list(self.symbols),
            "summary": self.summary,
            "key_findings": list(self.key_findings),
            "regime_implications": self.regime_implications,
            "risk_factors": list(self.risk_factors),
            "falsifiable_conclusions": list(self.falsifiable_conclusions),
            "source_document_ids": list(self.source_document_ids),
            "source_urls": list(self.source_urls),
            "synthesized_at": self.synthesized_at.isoformat(),
            "provenance_hash": self.provenance_hash,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ResearchSynthesisReport:
        return cls(
            synthesis_id=str(data["synthesis_id"]),
            topic=str(data["topic"]),
            symbols=tuple(str(s) for s in data.get("symbols", ())),
            summary=str(data["summary"]),
            key_findings=tuple(str(f) for f in data.get("key_findings", ())),
            regime_implications=str(data.get("regime_implications", "")),
            risk_factors=tuple(str(r) for r in data.get("risk_factors", ())),
            falsifiable_conclusions=tuple(str(c) for c in data.get("falsifiable_conclusions", ())),
            source_document_ids=tuple(str(did) for did in data.get("source_document_ids", ())),
            source_urls=tuple(str(u) for u in data.get("source_urls", ())),
            synthesized_at=datetime.fromisoformat(str(data["synthesized_at"])),
            provenance_hash=str(data.get("provenance_hash", "")),
        )


__all__ = [
    "ResearchSourceType",
    "ResearchTaskTrigger",
    "ResearchTaskStatus",
    "AutonomousResearchTask",
    "ResearchSynthesisReport",
    "ResearchDocument",
    "EventType",
]

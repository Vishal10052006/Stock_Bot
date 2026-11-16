"""Typed intent definitions and normalized request specifications for Jarvis."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class IntentType(str, Enum):
    """Supported intent categories recognized by Jarvis intelligence."""

    GREETING = "GREETING"
    MARKET_STATUS = "MARKET_STATUS"
    PAPER_PORTFOLIO = "PAPER_PORTFOLIO"
    SYSTEM_HEALTH = "SYSTEM_HEALTH"
    RESEARCH_QUERY = "RESEARCH_QUERY"
    STRATEGY_SIMULATION = "STRATEGY_SIMULATION"
    STRATEGY_COMPARISON = "STRATEGY_COMPARISON"
    FILE_QUERY = "FILE_QUERY"
    APP_LAUNCH = "APP_LAUNCH"
    SETTINGS_QUERY = "SETTINGS_QUERY"
    SCANNER_QUERY = "SCANNER_QUERY"
    MEMORY_QUERY = "MEMORY_QUERY"
    CANCEL_TASK = "CANCEL_TASK"
    SCHEDULE_TASK = "SCHEDULE_TASK"
    TASK_STATUS_QUERY = "TASK_STATUS_QUERY"
    NOTIFICATION_QUERY = "NOTIFICATION_QUERY"
    PREFLIGHT_DIAGNOSTICS = "PREFLIGHT_DIAGNOSTICS"
    RISK_LIMITS_QUERY = "RISK_LIMITS_QUERY"
    PROVENANCE_QUERY = "PROVENANCE_QUERY"
    RECOMMENDATIONS_QUERY = "RECOMMENDATIONS_QUERY"
    DAILY_PNL_QUERY = "DAILY_PNL_QUERY"
    SL_TRADES_QUERY = "SL_TRADES_QUERY"
    SL_INVESTIGATION_QUERY = "SL_INVESTIGATION_QUERY"
    PREDICTION_VS_ACTUAL_QUERY = "PREDICTION_VS_ACTUAL_QUERY"
    STRATEGY_PERFORMANCE_QUERY = "STRATEGY_PERFORMANCE_QUERY"
    HISTORICAL_PERFORMANCE_QUERY = "HISTORICAL_PERFORMANCE_QUERY"
    REPEATED_MISTAKES_QUERY = "REPEATED_MISTAKES_QUERY"
    IMPROVEMENTS_INVESTIGATION_QUERY = "IMPROVEMENTS_INVESTIGATION_QUERY"
    SHADOW_OBSERVATION_QUERY = "SHADOW_OBSERVATION_QUERY"
    RESET_SESSION = "RESET_SESSION"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    UNSUPPORTED = "UNSUPPORTED"
    PROHIBITED_ACTION = "PROHIBITED_ACTION"


@dataclass(frozen=True, slots=True)
class ParsedIntent:
    """Normalized, validated semantic intent produced by IntentParser."""

    intent_type: IntentType
    confidence: float
    raw_text: str
    entities: Mapping[str, Any] = field(default_factory=dict)
    missing_entities: tuple[str, ...] = ()
    clarification_prompt: str | None = None
    is_actionable: bool = True
    is_prohibited: bool = False
    prohibition_reason: str | None = None
    context: Mapping[str, Any] = field(default_factory=dict)
    constraints: Mapping[str, Any] = field(default_factory=dict)
    requested_outcomes: tuple[str, ...] = ()
    is_ambiguous: bool = False
    correlation_id: str | None = None

    def __post_init__(self) -> None:
        if not (0.0 <= self.confidence <= 1.0):
            raise ValueError("confidence must be between 0.0 and 1.0")
        if self.is_prohibited and self.is_actionable:
            raise ValueError("Prohibited intents must not be marked actionable")
        if self.intent_type == IntentType.PROHIBITED_ACTION and not self.is_prohibited:
            raise ValueError("PROHIBITED_ACTION intent must have is_prohibited=True")

    def as_dict(self) -> dict[str, Any]:
        return {
            "intent_type": self.intent_type.value,
            "confidence": self.confidence,
            "raw_text": self.raw_text,
            "entities": dict(self.entities),
            "missing_entities": list(self.missing_entities),
            "clarification_prompt": self.clarification_prompt,
            "is_actionable": self.is_actionable,
            "is_prohibited": self.is_prohibited,
            "prohibition_reason": self.prohibition_reason,
            "context": dict(self.context),
            "constraints": dict(self.constraints),
            "requested_outcomes": list(self.requested_outcomes),
            "is_ambiguous": self.is_ambiguous,
            "correlation_id": self.correlation_id,
        }


"""Screen Observer foundation.

References:
- STOCK_BOT Screen Intelligence roadmap: S00-S12.
- TRADING_SPECIFICATION.md: timestamp/causality requirements.
- monitoring/monitoring_contract.py: observation-only authority boundary.
"""

from .contracts import (
    CandleObservation,
    ChartLayout,
    ChartObservation,
    FieldUncertainty,
    IndicatorPanel,
    ObserverState,
    OrderFormObservation,
    ReconciliationDiscrepancy,
    ReconciliationReasonCode,
    ReconciliationSeverity,
    ScreenConfidence,
    ScreenObservation,
    VisibleTradeFields,
    VisualContext,
    WindowObservation,
)
from .observer import ScreenObserver
from .runtime import ScreenEvent, ScreenObserverRuntime
from .window_provider import LinuxWindowProvider
from .analysis import build_screen_analysis_context
from .validation import ScreenValidationResult, validate_screen_observation
from .confidence import (
    CalibrationReport,
    LabelledSample,
    calculate_screen_confidence,
    evaluate_confidence_calibration,
    screen_confidence_state,
    screen_is_usable,
    validate_screen_confidence,
)
from .context import build_visual_context
from .evidence import CandleVisualEvidence, IndicatorEvidence, ScreenAnalysisContext, TimeframeEvidence
from .layout import detect_chart_layout, to_normalized_bbox
from .reconciliation import ReconciliationResult, reconcile
from .timeframe import normalize_timeframe
from .parsers import (
    clean_ocr_numeric_text,
    parse_currency_amount,
    parse_indicator_evidence_robust,
    parse_symbol_robust,
    parse_trade_fields_robust,
)
from .structure import (
    ChartStructureInterpretation,
    PriceExtremum,
    SupportResistanceZone,
    TrendStructure,
    interpret_chart_structure,
)
from .multi_timeframe import (
    ContradictionSeverity,
    CrossTimeframeContradiction,
    CrossTimeframeContradictionCode,
    MultiTimeframeAnalysisContext,
    evaluate_multi_timeframe_context,
)
from .integration import (
    ScreenIntelligenceContext,
    get_screen_intelligence_context,
    screen_context_for_analysis,
)
from .timeline import (
    ScreenEvidenceTimeline,
    ScreenTimelineEvent,
)
from .alerts import (
    ScreenAlert,
    ScreenAlertManager,
)
from .explanation import (
    ScreenDecisionExplanation,
    explain_screen_decision,
)
from .service import ScreenObserverService

__all__ = [
    "CandleObservation",
    "ChartLayout",
    "ChartObservation",
    "IndicatorPanel",
    "ObserverState",
    "OrderFormObservation",
    "ScreenConfidence",
    "ScreenObservation",
    "VisibleTradeFields",
    "VisualContext",
    "WindowObservation",
    "FieldUncertainty",
    "ReconciliationDiscrepancy",
    "ReconciliationReasonCode",
    "ReconciliationSeverity",
    "ScreenObserver",
    "ScreenEvent",
    "ScreenObserverRuntime",
    "LinuxWindowProvider",
    "CandleVisualEvidence",
    "IndicatorEvidence",
    "TimeframeEvidence",
    "ScreenAnalysisContext",
    "build_visual_context",
    "calculate_screen_confidence",
    "screen_is_usable",
    "build_screen_analysis_context",
    "ScreenValidationResult",
    "validate_screen_observation",
    "detect_chart_layout",
    "to_normalized_bbox",
    "normalize_timeframe",
    "LabelledSample",
    "CalibrationReport",
    "evaluate_confidence_calibration",
    "reconcile",
    "ReconciliationResult",
    "clean_ocr_numeric_text",
    "parse_currency_amount",
    "parse_indicator_evidence_robust",
    "parse_symbol_robust",
    "parse_trade_fields_robust",
    "TrendStructure",
    "SupportResistanceZone",
    "PriceExtremum",
    "ChartStructureInterpretation",
    "interpret_chart_structure",
    "CrossTimeframeContradictionCode",
    "ContradictionSeverity",
    "CrossTimeframeContradiction",
    "MultiTimeframeAnalysisContext",
    "evaluate_multi_timeframe_context",
    "ScreenIntelligenceContext",
    "get_screen_intelligence_context",
    "screen_context_for_analysis",
    "ScreenTimelineEvent",
    "ScreenEvidenceTimeline",
    "ScreenAlert",
    "ScreenAlertManager",
    "ScreenDecisionExplanation",
    "explain_screen_decision",
    "ScreenObserverService",
]

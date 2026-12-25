"""Pure re-export facade for NSE corporate-actions processing helpers."""

from market.data.historical.corporate_actions_engine import (
    AdjustmentSeriesType,
    CorporateActionRecord,
    CorporateActionsEngine,
    PointInTimeUniverseEngine,
    attach_causal_corp_action_context_to_5m,
    detect_unexplained_overnight_gaps,
    load_nse_circular_actions,
    save_raw_and_adjusted_series,
)

__all__ = [
    "AdjustmentSeriesType",
    "CorporateActionRecord",
    "CorporateActionsEngine",
    "PointInTimeUniverseEngine",
    "attach_causal_corp_action_context_to_5m",
    "detect_unexplained_overnight_gaps",
    "load_nse_circular_actions",
    "save_raw_and_adjusted_series",
]

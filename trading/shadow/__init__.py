"""Shadow Observation & Forward Paper Trading Package."""

from trading.shadow.candidate_data_parity import (
    CandidateDataParityAuditor,
    CandidateDataParityRecord,
    compute_market_snapshot_hash,
)
from trading.shadow.feed_reliability import (
    CandleFormationTelemetry,
    FeedQualityReport,
    FeedReliabilityAuditor,
    FeedTickTelemetry,
    StaleFeedConfig,
)
from trading.shadow.session_registry import (
    ACTUAL_ENGINE_DEPLOYMENT_TIMESTAMP,
    HISTORICAL_CUTOFF_DATE,
    HISTORICAL_CUTOFF_TIMESTAMP,
    NSE_TIMEZONE,
    DataQualityStatus,
    SessionClassification,
    ShadowSessionRecord,
    ShadowSessionRegistryManager,
    get_exchange_date_ist,
    is_nse_market_hours,
    to_kolkata_iso,
)

__all__ = [
    "ACTUAL_ENGINE_DEPLOYMENT_TIMESTAMP",
    "HISTORICAL_CUTOFF_DATE",
    "HISTORICAL_CUTOFF_TIMESTAMP",
    "NSE_TIMEZONE",
    "CandleFormationTelemetry",
    "CandidateDataParityAuditor",
    "CandidateDataParityRecord",
    "DataQualityStatus",
    "FeedQualityReport",
    "FeedReliabilityAuditor",
    "FeedTickTelemetry",
    "SessionClassification",
    "ShadowSessionRecord",
    "ShadowSessionRegistryManager",
    "StaleFeedConfig",
    "compute_market_snapshot_hash",
    "get_exchange_date_ist",
    "is_nse_market_hours",
    "to_kolkata_iso",
]

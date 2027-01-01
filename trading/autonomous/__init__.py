"""STOCK_BOT Autonomous Trading & Human-Approved Live Recommendation Engine."""

from trading.autonomous.engine import AutonomousTradingEngine
from trading.autonomous.models import (
    AutonomousConfig,
    LiveTradeRecommendation,
    MonitoringStatus,
    OpportunitySetup,
    OpportunityStatus,
    PositionMonitoringAssessment,
    RecommendationAction,
)
from trading.autonomous.monitoring import AutonomousPositionMonitor
from trading.autonomous.notifications import (
    AutonomousNotificationDispatcher,
    NotificationDeliveryError,
)
from trading.autonomous.recommendation import (
    StaleMarketDataError,
    build_live_recommendation,
)

__all__ = [
    "AutonomousConfig",
    "AutonomousNotificationDispatcher",
    "AutonomousPositionMonitor",
    "AutonomousTradingEngine",
    "LiveTradeRecommendation",
    "MonitoringStatus",
    "NotificationDeliveryError",
    "OpportunitySetup",
    "OpportunityStatus",
    "PositionMonitoringAssessment",
    "RecommendationAction",
    "StaleMarketDataError",
    "build_live_recommendation",
]

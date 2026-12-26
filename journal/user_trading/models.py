"""Data models for User Trades, Screenshot Extraction, Reconciliation, and Daily Reports.

Maintains strict separation between:
1. Recommendation records (predictive models / Stock_Bot generated).
2. User trade records (executed manually by the trader).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Mapping


class TradeOutcomeStatus(str, Enum):
    """Outcome status of a user executed trade."""

    OPEN = "OPEN"
    WIN = "WIN"
    LOSS = "LOSS"
    BREAKEVEN = "BREAKEVEN"


@dataclass(frozen=True, slots=True)
class ExtractedField:
    """Field extracted via OCR/vision with confidence and source tracing."""

    field_name: str
    value: Any
    confidence: float  # 0.0 to 1.0
    source_reference: str  # OCR text snippet or token location
    is_ambiguous: bool = False

    def __post_init__(self) -> None:
        if not (0.0 <= self.confidence <= 1.0):
            raise ValueError("confidence must be in [0.0, 1.0]")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ScreenshotExtraction:
    """Structured extraction of trade data from uploaded broker screenshot."""

    extraction_id: str
    screenshot_hash: str
    filename: str
    extracted_at: str
    broker_detected: str
    trading_date: ExtractedField
    symbol: ExtractedField
    exchange: ExtractedField
    direction: ExtractedField
    actual_entry_price: ExtractedField
    actual_exit_price: ExtractedField
    quantity: ExtractedField
    stop_loss: ExtractedField
    target: ExtractedField
    entry_timestamp: ExtractedField
    exit_timestamp: ExtractedField
    charges: ExtractedField
    realized_pnl: ExtractedField
    overall_confidence: float
    needs_confirmation: bool
    missing_fields: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        res = asdict(self)
        for key in (
            "trading_date",
            "symbol",
            "exchange",
            "direction",
            "actual_entry_price",
            "actual_exit_price",
            "quantity",
            "stop_loss",
            "target",
            "entry_timestamp",
            "exit_timestamp",
            "charges",
            "realized_pnl",
        ):
            field_obj = getattr(self, key)
            if hasattr(field_obj, "to_dict"):
                res[key] = field_obj.to_dict()
        return res


@dataclass(frozen=True, slots=True)
class UserTradeRecord:
    """Authoritative record of a trade manually executed by the human trader."""

    trade_id: str
    symbol: str
    direction: str  # "BUY" or "SHORT"
    actual_entry_price: float
    quantity: float
    entry_timestamp: str
    exchange: str = "NSE"
    actual_exit_price: float | None = None
    exit_timestamp: str | None = None
    actual_stop_loss: float | None = None
    actual_target: float | None = None
    broker_name: str = "Groww"
    charges: float = 0.0
    gross_pnl: float = 0.0
    net_pnl: float = 0.0
    outcome_status: TradeOutcomeStatus = TradeOutcomeStatus.OPEN
    recommendation_id: str | None = None  # Link to RecommendationRecord if followed
    screenshot_id: str | None = None
    screenshot_hash: str | None = None
    user_confirmed: bool = True
    confirmed_at: str = ""
    user_notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["outcome_status"] = self.outcome_status.value
        return d


@dataclass(frozen=True, slots=True)
class TradeComparison:
    """Detailed side-by-side comparison between recommendation and executed trade."""

    trade_id: str
    recommendation_id: str
    symbol: str
    predicted_direction: str
    actual_direction: str
    recommended_entry: float
    actual_entry: float
    entry_slippage_pts: float
    recommended_sl: float
    actual_sl: float
    recommended_target: float
    actual_target: float
    predicted_outcome: str
    actual_outcome: str
    expected_risk_reward: float
    realized_risk_reward: float
    model_confidence: float
    discipline_score: float  # 0 to 100
    alignment_summary: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class DailyTradingReport:
    """Comprehensive daily performance report distinguishing bot and user metrics."""

    report_date: str
    total_recommendations: int
    long_recommendations: int
    short_recommendations: int
    no_trade_decisions: int
    trades_executed_by_user: int
    winning_trades: int
    losing_trades: int
    breakeven_trades: int
    gross_profit: float
    gross_loss: float
    total_charges: float
    net_pnl: float
    win_rate: float
    average_risk_reward: float
    max_drawdown: float
    target_hits: int
    sl_hits: int
    missed_opportunities: tuple[str, ...]
    prediction_accuracy_pct: float
    recommendation_pnl_est: float
    user_executed_pnl: float
    comparisons: tuple[TradeComparison, ...] = ()
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["comparisons"] = [c.to_dict() for c in self.comparisons]
        return d

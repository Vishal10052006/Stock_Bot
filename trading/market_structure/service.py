"""Market Structure & Entry Intelligence Service.

Unified facade coordinating:
- Multi-timeframe Support & Resistance detection
- User-drawn chart annotations repository
- Entry location gating & candle-by-candle confirmation
- Volume confirmation evaluation
- Persistence of structural learning records
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
from typing import Any, Mapping, Sequence

from trading.market_structure.contracts import (
    BreakoutStatus,
    MarketStructureDecisionStatus,
    MarketStructureEvaluation,
    MarketStructureZoneType,
    SupportResistanceZone,
    ZoneOrigin,
)
from trading.market_structure.entry_validator import MarketStructureEntryValidator
from trading.market_structure.volume_confirmation import VolumeConfirmationEvaluator
from trading.market_structure.zone_detection import SupportResistanceDetector

logger = logging.getLogger(__name__)

DEFAULT_LEARNING_RECORDS_PATH = Path(".stock_bot_runtime/trade_intelligence/market_structure_records.jsonl")


class MarketStructureService:
    """Thread-safe production service for market structure and entry timing intelligence."""

    def __init__(
        self,
        detector: SupportResistanceDetector | None = None,
        validator: MarketStructureEntryValidator | None = None,
        learning_storage_path: Path | str | None = None,
    ) -> None:
        self.detector = detector or SupportResistanceDetector()
        self.validator = validator or MarketStructureEntryValidator()
        self.learning_storage_path = Path(learning_storage_path or DEFAULT_LEARNING_RECORDS_PATH)
        self.learning_storage_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()

    def ingest_user_annotation(
        self,
        symbol: str,
        lower_boundary: float,
        upper_boundary: float,
        zone_type: MarketStructureZoneType | str = MarketStructureZoneType.USER_DRAWN_ZONE,
        timeframe: str = "15m",
        notes: str = "",
        user_id: str = "operator",
    ) -> SupportResistanceZone:
        """Explicitly register a user-drawn chart annotation."""
        return self.detector.register_user_annotation(
            symbol=symbol,
            lower_boundary=lower_boundary,
            upper_boundary=upper_boundary,
            zone_type=zone_type,
            timeframe=timeframe,
            notes=notes,
            user_id=user_id,
        )

    def get_zones_for_symbol(
        self,
        symbol: str,
        current_price: float,
        candles_5m: Sequence[Mapping[str, Any]] | None = None,
        candles_15m: Sequence[Mapping[str, Any]] | None = None,
        candles_1h: Sequence[Mapping[str, Any]] | None = None,
        candles_daily: Sequence[Mapping[str, Any]] | None = None,
        vwap: float | None = None,
    ) -> list[SupportResistanceZone]:
        """Detect and return all active zones for a symbol."""
        return self.detector.detect_all_zones(
            symbol=symbol,
            current_price=current_price,
            candles_5m=candles_5m,
            candles_15m=candles_15m,
            candles_1h=candles_1h,
            candles_daily=candles_daily,
            vwap=vwap,
            include_user_annotations=True,
        )

    def evaluate(
        self,
        symbol: str,
        current_price: float,
        directional_bias: str,
        candles_5m: Sequence[Mapping[str, Any]] | None = None,
        candles_15m: Sequence[Mapping[str, Any]] | None = None,
        candles_1h: Sequence[Mapping[str, Any]] | None = None,
        candles_daily: Sequence[Mapping[str, Any]] | None = None,
        vwap: float | None = None,
        rvol: float | None = None,
        is_candle_closed: bool = True,
        extra_zones: Sequence[SupportResistanceZone] | None = None,
    ) -> MarketStructureEvaluation:
        """Conduct comprehensive market structure, entry location, and confirmation evaluation."""
        zones = self.get_zones_for_symbol(
            symbol=symbol,
            current_price=current_price,
            candles_5m=candles_5m,
            candles_15m=candles_15m,
            candles_1h=candles_1h,
            candles_daily=candles_daily,
            vwap=vwap,
        )

        if extra_zones:
            zones = list(extra_zones) + zones

        evaluation = self.validator.evaluate_entry(
            symbol=symbol,
            current_price=current_price,
            directional_bias=directional_bias,
            active_zones=zones,
            candles_5m=candles_5m,
            candles_15m=candles_15m,
            candles_1h=candles_1h,
            vwap=vwap,
            rvol=rvol,
            is_candle_closed=is_candle_closed,
        )

        # Log and persist blocked/eligible events for continuous learning
        self._record_learning_event(evaluation)
        return evaluation

    def _record_learning_event(self, eval_res: MarketStructureEvaluation) -> None:
        """Persist structured decision outcome for continuous self-learning."""
        try:
            record = {
                "symbol": eval_res.symbol,
                "timestamp": eval_res.evaluation_timestamp,
                "price": eval_res.current_price,
                "direction": eval_res.directional_bias,
                "status": eval_res.decision_status.value,
                "entry_eligible": eval_res.entry_eligible,
                "nearest_support": eval_res.nearest_support.to_dict() if eval_res.nearest_support else None,
                "nearest_resistance": eval_res.nearest_resistance.to_dict() if eval_res.nearest_resistance else None,
                "blocking_reasons": list(eval_res.blocking_reasons),
                "volume_status": eval_res.volume_status,
                "rvol": eval_res.relative_volume,
            }
            with self._lock:
                with self.learning_storage_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(record) + "\n")
        except Exception as exc:
            logger.debug("Non-blocking learning event persistence error: %s", exc)


# Singleton instance
_GLOBAL_STRUCTURE_SERVICE: MarketStructureService | None = None
_GLOBAL_LOCK = threading.RLock()


def get_market_structure_service() -> MarketStructureService:
    """Retrieve singleton MarketStructureService."""
    global _GLOBAL_STRUCTURE_SERVICE
    with _GLOBAL_LOCK:
        if _GLOBAL_STRUCTURE_SERVICE is None:
            _GLOBAL_STRUCTURE_SERVICE = MarketStructureService()
        return _GLOBAL_STRUCTURE_SERVICE

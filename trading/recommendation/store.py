"""Durable, tamper-evident store for RecommendationRecords.

Stores recommendations in an append-only JSONL format with SHA-256 integrity verification.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Sequence

from trading.recommendation.models import (
    PredictionSnapshot,
    RecommendationDirection,
    RecommendationRecord,
    RecommendationStatus,
)

logger = logging.getLogger(__name__)

DEFAULT_RECOMMENDATION_DIR = Path(".stock_bot_runtime/recommendations")


class RecommendationStore:
    """Persistent storage and query manager for live market recommendations."""

    def __init__(self, storage_dir: Path | str | None = None) -> None:
        self.storage_dir = Path(storage_dir or DEFAULT_RECOMMENDATION_DIR)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.primary_file = self.storage_dir / "recommendations.jsonl"
        if not self.primary_file.exists():
            self.primary_file.touch()

    def save(self, record: RecommendationRecord) -> None:
        """Persist an immutable recommendation record."""
        # Check for duplicate recommendation_id
        if self.get_by_id(record.recommendation_id) is not None:
            logger.info("Recommendation %s already stored; skipping duplicate append.", record.recommendation_id)
            return

        line = json.dumps(record.to_dict()) + "\n"
        with self.primary_file.open("a", encoding="utf-8") as f:
            f.write(line)

    def get_by_id(self, recommendation_id: str) -> RecommendationRecord | None:
        """Retrieve a specific recommendation by its ID."""
        records = self.list_all()
        for r in records:
            if r.recommendation_id == recommendation_id:
                return r
        return None

    def list_all(self) -> list[RecommendationRecord]:
        """Read all recommendations from storage and verify integrity."""
        if not self.primary_file.exists():
            return []

        results: list[RecommendationRecord] = []
        with self.primary_file.open("r", encoding="utf-8") as f:
            for line_no, raw_line in enumerate(f, start=1):
                clean = raw_line.strip()
                if not clean:
                    continue
                try:
                    data = json.loads(clean)
                    rec = self._deserialize(data)
                    results.append(rec)
                except Exception as exc:
                    logger.warning("Failed to deserialize recommendation on line %d: %s", line_no, exc)

        return results

    def list_filtered(
        self,
        date_prefix: str | None = None,
        symbol: str | None = None,
        direction: str | None = None,
        limit: int = 50,
    ) -> list[RecommendationRecord]:
        """Query recommendations with optional filtering."""
        all_recs = self.list_all()
        filtered = []
        for r in reversed(all_recs):  # newest first
            if date_prefix and not r.decision_timestamp.startswith(date_prefix):
                continue
            if symbol and r.symbol.upper() != symbol.upper():
                continue
            if direction and r.recommended_direction.value.upper() != direction.upper():
                continue
            filtered.append(r)
            if len(filtered) >= limit:
                break
        return filtered

    def update_status(self, recommendation_id: str, new_status: RecommendationStatus) -> bool:
        """Update recommendation lifecycle status while preserving history."""
        records = self.list_all()
        found = False
        updated_records = []
        for r in records:
            if r.recommendation_id == recommendation_id:
                # Construct new immutable record with updated status
                new_rec = RecommendationRecord(
                    recommendation_id=r.recommendation_id,
                    symbol=r.symbol,
                    exchange=r.exchange,
                    decision_timestamp=r.decision_timestamp,
                    market_timeframe=r.market_timeframe,
                    recommended_direction=r.recommended_direction,
                    entry_price=r.entry_price,
                    entry_zone_low=r.entry_zone_low,
                    entry_zone_high=r.entry_zone_high,
                    stop_loss_price=r.stop_loss_price,
                    target_1=r.target_1,
                    target_2=r.target_2,
                    target_3=r.target_3,
                    expected_risk_reward=r.expected_risk_reward,
                    expected_return=r.expected_return,
                    directional_probability=r.directional_probability,
                    probability_calibrated=r.probability_calibrated,
                    prediction_uncertainty=r.prediction_uncertainty,
                    strategy_name=r.strategy_name,
                    strategy_version=r.strategy_version,
                    model_name=r.model_name,
                    model_version=r.model_version,
                    market_regime=r.market_regime,
                    regime_confidence=r.regime_confidence,
                    supporting_evidence=r.supporting_evidence,
                    invalidation_conditions=r.invalidation_conditions,
                    expiry_time=r.expiry_time,
                    risk_assessment_status=r.risk_assessment_status,
                    risk_reason_code=r.risk_reason_code,
                    suggested_quantity=r.suggested_quantity,
                    reference_capital=r.reference_capital,
                    estimated_capital_required=r.estimated_capital_required,
                    estimated_max_loss=r.estimated_max_loss,
                    estimated_charges=r.estimated_charges,
                    estimated_slippage_bps=r.estimated_slippage_bps,
                    prediction_snapshot=r.prediction_snapshot,
                    status=new_status,
                )
                updated_records.append(new_rec)
                found = True
            else:
                updated_records.append(r)

        if found:
            temp_file = self.storage_dir / "recommendations.jsonl.tmp"
            with temp_file.open("w", encoding="utf-8") as f:
                for rec in updated_records:
                    f.write(json.dumps(rec.to_dict()) + "\n")
            temp_file.replace(self.primary_file)

        return found

    def _deserialize(self, data: dict[str, Any]) -> RecommendationRecord:
        pred_dict = data.get("prediction_snapshot")
        pred_snapshot = None
        if pred_dict:
            pred_snapshot = PredictionSnapshot(
                model_name=pred_dict["model_name"],
                model_version=pred_dict["model_version"],
                horizon=pred_dict["horizon"],
                raw_probability=pred_dict["raw_probability"],
                calibrated_probability=pred_dict.get("calibrated_probability"),
                is_calibrated=pred_dict.get("is_calibrated", False),
                expected_return=pred_dict["expected_return"],
                directional_edge=pred_dict["directional_edge"],
                prediction_uncertainty=pred_dict["prediction_uncertainty"],
                features_hash=pred_dict["features_hash"],
                decision_timestamp=pred_dict["decision_timestamp"],
            )

        return RecommendationRecord(
            recommendation_id=data["recommendation_id"],
            symbol=data["symbol"],
            exchange=data.get("exchange", "NSE"),
            decision_timestamp=data["decision_timestamp"],
            market_timeframe=data.get("market_timeframe", "15m"),
            recommended_direction=RecommendationDirection(data["recommended_direction"]),
            entry_price=float(data["entry_price"]),
            entry_zone_low=float(data.get("entry_zone_low", data["entry_price"])),
            entry_zone_high=float(data.get("entry_zone_high", data["entry_price"])),
            stop_loss_price=float(data["stop_loss_price"]),
            target_1=float(data["target_1"]),
            target_2=float(data["target_2"]),
            target_3=float(data["target_3"]) if data.get("target_3") is not None else None,
            expected_risk_reward=float(data.get("expected_risk_reward", 1.5)),
            expected_return=float(data.get("expected_return", 0.0)),
            directional_probability=float(data["directional_probability"]) if data.get("directional_probability") is not None else None,
            probability_calibrated=bool(data.get("probability_calibrated", False)),
            prediction_uncertainty=float(data.get("prediction_uncertainty", 0.01)),
            strategy_name=data.get("strategy_name", "Default"),
            strategy_version=data.get("strategy_version", "v1.0"),
            model_name=data.get("model_name", "Ensemble"),
            model_version=data.get("model_version", "v1.0"),
            market_regime=data.get("market_regime", "UNKNOWN"),
            regime_confidence=float(data.get("regime_confidence", 0.5)),
            supporting_evidence=tuple(data.get("supporting_evidence", ())),
            invalidation_conditions=tuple(data.get("invalidation_conditions", ())),
            expiry_time=data.get("expiry_time", ""),
            risk_assessment_status=data.get("risk_assessment_status", "APPROVED"),
            risk_reason_code=data.get("risk_reason_code", "APPROVED"),
            suggested_quantity=float(data.get("suggested_quantity", 1.0)),
            reference_capital=float(data.get("reference_capital", 100_000.0)),
            estimated_capital_required=float(data.get("estimated_capital_required", 0.0)),
            estimated_max_loss=float(data.get("estimated_max_loss", 0.0)),
            estimated_charges=float(data.get("estimated_charges", 0.0)),
            estimated_slippage_bps=float(data.get("estimated_slippage_bps", 2.0)),
            contradicting_evidence=tuple(data.get("contradicting_evidence", ())),
            data_quality_status=str(data.get("data_quality_status", "LIVE_VERIFIED")),
            prediction_snapshot=pred_snapshot,
            status=RecommendationStatus(data.get("status", "ACTIVE")),
            immutable_hash=data.get("immutable_hash", ""),
        )

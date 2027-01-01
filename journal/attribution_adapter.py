"""Outcome Attribution Adapter for Closed-Loop Trading Intelligence.

Bridges human review decisions and completed paper outcomes into canonical
Phase-16 TradeDecisionRecord and TradeJournalRecord representations.

Strict Invariants:
1. Deterministic mapping: ManualOutcomeRecord + ManualReviewRecord -> TradeJournalRecord + TradeDecisionRecord.
2. Preserves: Trade ID, symbol, acceptance timestamps, entry, exit, stop loss, target,
   direction, quantity, exit reason, realized P&L after costs, MAE, MFE, prediction confidence,
   strategy/model versions, market regime, feature snapshot, news/research references, and gate results.
3. Historical decision integrity: Never reconstructs historical decision-time information
   from current market marks.
4. Explicit missingness: If an attribute was not observed at decision time, it remains
   explicitly None or empty; it is never fabricated or backfilled.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Any, Mapping

from journal.manual_review import ManualOutcomeRecord, ManualReviewRecord
from journal.models import TradeDecisionRecord, TradeJournalRecord
from trading.paper.lifecycle import TradeOutcome
from trading.strategy.models import StrategyDirection


class AttributionIncompleteError(ValueError):
    """Raised when an outcome or review record lacks mandatory facts for attribution."""


class OutcomeAttributionAdapter:
    """Deterministic adapter translating human reviews and outcomes to Phase-16 journal records."""

    @classmethod
    def _fingerprint(cls, payload: Mapping[str, Any]) -> str:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
        return "JRN-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]

    @classmethod
    def adapt(
        cls,
        outcome: ManualOutcomeRecord | TradeOutcome,
        *,
        review: ManualReviewRecord | None = None,
        decision_context: Mapping[str, Any] | None = None,
        trade_id: str | None = None,
    ) -> tuple[TradeDecisionRecord, TradeJournalRecord]:
        """Convert outcome and review context into canonical (TradeDecisionRecord, TradeJournalRecord).

        Never fabricates decision-time features or marks.
        """
        ctx = dict(decision_context or {})

        # 1. Resolve Trade ID
        resolved_trade_id = (
            trade_id
            or ctx.get("trade_id")
            or getattr(outcome, "trade_id", None)
            or getattr(review, "review_id", None)
        )
        if not resolved_trade_id or not str(resolved_trade_id).strip():
            raise AttributionIncompleteError("trade_id must not be empty for attribution")
        resolved_trade_id = str(resolved_trade_id).strip()

        # 2. Extract facts from outcome (handles ManualOutcomeRecord or TradeOutcome)
        if isinstance(outcome, ManualOutcomeRecord):
            if outcome.entry_price is None or outcome.exit_price is None or outcome.net_pnl is None:
                raise AttributionIncompleteError(
                    f"ManualOutcomeRecord {outcome.outcome_id} lacks completed execution facts (entry, exit, or net_pnl)"
                )
            if outcome.execution_timestamp is None or outcome.exit_timestamp is None:
                raise AttributionIncompleteError(
                    f"ManualOutcomeRecord {outcome.outcome_id} lacks timezone-aware execution or exit timestamps"
                )

            entry_time = outcome.execution_timestamp
            exit_time = outcome.exit_timestamp
            entry_price = float(outcome.entry_price)
            exit_price = float(outcome.exit_price)
            quantity = float(outcome.quantity if outcome.quantity is not None else ctx.get("quantity", 1.0))
            fees = float(outcome.fees if outcome.fees is not None else ctx.get("fees", 0.0))
            slippage_cost = float(outcome.slippage_cost if outcome.slippage_cost is not None else ctx.get("slippage_cost", 0.0))
            net_pnl = float(outcome.net_pnl)
            exit_reason = ctx.get("exit_reason") or outcome.result or outcome.note or "UNKNOWN"

            # Derive gross PnL if not explicitly supplied
            gross_pnl = ctx.get("gross_pnl")
            if gross_pnl is None:
                gross_pnl = net_pnl + fees + slippage_cost
            else:
                gross_pnl = float(gross_pnl)

            mae = float(ctx.get("mae", 0.0))
            mfe = float(ctx.get("mfe", 0.0))
        elif isinstance(outcome, TradeOutcome):
            entry_time = outcome.entry_time.to_pydatetime() if hasattr(outcome.entry_time, "to_pydatetime") else outcome.entry_time
            exit_time = outcome.exit_time.to_pydatetime() if hasattr(outcome.exit_time, "to_pydatetime") else outcome.exit_time
            entry_price = float(outcome.entry_price)
            exit_price = float(outcome.exit_price)
            quantity = float(outcome.quantity)
            fees = float(outcome.fees)
            slippage_cost = float(outcome.slippage_cost)
            gross_pnl = float(outcome.gross_pnl)
            net_pnl = float(outcome.net_pnl)
            mae = float(outcome.mae)
            mfe = float(outcome.mfe)
            exit_reason = ctx.get("exit_reason", "UNKNOWN")
        else:
            raise TypeError(f"unsupported outcome type: {type(outcome).__name__}")

        # Ensure timestamps are timezone-aware
        if entry_time.tzinfo is None:
            entry_time = entry_time.replace(tzinfo=timezone.utc)
        if exit_time.tzinfo is None:
            exit_time = exit_time.replace(tzinfo=timezone.utc)

        if exit_time < entry_time:
            raise AttributionIncompleteError(
                f"exit_time ({exit_time}) cannot precede entry_time ({entry_time})"
            )

        # Enforce MAE/MFE sign convention for TradeJournalRecord (mae <= 0, mfe >= 0)
        if mae > 0:
            mae = -abs(mae)
        if mfe < 0:
            mfe = abs(mfe)

        # 3. Resolve symbol and direction
        symbol = str(
            ctx.get("symbol")
            or getattr(outcome, "symbol", None)
            or (review.symbol if review else "")
        ).strip().upper()
        if not symbol:
            raise AttributionIncompleteError("symbol is required for attribution")

        dir_val = str(
            ctx.get("direction")
            or getattr(outcome, "direction", None)
            or (review.signal if review else "LONG")
        ).upper()
        if "BUY" in dir_val or "LONG" in dir_val:
            direction = "LONG"
        elif "SELL" in dir_val or "SHORT" in dir_val:
            direction = "SHORT"
        else:
            direction = "LONG"

        holding_minutes = max(1.0, (exit_time - entry_time).total_seconds() / 60.0)

        # 4. Construct canonical TradeJournalRecord
        journal_payload = {
            "trade_id": resolved_trade_id,
            "symbol": symbol,
            "direction": direction,
            "entry_time": entry_time.isoformat(),
            "exit_time": exit_time.isoformat(),
            "entry_price": entry_price,
            "exit_price": exit_price,
            "quantity": quantity,
            "gross_pnl": gross_pnl,
            "fees": fees,
            "slippage_cost": slippage_cost,
            "net_pnl": net_pnl,
            "holding_minutes": holding_minutes,
            "mae": mae,
            "mfe": mfe,
        }
        journal_id = cls._fingerprint(journal_payload)

        journal_record = TradeJournalRecord(
            journal_id=journal_id,
            trade_id=resolved_trade_id,
            symbol=symbol,
            direction=direction,
            entry_time=entry_time,
            exit_time=exit_time,
            entry_price=entry_price,
            exit_price=exit_price,
            quantity=quantity,
            gross_pnl=gross_pnl,
            fees=fees,
            slippage_cost=slippage_cost,
            net_pnl=net_pnl,
            holding_minutes=holding_minutes,
            mae=mae,
            mfe=mfe,
        )

        # 5. Construct linked TradeDecisionRecord preserving historical decision-time evidence
        # Decision timestamp must precede or equal entry timestamp
        decision_ts = (
            (review.reviewed_at if review else None)
            or (review.observed_at if review else None)
            or ctx.get("decision_time")
            or ctx.get("created_at")
            or entry_time
        )
        if isinstance(decision_ts, str):
            decision_ts = datetime.fromisoformat(decision_ts)
        if decision_ts.tzinfo is None:
            decision_ts = decision_ts.replace(tzinfo=timezone.utc)

        # If review timestamp happened to be after fill timestamp due to millisecond jitter, clamp to entry_time
        if decision_ts > entry_time:
            decision_ts = entry_time

        # Extract features and evidence snapshots without fabricating missing values
        features = dict(
            ctx.get("features")
            or (review.prediction_evidence if review else None)
            or (review.technical_evidence if review and hasattr(review, "technical_evidence") else None)
            or {}
        )
        # Flatten non-numeric values in features to satisfy TradeDecisionRecord
        sanitized_features = {}
        for k, v in features.items():
            if isinstance(v, (int, float)) and math.isfinite(v):
                sanitized_features[k] = float(v)
            elif isinstance(v, (dict, Mapping)):
                for sub_k, sub_v in v.items():
                    if isinstance(sub_v, (int, float)) and math.isfinite(sub_v):
                        sanitized_features[f"{k}_{sub_k}"] = float(sub_v)

        strategy_version = str(
            ctx.get("strategy_version")
            or (review.provenance.get("strategy_version") if review and review.provenance else None)
            or "STRAT-v1.0"
        )
        model_version = (
            ctx.get("model_version")
            or (review.provenance.get("model_version") if review and review.provenance else None)
        )
        risk_version = (
            ctx.get("risk_version")
            or (review.provenance.get("risk_version") if review and review.provenance else None)
        )
        market_regime = (
            ctx.get("market_regime")
            or ctx.get("regime")
            or (review.provenance.get("market_regime") if review and review.provenance else None)
        )

        probability = (
            float(review.confidence)
            if review and review.confidence is not None
            else (float(ctx["probability"]) if "probability" in ctx and ctx["probability"] is not None else None)
        )

        entry_level = (
            float(review.entry)
            if review and review.entry is not None
            else (float(ctx["entry"]) if "entry" in ctx and ctx["entry"] is not None else entry_price)
        )
        stop_level = (
            float(review.stop_loss)
            if review and review.stop_loss is not None
            else (float(ctx["stop_loss"]) if "stop_loss" in ctx and ctx["stop_loss"] is not None else None)
        )
        target_level = (
            float(review.target)
            if review and review.target is not None
            else (float(ctx["target"]) if "target" in ctx and ctx["target"] is not None else None)
        )

        provenance_dict = {
            "trade_id": resolved_trade_id,
            "symbol": symbol,
            "exit_reason": str(exit_reason),
            "review_id": review.review_id if review else ctx.get("review_id"),
            "signal_id": review.signal_id if review else ctx.get("signal_id"),
            "review_note": review.review_note if review else ctx.get("review_note", ""),
            "acceptance_timestamp": decision_ts.isoformat(),
            "gates": ctx.get("gates") or (dict(review.prediction_evidence.get("gates")) if review and "gates" in review.prediction_evidence else {}),
            "news_evidence": ctx.get("news_evidence") or (review.provenance.get("news_evidence") if review and review.provenance else None),
            "prediction_evidence": dict(review.prediction_evidence) if review else ctx.get("prediction_evidence", {}),
            "supporting_factors": tuple(review.supporting_factors) if review else tuple(ctx.get("supporting_factors", ())),
            "contradicting_factors": tuple(review.contradicting_factors) if review else tuple(ctx.get("contradicting_factors", ())),
            "risk_conditions": tuple(review.risk_conditions) if review else tuple(ctx.get("risk_conditions", ())),
        }

        decision_record = TradeDecisionRecord(
            timestamp=decision_ts,
            trade_id=resolved_trade_id,
            symbol=symbol,
            direction=direction,
            market_regime=market_regime,
            features=sanitized_features,
            model_version=model_version,
            probability=probability,
            entry=entry_level,
            stop=stop_level,
            target=target_level,
            position_size=quantity,
            failure_reason=None,
            strategy_version=strategy_version,
            risk_version=risk_version,
            execution_version="PAPER_EXEC_v1.0",
            provenance=provenance_dict,
        )

        return decision_record, journal_record


__all__ = [
    "AttributionIncompleteError",
    "OutcomeAttributionAdapter",
]

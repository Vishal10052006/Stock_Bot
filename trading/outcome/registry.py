"""Durable Registry for Actionable Trade Recommendations.

Maintains immutable records of generated recommendations for independent outcome tracking.
Protects original recommendation trigger levels from post-hoc mutation.

Strict Invariants:
1. Trigger levels (entry, stop loss, targets) are immutable once registered.
2. LIVE BROKER REMAINS LOCKED (STOCK_BOT NEVER submits automated broker orders).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
from typing import Any, Mapping

from trading.outcome.contracts import (
    RecommendationOutcomeStatus,
    RegisteredRecommendation,
)

logger = logging.getLogger(__name__)

DEFAULT_OUTCOME_REGISTRY_DIR = Path(".stock_bot_runtime/outcome_detection")


class RecommendationOutcomeRegistry:
    """Thread-safe, durable registry for recommendation outcome tracking."""

    def __init__(self, storage_dir: Path | str | None = None) -> None:
        self.storage_dir = Path(storage_dir or DEFAULT_OUTCOME_REGISTRY_DIR)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.primary_file = self.storage_dir / "recommendations.jsonl"
        if not self.primary_file.exists():
            self.primary_file.touch()

        self._lock = threading.RLock()
        self._recommendations: dict[str, RegisteredRecommendation] = {}
        self._load_from_disk()

    def _load_from_disk(self) -> None:
        with self._lock:
            self._recommendations.clear()
            if not self.primary_file.exists():
                return
            with self.primary_file.open("r", encoding="utf-8") as f:
                for line in f:
                    clean = line.strip()
                    if not clean:
                        continue
                    try:
                        d = json.loads(clean)
                        rec = self._deserialize(d)
                        self._recommendations[rec.decision_id] = rec
                    except Exception as exc:
                        logger.warning("Error loading registered recommendation: %s", exc)

    def _deserialize(self, d: dict[str, Any]) -> RegisteredRecommendation:
        return RegisteredRecommendation(
            decision_id=d["decision_id"],
            symbol=d["symbol"].upper(),
            direction=d["direction"].upper(),
            generated_at=d.get("generated_at", ""),
            entry_zone=d.get("entry_zone", ""),
            entry_reference=float(d.get("entry_reference", d.get("entry", 0.0))),
            stop_loss=float(d.get("stop_loss", 0.0)),
            target_1=float(d.get("target_1", 0.0)),
            target_2=float(d.get("target_2", 0.0)),
            target_3=float(d["target_3"]) if d.get("target_3") is not None else None,
            validity_window=d.get("validity_window", "Intraday Cash Session"),
            strategy_version=d.get("strategy_version", "v1.2-INTRADAY"),
            prediction_reference=d.get("prediction_reference", "M4-PROB-0.55"),
            risk_reference=d.get("risk_reference", "M5-RISK-APPROVED"),
            original_decision_fingerprint=d.get("original_decision_fingerprint", ""),
            monitoring_status=RecommendationOutcomeStatus(d.get("monitoring_status", "ACTIVE")),
            last_trigger_price=float(d["last_trigger_price"]) if d.get("last_trigger_price") is not None else None,
            last_event_timestamp=d.get("last_event_timestamp"),
            last_exchange_timestamp=d.get("last_exchange_timestamp"),
            target_1_hit=bool(d.get("target_1_hit", False)),
            target_2_hit=bool(d.get("target_2_hit", False)),
            target_3_hit=bool(d.get("target_3_hit", False)),
            sl_breached=bool(d.get("sl_breached", False)),
            ambiguous_flag=bool(d.get("ambiguous_flag", False)),
            failure_report=d.get("failure_report"),
            live_broker_locked=True,
        )

    def _persist_all(self) -> None:
        tmp_file = self.storage_dir / "recommendations.jsonl.tmp"
        with tmp_file.open("w", encoding="utf-8") as f:
            for r in self._recommendations.values():
                f.write(json.dumps(r.to_dict()) + "\n")
        tmp_file.replace(self.primary_file)

    def register(self, data: Mapping[str, Any] | RegisteredRecommendation) -> RegisteredRecommendation:
        """Register an actionable recommendation.

        Preserves original recommendation levels if already registered (immutability).
        """
        payload: Mapping[str, Any]
        if hasattr(data, "to_dict"):
            payload = data.to_dict()
        else:
            payload = dict(data)

        symbol = str(payload.get("symbol", "")).strip().upper()
        if not symbol:
            raise ValueError("symbol is required.")

        direction = str(payload.get("direction") or payload.get("signal") or "LONG").upper()
        if direction in ("BUY", "LONG"):
            norm_dir = "LONG"
        elif direction in ("SELL", "SHORT"):
            norm_dir = "SHORT"
        else:
            raise ValueError(f"Ineligible directional action for outcome tracking: {direction}")

        now_iso = datetime.now(timezone.utc).isoformat()
        decision_id = str(payload.get("decision_id") or f"DEC-{symbol}-{now_iso[:10]}-{now_iso[11:19].replace(':', '')}")

        with self._lock:
            # Immutability guarantee: existing registration levels are never mutated
            if decision_id in self._recommendations:
                return self._recommendations[decision_id]

            entry_p = float(payload.get("entry_reference") or payload.get("entry") or payload.get("price") or 0.0)
            sl_p = float(payload.get("stop_loss") or 0.0)
            t1_p = float(payload.get("target_1") or 0.0)
            t2_p = float(payload.get("target_2") or 0.0)
            t3_val = payload.get("target_3")
            t3_p = float(t3_val) if t3_val is not None else None

            if entry_p <= 0 or sl_p <= 0 or t1_p <= 0:
                raise ValueError(
                    f"Incomplete geometry for {symbol}: Entry ({entry_p}), Stop Loss ({sl_p}), and Target 1 ({t1_p}) must all be positive."
                )

            zone = str(payload.get("entry_zone") or f"₹{entry_p - 1.0:.2f} – ₹{entry_p + 1.0:.2f}")
            validity = str(payload.get("validity_window") or payload.get("validity_period") or "Intraday Cash Session (until 15:15 IST)")

            rec = RegisteredRecommendation(
                decision_id=decision_id,
                symbol=symbol,
                direction=norm_dir,
                generated_at=str(payload.get("generated_at") or now_iso),
                entry_zone=zone,
                entry_reference=entry_p,
                stop_loss=sl_p,
                target_1=t1_p,
                target_2=t2_p,
                target_3=t3_p,
                validity_window=validity,
                strategy_version=str(payload.get("strategy_version", "v1.2-INTRADAY")),
                prediction_reference=str(payload.get("prediction_reference", "M4-PROB-0.55")),
                risk_reference=str(payload.get("risk_reference", "M5-RISK-APPROVED")),
                monitoring_status=RecommendationOutcomeStatus.ACTIVE,
                live_broker_locked=True,
            )

            self._recommendations[decision_id] = rec
            self._persist_all()
            return rec

    def get(self, decision_id: str) -> RegisteredRecommendation | None:
        with self._lock:
            return self._recommendations.get(decision_id)

    def list_active(self, symbol: str | None = None) -> list[RegisteredRecommendation]:
        with self._lock:
            active_statuses = (
                RecommendationOutcomeStatus.ACTIVE,
                RecommendationOutcomeStatus.WAITING,
                RecommendationOutcomeStatus.TARGET_1_HIT,
                RecommendationOutcomeStatus.TARGET_2_HIT,
            )
            res = [r for r in self._recommendations.values() if r.monitoring_status in active_statuses]
            if symbol:
                s_up = symbol.strip().upper()
                res = [r for r in res if r.symbol == s_up]
            return res

    def list_all(
        self,
        filter_status: str | None = None,
        symbol: str | None = None,
    ) -> list[RegisteredRecommendation]:
        with self._lock:
            res = list(self._recommendations.values())
            if symbol:
                s_up = symbol.strip().upper()
                res = [r for r in res if r.symbol == s_up]
            if filter_status:
                fs_up = filter_status.strip().upper()
                if fs_up == "ACTIVE":
                    res = [
                        r
                        for r in res
                        if r.monitoring_status
                        in (
                            RecommendationOutcomeStatus.ACTIVE,
                            RecommendationOutcomeStatus.WAITING,
                            RecommendationOutcomeStatus.TARGET_1_HIT,
                            RecommendationOutcomeStatus.TARGET_2_HIT,
                        )
                    ]
                elif fs_up in ("SUCCESSFUL", "TARGET_HIT"):
                    res = [
                        r
                        for r in res
                        if r.monitoring_status
                        in (
                            RecommendationOutcomeStatus.TARGET_1_HIT,
                            RecommendationOutcomeStatus.TARGET_2_HIT,
                            RecommendationOutcomeStatus.TARGET_3_HIT,
                        )
                    ]
                elif fs_up in ("FAILED", "SL_BREACHED"):
                    res = [r for r in res if r.monitoring_status == RecommendationOutcomeStatus.SL_BREACHED]
                elif fs_up == "EXPIRED":
                    res = [r for r in res if r.monitoring_status == RecommendationOutcomeStatus.EXPIRED]
                elif fs_up != "ALL":
                    res = [r for r in res if r.monitoring_status.value == fs_up]
            return res

    def save_updated(self, record: RegisteredRecommendation) -> None:
        with self._lock:
            self._recommendations[record.decision_id] = record
            self._persist_all()

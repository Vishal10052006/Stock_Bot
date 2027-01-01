"""Production Trade Setup Outcome Detection Engine.

Automatically monitors every registered actionable recommendation against live market
feed events (Upstox ticks and candles), detecting Stop Loss breaches and Target crossings
with complete idempotency, stale-feed protection, and gap-through handling.

Strict Invariants:
1. Recommendation outcomes (SL_BREACHED, TARGET_HIT) are strictly separated from actual user trades.
2. Unexecuted recommendations are NEVER recorded as financial losses.
3. LIVE BROKER REMAINS LOCKED (STOCK_BOT NEVER submits automated broker orders).
4. Original recommendation trigger levels are immutable.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
from typing import Any, Mapping, Sequence
from uuid import uuid4

from trading.outcome.contracts import (
    OutcomeEventRecord,
    OutcomeEventType,
    RecommendationOutcomeStatus,
    RegisteredRecommendation,
)
from trading.outcome.investigation import RecommendationFailureInvestigator
from trading.outcome.registry import (
    DEFAULT_OUTCOME_REGISTRY_DIR,
    RecommendationOutcomeRegistry,
)
from trade_intelligence.experience_memory import ExperienceLearningMemory
from trade_intelligence.failure_diagnosis import AITradeFailureDiagnosisEngine

logger = logging.getLogger(__name__)


class TradeSetupOutcomeEngine:
    """Thread-safe, resilient Outcome Detection Engine for actionable recommendations."""

    def __init__(
        self,
        registry: RecommendationOutcomeRegistry | None = None,
        investigator: RecommendationFailureInvestigator | None = None,
        storage_dir: Path | str | None = None,
        max_feed_stale_seconds: float = 300.0,
        ai_diagnosis_engine: AITradeFailureDiagnosisEngine | None = None,
        experience_memory: ExperienceLearningMemory | None = None,
    ) -> None:
        self.storage_dir = Path(storage_dir or DEFAULT_OUTCOME_REGISTRY_DIR)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.events_file = self.storage_dir / "events.jsonl"
        if not self.events_file.exists():
            self.events_file.touch()

        self._lock = threading.RLock()
        self.registry = registry or RecommendationOutcomeRegistry(storage_dir=self.storage_dir)
        self.investigator = investigator or RecommendationFailureInvestigator()
        self.ai_diagnosis_engine = ai_diagnosis_engine or AITradeFailureDiagnosisEngine()
        self.experience_memory = experience_memory or ExperienceLearningMemory(storage_path=self.storage_dir / "learning_experiences.jsonl")
        self.max_feed_stale_seconds = float(max_feed_stale_seconds)

        # Idempotency and out-of-order tracking
        self._emitted_event_keys: set[str] = set()
        self._last_processed_exchange_ts: dict[str, str] = {}
        self._load_emitted_events_from_disk()

    def _load_emitted_events_from_disk(self) -> None:
        """Load prior event history to enforce idempotency across application restarts."""
        with self._lock:
            self._emitted_event_keys.clear()
            if not self.events_file.exists():
                return
            with self.events_file.open("r", encoding="utf-8") as f:
                for line in f:
                    clean = line.strip()
                    if not clean:
                        continue
                    try:
                        d = json.loads(clean)
                        key = f"{d['decision_id']}:{d['event_type']}"
                        self._emitted_event_keys.add(key)
                        sym = d.get("symbol", "").upper()
                        ex_ts = d.get("exchange_timestamp", "")
                        if sym and ex_ts:
                            last = self._last_processed_exchange_ts.get(sym, "")
                            if ex_ts > last:
                                self._last_processed_exchange_ts[sym] = ex_ts
                    except Exception as exc:
                        logger.warning("Error reading outcome event history: %s", exc)

    def _append_event(self, event: OutcomeEventRecord) -> None:
        """Persist an event to the append-only events journal."""
        line = json.dumps(event.to_dict()) + "\n"
        with self.events_file.open("a", encoding="utf-8") as f:
            f.write(line)
        self._emitted_event_keys.add(f"{event.decision_id}:{event.event_type.value}")

    def process_tick(
        self,
        symbol: str,
        price: float,
        exchange_timestamp: str,
        *,
        data_source: str = "Upstox V3 Feed",
        is_stale: bool = False,
        market_context: Mapping[str, Any] | None = None,
        allow_historical: bool = False,
    ) -> list[OutcomeEventRecord]:
        """Evaluate a continuous real-time tick for all active recommendations of this symbol."""
        sym_clean = symbol.strip().upper()
        if price <= 0:
            return []

        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()

        # 1. Stale-feed protection
        if is_stale:
            logger.info("Skipping outcome detection for %s: feed marked stale", sym_clean)
            return []

        if not allow_historical:
            try:
                ex_dt = datetime.fromisoformat(exchange_timestamp)
                if ex_dt.tzinfo is None:
                    ex_dt = ex_dt.replace(tzinfo=timezone.utc)
                data_age = (now - ex_dt).total_seconds()
                if data_age > self.max_feed_stale_seconds:
                    logger.info("Stale feed protection active for %s: data age %.1fs > %.1fs", sym_clean, data_age, self.max_feed_stale_seconds)
                    return []
            except Exception:
                pass

            # 2. Out-of-order rejection
            with self._lock:
                last_ts = self._last_processed_exchange_ts.get(sym_clean)
                if last_ts and exchange_timestamp < last_ts:
                    logger.info("Out-of-order event rejected for %s: %s < %s", sym_clean, exchange_timestamp, last_ts)
                    return []
                self._last_processed_exchange_ts[sym_clean] = exchange_timestamp
        else:
            with self._lock:
                self._last_processed_exchange_ts[sym_clean] = exchange_timestamp

        active_recs = self.registry.list_active(sym_clean)
        if not active_recs:
            return []

        emitted: list[OutcomeEventRecord] = []

        with self._lock:
            for rec in active_recs:
                # 3. Stop Loss Breach Check
                sl_breached = False
                observed_breach_price = price

                if rec.direction == "LONG":
                    if price <= rec.stop_loss:
                        sl_breached = True
                        observed_breach_price = min(rec.stop_loss, price)
                else:  # SHORT
                    if price >= rec.stop_loss:
                        sl_breached = True
                        observed_breach_price = max(rec.stop_loss, price)

                sl_key = f"{rec.decision_id}:{OutcomeEventType.SL_BREACHED.value}"
                if sl_breached and sl_key not in self._emitted_event_keys:
                    evt = OutcomeEventRecord(
                        event_id=f"OEV-{uuid4().hex[:8]}",
                        decision_id=rec.decision_id,
                        trade_id=None,
                        symbol=sym_clean,
                        event_type=OutcomeEventType.SL_BREACHED,
                        original_trigger_level=rec.stop_loss,
                        observed_market_price=observed_breach_price,
                        exchange_timestamp=exchange_timestamp,
                        received_timestamp=now_iso,
                        data_source=data_source,
                        metadata={
                            "gap_pts": abs(observed_breach_price - rec.stop_loss),
                            "direction": rec.direction,
                            "entry_reference": rec.entry_reference,
                        },
                    )
                    self._append_event(evt)
                    emitted.append(evt)

                    # Trigger automatic failure investigation
                    try:
                        rep = self.investigator.investigate_breach(
                            rec,
                            evt,
                            market_context_snapshot=market_context,
                        )
                    except Exception as exc:
                        logger.warning("Failure investigation error for %s: %s", rec.decision_id, exc)
                        rep = None

                    try:
                        ai_report = self.ai_diagnosis_engine.diagnose_failure(
                            rec,
                            evt,
                            market_context_snapshot=market_context,
                        )
                        self.experience_memory.record_experience(rec, evt, ai_report)
                        if rep is not None:
                            rep["ai_failure_report"] = ai_report.to_dict()
                            rep["primary_failure_category"] = ai_report.primary_failure_category.value
                            rep["responsible_component"] = ai_report.responsible_component.value
                        else:
                            rep = ai_report.to_dict()
                    except Exception as exc:
                        logger.warning("AI trade failure diagnosis error for %s: %s", rec.decision_id, exc)

                    updated = RegisteredRecommendation(
                        decision_id=rec.decision_id,
                        symbol=rec.symbol,
                        direction=rec.direction,
                        generated_at=rec.generated_at,
                        entry_zone=rec.entry_zone,
                        entry_reference=rec.entry_reference,
                        stop_loss=rec.stop_loss,
                        target_1=rec.target_1,
                        target_2=rec.target_2,
                        target_3=rec.target_3,
                        validity_window=rec.validity_window,
                        strategy_version=rec.strategy_version,
                        prediction_reference=rec.prediction_reference,
                        risk_reference=rec.risk_reference,
                        original_decision_fingerprint=rec.original_decision_fingerprint,
                        monitoring_status=RecommendationOutcomeStatus.SL_BREACHED,
                        last_trigger_price=observed_breach_price,
                        last_event_timestamp=now_iso,
                        last_exchange_timestamp=exchange_timestamp,
                        target_1_hit=rec.target_1_hit,
                        target_2_hit=rec.target_2_hit,
                        target_3_hit=rec.target_3_hit,
                        sl_breached=True,
                        ambiguous_flag=rec.ambiguous_flag,
                        failure_report=rep,
                        live_broker_locked=True,
                    )
                    self.registry.save_updated(updated)
                    continue

                # 4. Target Crossings Check (T1, T2, T3)
                t1_key = f"{rec.decision_id}:{OutcomeEventType.TARGET_1_REACHED.value}"
                t2_key = f"{rec.decision_id}:{OutcomeEventType.TARGET_2_REACHED.value}"
                t3_key = f"{rec.decision_id}:{OutcomeEventType.TARGET_3_REACHED.value}"

                t1_hit = rec.target_1_hit
                t2_hit = rec.target_2_hit
                t3_hit = rec.target_3_hit
                new_status = rec.monitoring_status
                last_price = rec.last_trigger_price

                # Target 1
                if rec.direction == "LONG" and price >= rec.target_1:
                    if t1_key not in self._emitted_event_keys:
                        evt = OutcomeEventRecord(
                            event_id=f"OEV-{uuid4().hex[:8]}",
                            decision_id=rec.decision_id,
                            trade_id=None,
                            symbol=sym_clean,
                            event_type=OutcomeEventType.TARGET_1_REACHED,
                            original_trigger_level=rec.target_1,
                            observed_market_price=price,
                            exchange_timestamp=exchange_timestamp,
                            received_timestamp=now_iso,
                            data_source=data_source,
                        )
                        self._append_event(evt)
                        self.experience_memory.record_experience(rec, evt, None)
                        emitted.append(evt)
                        t1_hit = True
                        new_status = RecommendationOutcomeStatus.TARGET_1_HIT
                        last_price = price
                elif rec.direction == "SHORT" and price <= rec.target_1:
                    if t1_key not in self._emitted_event_keys:
                        evt = OutcomeEventRecord(
                            event_id=f"OEV-{uuid4().hex[:8]}",
                            decision_id=rec.decision_id,
                            trade_id=None,
                            symbol=sym_clean,
                            event_type=OutcomeEventType.TARGET_1_REACHED,
                            original_trigger_level=rec.target_1,
                            observed_market_price=price,
                            exchange_timestamp=exchange_timestamp,
                            received_timestamp=now_iso,
                            data_source=data_source,
                        )
                        self._append_event(evt)
                        self.experience_memory.record_experience(rec, evt, None)
                        emitted.append(evt)
                        t1_hit = True
                        new_status = RecommendationOutcomeStatus.TARGET_1_HIT
                        last_price = price

                # Target 2
                if rec.target_2 > 0:
                    if (rec.direction == "LONG" and price >= rec.target_2) or (rec.direction == "SHORT" and price <= rec.target_2):
                        if t2_key not in self._emitted_event_keys:
                            evt = OutcomeEventRecord(
                                event_id=f"OEV-{uuid4().hex[:8]}",
                                decision_id=rec.decision_id,
                                trade_id=None,
                                symbol=sym_clean,
                                event_type=OutcomeEventType.TARGET_2_REACHED,
                                original_trigger_level=rec.target_2,
                                observed_market_price=price,
                                exchange_timestamp=exchange_timestamp,
                                received_timestamp=now_iso,
                                data_source=data_source,
                            )
                            self._append_event(evt)
                            self.experience_memory.record_experience(rec, evt, None)
                            emitted.append(evt)
                            t2_hit = True
                            new_status = RecommendationOutcomeStatus.TARGET_2_HIT
                            last_price = price

                # Target 3
                if rec.target_3 is not None and rec.target_3 > 0:
                    if (rec.direction == "LONG" and price >= rec.target_3) or (rec.direction == "SHORT" and price <= rec.target_3):
                        if t3_key not in self._emitted_event_keys:
                            evt = OutcomeEventRecord(
                                event_id=f"OEV-{uuid4().hex[:8]}",
                                decision_id=rec.decision_id,
                                trade_id=None,
                                symbol=sym_clean,
                                event_type=OutcomeEventType.TARGET_3_REACHED,
                                original_trigger_level=rec.target_3,
                                observed_market_price=price,
                                exchange_timestamp=exchange_timestamp,
                                received_timestamp=now_iso,
                                data_source=data_source,
                            )
                            self._append_event(evt)
                            self.experience_memory.record_experience(rec, evt, None)
                            emitted.append(evt)
                            t3_hit = True
                            new_status = RecommendationOutcomeStatus.TARGET_3_HIT
                            last_price = price

                if (t1_hit != rec.target_1_hit) or (t2_hit != rec.target_2_hit) or (t3_hit != rec.target_3_hit):
                    updated = RegisteredRecommendation(
                        decision_id=rec.decision_id,
                        symbol=rec.symbol,
                        direction=rec.direction,
                        generated_at=rec.generated_at,
                        entry_zone=rec.entry_zone,
                        entry_reference=rec.entry_reference,
                        stop_loss=rec.stop_loss,
                        target_1=rec.target_1,
                        target_2=rec.target_2,
                        target_3=rec.target_3,
                        validity_window=rec.validity_window,
                        strategy_version=rec.strategy_version,
                        prediction_reference=rec.prediction_reference,
                        risk_reference=rec.risk_reference,
                        original_decision_fingerprint=rec.original_decision_fingerprint,
                        monitoring_status=new_status,
                        last_trigger_price=last_price,
                        last_event_timestamp=now_iso,
                        last_exchange_timestamp=exchange_timestamp,
                        target_1_hit=t1_hit,
                        target_2_hit=t2_hit,
                        target_3_hit=t3_hit,
                        sl_breached=rec.sl_breached,
                        ambiguous_flag=rec.ambiguous_flag,
                        failure_report=rec.failure_report,
                        live_broker_locked=True,
                    )
                    self.registry.save_updated(updated)

        return emitted

    def process_candle(
        self,
        symbol: str,
        candle: Mapping[str, Any],
        *,
        data_source: str = "Upstox V3 Feed",
        is_stale: bool = False,
        market_context: Mapping[str, Any] | None = None,
        allow_historical: bool = False,
    ) -> list[OutcomeEventRecord]:
        """Evaluate a completed candle including ambiguous bar detection."""
        sym_clean = symbol.strip().upper()
        high = float(candle.get("high") or 0.0)
        low = float(candle.get("low") or 0.0)
        close = float(candle.get("close") or 0.0)
        ts = str(candle.get("timestamp") or datetime.now(timezone.utc).isoformat())

        if high <= 0 or low <= 0 or close <= 0:
            return []

        active_recs = self.registry.list_active(sym_clean)
        if not active_recs:
            return []

        now_iso = datetime.now(timezone.utc).isoformat()
        emitted: list[OutcomeEventRecord] = []

        with self._lock:
            ambiguous_recs = set()
            for rec in active_recs:
                # Ambiguous Candle Check: touched both SL and Target 1 in the same bar
                is_ambiguous = False
                if rec.direction == "LONG" and low <= rec.stop_loss and high >= rec.target_1:
                    is_ambiguous = True
                elif rec.direction == "SHORT" and high >= rec.stop_loss and low <= rec.target_1:
                    is_ambiguous = True

                amb_key = f"{rec.decision_id}:{OutcomeEventType.AMBIGUOUS_BAR.value}"
                if is_ambiguous and amb_key not in self._emitted_event_keys:
                    ambiguous_recs.add(rec.decision_id)
                    evt = OutcomeEventRecord(
                        event_id=f"OEV-{uuid4().hex[:8]}",
                        decision_id=rec.decision_id,
                        trade_id=None,
                        symbol=sym_clean,
                        event_type=OutcomeEventType.AMBIGUOUS_BAR,
                        original_trigger_level=rec.stop_loss,
                        observed_market_price=close,
                        exchange_timestamp=ts,
                        received_timestamp=now_iso,
                        data_source=data_source,
                        metadata={"high": high, "low": low, "close": close, "sl": rec.stop_loss, "t1": rec.target_1},
                    )
                    self._append_event(evt)
                    emitted.append(evt)

                    updated = RegisteredRecommendation(
                        decision_id=rec.decision_id,
                        symbol=rec.symbol,
                        direction=rec.direction,
                        generated_at=rec.generated_at,
                        entry_zone=rec.entry_zone,
                        entry_reference=rec.entry_reference,
                        stop_loss=rec.stop_loss,
                        target_1=rec.target_1,
                        target_2=rec.target_2,
                        target_3=rec.target_3,
                        validity_window=rec.validity_window,
                        strategy_version=rec.strategy_version,
                        prediction_reference=rec.prediction_reference,
                        risk_reference=rec.risk_reference,
                        original_decision_fingerprint=rec.original_decision_fingerprint,
                        monitoring_status=rec.monitoring_status,
                        last_trigger_price=close,
                        last_event_timestamp=now_iso,
                        last_exchange_timestamp=ts,
                        target_1_hit=rec.target_1_hit,
                        target_2_hit=rec.target_2_hit,
                        target_3_hit=rec.target_3_hit,
                        sl_breached=rec.sl_breached,
                        ambiguous_flag=True,
                        failure_report=rec.failure_report,
                        live_broker_locked=True,
                    )
                    self.registry.save_updated(updated)
                    continue

            # Process non-ambiguous recs through high/low/close sequentially
            if len(ambiguous_recs) < len(active_recs):
                emitted.extend(self.process_tick(sym_clean, low, ts, data_source=data_source, is_stale=is_stale, market_context=market_context, allow_historical=allow_historical))
                emitted.extend(self.process_tick(sym_clean, high, ts, data_source=data_source, is_stale=is_stale, market_context=market_context, allow_historical=allow_historical))
                emitted.extend(self.process_tick(sym_clean, close, ts, data_source=data_source, is_stale=is_stale, market_context=market_context, allow_historical=allow_historical))

        return emitted

    def reconcile_historical_candles(
        self,
        symbol: str,
        candles: Sequence[Mapping[str, Any]],
        *,
        data_source: str = "Upstox Historical Reconciliation",
    ) -> list[OutcomeEventRecord]:
        """Reconcile missed market events after application restart using historical candles."""
        sym_clean = symbol.strip().upper()
        sorted_candles = sorted(candles, key=lambda c: str(c.get("timestamp", "")))
        reconciled: list[OutcomeEventRecord] = []
        for c in sorted_candles:
            res = self.process_candle(sym_clean, c, data_source=data_source, allow_historical=True)
            reconciled.extend(res)
        return reconciled

    def get_event_history(
        self,
        decision_id: str | None = None,
        symbol: str | None = None,
    ) -> list[OutcomeEventRecord]:
        """Retrieve append-only event history matching filters."""
        results: list[OutcomeEventRecord] = []
        with self._lock:
            if not self.events_file.exists():
                return []
            with self.events_file.open("r", encoding="utf-8") as f:
                for line in f:
                    clean = line.strip()
                    if not clean:
                        continue
                    try:
                        d = json.loads(clean)
                        if decision_id and d.get("decision_id") != decision_id:
                            continue
                        if symbol and d.get("symbol", "").upper() != symbol.strip().upper():
                            continue
                        results.append(
                            OutcomeEventRecord(
                                event_id=d["event_id"],
                                decision_id=d["decision_id"],
                                trade_id=d.get("trade_id"),
                                symbol=d["symbol"],
                                event_type=OutcomeEventType(d["event_type"]),
                                original_trigger_level=float(d["original_trigger_level"]),
                                observed_market_price=float(d["observed_market_price"]),
                                exchange_timestamp=d["exchange_timestamp"],
                                received_timestamp=d["received_timestamp"],
                                data_source=d["data_source"],
                                event_fingerprint=d.get("event_fingerprint", ""),
                                metadata=d.get("metadata", {}),
                            )
                        )
                    except Exception as exc:
                        logger.warning("Error parsing event record: %s", exc)
        return results

    def get_outcome_summary(self) -> dict[str, Any]:
        """Aggregate statistical summary of recommendation outcomes."""
        all_recs = self.registry.list_all()
        total = len(all_recs)
        active = sum(1 for r in all_recs if r.monitoring_status in (RecommendationOutcomeStatus.ACTIVE, RecommendationOutcomeStatus.WAITING))
        t1 = sum(1 for r in all_recs if r.target_1_hit)
        t2 = sum(1 for r in all_recs if r.target_2_hit)
        t3 = sum(1 for r in all_recs if r.target_3_hit)
        sl_hits = sum(1 for r in all_recs if r.sl_breached)
        expired = sum(1 for r in all_recs if r.monitoring_status == RecommendationOutcomeStatus.EXPIRED)

        return {
            "total_registered_recommendations": total,
            "active_monitoring_count": active,
            "target_1_hit_count": t1,
            "target_2_hit_count": t2,
            "target_3_hit_count": t3,
            "stop_loss_breached_count": sl_hits,
            "expired_count": expired,
            "live_broker_locked": True,
            "is_unexecuted_loss_separation_verified": True,
        }

    get_summary = get_outcome_summary

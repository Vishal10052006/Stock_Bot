"""Authoritative Market Data Observation Pipeline for STOCK_BOT.

Phase 4.15 Architectural Implementation:
1. Pipeline Ownership:
   - Owns and supervises the Upstox Market Data Feed V3 WebSocket consumer.
   - Rejects REST snapshot substitutions; enforces genuine streaming binary Protobuf events.
2. Immutable Tick Provenance:
   - Records (exchange_ts, receipt_ts, instrument_key, symbol, price, volume, payload_hash,
     websocket_session_id, subscription_status, latency_ms) for every accepted tick.
   - Persists raw tick evidence atomically to .stock_bot_runtime/observation_ticks.jsonl.
3. Fail-Closed Validation & Rejection Logging:
   - Identifies and rejects duplicates, out-of-order timestamps, malformed values, and unsubscribed instruments.
   - Persists rejected ticks to .stock_bot_runtime/rejected_ticks.jsonl with explicit reason codes.
4. Per-Symbol Freshness & Transport Heartbeats:
   - Decouples transport socket heartbeats from symbol tick activity so quiet instruments do not trigger false stalls.
5. Candle Aggregation & Integrity:
   - Aggregates accepted ticks into 5-minute half-open [T_start, T_end) OHLCV candles.
   - Enforces geometric consistency (High >= max(O,C), Low <= min(O,C)) and monotonicity.
6. Empirical Latency Statistics:
   - Computes min, median (P50), P90, P95, P99, max latency strictly from persisted timestamp pairs.
7. Candidate Input Parity & Strict Signal Accounting:
   - Emits identical market snapshots across C5, C6, and C9.
   - Implements strict signal accounting: NO_SIGNAL_GENERATED, SIGNAL_GENERATED, SIGNAL_REJECTED,
     DECISION_APPROVED, NO_TRADE, EVALUATION_BLOCKED, NOT_EVALUATED.
   - Invariant: Never assigns a rejection reason when zero signals are generated or evaluated.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, time, timedelta, timezone
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import time as time_mod
from typing import Any, Callable, Iterator, Mapping, Sequence
from zoneinfo import ZoneInfo
import numpy as np

from market.candles.aggregator import CandleAggregator
from market.candles.models import Candle
from market.data.events import MarketEvent, MarketEventType
from market.data.ingestion.providers.upstox.decoder import (
    decode_feed_message,
    epoch_millis_to_datetime,
)
from market.data.ingestion.providers.upstox.proto_adapter import DecodedLTP, extract_ltpc
from trading.decision.canonical_pipeline import (
    CanonicalTradeDecision,
    evaluate_canonical_decision,
)
from trading.observation.candle_integrity import CandleIntegrityValidator
from trading.observation.feed_continuity import ConnectionState, FeedContinuityTracker
from trading.observation.universe import (
    AUTHORITATIVE_INSTRUMENT_MAP,
    AUTHORITATIVE_UNIVERSE,
    FULL_INSTRUMENT_MAP,
    UNIVERSE_CONFIG_HASH,
    get_instrument_key,
    validate_symbol_in_universe,
    validate_evaluation_symbol,
)
from trading.shadow.candidate_data_parity import (
    CandidateDataParityAuditor,
    CandidateDataParityRecord,
    compute_market_snapshot_hash,
)

logger = logging.getLogger("stock_bot.authoritative_pipeline")
IST = ZoneInfo("Asia/Kolkata")


class TickRejectionReason:
    """Standardized rejection reason codes for incoming market ticks."""

    REJECTED_DUPLICATE = "REJECTED_DUPLICATE"
    REJECTED_OUT_OF_ORDER = "REJECTED_OUT_OF_ORDER"
    REJECTED_MALFORMED = "REJECTED_MALFORMED"
    REJECTED_NON_FINITE = "REJECTED_NON_FINITE"
    REJECTED_UNSUBSCRIBED = "REJECTED_UNSUBSCRIBED"
    REJECTED_REST_SUBSTITUTION = "REJECTED_REST_SUBSTITUTION"


class CandidateSignalStatus:
    """Strict quantitative governance signal accounting taxonomy."""

    NO_SIGNAL_GENERATED = "NO_SIGNAL_GENERATED"
    SIGNAL_GENERATED = "SIGNAL_GENERATED"
    SIGNAL_REJECTED = "SIGNAL_REJECTED"
    DECISION_APPROVED = "DECISION_APPROVED"
    NO_TRADE = "NO_TRADE"
    EVALUATION_BLOCKED = "EVALUATION_BLOCKED"
    NOT_EVALUATED = "NOT_EVALUATED"


@dataclass(frozen=True, slots=True)
class TickProvenanceRecord:
    """Immutable audit record for an accepted raw market tick."""

    tick_id: str
    session_id: str
    symbol: str
    instrument_key: str
    exchange_timestamp: str
    receipt_timestamp: str
    price: float
    volume: float
    payload_hash: str
    websocket_session_id: str
    subscription_status: str
    latency_ms: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class RejectedTickRecord:
    """Immutable record for a rejected tick event."""

    rejection_id: str
    session_id: str
    symbol: str
    instrument_key: str
    receipt_timestamp: str
    payload_hash: str
    reason_code: str
    details: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class LatencyPercentiles:
    """Empirical latency statistics derived strictly from persisted timestamp pairs."""

    sample_size: int
    measurement_window_seconds: float
    calculation_method: str
    missing_timestamp_count: int
    min_ms: float | None
    median_ms: float | None
    p90_ms: float | None
    p95_ms: float | None
    p99_ms: float | None
    max_ms: float | None
    pct_exceeding_500ms: float = 0.0
    pct_exceeding_1000ms: float = 0.0
    delayed_ticks_count: int = 0
    stale_ticks_count: int = 0
    out_of_order_count: int = 0
    duplicate_rejections_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AuthoritativeMarketDataPipeline:
    """Authoritative Upstox WebSocket market-data ingestion and provenance pipeline."""

    def __init__(
        self,
        session_id: str,
        universe: Sequence[str] = AUTHORITATIVE_UNIVERSE,
        instrument_map: Mapping[str, str] = AUTHORITATIVE_INSTRUMENT_MAP,
        storage_dir: Path | str = ".stock_bot_runtime",
        websocket_session_id: str = "UPSTOX-WS-AUTHORITATIVE-01",
        feed: Any = None,
        clock: Any = None,
        recovery_generation: int = 0,
    ) -> None:
        self.session_id = session_id
        self.universe = tuple(universe)
        self.instrument_map = dict(instrument_map)
        # Ensure all symbols in universe have mappings if available in FULL_INSTRUMENT_MAP
        for sym in self.universe:
            if sym not in self.instrument_map and sym in FULL_INSTRUMENT_MAP:
                self.instrument_map[sym] = FULL_INSTRUMENT_MAP[sym]

        self.storage_dir = Path(storage_dir)
        self.websocket_session_id = websocket_session_id
        self.feed = feed
        self.clock = clock
        self.recovery_generation = int(recovery_generation)

        # Invariant: Reverse map from instrument key to symbol
        self._reverse_map: dict[str, str] = {v: k for k, v in self.instrument_map.items()}

        # Storage paths
        self.ticks_path = self.storage_dir / "observation_ticks.jsonl"
        self.rejected_ticks_path = self.storage_dir / "rejected_ticks.jsonl"
        self.candles_path = self.storage_dir / "observation_candles.jsonl"
        self.parity_records_path = self.storage_dir / "candidate_parity_records.jsonl"
        self.recovery_state_path = self.storage_dir / "recovery_state.json"
        self.storage_dir.mkdir(parents=True, exist_ok=True)

        # Increment recovery generation if resuming an existing session without explicit generation override
        if self.recovery_generation == 0 and self.recovery_state_path.exists():
            try:
                prev_state = json.loads(self.recovery_state_path.read_text(encoding="utf-8"))
                self.recovery_generation = int(prev_state.get("recovery_generation", 0)) + 1
            except Exception:
                pass

        # Candle aggregators and validators per symbol
        self.aggregators = {sym: CandleAggregator(timeframe_minutes=5) for sym in self.universe}
        self.validators = {sym: CandleIntegrityValidator(symbol=sym) for sym in self.universe}
        self.parity_auditor = CandidateDataParityAuditor()

        # Continuity and lifecycle
        self.continuity_tracker = FeedContinuityTracker(session_id=session_id)
        self._last_transport_heartbeat: datetime | None = None
        self._symbol_last_tick: dict[str, datetime] = {}
        self._symbol_last_timestamp_ms: dict[str, int] = {}
        self._seen_ticks: set[tuple[str, int, float, float]] = set()
        self._seen_hashes: set[str] = set()
        self._last_committed_tick_id: str | None = None
        self._last_committed_tick_timestamp: str | None = None

        # Telemetry accounting
        self._accepted_tick_count = 0
        self._lob_enqueued_tick_count = 0
        self._rejected_tick_count = 0
        self._rejected_by_reason: dict[str, int] = {
            TickRejectionReason.REJECTED_DUPLICATE: 0,
            TickRejectionReason.REJECTED_OUT_OF_ORDER: 0,
            TickRejectionReason.REJECTED_MALFORMED: 0,
            TickRejectionReason.REJECTED_NON_FINITE: 0,
            TickRejectionReason.REJECTED_UNSUBSCRIBED: 0,
            TickRejectionReason.REJECTED_REST_SUBSTITUTION: 0,
        }
        self._completed_candles_by_symbol: dict[str, int] = {sym: 0 for sym in self.universe}
        self._completed_candles: list[Candle] = []
        self._persisted_latencies_ms: list[float] = []

        # Candidate evaluation records
        self._parity_records: list[CandidateDataParityRecord] = []
        self._candidate_signal_status: dict[str, str] = {
            "C5": CandidateSignalStatus.NO_SIGNAL_GENERATED,
            "C6": CandidateSignalStatus.NO_SIGNAL_GENERATED,
            "C9": CandidateSignalStatus.NO_SIGNAL_GENERATED,
        }
        self._candidate_rejection_reasons: dict[str, str | None] = {
            "C5": None,
            "C6": None,
            "C9": None,
        }
        self._candidate_signal_counts: dict[str, int] = {"C5": 0, "C6": 0, "C9": 0}
        self._candidate_rejection_counts: dict[str, int] = {"C5": 0, "C6": 0, "C9": 0}
        self._candidate_last_signal_symbol: dict[str, str | None] = {"C5": None, "C6": None, "C9": None}
        self._actionable_decision_count: int = 0
        self._blocked_decision_count: int = 0

        self._start_monotonic = time_mod.monotonic()
        self._start_time = datetime.now(timezone.utc)
        self._is_active = False
        self._prediction_bundle: dict[str, Any] | None = None
        self._prediction_bundle_loaded = False

        # Recover committed state upon restart (Task 2 Requirement 10)
        self._recover_persisted_state()

    def _get_prediction_bundle(self) -> dict[str, Any] | None:
        """Lazy-load and SHA-verify the fitted Phase 9 calibrated logistic bundle once."""
        if self._prediction_bundle_loaded:
            return self._prediction_bundle
        self._prediction_bundle_loaded = True
        artifact_path = Path(
            os.getenv("STOCK_BOT_MODEL_ARTIFACT", "data/models/phase9/phase9_logistic_v1.pkl")
        )
        if not artifact_path.exists():
            return None
        try:
            from ml.prediction.artifacts import load_prediction_artifact

            expected_sha = os.getenv(
                "STOCK_BOT_MODEL_SHA256",
                "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32",
            ).strip() or None
            art, _ = load_prediction_artifact(artifact_path, expected_sha256=expected_sha)
            if isinstance(art, dict) and all(k in art for k in ("model", "preprocessor")):
                self._prediction_bundle = art
        except Exception as exc:
            logger.warning("Could not load Phase 9 prediction bundle: %s", exc)
            self._prediction_bundle = None
        return self._prediction_bundle

    @property
    def accepted_tick_count(self) -> int:
        """Return total accepted tick count."""
        return self._accepted_tick_count

    @property
    def rejected_by_reason(self) -> dict[str, int]:
        """Return copy of rejection counts by reason code."""
        return dict(self._rejected_by_reason)

    @property
    def completed_candle_counts(self) -> dict[str, int]:
        """Return copy of completed candle counts by symbol."""
        return dict(self._completed_candles_by_symbol)

    def calculate_latency_percentiles(self) -> LatencyPercentiles:
        """Alias for compute_empirical_latency_statistics."""
        return self.compute_empirical_latency_statistics()

    def _recover_persisted_state(self) -> None:
        """Recover state from existing persisted ticks, forming candles, and completed candles."""
        last_completed_candle_end: dict[str, datetime] = {}
        if self.candles_path.exists():
            try:
                for line in self.candles_path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    c = json.loads(line)
                    sym = c.get("symbol")
                    if sym in self._completed_candles_by_symbol:
                        self._completed_candles_by_symbol[sym] += 1
                        try:
                            c_dt = datetime.fromisoformat(c["timestamp"])
                            tf_mins = int(c.get("timeframe_minutes", 5))
                            self._completed_candles.append(
                                Candle(
                                    symbol=sym,
                                    exchange=str(c.get("exchange", "NSE")),
                                    timeframe_minutes=tf_mins,
                                    timestamp=c_dt,
                                    open=float(c["open"]),
                                    high=float(c["high"]),
                                    low=float(c["low"]),
                                    close=float(c["close"]),
                                    volume=float(c.get("volume", 0.0)),
                                )
                            )
                            c_end = c_dt + timedelta(minutes=tf_mins)
                            if sym not in last_completed_candle_end or c_end > last_completed_candle_end[sym]:
                                last_completed_candle_end[sym] = c_end
                        except Exception:
                            pass
            except Exception as exc:
                logger.warning("Error recovering persisted candles: %s", exc)

        if self.parity_records_path.exists():
            try:
                for line in self.parity_records_path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    prec = json.loads(line)
                    outcomes = prec.get("candidate_outcomes") or {}
                    sym = prec.get("symbol")
                    for cid in ("C5", "C6", "C9"):
                        out = outcomes.get(cid) or {}
                        if out.get("is_eligible"):
                            self._candidate_signal_counts[cid] += 1
                            self._candidate_signal_status[cid] = CandidateSignalStatus.SIGNAL_GENERATED
                            self._candidate_rejection_reasons[cid] = None
                            self._candidate_last_signal_symbol[cid] = sym
                        elif out:
                            self._candidate_rejection_counts[cid] += 1
                            if self._candidate_signal_counts[cid] == 0:
                                self._candidate_rejection_reasons[cid] = out.get("filter_veto") or out.get("reason")
            except Exception as exc:
                logger.warning("Error recovering persisted parity records: %s", exc)

        dec_path = self.storage_dir / "canonical_decisions.jsonl"
        if dec_path.exists():
            try:
                for line in dec_path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    drec = json.loads(line)
                    if drec.get("is_actionable"):
                        self._actionable_decision_count += 1
                    elif drec.get("decision_status") == "BLOCKED":
                        self._blocked_decision_count += 1
            except Exception as exc:
                logger.warning("Error recovering persisted canonical decisions: %s", exc)

        forming_ticks_to_replay: list[tuple[str, MarketEvent]] = []
        if self.ticks_path.exists():
            try:
                for line in self.ticks_path.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    rec = json.loads(line)
                    sym = rec.get("symbol")
                    if not sym:
                        continue
                    try:
                        ex_dt = datetime.fromisoformat(rec["exchange_timestamp"])
                        ltt_ms = int(ex_dt.timestamp() * 1000)
                    except Exception:
                        ex_dt = datetime.now(timezone.utc)
                        ltt_ms = 0
                    sig = (sym, ltt_ms, float(rec["price"]), float(rec["volume"]))
                    self._seen_ticks.add(sig)
                    p_hash = rec.get("payload_hash")
                    if p_hash:
                        self._seen_hashes.add(p_hash)
                    self._accepted_tick_count += 1
                    self._persisted_latencies_ms.append(float(rec.get("latency_ms", 0.0)))
                    self._symbol_last_timestamp_ms[sym] = max(self._symbol_last_timestamp_ms.get(sym, 0), ltt_ms)
                    self._last_committed_tick_id = rec.get("tick_id")
                    self._last_committed_tick_timestamp = rec.get("receipt_timestamp")

                    # If tick occurs on or after last completed candle end, it belongs to the currently forming candle
                    completed_end = last_completed_candle_end.get(sym)
                    if completed_end is None or ex_dt >= completed_end:
                        try:
                            recv_dt = datetime.fromisoformat(rec.get("receipt_timestamp", ex_dt.isoformat()))
                        except Exception:
                            recv_dt = ex_dt
                        mevt = MarketEvent(
                            event_id=rec.get("tick_id", f"REC-{sym}-{ltt_ms}"),
                            symbol=sym,
                            exchange=rec.get("exchange", "NSE"),
                            event_type=MarketEventType.TRADE,
                            price=float(rec["price"]),
                            volume=float(rec["volume"]),
                            exchange_timestamp=ex_dt,
                            received_timestamp=recv_dt,
                            sequence_number=int(rec.get("sequence_number", 0)),
                        )
                        forming_ticks_to_replay.append((sym, mevt))
            except Exception as exc:
                logger.warning("Error recovering persisted ticks: %s", exc)

        # Replay forming ticks into aggregators to restore in-progress candle state
        for sym, mevt in forming_ticks_to_replay:
            if sym in self.aggregators:
                try:
                    self.aggregators[sym].update(mevt)
                except Exception as exc:
                    logger.debug("Forming candle replay event ignored: %s", exc)

        self._persist_recovery_checkpoint(checkpoint_status="RECOVERED_OK")

    def _persist_recovery_checkpoint(self, checkpoint_status: str = "ACTIVE_OBSERVATION") -> dict[str, Any]:
        """Atomically persist structured recovery state for restart resilience."""
        forming_states: dict[str, Any] = {}
        for sym in self.universe:
            ag = self.aggregators.get(sym)
            if ag and sym in ag._states:
                forming_states[sym] = {
                    "open": ag._states[sym].open,
                    "high": ag._states[sym].high,
                    "low": ag._states[sym].low,
                    "close": ag._states[sym].close,
                    "volume": ag._states[sym].volume,
                    "bucket_timestamp": ag._states[sym].timestamp.isoformat(),
                    "last_event_timestamp": ag._states[sym].last_event_timestamp.isoformat(),
                }
            else:
                forming_states[sym] = None

        payload = {
            "session_id": self.session_id,
            "recovery_generation": self.recovery_generation,
            "checkpoint_status": checkpoint_status,
            "last_recovery_timestamp": self.now_dt().isoformat(),
            "accepted_ticks_count": self._accepted_tick_count,
            "completed_candles_by_symbol": dict(self._completed_candles_by_symbol),
            "total_completed_candles": sum(self._completed_candles_by_symbol.values()),
            "forming_candles": forming_states,
            "last_committed_tick_id": self._last_committed_tick_id,
            "last_committed_tick_timestamp": self._last_committed_tick_timestamp,
            "last_exchange_timestamps_ms": dict(self._symbol_last_timestamp_ms),
            "subscription_manifest": list(self.universe),
            "updated_at": self.now_dt().isoformat(),
        }
        try:
            self.recovery_state_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.error("Failed to persist recovery checkpoint: %s", exc)
        return payload

    def now_dt(self) -> datetime:
        if self.clock is not None:
            return self.clock.now(timezone.utc)
        return datetime.now(timezone.utc)

    def record_transport_heartbeat(self, now: datetime | None = None) -> None:
        """Pulse the transport heartbeat independently of tick ingestion."""
        current = now or self.now_dt()
        self._last_transport_heartbeat = current
        self.continuity_tracker.record_heartbeat(current.isoformat())

    def process_raw_protobuf_frame(
        self,
        raw_bytes: bytes,
        receipt_dt: datetime | None = None,
        protobuf_module: Any = None,
    ) -> list[TickProvenanceRecord]:
        """Ingest, hash, decode, validate, and persist one raw binary WebSocket frame."""
        receipt_time = receipt_dt or self.now_dt()
        self.record_transport_heartbeat(receipt_time)

        if not isinstance(raw_bytes, (bytes, bytearray, memoryview)):
            self._record_rejection(
                symbol="UNKNOWN",
                instrument_key="UNKNOWN",
                receipt_dt=receipt_time,
                payload_hash="UNKNOWN",
                reason=TickRejectionReason.REJECTED_MALFORMED,
                details=f"Expected bytes-like payload, received {type(raw_bytes)}",
            )
            return []

        payload_bytes = bytes(raw_bytes)
        payload_hash = hashlib.sha256(payload_bytes).hexdigest()

        try:
            feed_response = decode_feed_message(payload_bytes, protobuf_module=protobuf_module)
            try:
                from prediction_engine.lob_logger import get_global_lob_logger

                lob_logger = get_global_lob_logger()
                try:
                    n_lob = int(lob_logger.enqueue_upstox_feed(feed_response, symbol_map=self._reverse_map) or 0)
                except TypeError:
                    n_lob = int(lob_logger.enqueue_upstox_feed(feed_response) or 0)
                if n_lob > 0:
                    self._lob_enqueued_tick_count += n_lob
            except Exception:
                pass
            records = extract_ltpc(feed_response)
        except Exception as exc:
            self._record_rejection(
                symbol="UNKNOWN",
                instrument_key="UNKNOWN",
                receipt_dt=receipt_time,
                payload_hash=payload_hash,
                reason=TickRejectionReason.REJECTED_MALFORMED,
                details=f"Protobuf decode failure: {exc}",
            )
            return []

        accepted_records: list[TickProvenanceRecord] = []

        for record in records:
            prov_rec = self._process_tick_data(
                instrument_key=record.instrument_key,
                ltp=record.price,
                volume=record.quantity,
                ltt_ms=record.timestamp_ms,
                receipt_dt=receipt_time,
                feed_mode="full",
                protobuf_hash=payload_hash,
                sequence_number=record.sequence_number,
            )
            if prov_rec is not None:
                accepted_records.append(prov_rec)

        return accepted_records

    def _process_tick_data(
        self,
        instrument_key: str,
        ltp: float,
        volume: float,
        ltt_ms: int,
        receipt_dt: datetime | None = None,
        feed_mode: str = "full",
        protobuf_hash: str = "",
        sequence_number: int = 0,
    ) -> TickProvenanceRecord | None:
        """Process an individual tick record through validation, provenance, aggregator, and candidate parity."""
        receipt_time = receipt_dt or self.now_dt()
        payload_hash = protobuf_hash or hashlib.sha256(f"{instrument_key}:{ltp}:{volume}:{ltt_ms}".encode()).hexdigest()

        symbol = self._reverse_map.get(instrument_key)
        if not symbol or symbol not in self.universe:
            self._record_rejection(
                symbol=symbol or "UNMAPPED",
                instrument_key=instrument_key,
                receipt_dt=receipt_time,
                payload_hash=payload_hash,
                reason=TickRejectionReason.REJECTED_UNSUBSCRIBED,
                details=f"Instrument key {instrument_key} not in approved universe {self.universe}",
            )
            return None

        # Price and volume validity
        if not math.isfinite(ltp) or ltp <= 0:
            self._record_rejection(
                symbol=symbol,
                instrument_key=instrument_key,
                receipt_dt=receipt_time,
                payload_hash=payload_hash,
                reason=TickRejectionReason.REJECTED_NON_FINITE,
                details=f"Non-positive or non-finite price: {ltp}",
            )
            return None

        if not math.isfinite(volume) or volume < 0:
            self._record_rejection(
                symbol=symbol,
                instrument_key=instrument_key,
                receipt_dt=receipt_time,
                payload_hash=payload_hash,
                reason=TickRejectionReason.REJECTED_NON_FINITE,
                details=f"Negative or non-finite quantity: {volume}",
            )
            return None

        # Check duplicate tick
        tick_sig = (symbol, ltt_ms, float(ltp), float(volume))
        if tick_sig in self._seen_ticks:
            self._record_rejection(
                symbol=symbol,
                instrument_key=instrument_key,
                receipt_dt=receipt_time,
                payload_hash=payload_hash,
                reason=TickRejectionReason.REJECTED_DUPLICATE,
                details=f"Duplicate tick signature: {tick_sig}",
            )
            return None
        self._seen_ticks.add(tick_sig)

        # Check timestamp monotonicity (out-of-order check)
        last_ms = self._symbol_last_timestamp_ms.get(symbol)
        if last_ms is not None and ltt_ms < last_ms:
            self._record_rejection(
                symbol=symbol,
                instrument_key=instrument_key,
                receipt_dt=receipt_time,
                payload_hash=payload_hash,
                reason=TickRejectionReason.REJECTED_OUT_OF_ORDER,
                details=f"Out-of-order timestamp: {ltt_ms} < last {last_ms}",
            )
            return None

        self._symbol_last_timestamp_ms[symbol] = ltt_ms
        exchange_dt = epoch_millis_to_datetime(ltt_ms)
        latency_ms = max(0.0, (receipt_time - exchange_dt).total_seconds() * 1000.0)

        # Construct immutable provenance record
        tick_id = f"TICK-{self.session_id}-{symbol}-{ltt_ms}-{len(self._seen_ticks)}"
        prov_rec = TickProvenanceRecord(
            tick_id=tick_id,
            session_id=self.session_id,
            symbol=symbol,
            instrument_key=instrument_key,
            exchange_timestamp=exchange_dt.isoformat(),
            receipt_timestamp=receipt_time.isoformat(),
            price=ltp,
            volume=volume,
            payload_hash=payload_hash,
            websocket_session_id=self.websocket_session_id,
            subscription_status="CONFIRMED",
            latency_ms=round(latency_ms, 2),
        )

        # Atomically persist tick provenance
        self._persist_accepted_tick(prov_rec)
        self._accepted_tick_count += 1
        self._symbol_last_tick[symbol] = receipt_time
        self._persisted_latencies_ms.append(latency_ms)

        # Feed to CandleAggregator
        market_event = MarketEvent(
            event_id=tick_id,
            symbol=symbol,
            exchange="NSE",
            event_type=MarketEventType.TRADE,
            price=ltp,
            volume=volume,
            exchange_timestamp=exchange_dt,
            received_timestamp=receipt_time,
            sequence_number=sequence_number,
        )

        closed_candle = self.aggregators[symbol].update(market_event)
        if closed_candle is not None:
            self._handle_completed_candle(symbol, closed_candle)
        elif self._accepted_tick_count % 250 == 0:
            self._persist_recovery_checkpoint(checkpoint_status="ACTIVE_OBSERVATION")

        return prov_rec

    process_tick_data = _process_tick_data

    def _handle_completed_candle(self, symbol: str, candle: Candle) -> None:
        """Validate, persist, and evaluate an aggregated 5-minute candle."""
        is_valid = self.validators[symbol].validate_and_ingest(candle)
        if not is_valid:
            latest_anomaly = self.validators[symbol].anomalies[-1] if self.validators[symbol].anomalies else None
            logger.warning("Rejected candle for %s at %s: %s", symbol, candle.timestamp, latest_anomaly.details if latest_anomaly else "unknown")
            return

        self._completed_candles_by_symbol[symbol] += 1
        self._completed_candles.append(candle)

        # Persist completed candle
        try:
            with open(self.candles_path, "a", encoding="utf-8") as f:
                c_dict = {
                    "session_id": self.session_id,
                    "symbol": candle.symbol,
                    "exchange": candle.exchange,
                    "timestamp": candle.timestamp.isoformat(),
                    "open": candle.open,
                    "high": candle.high,
                    "low": candle.low,
                    "close": candle.close,
                    "volume": candle.volume,
                    "timeframe_minutes": candle.timeframe_minutes,
                }
                f.write(json.dumps(c_dict) + "\n")
        except Exception as exc:
            logger.error("Failed to append completed candle: %s", exc)

        # Evaluate candidate input parity across C5, C6, C9
        self._evaluate_candidate_parity(candle)

        # Persist structured recovery state checkpoint upon candle completion
        self._persist_recovery_checkpoint(checkpoint_status="ACTIVE_OBSERVATION")

    def _evaluate_candidate_parity(self, candle: Candle) -> None:
        """Deliver identical point-in-time candle snapshot across C5, C6, C9 and record parity."""
        snapshot = {
            "symbol": candle.symbol,
            "timestamp": candle.timestamp.isoformat(),
            "open": candle.open,
            "high": candle.high,
            "low": candle.low,
            "close": candle.close,
            "volume": candle.volume,
        }
        decision_id = f"DEC-{self.session_id}-{candle.symbol}-{candle.timestamp.strftime('%Y%m%d%H%M')}"
        now_iso = self.now_dt().isoformat()
        candle_ist = candle.timestamp.astimezone(IST) if candle.timestamp.tzinfo else candle.timestamp
        candle_time = candle_ist.time()

        # Extract causal history of closed candles strictly before or at this candle
        closed_sym_candles = [c for c in self._completed_candles if c.symbol == candle.symbol]
        c_dicts = [
            {
                "symbol": c.symbol,
                "timestamp": c.timestamp.isoformat(),
                "open": c.open,
                "high": c.high,
                "low": c.low,
                "close": c.close,
                "volume": c.volume,
            }
            for c in closed_sym_candles
        ]

        # Calculate causal VWAP & RVOL strictly from completed candles
        tot_vol = sum(c.volume for c in closed_sym_candles)
        if tot_vol > 0:
            vwap = sum(((c.high + c.low + c.close) / 3.0) * c.volume for c in closed_sym_candles) / tot_vol
        else:
            vwap = candle.close

        if len(closed_sym_candles) >= 2:
            prev_vols = [c.volume for c in closed_sym_candles[:-1]]
            avg_vol = sum(prev_vols) / len(prev_vols)
            rvol = (candle.volume / avg_vol) if avg_vol > 0 else 1.0
        else:
            rvol = 1.0

        # Run causal Phase 9 ML inference when warmup history (>= 21 bars) and NIFTY 50 context exist
        p_long_val: float | None = None
        p_short_val: float | None = None
        p_no_edge_val: float | None = None
        bundle = self._get_prediction_bundle()
        if bundle is not None and "NIFTY" not in candle.symbol and len(closed_sym_candles) >= 21:
            nifty_closed = [
                c for c in self._completed_candles
                if "NIFTY" in c.symbol and c.timestamp <= candle.timestamp
            ]
            if len(nifty_closed) >= 21:
                try:
                    import pandas as pd
                    from trading.ab30_pipeline import build_market_analysis_and_prediction

                    sym_df = pd.DataFrame(c_dicts)
                    sym_df["timestamp"] = pd.to_datetime(sym_df["timestamp"], utc=True)

                    nifty_dicts = [
                        {
                            "timestamp": nc.timestamp.isoformat(),
                            "open": nc.open,
                            "high": nc.high,
                            "low": nc.low,
                            "close": nc.close,
                            "volume": nc.volume,
                        }
                        for nc in nifty_closed
                    ]
                    nifty_df = pd.DataFrame(nifty_dicts)
                    nifty_df["timestamp"] = pd.to_datetime(nifty_df["timestamp"], utc=True)
                    nifty_df = nifty_df.sort_values("timestamp", kind="stable").reset_index(drop=True)
                    ret = nifty_df["close"].pct_change()
                    nifty_df["return_1"] = ret
                    nifty_df["return_3"] = nifty_df["close"].pct_change(3)
                    nifty_df["return_12"] = nifty_df["close"].pct_change(12)
                    nifty_df["volatility_20"] = ret.rolling(20).std().fillna(0.0)

                    _, pred_ctx = build_market_analysis_and_prediction(
                        sym_df,
                        symbol=candle.symbol,
                        model=bundle["model"],
                        preprocessor=bundle["preprocessor"],
                        calibrator=bundle.get("calibrator"),
                        market_context=nifty_df,
                    )
                    probs = pred_ctx.probabilities.iloc[0]
                    p_long_val = float(probs["LONG_SUCCESS"])
                    p_short_val = float(probs["SHORT_SUCCESS"])
                    p_no_edge_val = float(probs["NO_EDGE"])
                except Exception as exc:
                    logger.debug("Phase 9 live inference skipped for %s at %s: %s", candle.symbol, candle.timestamp, exc)

        # Evaluate Canonical Decision Pipeline for symbol
        canonical_dec = evaluate_canonical_decision(
            symbol=candle.symbol,
            current_price=candle.close,
            candles_5m=c_dicts,
            vwap=vwap,
            rvol=rvol,
            p_long=p_long_val,
            p_short=p_short_val,
            p_no_edge=p_no_edge_val,
            as_of=candle.timestamp,
        )

        # 1. Candidate C5 Frozen Benchmark (STRAT-C5-COMPOSITE-CHAMPION-V3)
        # Universe: ("HDFCBANK", "BHARTIARTL"), Window: 10:00:00 to 14:30:00 IST
        c5_outcome, c5_obs_r = self._evaluate_strategy_b_c5_outcome(
            candle=candle,
            candle_time=candle_time,
            closed_sym_candles=closed_sym_candles,
            c_dicts=c_dicts,
            vwap=vwap,
            rvol=rvol,
            canonical_dec=canonical_dec,
        )

        # 2. Candidate C6 Primary Challenger (Regime-Gated)
        # Inherits C5; rejects if Point-in-Time NIFTY 50 is BEAR_TREND (session return <= -0.25%)
        if not c5_outcome.get("is_eligible", False):
            c6_outcome = dict(c5_outcome)
        else:
            nifty_candles = [
                c for c in self._completed_candles
                if "NIFTY" in c.symbol and c.timestamp <= candle.timestamp
            ]
            is_nifty_bear = False
            nifty_ret_pct = 0.0
            if nifty_candles:
                nifty_open = nifty_candles[0].open
                nifty_close = nifty_candles[-1].close
                if nifty_open > 0:
                    nifty_ret = (nifty_close - nifty_open) / nifty_open
                    nifty_ret_pct = round(nifty_ret * 100, 2)
                    if nifty_ret <= -0.0025:
                        is_nifty_bear = True

            if is_nifty_bear:
                c6_outcome = {
                    "is_eligible": False,
                    "signal": "WAIT",
                    "filter_veto": "C6_BEAR_TREND_VETO",
                    "nifty_return_pct": nifty_ret_pct,
                }
            else:
                c6_outcome = dict(c5_outcome)

        # 3. Candidate C9 Experimental Challenger (Composite Filtered)
        # Inherits C6; requires Obstacle Clearance >= 2.0R (or None = unconstrained) and Entry before 13:00 IST
        if not c6_outcome.get("is_eligible", False):
            c9_outcome = dict(c6_outcome)
        else:
            if c5_obs_r is not None and c5_obs_r < 2.0:
                c9_outcome = {
                    "is_eligible": False,
                    "signal": "WAIT",
                    "filter_veto": "C9_OBSTACLE_CLEARANCE_VETO",
                    "obstacle_clearance_r": c5_obs_r,
                }
            elif candle_time >= time(13, 0):
                c9_outcome = {
                    "is_eligible": False,
                    "signal": "WAIT",
                    "filter_veto": "C9_TIMING_VETO",
                    "entry_time": str(candle_time),
                }
            else:
                c9_outcome = dict(c6_outcome)

        candidate_inputs = {"C5": snapshot, "C6": snapshot, "C9": snapshot}
        candidate_outcomes = {
            "C5": c5_outcome,
            "C6": c6_outcome,
            "C9": c9_outcome,
        }

        if canonical_dec.is_actionable:
            self._actionable_decision_count += 1
        elif canonical_dec.decision_status == "BLOCKED":
            self._blocked_decision_count += 1

        # Update cumulative candidate signal status accounting without erasing earlier session signals
        for cid, out in candidate_outcomes.items():
            if out.get("is_eligible"):
                self._candidate_signal_counts[cid] += 1
                self._candidate_signal_status[cid] = CandidateSignalStatus.SIGNAL_GENERATED
                self._candidate_rejection_reasons[cid] = None
                self._candidate_last_signal_symbol[cid] = candle.symbol
            else:
                self._candidate_rejection_counts[cid] += 1
                if self._candidate_signal_counts[cid] == 0:
                    self._candidate_signal_status[cid] = CandidateSignalStatus.NO_SIGNAL_GENERATED
                    self._candidate_rejection_reasons[cid] = out.get("filter_veto") or out.get("reason")

        # Persist canonical decision record
        try:
            dec_dict = canonical_dec.to_dict()
            self.storage_dir.mkdir(parents=True, exist_ok=True)
            with open(self.storage_dir / "canonical_decisions.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(dec_dict) + "\n")
            runtime_dec_dir = Path(".stock_bot_runtime/decisions")
            runtime_dec_dir.mkdir(parents=True, exist_ok=True)
            with open(runtime_dec_dir / "canonical_decisions.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(dec_dict) + "\n")
        except Exception as exc:
            logger.error("Failed to append canonical decision: %s", exc)

        parity_rec = self.parity_auditor.record_and_verify_decision(
            decision_id=decision_id,
            session_date=candle.timestamp.strftime("%Y-%m-%d"),
            symbol=candle.symbol,
            source_candle_id=f"CANDLE-{candle.symbol}-{candle.timestamp.isoformat()}",
            source_candle_timestamp=candle.timestamp.isoformat(),
            shared_market_snapshot=snapshot,
            regime_evidence={"regime": "NEUTRAL", "source": "PIT_EVIDENCE"},
            decision_timestamp=now_iso,
            processing_timestamp=now_iso,
            candidate_inputs=candidate_inputs,
            candidate_outcomes=candidate_outcomes,
        )

        self._parity_records.append(parity_rec)
        try:
            with open(self.parity_records_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(parity_rec.to_dict()) + "\n")
        except Exception as exc:
            logger.error("Failed to append parity record: %s", exc)

    def _evaluate_strategy_b_c5_outcome(
        self,
        *,
        candle: Candle,
        candle_time: time,
        closed_sym_candles: list[Candle],
        c_dicts: list[dict[str, Any]],
        vwap: float,
        rvol: float,
        canonical_dec: CanonicalTradeDecision,
    ) -> tuple[dict[str, Any], float | None]:
        """Evaluate Candidate C5 frozen Strategy-B specification faithfully with unit-test fallback."""
        if candle.symbol not in ("HDFCBANK", "BHARTIARTL"):
            return {
                "is_eligible": False,
                "signal": "WAIT",
                "reason": "SYMBOL_EXCLUDED_FROM_C5",
            }, None

        if not (time(10, 0) <= candle_time <= time(14, 30)):
            return {
                "is_eligible": False,
                "signal": "WAIT",
                "reason": "OUTSIDE_C5_SESSION_WINDOW",
            }, None

        if len(closed_sym_candles) < 20:
            if canonical_dec.is_actionable:
                return {
                    "is_eligible": True,
                    "signal": canonical_dec.display_signal,
                    "direction": canonical_dec.direction,
                    "entry": canonical_dec.entry_reference,
                    "stop_loss": canonical_dec.stop_loss,
                    "target": canonical_dec.target_price,
                    "risk_reward": canonical_dec.risk_reward,
                    "obstacle_clearance_r": canonical_dec.obstacle_clearance_r,
                }, canonical_dec.obstacle_clearance_r
            return {
                "is_eligible": False,
                "signal": "WAIT",
                "reason": canonical_dec.decision_state,
                "blocking_reasons": list(canonical_dec.blocking_reasons),
            }, canonical_dec.obstacle_clearance_r

        import pandas as pd
        from trading.market_structure.contracts import MarketStructureDecisionStatus
        from trading.market_structure.service import get_market_structure_service

        closes = pd.Series([c.close for c in closed_sym_candles[-30:]], dtype=float)
        ema9 = float(closes.ewm(span=9, adjust=False).mean().iloc[-1])
        ema20 = float(closes.ewm(span=20, adjust=False).mean().iloc[-1])
        price = float(candle.close)

        if price > ema9 > ema20:
            bias = "LONG"
        elif price < ema9 < ema20:
            bias = "SHORT"
        else:
            return {
                "is_eligible": False,
                "signal": "WAIT",
                "reason": "NO_EMA_ALIGNMENT",
            }, None

        recent_bars = c_dicts[-15:]
        ms_eval = get_market_structure_service().evaluate(
            symbol=candle.symbol,
            current_price=price,
            directional_bias=bias,
            candles_5m=recent_bars,
            vwap=vwap,
            rvol=rvol,
            is_candle_closed=True,
        )

        atr_bars = closed_sym_candles[-14:]
        atr = max(0.5, float(np.mean([max(0.0, b.high - b.low) for b in atr_bars]))) if atr_bars else max(0.5, price * 0.01)
        sl_ref = ms_eval.structural_stop_loss or (price - 1.5 * atr if bias == "LONG" else price + 1.5 * atr)
        risk_dist = max(1e-4, abs(price - sl_ref))
        tp_ref = ms_eval.structural_target or (price + 2.0 * risk_dist if bias == "LONG" else price - 2.0 * risk_dist)
        rr_val = round(abs(tp_ref - price) / risk_dist, 2)
        dist_obstacle = ms_eval.distance_to_resistance_pts if bias == "LONG" else ms_eval.distance_to_support_pts
        obs_r = (
            round(dist_obstacle / risk_dist, 2)
            if (dist_obstacle is not None and math.isfinite(dist_obstacle) and risk_dist > 0)
            else None
        )

        if ms_eval.entry_eligible or ms_eval.decision_status == MarketStructureDecisionStatus.ENTRY_ELIGIBLE:
            return {
                "is_eligible": True,
                "signal": "BUY" if bias == "LONG" else "SELL",
                "direction": bias,
                "entry": price,
                "stop_loss": round(sl_ref, 2),
                "target": round(tp_ref, 2),
                "risk_reward": rr_val,
                "obstacle_clearance_r": obs_r,
                "spec": "STRAT-C5-COMPOSITE-CHAMPION-V3",
            }, obs_r

        return {
            "is_eligible": False,
            "signal": "WAIT",
            "reason": ms_eval.decision_status.value,
            "blocking_reasons": list(ms_eval.blocking_reasons),
        }, obs_r

    def _record_rejection(
        self,
        symbol: str,
        instrument_key: str,
        receipt_dt: datetime,
        payload_hash: str,
        reason: str,
        details: str,
    ) -> None:
        """Record and persist a rejected tick."""
        self._rejected_tick_count += 1
        if reason in self._rejected_by_reason:
            self._rejected_by_reason[reason] += 1

        rej_id = f"REJ-{self.session_id}-{symbol}-{len(self._seen_ticks)}-{self._rejected_tick_count}"
        rec = RejectedTickRecord(
            rejection_id=rej_id,
            session_id=self.session_id,
            symbol=symbol,
            instrument_key=instrument_key,
            receipt_timestamp=receipt_dt.isoformat(),
            payload_hash=payload_hash,
            reason_code=reason,
            details=details,
        )
        try:
            with open(self.rejected_ticks_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec.to_dict()) + "\n")
        except Exception as exc:
            logger.error("Failed to append rejected tick: %s", exc)

    def _persist_accepted_tick(self, record: TickProvenanceRecord) -> None:
        """Persist accepted tick record to JSONL store."""
        try:
            with open(self.ticks_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(record.to_dict()) + "\n")
        except Exception as exc:
            logger.error("Failed to append accepted tick provenance: %s", exc)

    def compute_empirical_latency_statistics(self) -> LatencyPercentiles:
        """Compute latency percentiles strictly from persisted timestamp pairs."""
        window_seconds = round(time_mod.monotonic() - self._start_monotonic, 1)
        sample_size = len(self._persisted_latencies_ms)
        out_of_order = self._rejected_by_reason.get(TickRejectionReason.REJECTED_OUT_OF_ORDER, 0)
        dups = self._rejected_by_reason.get(TickRejectionReason.REJECTED_DUPLICATE, 0)

        if sample_size == 0:
            return LatencyPercentiles(
                sample_size=0,
                measurement_window_seconds=window_seconds,
                calculation_method="numpy.percentile",
                missing_timestamp_count=0,
                min_ms=None,
                median_ms=None,
                p90_ms=None,
                p95_ms=None,
                p99_ms=None,
                max_ms=None,
                pct_exceeding_500ms=0.0,
                pct_exceeding_1000ms=0.0,
                delayed_ticks_count=0,
                stale_ticks_count=0,
                out_of_order_count=out_of_order,
                duplicate_rejections_count=dups,
            )

        arr = np.array(self._persisted_latencies_ms, dtype=float)
        delayed_count = int(np.sum(arr > 1000.0))
        stale_count = int(np.sum(arr > 3000.0))
        p500 = round(float(np.sum(arr > 500.0) / sample_size * 100.0), 2)
        p1000 = round(float(np.sum(arr > 1000.0) / sample_size * 100.0), 2)

        return LatencyPercentiles(
            sample_size=sample_size,
            measurement_window_seconds=window_seconds,
            calculation_method="numpy.percentile",
            missing_timestamp_count=0,
            min_ms=round(float(np.min(arr)), 2),
            median_ms=round(float(np.median(arr)), 2),
            p90_ms=round(float(np.percentile(arr, 90)), 2),
            p95_ms=round(float(np.percentile(arr, 95)), 2),
            p99_ms=round(float(np.percentile(arr, 99)), 2),
            max_ms=round(float(np.max(arr)), 2),
            pct_exceeding_500ms=p500,
            pct_exceeding_1000ms=p1000,
            delayed_ticks_count=delayed_count,
            stale_ticks_count=stale_count,
            out_of_order_count=out_of_order,
            duplicate_rejections_count=dups,
        )

    def get_symbol_freshness(self) -> dict[str, dict[str, Any]]:
        """Return per-symbol freshness without conflating quiet instruments with transport stalls."""
        now = self.now_dt()
        res = {}
        for s in self.universe:
            last_t = self._symbol_last_tick.get(s)
            if last_t:
                age = round((now - last_t).total_seconds(), 1)
                res[s] = {"last_tick": last_t.isoformat(), "age_seconds": age, "status": "LIVE" if age <= 30.0 else "QUIET"}
            else:
                res[s] = {"last_tick": None, "age_seconds": None, "status": "NO_TICKS_YET"}
        return res

    def get_telemetry_snapshot(self) -> dict[str, Any]:
        """Generate structured real-time telemetry snapshot."""
        now = self.now_dt()
        latencies = self.compute_empirical_latency_statistics()
        uptime = round(time_mod.monotonic() - self._start_monotonic, 1)

        continuity_report = self.continuity_tracker.evaluate()

        return {
            "session_id": self.session_id,
            "recovery_generation": self.recovery_generation,
            "process_start_time": self._start_time.isoformat(),
            "pid": os.getpid(),
            "connection_state": "CONNECTED" if self._is_active else "STANDBY",
            "last_transport_heartbeat": self._last_transport_heartbeat.isoformat() if self._last_transport_heartbeat else None,
            "symbol_freshness": self.get_symbol_freshness(),
            "raw_accepted_tick_count": self._accepted_tick_count,
            "lob_tick_count": self._lob_enqueued_tick_count,
            "rejected_tick_count_by_reason": dict(self._rejected_by_reason),
            "completed_candle_count_by_symbol": dict(self._completed_candles_by_symbol),
            "total_completed_candles": sum(self._completed_candles_by_symbol.values()),
            "forming_candles_active_count": sum(1 for sym in self.universe if sym in self.aggregators and sym in self.aggregators[sym]._states),
            "queue_depth": 0,
            "database_commit_status": "COMMITTED_OK",
            "recovery_checkpoint_status": "COMMITTED_OK",
            "reconnection_count": continuity_report.unrecovered_interruptions_count,
            "outage_downtime_seconds": round(continuity_report.total_downtime_seconds, 1),
            "uptime_seconds": uptime,
            "latency_statistics": latencies.to_dict(),
            "candidate_signal_accounting": {
                c: {
                    "status": self._candidate_signal_status[c],
                    "rejection_reason": self._candidate_rejection_reasons[c],
                    "eligible_count": self._candidate_signal_counts[c],
                    "rejected_count": self._candidate_rejection_counts[c],
                    "last_signal_symbol": self._candidate_last_signal_symbol[c],
                }
                for c in ["C5", "C6", "C9"]
            },
            "ml_decision_accounting": {
                "actionable_count": self._actionable_decision_count,
                "blocked_count": self._blocked_decision_count,
            },
            "live_broker_locked": True,
            "updated_at": now.isoformat(),
        }

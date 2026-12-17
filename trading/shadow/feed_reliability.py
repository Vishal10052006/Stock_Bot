"""Market Feed Reliability & Latency Audit Engine.

Audits and enforces:
1. Timestamp Triad:
   - Exchange Event Timestamp (t_exchange)
   - Local Feed Receipt Timestamp (t_receipt)
   - Strategy Processing Timestamp (t_process)
2. Latency Metrics:
   - Receipt Latency (t_receipt - t_exchange)
   - Processing Latency (t_process - t_receipt)
   - End-to-End Latency (t_process - t_exchange)
   - Distribution reporting: Median, p95, p99, Maximum.
3. Anomaly Detection:
   - Missing updates / Sequence gaps
   - Duplicate updates
   - Out-of-order updates (negative delta t_exchange)
   - Reconnection events
   - Feed outages (sustained loss of updates during market hours)
   - Candle completion delay (t_completion - interval_end)
   - Five-minute candle OHLCV consistency
4. Stale-Feed Gating:
   - Configurable latency and staleness thresholds.
   - Hard execution block: Any stale or corrupted feed prevents an invalid decision
     from counting as a valid prospective observation.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any, Mapping, Sequence
import numpy as np
import pandas as pd

logger = logging.getLogger("FeedReliabilityAuditor")


@dataclass(frozen=True, slots=True)
class StaleFeedConfig:
    """Configurable thresholds for market feed health."""

    max_stale_seconds: float = 30.0
    max_end_to_end_latency_ms: float = 10000.0  # 10.0 seconds
    max_receipt_latency_ms: float = 8000.0      # 8.0 seconds
    max_candle_completion_delay_seconds: float = 15.0
    max_clock_skew_seconds: float = 5.0


@dataclass(frozen=True, slots=True)
class FeedTickTelemetry:
    """Audit record for a single market data update tick."""

    symbol: str
    exchange_timestamp: str  # ISO 8601
    receipt_timestamp: str   # ISO 8601
    processing_timestamp: str  # ISO 8601
    price: float
    volume: float
    sequence_id: int | None = None
    feed_mode: str = "WEBSOCKET_STREAM"
    reconnection_event: bool = False
    is_forming: bool = True
    instrument_key: str = ""
    raw_payload_hash: str = ""
    websocket_session_id: str = ""
    data_source_classification: str = "LIVE_UPSTOX_V3_STREAM"
    subscription_acknowledged: bool = True

    @property
    def receipt_latency_ms(self) -> float:
        t_ex = pd.to_datetime(self.exchange_timestamp)
        t_rc = pd.to_datetime(self.receipt_timestamp)
        return float((t_rc - t_ex).total_seconds() * 1000.0)

    @property
    def processing_latency_ms(self) -> float:
        t_rc = pd.to_datetime(self.receipt_timestamp)
        t_pr = pd.to_datetime(self.processing_timestamp)
        return float((t_pr - t_rc).total_seconds() * 1000.0)

    @property
    def end_to_end_latency_ms(self) -> float:
        t_ex = pd.to_datetime(self.exchange_timestamp)
        t_pr = pd.to_datetime(self.processing_timestamp)
        return float((t_pr - t_ex).total_seconds() * 1000.0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "instrument_key": self.instrument_key,
            "exchange_timestamp": self.exchange_timestamp,
            "receipt_timestamp": self.receipt_timestamp,
            "processing_timestamp": self.processing_timestamp,
            "price": self.price,
            "volume": self.volume,
            "sequence_id": self.sequence_id,
            "feed_mode": self.feed_mode,
            "raw_payload_hash": self.raw_payload_hash,
            "websocket_session_id": self.websocket_session_id,
            "data_source_classification": self.data_source_classification,
            "subscription_acknowledged": self.subscription_acknowledged,
            "reconnection_event": self.reconnection_event,
            "is_forming": self.is_forming,
            "receipt_latency_ms": round(self.receipt_latency_ms, 2),
            "processing_latency_ms": round(self.processing_latency_ms, 2),
            "end_to_end_latency_ms": round(self.end_to_end_latency_ms, 2),
        }


@dataclass(frozen=True, slots=True)
class CandleFormationTelemetry:
    """Telemetry tracking the completion and delivery of a 5-minute candle."""

    symbol: str
    interval_start: str
    interval_end: str
    candle_completion_timestamp: str
    open: float
    high: float
    low: float
    close: float
    volume: float

    @property
    def completion_delay_seconds(self) -> float:
        t_end = pd.to_datetime(self.interval_end)
        t_comp = pd.to_datetime(self.candle_completion_timestamp)
        return float((t_comp - t_end).total_seconds())

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "interval_start": self.interval_start,
            "interval_end": self.interval_end,
            "candle_completion_timestamp": self.candle_completion_timestamp,
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
            "completion_delay_seconds": round(self.completion_delay_seconds, 3),
        }


@dataclass(frozen=True, slots=True)
class FeedQualityReport:
    """Comprehensive statistical report of feed reliability and latency."""

    total_ticks: int
    end_to_end_latency_ms: Mapping[str, float]
    receipt_latency_ms: Mapping[str, float]
    processing_latency_ms: Mapping[str, float]
    missing_updates_count: int
    duplicate_updates_count: int
    out_of_order_count: int
    reconnection_events_count: int
    feed_outages_count: int
    candle_completion_delay_seconds: Mapping[str, float]
    candle_consistency_violations: int
    is_feed_healthy: bool
    incidents: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_ticks": self.total_ticks,
            "end_to_end_latency_ms": dict(self.end_to_end_latency_ms),
            "receipt_latency_ms": dict(self.receipt_latency_ms),
            "processing_latency_ms": dict(self.processing_latency_ms),
            "missing_updates_count": self.missing_updates_count,
            "duplicate_updates_count": self.duplicate_updates_count,
            "out_of_order_count": self.out_of_order_count,
            "reconnection_events_count": self.reconnection_events_count,
            "feed_outages_count": self.feed_outages_count,
            "candle_completion_delay_seconds": dict(self.candle_completion_delay_seconds),
            "candle_consistency_violations": self.candle_consistency_violations,
            "is_feed_healthy": self.is_feed_healthy,
            "incidents": list(self.incidents),
        }


class FeedReliabilityAuditor:
    """Audits market data feeds, checks latency SLA, and enforces stale-feed gating."""

    def __init__(self, config: StaleFeedConfig | None = None) -> None:
        self.config = config or StaleFeedConfig()

    @staticmethod
    def _compute_distribution_stats(values: Sequence[float]) -> dict[str, float]:
        if not values:
            return {
                "median": 0.0,
                "p95": 0.0,
                "p99": 0.0,
                "max": 0.0,
                "min": 0.0,
                "mean": 0.0,
            }
        arr = np.array(values, dtype=float)
        return {
            "median": round(float(np.median(arr)), 2),
            "p95": round(float(np.percentile(arr, 95)), 2),
            "p99": round(float(np.percentile(arr, 99)), 2),
            "max": round(float(np.max(arr)), 2),
            "min": round(float(np.min(arr)), 2),
            "mean": round(float(np.mean(arr)), 2),
        }

    def audit_tick_stream(
        self,
        ticks: Sequence[FeedTickTelemetry],
        candles: Sequence[CandleFormationTelemetry] | None = None,
    ) -> FeedQualityReport:
        """Analyze a stream of ticks and optional candle completions for latency and anomalies."""
        incidents: list[str] = []

        if not ticks:
            return FeedQualityReport(
                total_ticks=0,
                end_to_end_latency_ms=self._compute_distribution_stats([]),
                receipt_latency_ms=self._compute_distribution_stats([]),
                processing_latency_ms=self._compute_distribution_stats([]),
                missing_updates_count=0,
                duplicate_updates_count=0,
                out_of_order_count=0,
                reconnection_events_count=0,
                feed_outages_count=0,
                candle_completion_delay_seconds=self._compute_distribution_stats([]),
                candle_consistency_violations=0,
                is_feed_healthy=False,
                incidents=("No tick telemetry provided.",),
            )

        e2e_latencies = [t.end_to_end_latency_ms for t in ticks]
        rc_latencies = [t.receipt_latency_ms for t in ticks]
        pr_latencies = [t.processing_latency_ms for t in ticks]

        duplicates = 0
        out_of_order = 0
        reconnections = 0
        missing_updates = 0
        feed_outages = 0

        # Group by symbol to audit chronological integrity per instrument
        by_symbol: dict[str, list[FeedTickTelemetry]] = {}
        for t in ticks:
            by_symbol.setdefault(t.symbol, []).append(t)

        for sym, sym_ticks in by_symbol.items():
            prev_ex_dt = None
            prev_seq = None

            for t in sym_ticks:
                ex_dt = pd.to_datetime(t.exchange_timestamp)

                if t.reconnection_event:
                    reconnections += 1

                # Check out-of-order
                if prev_ex_dt is not None:
                    delta_sec = (ex_dt - prev_ex_dt).total_seconds()
                    if delta_sec < 0:
                        out_of_order += 1
                        incidents.append(
                            f"[{sym}] Out-of-order tick: {t.exchange_timestamp} preceded previous {prev_ex_dt.isoformat()}"
                        )
                    elif delta_sec == 0 and prev_seq is not None and t.sequence_id == prev_seq:
                        duplicates += 1
                        incidents.append(f"[{sym}] Duplicate tick at {t.exchange_timestamp} (seq {t.sequence_id})")
                    elif ex_dt.date() == prev_ex_dt.date() and delta_sec > 300.0:  # Gap > 5 minutes within same session
                        feed_outages += 1
                        incidents.append(f"[{sym}] Feed outage detected: {delta_sec:.1f}s gap ending at {t.exchange_timestamp}")

                # Check sequence gap
                if prev_seq is not None and t.sequence_id is not None:
                    if t.sequence_id > prev_seq + 1:
                        gap = t.sequence_id - (prev_seq + 1)
                        missing_updates += gap
                        incidents.append(f"[{sym}] Sequence gap of {gap} update(s) between seq {prev_seq} and {t.sequence_id}")

                prev_ex_dt = ex_dt
                if t.sequence_id is not None:
                    prev_seq = t.sequence_id

        # Audit candle completion delays and consistency
        candle_delays: list[float] = []
        consistency_violations = 0

        if candles:
            for c in candles:
                delay = c.completion_delay_seconds
                candle_delays.append(delay)
                if delay > self.config.max_candle_completion_delay_seconds:
                    incidents.append(
                        f"[{c.symbol}] Candle completion delay {delay:.2f}s exceeds limit {self.config.max_candle_completion_delay_seconds}s"
                    )

                # OHLC consistency
                if (c.high < c.open) or (c.high < c.close) or (c.high < c.low) or (c.low > c.open) or (c.low > c.close) or (c.volume < 0):
                    consistency_violations += 1
                    incidents.append(f"[{c.symbol}] OHLCV consistency violation in candle ending {c.interval_end}")

        e2e_stats = self._compute_distribution_stats(e2e_latencies)
        rc_stats = self._compute_distribution_stats(rc_latencies)
        pr_stats = self._compute_distribution_stats(pr_latencies)
        candle_stats = self._compute_distribution_stats(candle_delays)

        # Health gate
        is_healthy = (
            duplicates == 0
            and out_of_order == 0
            and feed_outages == 0
            and consistency_violations == 0
            and e2e_stats["p99"] <= self.config.max_end_to_end_latency_ms
        )

        return FeedQualityReport(
            total_ticks=len(ticks),
            end_to_end_latency_ms=e2e_stats,
            receipt_latency_ms=rc_stats,
            processing_latency_ms=pr_stats,
            missing_updates_count=missing_updates,
            duplicate_updates_count=duplicates,
            out_of_order_count=out_of_order,
            reconnection_events_count=reconnections,
            feed_outages_count=feed_outages,
            candle_completion_delay_seconds=candle_stats,
            candle_consistency_violations=consistency_violations,
            is_feed_healthy=is_healthy,
            incidents=tuple(incidents),
        )

    def evaluate_decision_staleness(
        self,
        tick: FeedTickTelemetry,
        reference_time: str | None = None,
    ) -> tuple[bool, list[str]]:
        """Evaluate whether an incoming tick is eligible for decision making.

        Returns (is_eligible, failure_reasons).
        If ineligible, trading decisions must be blocked from valid prospective observation.
        """
        reasons: list[str] = []
        now_dt = pd.to_datetime(reference_time) if reference_time else pd.to_datetime(datetime.now(timezone.utc))
        ex_dt = pd.to_datetime(tick.exchange_timestamp)

        # 1. End-to-end latency check
        e2e_ms = tick.end_to_end_latency_ms
        if e2e_ms > self.config.max_end_to_end_latency_ms:
            reasons.append(
                f"Tick end-to-end latency {e2e_ms:.1f}ms exceeds maximum threshold {self.config.max_end_to_end_latency_ms:.1f}ms"
            )

        # 2. Staleness vs wall-clock
        stale_sec = (now_dt - ex_dt).total_seconds()
        if stale_sec > self.config.max_stale_seconds:
            reasons.append(
                f"Tick age {stale_sec:.1f}s exceeds stale-feed threshold {self.config.max_stale_seconds:.1f}s"
            )

        # 3. Negative latency (future exchange timestamp / severe clock skew)
        if e2e_ms < -1000.0:  # tolerate minor 1s skew
            reasons.append(
                f"Severe forward clock skew detected: exchange timestamp is {abs(e2e_ms):.1f}ms in the future"
            )

        is_eligible = len(reasons) == 0
        return is_eligible, reasons

    def load_telemetry_from_json(self, json_path: Path | str) -> list[FeedTickTelemetry]:
        """Load empirical telemetry records from existing JSON log files."""
        p = Path(json_path)
        if not p.exists():
            return []
        data = json.loads(p.read_text(encoding="utf-8"))
        ticks: list[FeedTickTelemetry] = []
        for d in data:
            # Handle Upstox REST_SNAPSHOT / WEBSOCKET schema
            ex_ts = d.get("exchange_timestamp") or d.get("candle_time")
            rc_ts = d.get("received_timestamp")
            pr_ts = d.get("response_timestamp") or rc_ts

            if ex_ts and rc_ts and pr_ts:
                ticks.append(
                    FeedTickTelemetry(
                        symbol=d.get("symbol", "UNKNOWN"),
                        exchange_timestamp=ex_ts,
                        receipt_timestamp=rc_ts,
                        processing_timestamp=pr_ts,
                        price=float(d.get("price", 0.0)),
                        volume=float(d.get("volume", 0.0)),
                        sequence_id=d.get("cycle"),
                        feed_mode=d.get("feed_mode", "REST_SNAPSHOT"),
                        reconnection_event=False,
                        is_forming=d.get("is_forming", True),
                    )
                )
        return ticks

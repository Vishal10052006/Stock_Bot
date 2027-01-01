"""Market Data Candle Integrity & Validation Subsystem.

Phase 2B Architectural Implementation for Controlled Observation.
Provides deterministic, fail-closed validation for 5-minute equity candles:
1. Symbol and instrument identity validation.
2. Candle interval and timeframe validation.
3. Strict OHLCV consistency checks (high >= max(open, close), low <= min(open, close)).
4. Duplicate candle rejection (identical symbol, timestamp, and OHLCV).
5. Conflicting candle detection (same symbol and timestamp, but differing OHLCV).
6. Missing interval gap detection across exchange trading hours without fabricating candles.
7. Out-of-order candle arrival detection.
8. Late-arriving event handling without silent state mutation.
9. Session boundary enforcement (09:15–15:30 IST regular market hours).
10. Raw event preservation for auditability.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, time, timedelta
from enum import Enum
import math
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

from market.candles.models import Candle


IST = ZoneInfo("Asia/Kolkata")
REGULAR_MARKET_START = time(9, 15)
REGULAR_MARKET_END = time(15, 30)


class CandleAnomalyType(str, Enum):
    """Categorical classification of candle data anomalies."""

    INVALID_OHLCV = "INVALID_OHLCV"
    INVALID_TIMEFRAME = "INVALID_TIMEFRAME"
    DUPLICATE_CANDLE = "DUPLICATE_CANDLE"
    CONFLICTING_CANDLE = "CONFLICTING_CANDLE"
    OUT_OF_ORDER = "OUT_OF_ORDER"
    OUTSIDE_SESSION = "OUTSIDE_SESSION"
    MISSING_INTERVAL = "MISSING_INTERVAL"
    LATE_ARRIVAL = "LATE_ARRIVAL"


@dataclass(frozen=True, slots=True)
class CandleAnomalyRecord:
    """Immutable audit record for a detected candle defect or conflict."""

    anomaly_type: CandleAnomalyType
    symbol: str
    candle_timestamp: str
    detection_timestamp: str
    details: str
    raw_payload: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "anomaly_type": self.anomaly_type.value,
            "symbol": self.symbol,
            "candle_timestamp": self.candle_timestamp,
            "detection_timestamp": self.detection_timestamp,
            "details": self.details,
            "raw_payload": dict(self.raw_payload),
        }


@dataclass(frozen=True, slots=True)
class CandleIntegrityReport:
    """Summary of candle stream validation for an instrument or session."""

    symbol: str
    timeframe_minutes: int
    total_candles_processed: int
    valid_candles_count: int
    rejected_candles_count: int
    duplicates_count: int
    conflicts_count: int
    out_of_order_count: int
    missing_intervals_count: int
    completeness_pct: float
    anomalies: tuple[CandleAnomalyRecord, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "timeframe_minutes": self.timeframe_minutes,
            "total_candles_processed": self.total_candles_processed,
            "valid_candles_count": self.valid_candles_count,
            "rejected_candles_count": self.rejected_candles_count,
            "duplicates_count": self.duplicates_count,
            "conflicts_count": self.conflicts_count,
            "out_of_order_count": self.out_of_order_count,
            "missing_intervals_count": self.missing_intervals_count,
            "completeness_pct": round(self.completeness_pct, 2),
            "anomalies_count": len(self.anomalies),
            "anomalies": [a.as_dict() for a in self.anomalies],
        }


class CandleIntegrityValidator:
    """Deterministic validator maintaining historical candle ledger per symbol."""

    def __init__(
        self,
        symbol: str,
        *,
        timeframe_minutes: int = 5,
        session_start: time = REGULAR_MARKET_START,
        session_end: time = REGULAR_MARKET_END,
        timezone: ZoneInfo = IST,
    ) -> None:
        self.symbol = symbol.strip().upper()
        self.timeframe_minutes = timeframe_minutes
        self.session_start = session_start
        self.session_end = session_end
        self.timezone = timezone

        self._valid_candles: dict[datetime, Candle] = {}
        self._anomalies: list[CandleAnomalyRecord] = []
        self._total_processed = 0
        self._duplicates = 0
        self._conflicts = 0
        self._out_of_order = 0
        self._last_timestamp: datetime | None = None

    @property
    def valid_candles(self) -> Sequence[Candle]:
        return [self._valid_candles[k] for k in sorted(self._valid_candles.keys())]

    @property
    def anomalies(self) -> Sequence[CandleAnomalyRecord]:
        return tuple(self._anomalies)

    def validate_and_ingest(self, candle: Candle) -> bool:
        """Validate candle and add to ledger if valid and non-conflicting.

        Returns True if accepted as valid, False if rejected.
        """
        self._total_processed += 1
        now_iso = datetime.now(self.timezone).isoformat()

        # 1. Identity validation
        if candle.symbol.strip().upper() != self.symbol:
            self._anomalies.append(
                CandleAnomalyRecord(
                    anomaly_type=CandleAnomalyType.INVALID_OHLCV,
                    symbol=candle.symbol,
                    candle_timestamp=candle.timestamp.isoformat(),
                    detection_timestamp=now_iso,
                    details=f"Symbol mismatch: expected {self.symbol}, got {candle.symbol}",
                    raw_payload={"open": candle.open, "high": candle.high, "low": candle.low, "close": candle.close},
                )
            )
            return False

        # 2. Timeframe validation
        if candle.timeframe_minutes != self.timeframe_minutes:
            self._anomalies.append(
                CandleAnomalyRecord(
                    anomaly_type=CandleAnomalyType.INVALID_TIMEFRAME,
                    symbol=self.symbol,
                    candle_timestamp=candle.timestamp.isoformat(),
                    detection_timestamp=now_iso,
                    details=f"Timeframe mismatch: expected {self.timeframe_minutes}m, got {candle.timeframe_minutes}m",
                    raw_payload={"timeframe_minutes": candle.timeframe_minutes},
                )
            )
            return False

        # 3. OHLCV consistency
        if (
            candle.high < max(candle.open, candle.close)
            or candle.low > min(candle.open, candle.close)
            or candle.low > candle.high
            or not (math.isfinite(candle.open) and math.isfinite(candle.high) and math.isfinite(candle.low) and math.isfinite(candle.close))
            or candle.open <= 0 or candle.high <= 0 or candle.low <= 0 or candle.close <= 0
            or candle.volume < 0
        ):
            self._anomalies.append(
                CandleAnomalyRecord(
                    anomaly_type=CandleAnomalyType.INVALID_OHLCV,
                    symbol=self.symbol,
                    candle_timestamp=candle.timestamp.isoformat(),
                    detection_timestamp=now_iso,
                    details="OHLCV values violated geometric consistency or finiteness",
                    raw_payload={"open": candle.open, "high": candle.high, "low": candle.low, "close": candle.close, "volume": candle.volume},
                )
            )
            return False

        # 4. Session boundary validation
        candle_ist = candle.timestamp.astimezone(self.timezone)
        candle_time = candle_ist.time()
        if candle_time < self.session_start or candle_time >= self.session_end:
            self._anomalies.append(
                CandleAnomalyRecord(
                    anomaly_type=CandleAnomalyType.OUTSIDE_SESSION,
                    symbol=self.symbol,
                    candle_timestamp=candle.timestamp.isoformat(),
                    detection_timestamp=now_iso,
                    details=f"Candle timestamp {candle_time} is outside market hours ({self.session_start}–{self.session_end})",
                    raw_payload={"time": str(candle_time)},
                )
            )
            return False

        # 5. Duplicate and Conflicting Detection
        ts = candle.timestamp
        if ts in self._valid_candles:
            existing = self._valid_candles[ts]
            # Exact duplicate check
            if (
                math.isclose(existing.open, candle.open, rel_tol=1e-5)
                and math.isclose(existing.high, candle.high, rel_tol=1e-5)
                and math.isclose(existing.low, candle.low, rel_tol=1e-5)
                and math.isclose(existing.close, candle.close, rel_tol=1e-5)
                and math.isclose(existing.volume, candle.volume, rel_tol=1e-5)
            ):
                self._duplicates += 1
                self._anomalies.append(
                    CandleAnomalyRecord(
                        anomaly_type=CandleAnomalyType.DUPLICATE_CANDLE,
                        symbol=self.symbol,
                        candle_timestamp=ts.isoformat(),
                        detection_timestamp=now_iso,
                        details="Exact duplicate candle received; rejected without state mutation",
                        raw_payload={"open": candle.open, "high": candle.high, "low": candle.low, "close": candle.close},
                    )
                )
                return False
            else:
                # Conflicting candle (same timestamp, differing values)
                self._conflicts += 1
                self._anomalies.append(
                    CandleAnomalyRecord(
                        anomaly_type=CandleAnomalyType.CONFLICTING_CANDLE,
                        symbol=self.symbol,
                        candle_timestamp=ts.isoformat(),
                        detection_timestamp=now_iso,
                        details=(
                            f"Conflicting candle values for same bucket: "
                            f"existing O={existing.open}/C={existing.close} vs new O={candle.open}/C={candle.close}"
                        ),
                        raw_payload={
                            "existing": {"open": existing.open, "high": existing.high, "low": existing.low, "close": existing.close},
                            "conflicting": {"open": candle.open, "high": candle.high, "low": candle.low, "close": candle.close},
                        },
                    )
                )
                # Fail-closed: Never silently overwrite conflicting market data
                return False

        # 6. Out-of-order check
        if self._last_timestamp is not None and ts < self._last_timestamp:
            self._out_of_order += 1
            self._anomalies.append(
                CandleAnomalyRecord(
                    anomaly_type=CandleAnomalyType.OUT_OF_ORDER,
                    symbol=self.symbol,
                    candle_timestamp=ts.isoformat(),
                    detection_timestamp=now_iso,
                    details=f"Out-of-order candle arrival: arrived after {self._last_timestamp.isoformat()}",
                    raw_payload={"timestamp": ts.isoformat()},
                )
            )
            # Accept into historical bucket dictionary, but do not advance _last_timestamp
            self._valid_candles[ts] = candle
            return True

        self._valid_candles[ts] = candle
        self._last_timestamp = ts
        return True

    def detect_missing_session_intervals(
        self,
        session_date: datetime,
        *,
        expected_bars: int = 75,
    ) -> Sequence[CandleAnomalyRecord]:
        """Detect all missing 5-minute candle intervals across a regular session.

        Does NOT fabricate candles. Emits explicit CandleAnomalyRecord entries.
        """
        missing_records: list[CandleAnomalyRecord] = []
        now_iso = datetime.now(self.timezone).isoformat()

        # Build expected grid for the session date
        start_dt = datetime.combine(session_date.date(), self.session_start, tzinfo=self.timezone)
        delta = timedelta(minutes=self.timeframe_minutes)

        for i in range(expected_bars):
            bucket_ts = start_dt + (i * delta)
            # Check if bucket exists in _valid_candles (accounting for tz)
            matched = False
            for c_ts in self._valid_candles.keys():
                if abs((c_ts.astimezone(self.timezone) - bucket_ts).total_seconds()) < 1.0:
                    matched = True
                    break
            if not matched:
                rec = CandleAnomalyRecord(
                    anomaly_type=CandleAnomalyType.MISSING_INTERVAL,
                    symbol=self.symbol,
                    candle_timestamp=bucket_ts.isoformat(),
                    detection_timestamp=now_iso,
                    details=f"Missing expected {self.timeframe_minutes}m candle interval #{i + 1}/{expected_bars} at {bucket_ts.time()}",
                    raw_payload={"bucket_index": i, "bucket_timestamp": bucket_ts.isoformat()},
                )
                missing_records.append(rec)
                self._anomalies.append(rec)

        return tuple(missing_records)

    def generate_report(self, expected_bars: int = 75) -> CandleIntegrityReport:
        """Synthesize integrity report for the instrument."""
        valid_cnt = len(self._valid_candles)
        missing_cnt = max(0, expected_bars - valid_cnt)
        completeness = (valid_cnt / expected_bars) * 100.0 if expected_bars > 0 else 0.0

        return CandleIntegrityReport(
            symbol=self.symbol,
            timeframe_minutes=self.timeframe_minutes,
            total_candles_processed=self._total_processed,
            valid_candles_count=valid_cnt,
            rejected_candles_count=self._total_processed - valid_cnt,
            duplicates_count=self._duplicates,
            conflicts_count=self._conflicts,
            out_of_order_count=self._out_of_order,
            missing_intervals_count=missing_cnt,
            completeness_pct=completeness,
            anomalies=tuple(self._anomalies),
        )


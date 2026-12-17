"""Tests for Market Data Candle Integrity & Validation Subsystem."""

from __future__ import annotations

from datetime import datetime, time, timedelta
import pytest
from zoneinfo import ZoneInfo

from market.candles.models import Candle
from trading.observation.candle_integrity import (
    CandleAnomalyRecord,
    CandleAnomalyType,
    CandleIntegrityReport,
    CandleIntegrityValidator,
    IST,
)


class TestCandleIntegrity:
    def _make_candle(
        self,
        symbol: str = "ITC",
        hour: int = 10,
        minute: int = 0,
        open_: float = 400.0,
        high: float = 405.0,
        low: float = 398.0,
        close: float = 402.0,
        volume: float = 1000.0,
        timeframe_minutes: int = 5,
        day: int = 28,
    ) -> Candle:
        ts = datetime(2026, 10, day, hour, minute, tzinfo=IST)
        return Candle(
            symbol=symbol,
            exchange="NSE",
            timeframe_minutes=timeframe_minutes,
            timestamp=ts,
            open=open_,
            high=high,
            low=low,
            close=close,
            volume=volume,
        )

    def test_valid_candle_ingestion(self) -> None:
        """Valid candle within market hours is accepted."""
        validator = CandleIntegrityValidator("ITC")
        c = self._make_candle("ITC", 10, 0)
        assert validator.validate_and_ingest(c) is True
        assert len(validator.valid_candles) == 1

    def test_symbol_mismatch_rejected(self) -> None:
        """Candle with mismatched symbol is rejected."""
        validator = CandleIntegrityValidator("ITC")
        c = self._make_candle("RELIANCE", 10, 0)
        assert validator.validate_and_ingest(c) is False
        assert len(validator.anomalies) == 1
        assert validator.anomalies[0].anomaly_type == CandleAnomalyType.INVALID_OHLCV

    def test_timeframe_mismatch_rejected(self) -> None:
        """Candle with mismatched timeframe is rejected."""
        validator = CandleIntegrityValidator("ITC", timeframe_minutes=5)
        c = self._make_candle("ITC", 10, 0, timeframe_minutes=15)
        assert validator.validate_and_ingest(c) is False
        assert validator.anomalies[0].anomaly_type == CandleAnomalyType.INVALID_TIMEFRAME

    def test_outside_market_hours_rejected(self) -> None:
        """Candle timestamp before 09:15 or after 15:30 IST is rejected."""
        validator = CandleIntegrityValidator("ITC")
        # 08:30 IST (pre-market)
        c_early = self._make_candle("ITC", 8, 30)
        assert validator.validate_and_ingest(c_early) is False
        assert validator.anomalies[-1].anomaly_type == CandleAnomalyType.OUTSIDE_SESSION

        # 16:00 IST (post-market)
        c_late = self._make_candle("ITC", 16, 0)
        assert validator.validate_and_ingest(c_late) is False
        assert validator.anomalies[-1].anomaly_type == CandleAnomalyType.OUTSIDE_SESSION

    def test_duplicate_candle_rejected(self) -> None:
        """Identical candle is detected and rejected without duplicating in ledger."""
        validator = CandleIntegrityValidator("ITC")
        c = self._make_candle("ITC", 10, 0)
        assert validator.validate_and_ingest(c) is True
        assert validator.validate_and_ingest(c) is False  # Duplicate

        rep = validator.generate_report()
        assert rep.duplicates_count == 1
        assert rep.valid_candles_count == 1

    def test_conflicting_candle_rejected_fail_closed(self) -> None:
        """Conflicting candle values for the same timestamp are rejected without overwriting."""
        validator = CandleIntegrityValidator("ITC")
        c1 = self._make_candle("ITC", 10, 0, open_=400.0, high=405.0, low=398.0, close=402.0)
        c2 = self._make_candle("ITC", 10, 0, open_=410.0, high=420.0, low=408.0, close=415.0)  # Conflict

        assert validator.validate_and_ingest(c1) is True
        assert validator.validate_and_ingest(c2) is False  # Conflicting

        rep = validator.generate_report()
        assert rep.conflicts_count == 1
        assert rep.valid_candles_count == 1
        # Original remains preserved
        assert validator.valid_candles[0].open == 400.0

    def test_out_of_order_candle_handling(self) -> None:
        """Out-of-order candle is recorded and tracked."""
        validator = CandleIntegrityValidator("ITC")
        c2 = self._make_candle("ITC", 10, 15)
        c1 = self._make_candle("ITC", 10, 5)  # Arrives out of order

        assert validator.validate_and_ingest(c2) is True
        assert validator.validate_and_ingest(c1) is True
        assert validator.generate_report().out_of_order_count == 1
        assert len(validator.valid_candles) == 2

    def test_detect_missing_session_intervals(self) -> None:
        """Detect missing intervals across full 75-bar session without fabricating candles."""
        validator = CandleIntegrityValidator("ITC")
        base_dt = datetime(2026, 10, 28, 9, 15, tzinfo=IST)
        # Ingest only first 10 candles
        for i in range(10):
            ts = base_dt + timedelta(minutes=5 * i)
            c = Candle(
                symbol="ITC",
                exchange="NSE",
                timeframe_minutes=5,
                timestamp=ts,
                open=400.0,
                high=405.0,
                low=398.0,
                close=402.0,
                volume=1000.0,
            )
            validator.validate_and_ingest(c)

        session_dt = datetime(2026, 10, 28, 9, 15, tzinfo=IST)
        missing = validator.detect_missing_session_intervals(session_dt, expected_bars=75)
        # Expected 75 - 10 = 65 missing
        assert len(missing) == 65
        assert missing[0].anomaly_type == CandleAnomalyType.MISSING_INTERVAL
        # Valid candles count unchanged
        assert len(validator.valid_candles) == 10

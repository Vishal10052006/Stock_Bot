"""Deterministic unit and integration tests for strict fail-closed market data freshness validation.

Tests verify:
1. LIVE, DELAYED, STALE, UNAVAILABLE, and MARKET_CLOSED states.
2. Exchange session boundaries (active market, pre-market, post-market, weekend, holiday).
3. In-progress forming 5m candles are not penalized as stale.
4. Future timestamps beyond clock skew fail closed.
5. Malformed, missing, naive, or non-positive price data fail closed into UNAVAILABLE.
6. Snapshot generation time cannot falsely classify historical data as LIVE.
7. V1 hard gates fail closed for all non-LIVE freshness results with descriptive reasons.
8. Injection of deterministic test clocks (zero reliance on system wall-clock timing).
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from market.candles.models import Candle
from market.data.historical.nse_calendar import NSETradingCalendar
from market.data.validation import (
    FreshnessResult,
    FreshnessState,
    MarketDataFreshnessValidator,
)
from nse_universe.v1_gates import build_v1_hard_gate_report

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc


# --- Test Helpers & Fixtures ---

def _make_candle(
    start_dt: datetime,
    *,
    symbol: str = "ITC",
    timeframe_minutes: int = 5,
    open_price: float = 260.0,
    close_price: float = 262.0,
    volume: float = 50000.0,
    provenance: str = "UPSTOX_LIVE",
) -> Candle:
    """Create a canonical Candle instance."""
    return Candle(
        symbol=symbol,
        exchange="NSE",
        timeframe_minutes=timeframe_minutes,
        timestamp=start_dt,
        open=open_price,
        high=max(open_price, close_price) + 0.5,
        low=min(open_price, close_price) - 0.5,
        close=close_price,
        volume=volume,
    )


def _make_candidate(price: float = 262.0):
    return SimpleNamespace(
        symbol="ITC",
        instrument_key="NSE_EQ|INE154A01025",
        sector_status="AVAILABLE",
        price=price,
    )


def _make_prediction(timestamp: pd.Timestamp):
    return SimpleNamespace(
        timestamp=timestamp,
        analysis_version="AN-v1",
        feature_version="FV-v1",
        probabilities=pd.DataFrame(
            [{"LONG_SUCCESS": 0.84, "SHORT_SUCCESS": 0.06, "NO_EDGE": 0.10}]
        ),
    )


def _make_strategy(timestamp: pd.Timestamp, entry: float = 262.0, stop: float = 260.5, target: float = 265.9):
    return SimpleNamespace(
        timestamp=timestamp,
        direction=SimpleNamespace(value="LONG"),
        entry_reference=entry,
        stop_reference=stop,
        target_reference=target,
    )


def _make_risk():
    return SimpleNamespace(status=SimpleNamespace(value="APPROVED"))


def _make_decision(timestamp: pd.Timestamp, observed_at: pd.Timestamp):
    return SimpleNamespace(
        prediction=_make_prediction(timestamp),
        risk_context=SimpleNamespace(
            as_of=timestamp - pd.Timedelta(seconds=2),
            max_age_seconds=600.0,
            market_data_valid=True,
            validation_error=lambda *, observed_at, decision_timestamp: None,
            system_ready=True,
            kill_switch_active=False,
        ),
        research_context=SimpleNamespace(as_of=timestamp - pd.Timedelta(minutes=1)),
        market_context=SimpleNamespace(timestamp=timestamp),
        sector_context={"sector": "NIFTY_FMCG"},
        risk_assessment=SimpleNamespace(entry_price=262.0, stop_price=260.5, target_price=265.9),
    )


# ==============================================================================
# 1. Active Market Session Tests (LIVE, DELAYED, STALE, Forming Candles)
# ==============================================================================

class TestActiveMarketSessionFreshness:
    """Test freshness evaluation during regular open NSE trading hours."""

    def test_live_completed_candle_within_threshold(self) -> None:
        """A completed 5m candle evaluated 60s after bucket close is LIVE."""
        validator = MarketDataFreshnessValidator(live_threshold_seconds=300.0)

        # Friday Oct 9, 2026: Bucket 11:25:00 to 11:30:00 IST
        candle_start = datetime(2026, 10, 9, 11, 25, 0, tzinfo=IST)
        candle = _make_candle(candle_start)

        # Evaluated at 11:31:00 IST (60s after 11:30:00 close)
        now_dt = datetime(2026, 10, 9, 11, 31, 0, tzinfo=IST)
        result = validator.evaluate(candle=candle, now=now_dt)

        assert result.state is FreshnessState.LIVE
        assert result.valid is True
        assert result.is_live is True
        assert result.age_seconds == 60.0
        assert "live" in result.reason.lower()
        assert result.session_status == "LIVE_MARKET_OPEN"

    def test_forming_candle_in_progress_is_not_penalized_as_stale(self) -> None:
        """Requirement 4: In-progress candle is not classified as stale during its 5m interval."""
        validator = MarketDataFreshnessValidator(live_threshold_seconds=300.0)

        # Bucket: 11:25:00 to 11:30:00 IST
        candle_start = datetime(2026, 10, 9, 11, 25, 0, tzinfo=IST)
        candle = _make_candle(candle_start)

        # Evaluated at 11:29:45 IST (4m45s into the 5m interval)
        now_dt = datetime(2026, 10, 9, 11, 29, 45, tzinfo=IST)
        result = validator.evaluate(candle=candle, now=now_dt)

        assert result.state is FreshnessState.LIVE
        assert result.valid is True
        assert result.age_seconds == 0.0  # Forming candle active bucket
        assert result.details.get("is_forming") is True

    def test_forming_candle_with_fresh_incoming_event(self) -> None:
        """Incoming tick event timestamp takes precedence and verifies feed liveness."""
        validator = MarketDataFreshnessValidator(live_threshold_seconds=300.0)

        candle_start = datetime(2026, 10, 9, 11, 25, 0, tzinfo=IST)
        candle = _make_candle(candle_start)

        # Evaluated at 11:28:30 IST; latest tick received at 11:28:15 IST (15s age)
        now_dt = datetime(2026, 10, 9, 11, 28, 30, tzinfo=IST)
        event_dt = datetime(2026, 10, 9, 11, 28, 15, tzinfo=IST)

        result = validator.evaluate(
            candle=candle,
            latest_event_timestamp=event_dt,
            now=now_dt,
        )

        assert result.state is FreshnessState.LIVE
        assert result.valid is True
        assert result.age_seconds == 15.0

    def test_delayed_candle_between_live_and_delayed_thresholds(self) -> None:
        """Requirement 2: Data exceeding live threshold but within delayed threshold is DELAYED."""
        validator = MarketDataFreshnessValidator(
            live_threshold_seconds=300.0,  # 5 min
            delayed_threshold_seconds=900.0,  # 15 min
        )

        # Candle closed at 11:30:00 IST
        candle_start = datetime(2026, 10, 9, 11, 25, 0, tzinfo=IST)
        candle = _make_candle(candle_start)

        # Evaluated at 11:38:00 IST (8 minutes / 480s after candle close)
        now_dt = datetime(2026, 10, 9, 11, 38, 0, tzinfo=IST)
        result = validator.evaluate(candle=candle, now=now_dt)

        assert result.state is FreshnessState.DELAYED
        assert result.valid is False
        assert result.is_live is False
        assert result.age_seconds == 480.0
        assert "delayed" in result.reason.lower()

    def test_stale_candle_exceeding_max_permitted_age(self) -> None:
        """Requirement 2: Data exceeding maximum permitted age is STALE."""
        validator = MarketDataFreshnessValidator(
            live_threshold_seconds=300.0,
            delayed_threshold_seconds=900.0,
        )

        # Candle closed at 11:30:00 IST
        candle_start = datetime(2026, 10, 9, 11, 25, 0, tzinfo=IST)
        candle = _make_candle(candle_start)

        # Evaluated at 11:50:00 IST (20 minutes / 1200s after candle close)
        now_dt = datetime(2026, 10, 9, 11, 50, 0, tzinfo=IST)
        result = validator.evaluate(candle=candle, now=now_dt)

        assert result.state is FreshnessState.STALE
        assert result.valid is False
        assert result.age_seconds == 1200.0
        assert "stale" in result.reason.lower()
        assert "1200.0s exceeds maximum permitted age" in result.reason

    def test_stale_candle_from_prior_calendar_day(self) -> None:
        """A candle from a previous day during an active open market session is STALE."""
        validator = MarketDataFreshnessValidator()

        # Yesterday's candle: Thursday Oct 8, 2026 at 15:25:00 IST
        candle_start = datetime(2026, 10, 8, 15, 25, 0, tzinfo=IST)
        candle = _make_candle(candle_start)

        # Evaluated on Friday Oct 9, 2026 at 11:30:00 IST (market open)
        now_dt = datetime(2026, 10, 9, 11, 30, 0, tzinfo=IST)
        result = validator.evaluate(candle=candle, now=now_dt)

        assert result.state is FreshnessState.STALE
        assert result.valid is False
        assert "prior session" in result.reason.lower()

    def test_stale_candle_closed_before_today_market_open(self) -> None:
        """A candle ending before 09:15:00 IST is STALE during regular market hours."""
        validator = MarketDataFreshnessValidator()

        # Pre-market interval: 08:30:00 to 08:35:00 IST
        candle_start = datetime(2026, 10, 9, 8, 30, 0, tzinfo=IST)
        candle = _make_candle(candle_start)

        # Evaluated at 10:00:00 IST
        now_dt = datetime(2026, 10, 9, 10, 0, 0, tzinfo=IST)
        result = validator.evaluate(candle=candle, now=now_dt)

        assert result.state is FreshnessState.STALE
        assert result.valid is False
        assert "market open" in result.reason.lower()

    def test_historical_fallback_provenance_rejected_during_open_market(self) -> None:
        """Requirement 3: Explicit historical fallback provenance cannot be labeled live."""
        validator = MarketDataFreshnessValidator()

        candle_start = datetime(2026, 10, 9, 11, 25, 0, tzinfo=IST)
        candle_dict = {
            "timestamp": candle_start.isoformat(),
            "open": 260.0,
            "high": 262.0,
            "low": 259.0,
            "close": 261.0,
            "provenance": "UPSTOX_HISTORICAL_FALLBACK",
        }

        now_dt = datetime(2026, 10, 9, 11, 28, 0, tzinfo=IST)
        result = validator.evaluate(candle=candle_dict, now=now_dt)

        assert result.state is FreshnessState.STALE
        assert result.valid is False
        assert "historical fallback" in result.reason.lower()


# ==============================================================================
# 2. Market Closed Session Boundary Tests
# ==============================================================================

class TestMarketClosedBoundaries:
    """Test calendar recognition for weekend, holiday, pre-market, and post-market."""

    def test_saturday_is_market_closed_weekend(self) -> None:
        """Saturday observation is classified as MARKET_CLOSED (MARKET_CLOSED_WEEKEND)."""
        validator = MarketDataFreshnessValidator()

        # Saturday Oct 10, 2026 at 13:50:00 IST
        now_dt = datetime(2026, 10, 10, 13, 50, 0, tzinfo=IST)
        # Last valid candle from Friday close 15:25:00 IST
        last_candle = _make_candle(datetime(2026, 10, 9, 15, 25, 0, tzinfo=IST))

        result = validator.evaluate(candle=last_candle, now=now_dt)

        assert result.state is FreshnessState.MARKET_CLOSED
        assert result.valid is False
        assert result.session_status == "MARKET_CLOSED_WEEKEND"
        assert "MARKET_CLOSED_WEEKEND" in result.reason

    def test_sunday_is_market_closed_weekend(self) -> None:
        """Sunday observation is classified as MARKET_CLOSED (MARKET_CLOSED_WEEKEND)."""
        validator = MarketDataFreshnessValidator()

        now_dt = datetime(2026, 10, 11, 10, 0, 0, tzinfo=IST)
        last_candle = _make_candle(datetime(2026, 10, 9, 15, 25, 0, tzinfo=IST))

        result = validator.evaluate(candle=last_candle, now=now_dt)

        assert result.state is FreshnessState.MARKET_CLOSED
        assert result.valid is False
        assert result.session_status == "MARKET_CLOSED_WEEKEND"

    def test_national_holiday_is_market_closed_holiday(self) -> None:
        """Gandhi Jayanti (Oct 2, 2026) is classified as MARKET_CLOSED_HOLIDAY."""
        validator = MarketDataFreshnessValidator()

        # Friday Oct 2, 2026 at 11:30:00 IST
        now_dt = datetime(2026, 10, 2, 11, 30, 0, tzinfo=IST)
        last_candle = _make_candle(datetime(2026, 10, 1, 15, 25, 0, tzinfo=IST))

        result = validator.evaluate(candle=last_candle, now=now_dt)

        assert result.state is FreshnessState.MARKET_CLOSED
        assert result.valid is False
        assert result.session_status == "MARKET_CLOSED_HOLIDAY"
        assert "MARKET_CLOSED_HOLIDAY" in result.reason

    def test_pre_market_hours_classified_as_pre_market_closed(self) -> None:
        """08:45:00 IST on a trading Friday is PRE_MARKET."""
        validator = MarketDataFreshnessValidator()

        now_dt = datetime(2026, 10, 9, 8, 45, 0, tzinfo=IST)
        last_candle = _make_candle(datetime(2026, 10, 8, 15, 25, 0, tzinfo=IST))

        result = validator.evaluate(candle=last_candle, now=now_dt)

        assert result.state is FreshnessState.MARKET_CLOSED
        assert result.valid is False
        assert result.session_status == "PRE_MARKET"

    def test_post_market_hours_classified_as_post_market_closed(self) -> None:
        """16:15:00 IST on a trading Friday is POST_MARKET_CLOSED."""
        validator = MarketDataFreshnessValidator()

        now_dt = datetime(2026, 10, 9, 16, 15, 0, tzinfo=IST)
        last_candle = _make_candle(datetime(2026, 10, 9, 15, 25, 0, tzinfo=IST))

        result = validator.evaluate(candle=last_candle, now=now_dt)

        assert result.state is FreshnessState.MARKET_CLOSED
        assert result.valid is False
        assert result.session_status == "POST_MARKET_CLOSED"


# ==============================================================================
# 3. Fail-Closed Validation Tests (Missing, Malformed, Future, Non-Positive)
# ==============================================================================

class TestUnavailableAndFailClosedSemantics:
    """Test strict fail-closed handling for missing or corrupt data."""

    def test_missing_candle_is_unavailable(self) -> None:
        """None candle returns UNAVAILABLE."""
        validator = MarketDataFreshnessValidator()
        now_dt = datetime(2026, 10, 9, 11, 30, 0, tzinfo=IST)

        result = validator.evaluate(candle=None, now=now_dt)

        assert result.state is FreshnessState.UNAVAILABLE
        assert result.valid is False
        assert "missing or none" in result.reason.lower()

    def test_malformed_timestamp_string_is_unavailable(self) -> None:
        """Unparseable timestamp string returns UNAVAILABLE."""
        validator = MarketDataFreshnessValidator()
        now_dt = datetime(2026, 10, 9, 11, 30, 0, tzinfo=IST)

        result = validator.evaluate(candle="corrupt-timestamp-string", now=now_dt)

        assert result.state is FreshnessState.UNAVAILABLE
        assert result.valid is False
        assert "missing, malformed, or naive" in result.reason.lower()

    def test_naive_timestamp_without_tzinfo_is_unavailable(self) -> None:
        """Naive datetime without timezone returns UNAVAILABLE."""
        validator = MarketDataFreshnessValidator()
        now_dt = datetime(2026, 10, 9, 11, 30, 0, tzinfo=IST)
        naive_candle = datetime(2026, 10, 9, 11, 25, 0)  # No tzinfo

        result = validator.evaluate(candle=naive_candle, now=now_dt)

        assert result.state is FreshnessState.UNAVAILABLE
        assert result.valid is False
        assert "missing, malformed, or naive" in result.reason.lower()

    def test_future_candle_timestamp_exceeding_clock_skew_fails_closed(self) -> None:
        """Requirement 5: Timestamp in the future beyond allowed clock skew fails closed."""
        validator = MarketDataFreshnessValidator(max_future_skew_seconds=2.0)

        now_dt = datetime(2026, 10, 9, 11, 30, 0, tzinfo=IST)
        # Candle is 10 seconds in the future
        future_dt = now_dt + timedelta(seconds=10.0)
        future_candle = _make_candle(future_dt)

        result = validator.evaluate(candle=future_candle, now=now_dt)

        assert result.state is FreshnessState.UNAVAILABLE
        assert result.valid is False
        assert "in the future by 10.0s" in result.reason
        assert "clock skew" in result.reason

    def test_future_incoming_event_timestamp_exceeding_clock_skew(self) -> None:
        """Source event in future beyond 2.0s clock skew fails closed."""
        validator = MarketDataFreshnessValidator(max_future_skew_seconds=2.0)

        now_dt = datetime(2026, 10, 9, 11, 30, 0, tzinfo=IST)
        candle = _make_candle(now_dt - timedelta(minutes=5))
        future_event = now_dt + timedelta(seconds=5.0)

        result = validator.evaluate(
            candle=candle,
            latest_event_timestamp=future_event,
            now=now_dt,
        )

        assert result.state is FreshnessState.UNAVAILABLE
        assert result.valid is False
        assert "source event timestamp" in result.reason.lower()
        assert "in the future" in result.reason.lower()

    def test_non_positive_or_non_numeric_price_is_unavailable(self) -> None:
        """Candle mapping with zero or negative price returns UNAVAILABLE."""
        validator = MarketDataFreshnessValidator()
        now_dt = datetime(2026, 10, 9, 11, 30, 0, tzinfo=IST)

        bad_candle = {
            "timestamp": "2026-10-09T11:25:00+05:30",
            "open": 260.0,
            "high": 262.0,
            "low": 0.0,  # Zero price invalid
            "close": -5.0,  # Negative price invalid
        }

        result = validator.evaluate(candle=bad_candle, now=now_dt)

        assert result.state is FreshnessState.UNAVAILABLE
        assert result.valid is False
        assert "non-positive" in result.reason.lower()


# ==============================================================================
# 4. V1 Hard-Gate Integration Tests (Requirement 6, 7, 9)
# ==============================================================================

class TestV1HardGateFreshnessWiring:
    """Test integration of freshness validation into canonical V1 hard gates."""

    def test_gate_approves_only_live_freshness_result(self) -> None:
        """Requirement 6 & 9: Only LIVE freshness result permits data_fresh=True."""
        ts = pd.Timestamp("2026-10-09T11:25:00+05:30")
        obs_time = pd.Timestamp("2026-10-09T11:27:00+05:30")

        live_result = FreshnessResult(
            state=FreshnessState.LIVE,
            valid=True,
            age_seconds=120.0,
            reason="Market data is live (age 120.0s <= 300s).",
            session_status="LIVE_MARKET_OPEN",
            candle_timestamp=ts.to_pydatetime(),
        )

        report = build_v1_hard_gate_report(
            candidate=_make_candidate(),
            strategy=_make_strategy(ts),
            risk=_make_risk(),
            portfolio_approved=True,
            decision=_make_decision(ts, obs_time),
            candle_timestamp=ts,
            observed_at=obs_time,
            freshness_result=live_result,
        )

        assert report.states["data_fresh"] is True
        assert report.approved is True
        assert report.failed == ()

    def test_gate_blocks_delayed_state_with_exact_reason(self) -> None:
        """Requirement 6 & 7: DELAYED freshness blocks approval and reports exact reason."""
        ts = pd.Timestamp("2026-10-09T11:25:00+05:30")
        obs_time = pd.Timestamp("2026-10-09T11:38:00+05:30")

        delayed_result = FreshnessResult(
            state=FreshnessState.DELAYED,
            valid=False,
            age_seconds=480.0,
            reason="Market data is delayed (age 480.0s exceeds live threshold 300s).",
            session_status="LIVE_MARKET_OPEN",
            candle_timestamp=ts.to_pydatetime(),
        )

        report = build_v1_hard_gate_report(
            candidate=_make_candidate(),
            strategy=_make_strategy(ts),
            risk=_make_risk(),
            portfolio_approved=True,
            decision=_make_decision(ts, obs_time),
            candle_timestamp=ts,
            observed_at=obs_time,
            freshness_result=delayed_result,
        )

        assert report.states["data_fresh"] is False
        assert report.approved is False
        assert "data_fresh" in report.failed
        assert "Market data freshness failed [DELAYED]" in report.reasons["data_fresh"]
        assert "480.0s" in report.reasons["data_fresh"]

    def test_gate_blocks_stale_state_with_exact_reason(self) -> None:
        """STALE freshness result blocks setup approval."""
        ts = pd.Timestamp("2026-10-09T11:25:00+05:30")
        obs_time = pd.Timestamp("2026-10-09T11:55:00+05:30")

        stale_result = FreshnessResult(
            state=FreshnessState.STALE,
            valid=False,
            age_seconds=1500.0,
            reason="Market data is stale (age 1500.0s exceeds maximum permitted age 900s).",
            session_status="LIVE_MARKET_OPEN",
            candle_timestamp=ts.to_pydatetime(),
        )

        report = build_v1_hard_gate_report(
            candidate=_make_candidate(),
            strategy=_make_strategy(ts),
            risk=_make_risk(),
            portfolio_approved=True,
            decision=_make_decision(ts, obs_time),
            candle_timestamp=ts,
            observed_at=obs_time,
            freshness_result=stale_result,
        )

        assert report.states["data_fresh"] is False
        assert report.approved is False
        assert "data_fresh" in report.failed
        assert "Market data freshness failed [STALE]" in report.reasons["data_fresh"]

    def test_gate_blocks_market_closed_state(self) -> None:
        """MARKET_CLOSED freshness result blocks setup approval."""
        ts = pd.Timestamp("2026-10-09T15:25:00+05:30")
        obs_time = pd.Timestamp("2026-10-10T13:50:00+05:30")  # Saturday

        closed_result = FreshnessResult(
            state=FreshnessState.MARKET_CLOSED,
            valid=False,
            age_seconds=80700.0,
            reason="Market session is closed (MARKET_CLOSED_WEEKEND); candle age is 22.4h.",
            session_status="MARKET_CLOSED_WEEKEND",
            candle_timestamp=ts.to_pydatetime(),
        )

        report = build_v1_hard_gate_report(
            candidate=_make_candidate(),
            strategy=_make_strategy(ts),
            risk=_make_risk(),
            portfolio_approved=True,
            decision=_make_decision(ts, obs_time),
            candle_timestamp=ts,
            observed_at=obs_time,
            freshness_result=closed_result,
        )

        assert report.states["data_fresh"] is False
        assert report.approved is False
        assert "data_fresh" in report.failed
        assert "Market data freshness failed [MARKET_CLOSED]" in report.reasons["data_fresh"]

    def test_gate_evaluates_validator_with_injected_clock_end_to_end(self) -> None:
        """Passing freshness_validator and test clock evaluates deterministically."""
        validator = MarketDataFreshnessValidator()

        ts = pd.Timestamp("2026-10-09T11:25:00+05:30")
        # Observation at 11:27:00 IST (2 min into bucket) -> LIVE
        obs_time_live = pd.Timestamp("2026-10-09T11:27:00+05:30")

        candle = _make_candle(ts.to_pydatetime())

        report_live = build_v1_hard_gate_report(
            candidate=_make_candidate(),
            strategy=_make_strategy(ts),
            risk=_make_risk(),
            portfolio_approved=True,
            decision=_make_decision(ts, obs_time_live),
            candle_timestamp=ts,
            candle=candle,
            observed_at=obs_time_live,
            freshness_validator=validator,
        )
        assert report_live.states["data_fresh"] is True
        assert report_live.approved is True

        # Observation on Saturday Oct 10, 2026 -> MARKET_CLOSED -> fails gate
        obs_time_sat = pd.Timestamp("2026-10-10T11:00:00+05:30")
        report_sat = build_v1_hard_gate_report(
            candidate=_make_candidate(),
            strategy=_make_strategy(ts),
            risk=_make_risk(),
            portfolio_approved=True,
            decision=_make_decision(ts, obs_time_sat),
            candle_timestamp=ts,
            candle=candle,
            observed_at=obs_time_sat,
            freshness_validator=validator,
        )
        assert report_sat.states["data_fresh"] is False
        assert report_sat.approved is False
        assert "Market data freshness failed [MARKET_CLOSED]" in report_sat.reasons["data_fresh"]


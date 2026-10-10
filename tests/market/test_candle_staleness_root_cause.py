"""Focused tests verifying the root-cause fix for five-minute candle staleness and market data health."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo
import pytest

from maahi.market_feed import MaahiMarketFeed, MarketSessionState
from market.candles.aggregator import CandleAggregator
from market.candles.models import Candle
from market.data.events import MarketEvent, MarketEventType
from market.data.historical.nse_calendar import NSETradingCalendar
from market.data.ingestion.providers.upstox.decoder import epoch_millis_to_datetime
from market.data.realtime_pipeline import RealtimeMarketDataPipeline
from market.data.validation import MarketEventValidator

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc


def make_trade_event(
    timestamp: datetime,
    price: float = 265.0,
    volume: float = 100.0,
    *,
    symbol: str = "ITC",
    event_id: str | None = None,
) -> MarketEvent:
    ts = timestamp if timestamp.tzinfo is not None else timestamp.replace(tzinfo=IST)
    eid = event_id or f"{symbol}-{ts.isoformat()}-{price}"
    return MarketEvent(
        event_id=eid,
        symbol=symbol,
        exchange="NSE",
        event_type=MarketEventType.TRADE,
        price=price,
        volume=volume,
        exchange_timestamp=ts,
        received_timestamp=ts + timedelta(milliseconds=20),
    )


class TestEventToCandleAggregation:
    """Requirement 3 & 8: 5-minute candle aggregation from events, partial candles, completed candles."""

    def test_aggregation_and_non_destructive_partial_candle(self) -> None:
        aggregator = CandleAggregator(timeframe_minutes=5)
        t0 = datetime(2026, 10, 9, 9, 15, 10, tzinfo=IST)
        t1 = datetime(2026, 10, 9, 9, 17, 30, tzinfo=IST)
        t2 = datetime(2026, 10, 9, 9, 19, 45, tzinfo=IST)
        t_next = datetime(2026, 10, 9, 9, 20, 5, tzinfo=IST)

        # First event initializes in-progress candle
        res0 = aggregator.update(make_trade_event(t0, price=260.0, volume=50))
        assert res0 is None

        # Partial candle is visible non-destructively
        partial = aggregator.current_candle("ITC")
        assert partial is not None
        assert partial.open == 260.0
        assert partial.high == 260.0
        assert partial.low == 260.0
        assert partial.close == 260.0
        assert partial.volume == 50.0
        assert partial.end_timestamp == datetime(2026, 10, 9, 9, 20, tzinfo=IST)

        # More events update the forming candle
        aggregator.update(make_trade_event(t1, price=264.5, volume=100))
        aggregator.update(make_trade_event(t2, price=259.0, volume=150))

        partial2 = aggregator.current_candle("ITC")
        assert partial2 is not None
        assert partial2.open == 260.0
        assert partial2.high == 264.5
        assert partial2.low == 259.0
        assert partial2.close == 259.0
        assert partial2.volume == 300.0

        # Crossing to next bucket emits the completed candle
        completed = aggregator.update(make_trade_event(t_next, price=261.0, volume=70))
        assert completed is not None
        assert completed.timestamp == datetime(2026, 10, 9, 9, 15, tzinfo=IST)
        assert completed.open == 260.0
        assert completed.high == 264.5
        assert completed.low == 259.0
        assert completed.close == 259.0
        assert completed.volume == 300.0

        # New in-progress candle exists for the 09:20 bucket
        new_partial = aggregator.current_candle("ITC")
        assert new_partial is not None
        assert new_partial.timestamp == datetime(2026, 10, 9, 9, 20, tzinfo=IST)
        assert new_partial.open == 261.0
        assert new_partial.volume == 70.0


class TestTimestampNormalization:
    """Requirement 2 & 8: Timestamp normalization, units, timezone conversions."""

    def test_epoch_millis_to_utc_datetime(self) -> None:
        # 1791539100000 ms = 2026-10-09 09:45:00 UTC
        epoch_ms = 1_791_539_100_000
        dt = epoch_millis_to_datetime(epoch_ms)
        assert dt.tzinfo == UTC
        assert dt.year == 2026

    def test_candle_model_explicit_start_and_end(self) -> None:
        ts = datetime(2026, 10, 9, 15, 25, tzinfo=IST)
        candle = Candle(
            symbol="ITC",
            exchange="NSE",
            timeframe_minutes=5,
            timestamp=ts,
            open=266.4,
            high=266.4,
            low=266.0,
            close=266.0,
            volume=183761.0,
        )
        assert candle.timestamp == ts
        assert candle.end_timestamp == datetime(2026, 10, 9, 15, 30, tzinfo=IST)

        cdict = candle.to_dict()
        assert cdict["start_time"] == "2026-10-09T15:25:00+05:30"
        assert cdict["end_time"] == "2026-10-09T15:30:00+05:30"


class TestDuplicateAndOutOfOrderEvents:
    """Requirement 3, 8: Handling duplicate events and out-of-order events."""

    def test_validator_rejects_duplicate_and_out_of_order_events(self) -> None:
        validator = MarketEventValidator(max_event_age_seconds=60.0)
        t_base = datetime(2026, 10, 9, 10, 0, 0, tzinfo=UTC)

        e1 = make_trade_event(t_base, price=260.0, event_id="evt-1")
        e2_dup = make_trade_event(t_base + timedelta(seconds=1), price=260.5, event_id="evt-1")
        e3_out_of_order = make_trade_event(t_base - timedelta(seconds=5), price=259.0, event_id="evt-3")

        now = t_base + timedelta(seconds=2)
        r1 = validator.validate(e1, now=now)
        assert r1.valid is True

        # Duplicate ID is rejected
        r2 = validator.validate(e2_dup, now=now)
        assert r2.valid is False
        assert r2.duplicate is True
        assert r2.reason == "duplicate event"

        # Out-of-order exchange timestamp is filtered
        r3 = validator.validate(e3_out_of_order, now=now)
        assert r3.valid is False
        assert r3.reason == "out-of-order event"

    def test_pipeline_filters_out_of_order_without_crashing_aggregator(self) -> None:
        from tests.test_realtime_market_data_pipeline import StubMarketFeed

        t0 = datetime(2026, 9, 4, 9, 15, 10, tzinfo=UTC)
        t1 = datetime(2026, 9, 4, 9, 16, 0, tzinfo=UTC)
        t_out = datetime(2026, 9, 4, 9, 15, 30, tzinfo=UTC)  # Earlier than t1!

        events = (
            make_trade_event(t0, price=100.0, event_id="e-1"),
            make_trade_event(t1, price=105.0, event_id="e-2"),
            make_trade_event(t_out, price=102.0, event_id="e-3"),
        )

        feed = StubMarketFeed(events)
        validator = MarketEventValidator(max_event_age_seconds=3600)
        pipeline = RealtimeMarketDataPipeline(
            feed=feed,
            validator=validator,
            aggregator=CandleAggregator(),
        )
        pipeline.start(("ITC",))

        # Does not raise ValueError because validator caught the out-of-order event
        candles = list(pipeline.run(now=t1 + timedelta(seconds=10)))
        flushed = pipeline.flush()
        pipeline.stop()

        assert len(flushed) == 1
        # Close should be 105.0 because out-of-order event e-3 was rejected
        assert flushed[0].close == 105.0


class TestProviderFailureAndObservability:
    """Requirement 6 & 8: Provider failure and reconnect observability."""

    def test_observable_failure_state_on_http_error(self) -> None:
        mock_session = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 401
        mock_session.get.return_value = mock_resp

        feed = MaahiMarketFeed(access_token="expired_token", session=mock_session)
        assert feed.healthy is True  # Initial configured state

        quotes = feed.fetch_quotes(["ITC"])
        assert quotes == {}
        assert feed.healthy is False
        assert "401" in (feed.last_error or "")
        assert feed.consecutive_failures == 1

        report = feed.health_report()
        assert report["healthy"] is False
        assert report["consecutive_failures"] == 1
        assert "401" in report["last_error"]

    def test_observable_recovery_on_successful_fetch(self) -> None:
        mock_session = MagicMock()
        mock_err = MagicMock()
        mock_err.status_code = 503
        mock_ok = MagicMock()
        mock_ok.status_code = 200
        mock_ok.json.return_value = {"data": {"NSE_EQ|INE154A01025": {"last_price": 266.50}}}

        mock_session.get.side_effect = [mock_err, mock_ok]
        feed = MaahiMarketFeed(access_token="valid_token", session=mock_session)

        # First attempt fails
        feed.fetch_quotes(["ITC"])
        assert feed.healthy is False
        assert feed.consecutive_failures == 1

        # Second attempt succeeds and clears failure state
        quotes = feed.fetch_quotes(["ITC"])
        assert quotes["ITC"] == 266.50
        assert feed.healthy is True
        assert feed.last_error is None
        assert feed.consecutive_failures == 0
        assert feed.last_success_time is not None


class TestSessionCalendarAndStalenessProvenance:
    """Requirement 4, 5, 8: Calendar session boundaries, data provenance, and staleness detection."""

    def test_saturday_is_correctly_classified_as_weekend_closed(self) -> None:
        feed = MaahiMarketFeed(access_token="token")
        saturday_dt = datetime(2026, 10, 10, 13, 30, tzinfo=IST)
        state = feed.get_session_state(saturday_dt)

        assert state.is_trading_day is False
        assert state.is_open is False
        assert state.session_status == "MARKET_CLOSED_WEEKEND"

    def test_friday_trading_day_session_states(self) -> None:
        feed = MaahiMarketFeed(access_token="token")

        # 08:30 IST -> Pre-market
        pre = feed.get_session_state(datetime(2026, 10, 9, 8, 30, tzinfo=IST))
        assert pre.is_trading_day is True
        assert pre.is_open is False
        assert pre.session_status == "PRE_MARKET"

        # 11:30 IST -> Live market open
        live = feed.get_session_state(datetime(2026, 10, 9, 11, 30, tzinfo=IST))
        assert live.is_trading_day is True
        assert live.is_open is True
        assert live.session_status == "LIVE_MARKET_OPEN"

        # 16:00 IST -> Post-market closed
        post = feed.get_session_state(datetime(2026, 10, 9, 16, 0, tzinfo=IST))
        assert post.is_trading_day is True
        assert post.is_open is False
        assert post.session_status == "POST_MARKET_CLOSED"

    def test_candles_fetched_outside_market_hours_labeled_as_historical_provenance(self) -> None:
        mock_session = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "data": {
                "candles": [
                    ["2026-10-09T15:25:00+05:30", 266.4, 266.4, 266.0, 266.0, 183761, 0],
                ]
            }
        }
        mock_session.get.return_value = mock_resp

        feed = MaahiMarketFeed(access_token="valid_token", session=mock_session)
        candles = feed.fetch_candles("ITC", timeframe_minutes=5)

        assert len(candles) == 1
        candle = candles[0]
        # On Saturday, market is closed, so provenance MUST be UPSTOX_HISTORICAL_SESSION
        assert candle["provenance"] == "UPSTOX_HISTORICAL_SESSION"
        assert candle["start_time"] == "2026-10-09T15:25:00+05:30"
        assert candle["end_time"] == "2026-10-09T15:30:00+05:30"
        assert "ingestion_time" in candle


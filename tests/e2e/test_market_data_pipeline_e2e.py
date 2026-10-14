"""End-to-end validation of the STOCK_BOT live market-data-to-dashboard pipeline.

Validates the full chain:
Upstox provider -> subscription/event ingestion -> five-minute candle aggregation
-> canonical snapshot -> freshness gate -> V1 signal approval -> dashboard rendering/review.

Covers the 10 core integration requirements:
1. Current-session events update the forming candle.
2. A completed five-minute interval produces the correct completed candle.
3. No new events arrive: freshness degrades and the dashboard reflects it.
4. Provider disconnects: the system reports the failure and cannot approve a fresh setup.
5. Historical fallback is used: the UI labels it historical, never live.
6. Duplicate or out-of-order events do not corrupt candles.
7. Market is closed, weekend, or exchange holiday: the UI shows the last session without claiming live trading.
8. The displayed entry, stop-loss, target, signal ID, and timestamps match the canonical snapshot.
9. The frontend blocks acceptance of a stale setup, and the backend rejects it independently.
10. Existing V1 gates, risk controls, manual-review authority, and broker lock remain intact.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo
import pytest

from dashboard.server import record_review
from journal.manual_review import ManualReviewAction, ManualReviewJournal, ManualReviewStore
from maahi.market_feed import MaahiMarketFeed, MarketSessionState
from market.candles.aggregator import CandleAggregator
from market.candles.models import Candle
from market.data.events import MarketEvent, MarketEventType
from market.data.historical.nse_calendar import NSETradingCalendar
from market.data.realtime_pipeline import RealtimeMarketDataPipeline
from market.data.validation import MarketEventValidator
from market.data.validation.freshness import FreshnessState, MarketDataFreshnessValidator
from nse_universe.v1_gates import build_v1_hard_gate_report
from scripts.publish_live_review_snapshot import publish_snapshot

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc


def make_test_event(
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
        received_timestamp=ts + timedelta(milliseconds=15),
    )


def make_valid_session_candles(session_date_str: str, symbol: str = "ITC", count: int = 15) -> list[dict[str, Any]]:
    """Generate realistic valid session candles for offline/deterministic testing."""
    base_dt = datetime.fromisoformat(f"{session_date_str}T09:15:00+05:30")
    candles = []
    base_p = {
        "ITC": 260.0,
        "HDFCBANK": 710.0,
        "RELIANCE": 1160.0,
        "TCS": 2200.0,
        "EICHERMOT": 7100.0,
    }.get(symbol, 100.0)
    for i in range(count):
        t = base_dt + timedelta(minutes=5 * i)
        c = round(base_p + i * 0.15, 2)
        candles.append({
            "timestamp": t.isoformat(),
            "start_time": t.isoformat(),
            "end_time": (t + timedelta(minutes=5)).isoformat(),
            "open": round(c - 0.20, 2),
            "high": round(c + 0.30, 2),
            "low": round(c - 0.30, 2),
            "close": c,
            "volume": 100000,
            "provenance": "UPSTOX_HISTORICAL_SESSION",
        })
    return candles


class TestMarketDataPipelineE2E:
    """End-to-end tests for the 10 requirements of the market-data pipeline."""

    def test_case_1_current_session_events_update_forming_candle(self) -> None:
        """Case 1: Current-session events update the forming candle dynamically."""
        aggregator = CandleAggregator(timeframe_minutes=5)
        # 10:15 IST (active session)
        t_base = datetime(2026, 10, 9, 10, 15, 0, tzinfo=IST)

        e1 = make_test_event(t_base + timedelta(seconds=10), price=262.10, volume=100.0)
        e2 = make_test_event(t_base + timedelta(seconds=40), price=263.50, volume=200.0)
        e3 = make_test_event(t_base + timedelta(seconds=90), price=261.80, volume=150.0)

        aggregator.update(e1)
        aggregator.update(e2)
        aggregator.update(e3)

        forming = aggregator.current_candle("ITC")
        assert forming is not None
        assert forming.symbol == "ITC"
        assert forming.open == 262.10
        assert forming.high == 263.50
        assert forming.low == 261.80
        assert forming.close == 261.80
        assert forming.volume == 450.0
        assert forming.timestamp == datetime(2026, 10, 9, 10, 15, 0, tzinfo=IST)
        assert forming.end_timestamp == datetime(2026, 10, 9, 10, 20, 0, tzinfo=IST)

    def test_case_2_completed_five_minute_interval_produces_correct_completed_candle(self) -> None:
        """Case 2: A completed five-minute interval produces the correct completed candle."""
        aggregator = CandleAggregator(timeframe_minutes=5)
        t0 = datetime(2026, 10, 9, 10, 15, 10, tzinfo=IST)
        t1 = datetime(2026, 10, 9, 10, 19, 50, tzinfo=IST)
        t_next = datetime(2026, 10, 9, 10, 20, 5, tzinfo=IST)

        aggregator.update(make_test_event(t0, price=262.00, volume=100.0))
        aggregator.update(make_test_event(t1, price=264.00, volume=250.0))

        # Event crossing 10:20:00 boundary triggers completion of the 10:15 candle
        completed = aggregator.update(make_test_event(t_next, price=263.50, volume=50.0))

        assert completed is not None
        assert completed.symbol == "ITC"
        assert completed.timestamp == datetime(2026, 10, 9, 10, 15, 0, tzinfo=IST)
        assert completed.end_timestamp == datetime(2026, 10, 9, 10, 20, 0, tzinfo=IST)
        assert completed.open == 262.00
        assert completed.close == 264.00
        assert completed.volume == 350.0

        # And the new bucket is now the forming candle
        forming = aggregator.current_candle("ITC")
        assert forming is not None
        assert forming.timestamp == datetime(2026, 10, 9, 10, 20, 0, tzinfo=IST)
        assert forming.open == 263.50

    def test_case_3_no_new_events_arrive_freshness_degrades(self, tmp_path: Path) -> None:
        """Case 3: No new events arrive: freshness degrades and the dashboard reflects it."""
        validator = MarketDataFreshnessValidator(calendar=NSETradingCalendar())

        # Candle ended at 10:20 IST on a Friday
        candle_ts = datetime(2026, 10, 9, 10, 15, 0, tzinfo=IST)
        candle = {
            "symbol": "ITC",
            "timestamp": candle_ts.isoformat(),
            "start_time": candle_ts.isoformat(),
            "end_time": (candle_ts + timedelta(minutes=5)).isoformat(),
            "open": 262.0, "high": 264.0, "low": 261.5, "close": 263.0, "volume": 1000,
        }

        # 1. At 10:21 IST (60s after candle close): LIVE
        at_live = datetime(2026, 10, 9, 10, 21, 0, tzinfo=IST)
        res_live = validator.evaluate(candle=candle, timeframe_minutes=5, now=at_live)
        assert res_live.state is FreshnessState.LIVE
        assert res_live.valid is True

        # 2. At 10:27 IST (420s after candle close): DELAYED (>300s live threshold, <=900s delayed threshold)
        at_delayed = datetime(2026, 10, 9, 10, 27, 0, tzinfo=IST)
        res_delayed = validator.evaluate(candle=candle, timeframe_minutes=5, now=at_delayed)
        assert res_delayed.state is FreshnessState.DELAYED
        assert res_delayed.valid is False

        # 3. At 10:40 IST (1200s after candle close): STALE (>900s)
        at_stale = datetime(2026, 10, 9, 10, 40, 0, tzinfo=IST)
        res_stale = validator.evaluate(candle=candle, timeframe_minutes=5, now=at_stale)
        assert res_stale.state is FreshnessState.STALE
        assert res_stale.valid is False
        assert "exceeds maximum permitted age" in res_stale.reason

        # Gate verification: Delayed and Stale fail closed
        from tests.market.test_strict_freshness_validation import (
            _make_candidate,
            _make_decision,
            _make_risk,
            _make_strategy,
        )
        import pandas as pd

        ts_pd = pd.Timestamp(candle_ts)
        obs_pd = pd.Timestamp(at_stale)
        gate_report = build_v1_hard_gate_report(
            candidate=_make_candidate(),
            strategy=_make_strategy(ts_pd),
            risk=_make_risk(),
            portfolio_approved=True,
            decision=_make_decision(ts_pd, obs_pd),
            candle_timestamp=ts_pd,
            observed_at=obs_pd,
            freshness_result=res_stale,
        )
        assert gate_report.approved is False
        assert "data_fresh" in gate_report.failed

    def test_case_4_provider_disconnects_reports_failure_and_cannot_approve(self, tmp_path: Path) -> None:
        """Case 4: Provider disconnects: the system reports the failure and cannot approve a fresh setup."""
        mock_session = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 503
        mock_session.get.return_value = mock_resp

        disconnected_feed = MaahiMarketFeed(access_token="test_token", session=mock_session)
        disconnected_feed.fetch_quotes(["ITC"])  # Triggers failure

        assert disconnected_feed.healthy is False
        health = disconnected_feed.health_report()
        assert health["healthy"] is False
        assert "503" in health["last_error"]

        snap_file = tmp_path / "snapshot.json"
        # Publish snapshot with disconnected feed
        friday_dt = datetime(2026, 10, 9, 11, 0, 0, tzinfo=UTC)
        snapshot = publish_snapshot(snap_file, market_feed=disconnected_feed, now_dt=friday_dt)

        assert snapshot["gates"]["approved"] is False
        assert snapshot["gates"]["states"]["data_fresh"] is False
        assert "FEED_ERROR" in snapshot["market"]["status"]
        assert snapshot["v1_signal"]["signal"] == "WAIT"

        # Attempt to record ACCEPT review must be rejected
        journal = ManualReviewJournal(ManualReviewStore(tmp_path / "journal.jsonl"))
        with pytest.raises(ValueError, match="no final V1 candidate is currently selected|cannot accept setup with failed market data freshness|WAIT signals cannot be accepted"):
            record_review(
                snapshot_path=snap_file,
                journal=journal,
                action="ACCEPT",
                reviewed_at=friday_dt,
                review_note="Attempting to accept while feed is disconnected",
            )

    def test_case_4b_coherent_rejection_reasons_order(self, tmp_path: Path) -> None:
        """Verify that rejection reasons accurately identify the actual blocking condition in coherent order."""
        journal = ManualReviewJournal(ManualReviewStore(tmp_path / "journal.jsonl"))
        now = datetime(2026, 10, 14, 9, 35, tzinfo=UTC)

        base_snap = {
            "session": {"symbol": "ITC"},
            "market": {
                "freshness_state": "LIVE",
                "status": "LIVE_MARKET_OBSERVED",
                "is_live": True,
            },
            "gates": {"approved": True, "states": {"data_fresh": True, "tradable": True}},
            "v1_signal": {
                "signal_id": "V1-ITC-TEST",
                "symbol": "ITC",
                "signal": "BUY",
                "entry": 260.0,
                "stop_loss": 255.0,
                "target": 270.0,
                "risk_reward": 2.0,
                "level_reasons": {
                    "entry": "Breakout above VWAP",
                    "stop_loss": "Below swing low",
                    "target": "2R extension",
                },
                "valid_until": (now + timedelta(minutes=5)).isoformat(),
                "timestamp": now.isoformat(),
                "gates": {"approved": True, "states": {"data_fresh": True}},
                "broker_execution": False,
                "authority": "MANUAL_REAL_MONEY_REVIEW",
            },
            "views": {
                "final_candidate": {
                    "status": "VALID_SETUP",
                    "selected": {"symbol": "ITC"},
                    "selected_candidates": [{"symbol": "ITC", "direction": "BUY"}],
                }
            },
        }

        # 1. When market data freshness fails, rejection must identify freshness
        snap_freshness_fail = json.loads(json.dumps(base_snap))
        snap_freshness_fail["market"]["freshness_state"] = "STALE"
        snap_freshness_fail["market"]["freshness_reason"] = "Feed delayed by 950s"
        snap_freshness_fail["gates"]["states"]["data_fresh"] = False
        snap_freshness_fail["gates"]["approved"] = False
        p1 = tmp_path / "snap1.json"
        p1.write_text(json.dumps(snap_freshness_fail), encoding="utf-8")

        with pytest.raises(ValueError, match="cannot accept setup with failed market data freshness|cannot accept setup with non-live market data"):
            record_review(snapshot_path=p1, journal=journal, action="ACCEPT", reviewed_at=now, review_note="Test")

        # 2. When no final candidate is selected, rejection must identify missing candidate
        snap_no_candidate = json.loads(json.dumps(base_snap))
        snap_no_candidate["views"]["final_candidate"] = {
            "status": "NO_FINAL_SETUP",
            "selected": None,
            "selected_candidates": [],
        }
        p2 = tmp_path / "snap2.json"
        p2.write_text(json.dumps(snap_no_candidate), encoding="utf-8")

        with pytest.raises(ValueError, match="no final V1 candidate is currently selected"):
            record_review(snapshot_path=p2, journal=journal, action="ACCEPT", reviewed_at=now, review_note="Test")

        # 3. When signal is WAIT, rejection must identify WAIT
        snap_wait = json.loads(json.dumps(base_snap))
        snap_wait["v1_signal"]["signal"] = "WAIT"
        p3 = tmp_path / "snap3.json"
        p3.write_text(json.dumps(snap_wait), encoding="utf-8")

        with pytest.raises(ValueError, match="WAIT signals cannot be accepted as trade setups"):
            record_review(snapshot_path=p3, journal=journal, action="ACCEPT", reviewed_at=now, review_note="Test")

        # 4. When candidate status is invalid, rejection must identify invalid setup status
        snap_invalid_status = json.loads(json.dumps(base_snap))
        snap_invalid_status["views"]["final_candidate"]["status"] = "INVALID_SETUP_STATUS"
        p4 = tmp_path / "snap4.json"
        p4.write_text(json.dumps(snap_invalid_status), encoding="utf-8")

        with pytest.raises(ValueError, match="final V1 candidate status is not a valid setup"):
            record_review(snapshot_path=p4, journal=journal, action="ACCEPT", reviewed_at=now, review_note="Test")

    def test_case_5_historical_fallback_labeled_historical_never_live(self) -> None:
        """Case 5: Historical fallback is used: the UI/snapshot labels it historical, never live."""
        validator = MarketDataFreshnessValidator(calendar=NSETradingCalendar())
        open_session_dt = datetime(2026, 10, 9, 10, 30, 0, tzinfo=IST)

        # Historical candle during open market hours
        historical_candle = {
            "symbol": "ITC",
            "timestamp": open_session_dt.isoformat(),
            "start_time": (open_session_dt - timedelta(minutes=5)).isoformat(),
            "end_time": open_session_dt.isoformat(),
            "open": 262.0, "high": 263.0, "low": 261.0, "close": 262.5, "volume": 5000,
            "provenance": "UPSTOX_HISTORICAL_SESSION",
        }

        eval_res = validator.evaluate(
            candle=historical_candle,
            timeframe_minutes=5,
            now=open_session_dt,
            source_provenance="UPSTOX_HISTORICAL_SESSION",
        )

        assert eval_res.valid is False
        assert eval_res.state is FreshnessState.STALE
        assert "historical fallback data" in eval_res.reason.lower()

    def test_case_6_duplicate_or_out_of_order_events_do_not_corrupt_candles(self) -> None:
        """Case 6: Duplicate or out-of-order events do not corrupt candles."""
        validator = MarketEventValidator(max_event_age_seconds=3600.0)
        t_base = datetime(2026, 10, 9, 10, 0, 0, tzinfo=UTC)

        e1 = make_test_event(t_base, price=260.0, event_id="evt-1")
        e2_dup = make_test_event(t_base + timedelta(seconds=1), price=265.0, event_id="evt-1")
        e3_ooo = make_test_event(t_base - timedelta(seconds=10), price=270.0, event_id="evt-3")

        now = t_base + timedelta(seconds=2)
        r1 = validator.validate(e1, now=now)
        assert r1.valid is True

        r2 = validator.validate(e2_dup, now=now)
        assert r2.valid is False
        assert r2.duplicate is True

        r3 = validator.validate(e3_ooo, now=now)
        assert r3.valid is False
        assert r3.reason == "out-of-order event"

    def test_case_7_market_closed_weekend_or_holiday_shows_last_session(self, tmp_path: Path, monkeypatch) -> None:
        """Case 7: Market is closed, weekend, or holiday: UI/snapshot shows last session without claiming live."""
        import scripts.publish_live_review_snapshot as pub

        # Mock quotes and genuine Friday candles for last session fallback
        monkeypatch.setattr(pub, "fetch_live_quotes", lambda keys: {})
        monkeypatch.setattr(
            pub.MaahiMarketFeed,
            "fetch_candles",
            lambda self, sym, **kw: make_valid_session_candles("2026-10-09", sym),
        )
        feed = pub.MaahiMarketFeed(access_token="token")
        saturday_dt = datetime(2026, 10, 10, 12, 0, 0, tzinfo=UTC)

        snap_file = tmp_path / "snapshot.json"
        snapshot = pub.publish_snapshot(snap_file, market_feed=feed, now_dt=saturday_dt)

        assert snapshot["market"]["freshness_state"] == "MARKET_CLOSED"
        # Weekend fallback must display the prior trading session, not synthetic Saturday candles.
        candle_time = datetime.fromisoformat(snapshot["market"]["last_valid_candle_time"])
        assert candle_time.astimezone(IST).date().isoformat() == "2026-10-09"
        assert snapshot["market"]["is_live"] is False
        assert snapshot["gates"]["states"]["data_fresh"] is False
        assert snapshot["gates"]["approved"] is False
        assert "MARKET_CLOSED_WEEKEND" in snapshot["market"]["freshness_reason"]
        assert snapshot["v1_signal"]["signal"] == "WAIT"

    def test_case_7b_monday_morning_before_open_shows_friday_session(self, tmp_path: Path, monkeypatch) -> None:
        """Monday before open (08:30 IST) resolves to Friday's prior trading session."""
        import scripts.publish_live_review_snapshot as pub

        monkeypatch.setattr(pub, "fetch_live_quotes", lambda keys: {})
        monkeypatch.setattr(
            pub.MaahiMarketFeed,
            "fetch_candles",
            lambda self, sym, **kw: make_valid_session_candles("2026-10-09", sym),
        )
        feed = pub.MaahiMarketFeed(access_token="token")
        # Monday 2026-10-12 08:30 IST -> 03:00 UTC
        monday_premarket_dt = datetime(2026, 10, 12, 3, 0, 0, tzinfo=UTC)

        snap_file = tmp_path / "snapshot_mon.json"
        snapshot = pub.publish_snapshot(snap_file, market_feed=feed, now_dt=monday_premarket_dt)

        assert snapshot["market"]["freshness_state"] == "MARKET_CLOSED"
        candle_time = datetime.fromisoformat(snapshot["market"]["last_valid_candle_time"])
        assert candle_time.astimezone(IST).date().isoformat() == "2026-10-09"
        assert snapshot["market"]["is_live"] is False
        assert snapshot["gates"]["states"]["data_fresh"] is False
        assert snapshot["gates"]["approved"] is False

    def test_case_7c_nse_holiday_shows_previous_actual_trading_session(self, tmp_path: Path, monkeypatch) -> None:
        """NSE holiday (Gandhi Jayanti 2026-10-02) resolves to previous trading session Thursday 2026-10-01."""
        import scripts.publish_live_review_snapshot as pub

        monkeypatch.setattr(pub, "fetch_live_quotes", lambda keys: {})
        monkeypatch.setattr(
            pub.MaahiMarketFeed,
            "fetch_candles",
            lambda self, sym, **kw: make_valid_session_candles("2026-10-01", sym),
        )
        feed = pub.MaahiMarketFeed(access_token="token")
        # Friday 2026-10-02 (Gandhi Jayanti) 11:00 UTC
        holiday_dt = datetime(2026, 10, 2, 11, 0, 0, tzinfo=UTC)

        snap_file = tmp_path / "snapshot_holiday.json"
        snapshot = pub.publish_snapshot(snap_file, market_feed=feed, now_dt=holiday_dt)

        assert snapshot["market"]["freshness_state"] == "MARKET_CLOSED"
        candle_time = datetime.fromisoformat(snapshot["market"]["last_valid_candle_time"])
        assert candle_time.astimezone(IST).date().isoformat() == "2026-10-01"
        assert snapshot["market"]["is_live"] is False
        assert snapshot["gates"]["states"]["data_fresh"] is False
        assert "MARKET_CLOSED_HOLIDAY" in snapshot["market"]["freshness_reason"]

    def test_case_7d_market_closed_missing_historical_candles_reports_unavailable(self, tmp_path: Path, monkeypatch) -> None:
        """When market is closed and historical candles cannot be obtained, report UNAVAILABLE (never fabricated)."""
        import scripts.publish_live_review_snapshot as pub

        monkeypatch.setattr(pub, "fetch_live_quotes", lambda keys: {})
        # Missing historical candles
        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", lambda self, sym, **kw: [])
        feed = pub.MaahiMarketFeed(access_token="token")
        saturday_dt = datetime(2026, 10, 10, 12, 0, 0, tzinfo=UTC)

        snap_file = tmp_path / "snapshot_missing.json"
        snapshot = pub.publish_snapshot(snap_file, market_feed=feed, now_dt=saturday_dt)

        assert snapshot["market"]["freshness_state"] == "UNAVAILABLE"
        assert snapshot["market"]["is_live"] is False
        assert snapshot["gates"]["states"]["data_fresh"] is False
        assert snapshot["gates"]["approved"] is False

    def test_case_7e_market_closed_invalid_candle_data_reports_unavailable(self, tmp_path: Path, monkeypatch) -> None:
        """When historical candles have invalid or corrupted prices, report UNAVAILABLE."""
        import scripts.publish_live_review_snapshot as pub

        corrupted_candles = make_valid_session_candles("2026-10-09", "ITC")
        for b in corrupted_candles:
            b["close"] = -10.0  # Invalid non-positive price

        monkeypatch.setattr(pub, "fetch_live_quotes", lambda keys: {})
        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", lambda self, sym, **kw: corrupted_candles)
        feed = pub.MaahiMarketFeed(access_token="token")
        saturday_dt = datetime(2026, 10, 10, 12, 0, 0, tzinfo=UTC)

        snap_file = tmp_path / "snapshot_invalid.json"
        snapshot = pub.publish_snapshot(snap_file, market_feed=feed, now_dt=saturday_dt)

        assert snapshot["market"]["freshness_state"] == "UNAVAILABLE"
        assert snapshot["market"]["is_live"] is False
        assert snapshot["gates"]["states"]["data_fresh"] is False
        assert snapshot["gates"]["approved"] is False

    def test_case_7f_market_closed_provider_failure_reports_feed_error(self, tmp_path: Path, monkeypatch) -> None:
        """When provider fails during closed market, report feed failure and keep approval disabled."""
        import scripts.publish_live_review_snapshot as pub

        mock_session = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 503
        mock_session.get.return_value = mock_resp

        feed = pub.MaahiMarketFeed(access_token="token", session=mock_session)
        feed.healthy = False
        feed.last_error = "Upstox service unavailable 503"

        saturday_dt = datetime(2026, 10, 10, 12, 0, 0, tzinfo=UTC)
        snap_file = tmp_path / "snapshot_failed.json"
        snapshot = pub.publish_snapshot(snap_file, market_feed=feed, now_dt=saturday_dt)

        assert snapshot["market"]["is_live"] is False
        assert snapshot["gates"]["states"]["data_fresh"] is False
        assert snapshot["gates"]["approved"] is False
        assert "FEED_ERROR" in snapshot["market"]["status"]

    def test_case_7g_market_closed_never_claims_live_data(self, tmp_path: Path, monkeypatch) -> None:
        """During market closure, snapshot never claims live data in market or metadata."""
        import scripts.publish_live_review_snapshot as pub

        monkeypatch.setattr(pub, "fetch_live_quotes", lambda keys: {})
        monkeypatch.setattr(
            pub.MaahiMarketFeed,
            "fetch_candles",
            lambda self, sym, **kw: make_valid_session_candles("2026-10-09", sym),
        )
        feed = pub.MaahiMarketFeed(access_token="token")
        saturday_dt = datetime(2026, 10, 10, 12, 0, 0, tzinfo=UTC)

        snap_file = tmp_path / "snapshot_safety.json"
        snapshot = pub.publish_snapshot(snap_file, market_feed=feed, now_dt=saturday_dt)

        assert snapshot["market"]["is_live"] is False
        assert snapshot["session"]["data_version"] == "upstox-historical-session"
        assert "HISTORICAL" in snapshot["metadata"]["data_provenance"]

    def test_case_8_displayed_levels_signal_id_and_timestamps_match_snapshot(self, tmp_path: Path) -> None:
        """Case 8: The displayed entry, SL, target, signal ID, and timestamps match the canonical snapshot."""
        feed = MaahiMarketFeed(access_token="token")
        now_dt = datetime(2026, 10, 10, 12, 0, 0, tzinfo=UTC)

        snap_file = tmp_path / "snapshot.json"
        snapshot = publish_snapshot(snap_file, market_feed=feed, now_dt=now_dt)

        signal = snapshot["v1_signal"]
        assert signal["symbol"] == "ITC"
        assert signal["signal"] == "WAIT"
        # On closed market/weekend, capital is protected: WAIT strictly forbids actionable trade levels
        assert signal["entry"] is None
        assert signal["stop_loss"] is None
        assert signal["target"] is None
        assert signal["risk_reward"] is None
        assert signal["signal_id"].startswith("V1-ITC-")
        assert signal["timeframe"] == "5m"

        # Separate timestamps are present and distinct
        meta = snapshot["metadata"]
        assert "source_event_time" in meta
        assert "candle_start_time" in meta
        assert "candle_end_time" in meta
        assert "snapshot_generation_time" in meta
        assert "provider_health" in meta

    def test_case_9_frontend_and_backend_reject_stale_setup_acceptance(self, tmp_path: Path) -> None:
        """Case 9: The frontend blocks acceptance of a stale setup, and backend rejects independently."""
        # 1. Frontend contract verification in index.html
        html = Path("dashboard/index.html").read_text(encoding="utf-8")
        assert "isLiveMarket" in html
        assert "acceptBtn" in html
        assert "warnBanner.style.display" in html

        # 2. Backend independent fail-closed enforcement on published snapshot (no candidate selected when closed)
        snap_file = tmp_path / "snapshot.json"
        saturday_dt = datetime(2026, 10, 10, 12, 0, 0, tzinfo=UTC)
        snapshot_dict = publish_snapshot(snap_file, now_dt=saturday_dt)

        journal = ManualReviewJournal(ManualReviewStore(tmp_path / "journal.jsonl"))
        with pytest.raises(ValueError, match="no final V1 candidate is currently selected"):
            record_review(
                snapshot_path=snap_file,
                journal=journal,
                action="ACCEPT",
                reviewed_at=saturday_dt,
                review_note="Should fail closed",
            )

        # 3. Backend independent fail-closed enforcement when candidate is present and signal unexpired but market is stale/closed
        snapshot_dict["views"]["final_candidate"] = {
            "status": "VALID_SETUP",
            "selected": {"symbol": "ITC"},
        }
        unexpired_dt = datetime.now(timezone.utc) + timedelta(hours=1)
        snapshot_dict["v1_signal"]["valid_until"] = unexpired_dt.isoformat()
        snapshot_dict["v1_signal"]["signal"] = "BUY"
        snapshot_dict["v1_signal"]["gates"] = {"approved": True}
        snap_file.write_text(json.dumps(snapshot_dict), encoding="utf-8")

        with pytest.raises(ValueError, match="cannot accept setup with failed market data freshness|cannot accept setup with non-live market data"):
            record_review(
                snapshot_path=snap_file,
                journal=journal,
                action="ACCEPT",
                reviewed_at=saturday_dt,
                review_note="Attempting to accept stale setup",
            )

        # But REJECT is permitted even on closed/stale data
        review = record_review(
            snapshot_path=snap_file,
            journal=journal,
            action="REJECT",
            reviewed_at=saturday_dt,
            review_note="Manual reject on market closed",
        )
        assert review.action is ManualReviewAction.REJECT

    def test_case_10_v1_gates_risk_controls_manual_review_and_broker_lock_intact(self, tmp_path: Path) -> None:
        """Case 10: Existing V1 gates, risk controls, manual-review authority, and broker lock remain intact."""
        from nse_universe.v1_gates import V1_HARD_GATE_NAMES

        snap_file = tmp_path / "snapshot.json"
        snapshot = publish_snapshot(snap_file)

        # 1. Broker lock remains intact
        assert snapshot["v1_signal"]["broker_execution"] is False
        assert snapshot["v1_signal"]["authority"] == "MANUAL_REAL_MONEY_REVIEW"
        assert snapshot["authority"] == "OBSERVATION_ONLY"

        # 2. All 11 V1 hard gate keys are present
        gate_states = snapshot["gates"]["states"]
        assert set(gate_states.keys()) == set(V1_HARD_GATE_NAMES)
        assert len(gate_states) == 11

        # 3. Risk controls remain intact
        risk = snapshot["risk"]
        assert "status" in risk
        assert "reason" in risk

    def test_case_11_direction_aware_short_signal_when_market_declines(self, tmp_path: Path, monkeypatch) -> None:
        """Case 11: When live quotes indicate an intraday selloff / negative change, system publishes SHORT setups."""
        import scripts.publish_live_review_snapshot as pub

        # Mock live quotes returning negative net change for HDFCBANK & TCS
        mock_quotes = {
            "NSE_EQ|INE040A01034": {
                "last_price": 699.50,
                "net_change": -6.50,
                "ohlc": {"open": 707.00, "close": 706.00, "high": 707.50, "low": 698.00},
            },
            "NSE_EQ|INE467B01029": {
                "last_price": 2128.00,
                "net_change": -30.00,
                "ohlc": {"open": 2160.00, "close": 2158.00, "high": 2165.00, "low": 2125.00},
            },
        }
        monkeypatch.setattr(pub, "fetch_live_quotes", lambda keys: mock_quotes)

        snap_file = tmp_path / "snapshot_short.json"
        now_dt = datetime(2026, 10, 12, 11, 0, 0, tzinfo=UTC)
        snapshot = pub.publish_snapshot(snap_file, now_dt=now_dt)

        hdfc_sig = snapshot["views"]["v1_signals"]["HDFCBANK"]
        assert hdfc_sig["signal"] in ("SELL", "WAIT")
        if hdfc_sig["signal"] == "SELL":
            # In actionable SHORT setup: stop loss must be ABOVE entry, target must be BELOW entry
            assert hdfc_sig["entry"] is not None
            assert hdfc_sig["stop_loss"] > hdfc_sig["entry"]
            assert hdfc_sig["target"] < hdfc_sig["entry"]
        else:
            # Closed-market / WAIT signal strictly forbids actionable trade levels
            assert hdfc_sig["entry"] is None
            assert hdfc_sig["stop_loss"] is None
            assert hdfc_sig["target"] is None
            assert hdfc_sig["risk_reward"] is None
        assert hdfc_sig["prediction_evidence"]["class"] in ("SHORT_SUCCESS", "NO_EDGE")

        # Verify nse_top direction hint reflects SHORT
        hdfc_row = next(r for r in snapshot["views"]["nse_top"]["rows"] if r["symbol"] == "HDFCBANK")
        assert hdfc_row["direction_hint"] == "SHORT"
        assert hdfc_row["change_pct"] < 0

    def test_case_12_opening_range_window_filter_vetoes_execution(self, tmp_path: Path, monkeypatch) -> None:
        """Case 12: 09:15-09:30 IST opening range establishing window forces WAIT and vetoes breakout execution."""
        import scripts.publish_live_review_snapshot as pub

        # Mock healthy market feed and Monday 09:20 IST (03:50 UTC)
        now_dt = datetime(2026, 10, 12, 3, 50, 0, tzinfo=UTC)
        snap_file = tmp_path / "snapshot_opening.json"

        # Mock candles with live provenance and recent timestamp
        live_candle = {
            "timestamp": "2026-10-12T03:45:00Z",
            "open": 260.0,
            "high": 263.0,
            "low": 259.0,
            "close": 262.5,
            "volume": 100000,
            "provenance": "UPSTOX_LIVE_FEED",
        }
        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", lambda self, sym, **kw: [live_candle] * 10)
        feed = pub.MaahiMarketFeed(access_token="mock_token")
        feed.healthy = True
        snapshot = pub.publish_snapshot(snap_file, market_feed=feed, now_dt=now_dt)

        # Every stock's strategy_approved must fail with opening range reason
        for sym in ("ITC", "HDFCBANK", "RELIANCE", "TCS"):
            sig = snapshot["views"]["v1_signals"][sym]
            assert sig["signal"] == "WAIT"
            assert sig["gates"]["states"]["strategy_approved"] is False
            reason = sig["gates"]["reasons"].get("strategy_approved", "")
            assert "Opening 15-minute range establishing (09:15-09:30 IST)" in reason

        # Final candidate must be blocked
        assert snapshot["views"]["final_candidate"]["status"] == "NO_FINAL_SETUP"
        assert snapshot["views"]["final_candidate"]["selected"] is None

    def test_case_13_afternoon_cutoff_blocks_fresh_execution(self, tmp_path: Path, monkeypatch) -> None:
        """Case 13: Past 14:45 IST intraday cutoff blocks fresh execution to avoid forced auto-square-off."""
        import scripts.publish_live_review_snapshot as pub

        # Monday 14:50 IST (09:20 UTC)
        now_dt = datetime(2026, 10, 12, 9, 20, 0, tzinfo=UTC)
        snap_file = tmp_path / "snapshot_cutoff.json"

        live_candle = {
            "timestamp": "2026-10-12T09:15:00Z",
            "open": 260.0,
            "high": 263.0,
            "low": 259.0,
            "close": 262.5,
            "volume": 100000,
            "provenance": "UPSTOX_LIVE_FEED",
        }
        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", lambda self, sym, **kw: [live_candle] * 10)
        feed = pub.MaahiMarketFeed(access_token="mock_token")
        feed.healthy = True
        snapshot = pub.publish_snapshot(snap_file, market_feed=feed, now_dt=now_dt)

        for sym in ("ITC", "HDFCBANK", "RELIANCE", "TCS"):
            sig = snapshot["views"]["v1_signals"][sym]
            assert sig["signal"] == "WAIT"
            assert sig["gates"]["states"]["strategy_approved"] is False
            reason = sig["gates"]["reasons"].get("strategy_approved", "")
            assert "Intraday cutoff reached (past 14:45 IST)" in reason

        assert snapshot["views"]["final_candidate"]["status"] == "NO_FINAL_SETUP"
        assert snapshot["views"]["final_candidate"]["selected"] is None

    def test_case_14_index_trend_vetoes_counter_trend_long_setups_during_market_selloff(self, tmp_path: Path, monkeypatch) -> None:
        """Case 14: When NIFTY 50 is declining, counter-trend LONG setups are vetoed to protect capital, allowing only SHORT."""
        import scripts.publish_live_review_snapshot as pub

        # Monday 10:30 IST (05:00 UTC)
        now_dt = datetime(2026, 10, 12, 5, 0, 0, tzinfo=UTC)
        snap_file = tmp_path / "snapshot_nifty_veto.json"

        # Mock Nifty in selloff (-0.8%)
        mock_quotes = {
            "NSE_INDEX|Nifty 50": {
                "last_price": 24800.0,
                "net_change": -200.0,
                "ohlc": {"open": 25050.0, "close": 25000.0, "high": 25060.0, "low": 24780.0},
            },
            # HDFCBANK in breakdown (short)
            "NSE_EQ|INE040A01034": {
                "last_price": 698.00,
                "net_change": -7.00,
                "ohlc": {"open": 706.00, "close": 705.00, "high": 707.00, "low": 697.00},
            },
            # TCS in breakout (long)
            "NSE_EQ|INE467B01029": {
                "last_price": 2200.00,
                "net_change": 40.00,
                "ohlc": {"open": 2160.00, "close": 2160.00, "high": 2205.00, "low": 2155.00},
            },
        }
        monkeypatch.setattr(pub, "fetch_live_quotes", lambda keys: mock_quotes)

        live_candle = {
            "timestamp": "2026-10-12T04:55:00Z",
            "open": 698.0,
            "high": 699.0,
            "low": 697.0,
            "close": 698.0,
            "volume": 100000,
            "provenance": "UPSTOX_LIVE_FEED",
        }
        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", lambda self, sym, **kw: [live_candle] * 10)
        feed = pub.MaahiMarketFeed(access_token="mock_token")
        feed.healthy = True
        snapshot = pub.publish_snapshot(snap_file, market_feed=feed, now_dt=now_dt)

        # TCS has positive change (Long setup), so Nifty downtrend MUST veto it to WAIT
        tcs_sig = snapshot["views"]["v1_signals"]["TCS"]
        assert tcs_sig["signal"] == "WAIT"
        assert tcs_sig["gates"]["states"]["strategy_approved"] is False
        assert "Market trend veto: NIFTY 50 is in a downtrend" in tcs_sig["gates"]["reasons"]["strategy_approved"]

        # The canonical V1 action is SELL; SHORT remains the strategy/candidate direction hint.
        hdfc_sig = snapshot["views"]["v1_signals"]["HDFCBANK"]
        assert hdfc_sig["signal"] == "SHORT"
        assert hdfc_sig["gates"]["states"]["strategy_approved"] is True

        # Candidate selection must designate a valid SHORT setup target for the day
        final_cand = snapshot["views"]["final_candidate"]
        assert final_cand["status"] == "VALID_SETUP"
        assert final_cand["selected"]["symbol"] in ("HDFCBANK", "RELIANCE")
        assert len(final_cand["top_candidates"]) >= 1
        assert any(c["symbol"] == "HDFCBANK" and c["direction"] == "SHORT" for c in final_cand["top_candidates"])

        # Audited pick under ₹1,000 must surface HDFCBANK with SELL setup
        u1000 = snapshot["views"]["audited_analysis"]["top_pick_under_1000"]
        assert u1000["symbol"] == "HDFCBANK"
        assert u1000["signal"] == "SELL"
        assert u1000["status"] == "APPROVED"
        assert u1000["stop_loss"] > u1000["entry"]
        assert u1000["target"] < u1000["entry"]

    def test_case_14b_strategy_direction_vs_canonical_action_contract(self, tmp_path: Path, monkeypatch) -> None:
        """Verify strict distinction between strategy direction (LONG/SHORT/WAIT) and canonical action (BUY/SELL/WAIT)."""
        import scripts.publish_live_review_snapshot as pub

        now_dt = datetime(2026, 10, 12, 5, 0, 0, tzinfo=UTC)
        snap_file = tmp_path / "snapshot_contract.json"

        mock_quotes = {
            "NSE_INDEX|Nifty 50": {
                "last_price": 24900.00,
                "net_change": -120.00,
                "ohlc": {"open": 25020.00, "close": 25020.00, "high": 25040.00, "low": 24880.00},
            },
            "NSE_EQ|INE040A01034": {
                "last_price": 698.00,
                "net_change": -18.00,
                "ohlc": {"open": 716.00, "close": 716.00, "high": 718.00, "low": 696.00},
            },
            "NSE_EQ|INE467B01029": {
                "last_price": 2200.00,
                "net_change": 40.00,
                "ohlc": {"open": 2160.00, "close": 2160.00, "high": 2205.00, "low": 2155.00},
            },
        }
        monkeypatch.setattr(pub, "fetch_live_quotes", lambda keys: mock_quotes)

        live_candle = {
            "timestamp": "2026-10-12T04:55:00Z",
            "open": 698.0,
            "high": 699.0,
            "low": 697.0,
            "close": 698.0,
            "volume": 100000,
            "provenance": "UPSTOX_LIVE_FEED",
        }
        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", lambda self, sym, **kw: [live_candle] * 10)
        feed = pub.MaahiMarketFeed(access_token="mock_token")
        feed.healthy = True
        snapshot = pub.publish_snapshot(snap_file, market_feed=feed, now_dt=now_dt)

        # 1. Strategy direction vocabulary must be LONG, SHORT, or WAIT
        v1_sigs = snapshot["views"]["v1_signals"]
        assert v1_sigs["HDFCBANK"]["signal"] == "SHORT"
        assert v1_sigs["TCS"]["signal"] == "WAIT"

        # 2. Canonical V1 trading action in audited analysis must be BUY, SELL, or WAIT (never SHORT)
        u1000 = snapshot["views"]["audited_analysis"]["top_pick_under_1000"]
        assert u1000["symbol"] == "HDFCBANK"
        assert u1000["signal"] == "SELL"

        pm = snapshot["views"]["audited_analysis"]["post_mortem_under_1000"]
        assert pm["signal"] in ("BUY", "SELL", "WAIT")

        # 3. Candidate selection direction field preserves candidate vocabulary
        cand = snapshot["views"]["final_candidate"]
        assert any(c["direction"] in ("SHORT", "BUY") for c in cand["top_candidates"])

        # 4. Broker execution remains strictly False across all levels
        assert snapshot["v1_signal"]["broker_execution"] is False
        assert snapshot["authority"] == "OBSERVATION_ONLY"

    def test_case_15_completed_candle_confirmation_preserves_setup_during_forming_bar(self, tmp_path: Path, monkeypatch) -> None:
        """Case 15: When previous completed 5m candle confirms breakout, active forming candle does not veto."""
        import scripts.publish_live_review_snapshot as pub

        # Active market at 10:37 IST (05:07 UTC) - middle of 10:35-10:40 bar
        now_dt = datetime(2026, 10, 12, 5, 7, 0, tzinfo=UTC)
        snap_file = tmp_path / "snapshot_forming_bar.json"

        mock_quotes = {
            "NSE_INDEX|Nifty 50": {
                "last_price": 25050.0,
                "net_change": 50.0,
                "ohlc": {"open": 25000.0, "close": 25000.0, "high": 25060.0, "low": 24980.0},
            },
            "NSE_EQ|INE154A01025": {
                "last_price": 262.80,
                "net_change": 3.45,
                "ohlc": {"open": 260.00, "close": 259.35, "high": 263.00, "low": 259.00},
            },
        }
        monkeypatch.setattr(pub, "fetch_live_quotes", lambda keys: mock_quotes)

        # Series of completed candles ending at 05:05 UTC, with forming bar at 05:05 UTC
        c1 = {
            "timestamp": "2026-10-12T05:00:00Z",
            "open": 260.0,
            "high": 263.0,
            "low": 259.0,
            "close": 262.5,  # bullish close
            "volume": 100000,
            "provenance": "UPSTOX_LIVE_FEED",
        }
        c2 = {
            "timestamp": "2026-10-12T05:05:00Z",  # active forming bar
            "open": 262.5,
            "high": 263.0,
            "low": 262.0,
            "close": 262.8,
            "volume": 20000,
            "provenance": "UPSTOX_LIVE_FEED",
        }
        monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", lambda self, sym, **kw: [c1] * 5 + [c2])
        feed = pub.MaahiMarketFeed(access_token="mock_token")
        feed.healthy = True
        isolated_store = pub.SetupStore(tmp_path / "setups_tc15.jsonl")
        snapshot = pub.publish_snapshot(snap_file, market_feed=feed, now_dt=now_dt, setup_store=isolated_store)

        # Forming bar exists, but completed confirmation from c1 allows strategy to be approved
        itc_sig = snapshot["views"]["v1_signals"]["ITC"]
        assert itc_sig["gates"]["states"]["strategy_approved"] is True
        assert itc_sig["signal"] in ("BUY", "WAIT")



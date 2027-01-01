"""Tests for M20.2 MaahiMarketFeed."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from maahi.market_feed import MaahiMarketFeed


class TestMaahiMarketFeed(unittest.TestCase):
    def test_init_and_config(self) -> None:
        feed = MaahiMarketFeed(access_token="test_token")
        self.assertTrue(feed.is_configured())
        self.assertIn("ITC", feed.instrument_map)
        self.assertIn("RELIANCE", feed.instrument_map)

    def test_unconfigured_feed(self) -> None:
        feed = MaahiMarketFeed(access_token="")
        self.assertFalse(feed.is_configured())
        self.assertEqual(feed.fetch_quotes(["ITC"]), {})
        self.assertEqual(feed.fetch_candles("ITC"), [])

    def test_fetch_quotes_mocked(self) -> None:
        mock_session = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "data": {
                "NSE_EQ|INE154A01025": {"last_price": 266.50},
                "NSE_EQ|INE002A01018": {"last_price": 1180.20},
            }
        }
        mock_session.get.return_value = mock_resp

        feed = MaahiMarketFeed(access_token="valid_token", session=mock_session)
        quotes = feed.fetch_quotes(["ITC", "RELIANCE"])
        self.assertEqual(quotes["ITC"], 266.50)
        self.assertEqual(quotes["RELIANCE"], 1180.20)

    def test_candle_cache_refreshes_faster_during_market_hours(self) -> None:
        cached = [{"timestamp": "2026-10-09T15:25:00+05:30", "close": 266.2}]

        # During market hours, a 15-second-old candle cache must be refreshed.
        live_session = MagicMock()
        live_response = MagicMock()
        live_response.status_code = 400  # Stop before parsing a response body.
        live_session.get.return_value = live_response
        live_feed = MaahiMarketFeed(access_token="valid_token", session=live_session)
        live_feed.get_session_state = MagicMock(return_value=SimpleNamespace(is_open=True))
        live_feed._candle_query_cache[("ITC", 5, 2)] = (100.0, cached)

        with patch("maahi.market_feed.monotonic", return_value=115.0):
            live_feed.fetch_candles("ITC", timeframe_minutes=5, lookback_days=2)

        live_session.get.assert_called_once()

        # Outside market hours, the same cache age remains reusable.
        closed_session = MagicMock()
        closed_feed = MaahiMarketFeed(access_token="valid_token", session=closed_session)
        closed_feed.get_session_state = MagicMock(return_value=SimpleNamespace(is_open=False))
        closed_feed._candle_query_cache[("ITC", 5, 2)] = (100.0, cached)

        with patch("maahi.market_feed.monotonic", return_value=115.0):
            result = closed_feed.fetch_candles("ITC", timeframe_minutes=5, lookback_days=2)

        self.assertEqual(result, cached)
        closed_session.get.assert_not_called()

    def test_fetch_candles_mocked(self) -> None:
        mock_session = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "data": {
                "candles": [
                    ["2026-10-09T15:25:00+05:30", 266.0, 266.4, 265.8, 266.2, 10000, 0],
                    ["2026-10-09T15:20:00+05:30", 265.5, 266.1, 265.4, 266.0, 8500, 0],
                ]
            }
        }
        mock_session.get.return_value = mock_resp

        feed = MaahiMarketFeed(access_token="valid_token", session=mock_session)
        candles = feed.fetch_candles("ITC", timeframe_minutes=5)
        self.assertEqual(len(candles), 2)
        # Should be chronological (oldest first)
        self.assertEqual(candles[0]["timestamp"], "2026-10-09T15:20:00+05:30")
        self.assertEqual(candles[0]["close"], 266.0)
        self.assertEqual(candles[1]["timestamp"], "2026-10-09T15:25:00+05:30")
        self.assertEqual(candles[1]["close"], 266.2)


"""Tests for M20.2 MaahiMarketFeed."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock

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


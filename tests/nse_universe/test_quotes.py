"""Regression tests for invalid Upstox quote handling."""

from nse_universe.quotes import UpstoxQuoteClient


def test_fetch_skips_zero_price_quote(monkeypatch):
    client = object.__new__(UpstoxQuoteClient)
    client.access_token = "test"
    client.batch_size = 500
    client.timeout = 20

    class Instrument:
        symbol = "AAA"
        instrument_key = "NSE_EQ|AAA"

    client._get = lambda keys: {
        "NSE_EQ:AAA": {
            "instrument_token": "NSE_EQ|AAA",
            "last_price": 0,
            "volume": 0,
        }
    }

    assert client.fetch((Instrument(),)) == ()


def test_fetch_keeps_valid_quote(monkeypatch):
    client = object.__new__(UpstoxQuoteClient)
    client.access_token = "test"
    client.batch_size = 500
    client.timeout = 20

    class Instrument:
        symbol = "AAA"
        instrument_key = "NSE_EQ|AAA"

    client._get = lambda keys: {
        "NSE_EQ:AAA": {
            "instrument_token": "NSE_EQ|AAA",
            "last_price": 100,
            "volume": 1000,
            "prev_close_price": 99,
        }
    }

    quotes = client.fetch((Instrument(),))
    assert len(quotes) == 1
    assert quotes[0].last_price == 100

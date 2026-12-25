"""Tests for LiveUpstoxScalpingFeed non-blocking wiring."""

from __future__ import annotations

from pathlib import Path
import time

from trading.live_upstox_scalping_feed import LiveUpstoxScalpingFeed, build_scalping_instrument_map


def test_instrument_map_resolves_nifty_25_and_feed_processes_v3_payload(tmp_path: Path) -> None:
    imap = build_scalping_instrument_map()
    assert len(imap) >= 20
    assert imap["RELIANCE"] == "NSE_EQ|INE002A01018"

    feed = LiveUpstoxScalpingFeed()
    ts_ms = int(time.time() * 1000)
    payload = {
        "feeds": {
            "NSE_INDEX|Nifty 50": {
                "fullFeed": {
                    "indexFF": {
                        "ltpc": {"ltp": 25550.25, "ltq": 0, "ltt": ts_ms},
                        "atp": 25540.0,
                    }
                }
            },
            "NSE_EQ|INE002A01018": {
                "fullFeed": {
                    "marketFF": {
                        "ltpc": {"ltp": 1248.50, "ltq": 250, "ltt": ts_ms},
                        "vtt": 150000,
                        "atp": 1245.10,
                        "marketLevel": {
                            "bidAskQuote": [
                                {"bidP": 1248.40, "bidQ": 500, "noOfBidOrders": 4, "askP": 1248.55, "askQ": 420, "noOfAskOrders": 3},
                            ]
                        },
                    }
                }
            },
        }
    }
    feed._process_decoded_message(payload)
    feed._refresh_watchlist()

    wl = feed.watchlist_selector.get_watchlist_payload()
    assert wl["nifty_ltp"] == 25550.25
    assert wl["last_refresh_ist"] is not None
    rel = next(x for x in wl["stocks_in_play"] if x["symbol"] == "RELIANCE")
    assert rel["ltp"] == 1248.50
    assert rel["vwap"] == 1245.10
    assert feed.scalping_manager.executor.paper_trading is True

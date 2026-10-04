from datetime import datetime, timezone

import pandas as pd

from nse_universe.models import QuoteSnapshot
from nse_universe.ranking import CandidateRanker


def _row(symbol, sector, sector_status):
    quote = QuoteSnapshot(
        symbol=symbol,
        instrument_key=f"NSE_EQ|{symbol}",
        timestamp=pd.Timestamp(datetime.now(timezone.utc)),
        last_price=100.0,
        prev_close=100.0,
        volume=100_000,
        average_price=100.0,
        net_change=2.0,
        total_buy_quantity=1_000,
        total_sell_quantity=500,
    )
    from nse_universe.models import EquityInstrument

    return {
        "instrument": EquityInstrument(
            symbol=symbol,
            name=f"{symbol} LTD",
            isin=f"IN000000000{len(symbol)}",
            instrument_key=f"NSE_EQ|{symbol}",
        ),
        "quote": quote,
        "turnover": 10_000_000.0,
        "change_pct": 0.02,
        "liquidity_score": 0.8,
        "market_score": 0.9,
        "direction_hint": "LONG",
        "reasons": ("positive momentum", "liquid"),
        "sector": sector,
        "sector_status": sector_status,
    }


def test_ranker_preserves_sector_unavailable_status():
    candidate = CandidateRanker().rank(
        [_row("AAA", None, "UNAVAILABLE")],
        {},
    )[0]

    assert candidate.sector is None
    assert candidate.sector_status == "UNAVAILABLE"
    assert "sector unavailable" in candidate.reasons
    assert candidate.as_dict()["sector_status"] == "UNAVAILABLE"


def test_ranker_preserves_sector_available_status():
    candidate = CandidateRanker().rank(
        [_row("AAA", "NIFTY_IT", "AVAILABLE")],
        {"NIFTY_IT": 1.0},
    )[0]

    assert candidate.sector == "NIFTY_IT"
    assert candidate.sector_status == "AVAILABLE"
    assert "sector strength" in candidate.reasons

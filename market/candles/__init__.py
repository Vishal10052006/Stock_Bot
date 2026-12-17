"""Canonical candlestick and multi-timeframe candle aggregation package."""

from market.candles.models import Candle
from market.candles.aggregator import CandleAggregator
from market.candles.multi_timeframe import (
    SUPPORTED_TIMEFRAMES,
    TIMEFRAME_RANK,
    parse_timeframe_string,
    timeframe_to_minutes,
    aggregate_candles,
    SymbolTimeframeStore,
    MultiTimeframeCandleEngine,
    MULTI_TIMEFRAME_ENGINE,
)

__all__ = [
    "Candle",
    "CandleAggregator",
    "SUPPORTED_TIMEFRAMES",
    "TIMEFRAME_RANK",
    "parse_timeframe_string",
    "timeframe_to_minutes",
    "aggregate_candles",
    "SymbolTimeframeStore",
    "MultiTimeframeCandleEngine",
    "MULTI_TIMEFRAME_ENGINE",
]


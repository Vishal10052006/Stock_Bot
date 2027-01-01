"""Modular Multi-Strategy Quantitative StockBot package."""

from stockbot.engine import MultiStrategyStockBot
from stockbot.models import BotConsensusResponse, MarketSnapshot, SignalType, StrategyResponse
from stockbot.recommender import BestTradeRecommender, TradeRecommendation
from stockbot.strategies import (
    BaseStrategy,
    IntradayMomentumNoiseBandStrategy,
    OpeningRangeBreakoutStrategy,
    OrderFlowImbalanceStrategy,
    StatisticalArbitrageStrategy,
    VWAPTrendFollowingStrategy,
)

__all__ = [
    "BaseStrategy",
    "BestTradeRecommender",
    "BotConsensusResponse",
    "IntradayMomentumNoiseBandStrategy",
    "MarketSnapshot",
    "MultiStrategyStockBot",
    "OpeningRangeBreakoutStrategy",
    "OrderFlowImbalanceStrategy",
    "SignalType",
    "StatisticalArbitrageStrategy",
    "StrategyResponse",
    "TradeRecommendation",
    "VWAPTrendFollowingStrategy",
]

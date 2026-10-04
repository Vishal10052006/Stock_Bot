"""Immutable contracts for U01-U05 universe scanning."""
from __future__ import annotations
from dataclasses import dataclass, field
import hashlib, json, math
from typing import Any
import pandas as pd


def _finite(value: Any, name: str) -> float:
    result=float(value)
    if not math.isfinite(result): raise ValueError(f"{name} must be finite")
    return result

@dataclass(frozen=True, slots=True)
class EquityInstrument:
    symbol: str
    name: str
    isin: str
    instrument_key: str
    exchange: str = "NSE"
    segment: str = "NSE_EQ"
    instrument_type: str = "EQ"
    security_type: str = "NORMAL"
    lot_size: float = 1.0
    tick_size: float = 0.05
    def __post_init__(self):
        vals=("symbol","name","isin","instrument_key")
        for f in vals:
            if not str(getattr(self,f)).strip(): raise ValueError(f"{f} must not be empty")
        object.__setattr__(self,"symbol",self.symbol.strip().upper())
        object.__setattr__(self,"isin",self.isin.strip().upper())
        object.__setattr__(self,"instrument_key",self.instrument_key.strip())
        object.__setattr__(self,"exchange",self.exchange.strip().upper())
        object.__setattr__(self,"segment",self.segment.strip().upper())
        object.__setattr__(self,"instrument_type",self.instrument_type.strip().upper())
        object.__setattr__(self,"security_type",self.security_type.strip().upper())
        if self.lot_size <= 0 or self.tick_size <= 0: raise ValueError("lot_size/tick_size must be positive")

@dataclass(frozen=True, slots=True)
class UniverseSnapshot:
    as_of: pd.Timestamp
    source: str
    instruments: tuple[EquityInstrument,...]
    fingerprint: str=field(init=False)
    def __post_init__(self):
        ts=pd.Timestamp(self.as_of)
        if ts.tzinfo is None: raise ValueError("as_of must be timezone-aware")
        symbols=[x.symbol for x in self.instruments]
        if len(symbols)!=len(set(symbols)): raise ValueError("duplicate universe symbols")
        object.__setattr__(self,"as_of",ts)
        payload={"as_of":ts.isoformat(),"source":self.source,"symbols":symbols,"keys":[x.instrument_key for x in self.instruments]}
        object.__setattr__(self,"fingerprint",hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest())
    def as_dict(self): return {"as_of":self.as_of.isoformat(),"source":self.source,"count":len(self.instruments),"fingerprint":self.fingerprint,"instruments":[x.__dict__ if hasattr(x,"__dict__") else {"symbol":x.symbol,"name":x.name,"isin":x.isin,"instrument_key":x.instrument_key,"exchange":x.exchange,"segment":x.segment,"instrument_type":x.instrument_type,"security_type":x.security_type,"lot_size":x.lot_size,"tick_size":x.tick_size} for x in self.instruments]}

@dataclass(frozen=True, slots=True)
class QuoteSnapshot:
    symbol: str
    instrument_key: str
    timestamp: pd.Timestamp
    last_price: float
    prev_close: float | None
    volume: float
    average_price: float | None
    net_change: float | None
    total_buy_quantity: float | None
    total_sell_quantity: float | None
    def __post_init__(self):
        ts=pd.Timestamp(self.timestamp)
        if ts.tzinfo is None: raise ValueError("quote timestamp must be timezone-aware")
        object.__setattr__(self,"timestamp",ts); object.__setattr__(self,"symbol",self.symbol.strip().upper())
        if self.last_price<=0 or self.volume<0: raise ValueError("invalid quote price/volume")
        for f in ("prev_close","average_price","net_change","total_buy_quantity","total_sell_quantity"):
            v=getattr(self,f)
            if v is not None: _finite(v,f)

@dataclass(frozen=True, slots=True)
class Candidate:
    rank: int
    symbol: str
    instrument_key: str
    sector: str | None
    price: float
    change_pct: float
    turnover: float
    liquidity_score: float
    market_score: float
    sector_score: float
    opportunity_score: float
    direction_hint: str
    reasons: tuple[str,...]=()
    sector_status: str = "UNAVAILABLE"
    def __post_init__(self):
        if self.rank<1: raise ValueError("rank must be positive")
        if self.direction_hint not in {"LONG","SHORT","NEUTRAL"}: raise ValueError("invalid direction_hint")
        if self.sector_status not in {"AVAILABLE", "UNAVAILABLE"}: raise ValueError("invalid sector_status")
        for f in ("liquidity_score","market_score","sector_score","opportunity_score"):
            v=getattr(self,f)
            if not 0<=v<=1: raise ValueError(f"{f} must be in [0,1]")
    def as_dict(self): return {"rank":self.rank,"symbol":self.symbol,"instrument_key":self.instrument_key,"sector":self.sector,"sector_status":self.sector_status,"price":self.price,"change_pct":self.change_pct,"turnover":self.turnover,"liquidity_score":self.liquidity_score,"market_score":self.market_score,"sector_score":self.sector_score,"opportunity_score":self.opportunity_score,"direction_hint":self.direction_hint,"reasons":list(self.reasons)}

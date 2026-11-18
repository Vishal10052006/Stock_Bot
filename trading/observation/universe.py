"""Authoritative Instrument Universe Governance for STOCK_BOT Prospective Observation.

Enforces strict, single-source-of-truth instrument universe definition:
1. Canonical symbols: HDFCBANK, BHARTIARTL, ITC, RELIANCE, TCS.
2. Authoritative Upstox V3 instrument keys.
3. Deterministic SHA-256 configuration hash.
4. Fail-closed validation across scheduler, WebSocket subscriptions, candle aggregator, and candidate evaluators.
"""

from __future__ import annotations

import hashlib
import json
from typing import Mapping, Sequence

# Authoritative prospective universe (strictly ordered)
AUTHORITATIVE_UNIVERSE: tuple[str, ...] = (
    "HDFCBANK",
    "BHARTIARTL",
    "ITC",
    "RELIANCE",
    "TCS",
)

# Canonical Upstox V3 Instrument Keys (NSE Cash Segment)
AUTHORITATIVE_INSTRUMENT_MAP: dict[str, str] = {
    "HDFCBANK": "NSE_EQ|INE040A01034",
    "BHARTIARTL": "NSE_EQ|INE397D01024",
    "ITC": "NSE_EQ|INE154A01025",
    "RELIANCE": "NSE_EQ|INE002A01018",
    "TCS": "NSE_EQ|INE467B01029",
}

# Optional Benchmark Context
BENCHMARK_SYMBOL = "NIFTY_50"
BENCHMARK_INSTRUMENT_KEY = "NSE_INDEX|Nifty 50"


def compute_universe_config_hash(
    universe: Sequence[str] = AUTHORITATIVE_UNIVERSE,
    instrument_map: Mapping[str, str] = AUTHORITATIVE_INSTRUMENT_MAP,
) -> str:
    """Compute deterministic SHA-256 configuration hash of the approved universe."""
    payload = {
        "symbols": list(universe),
        "instrument_map": {k: instrument_map[k] for k in universe if k in instrument_map},
    }
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


UNIVERSE_CONFIG_HASH: str = compute_universe_config_hash()


def validate_symbol_in_universe(symbol: str) -> bool:
    """Validate whether a symbol belongs to the authoritative universe."""
    return symbol.strip().upper() in AUTHORITATIVE_UNIVERSE


def get_instrument_key(symbol: str) -> str:
    """Retrieve canonical Upstox instrument key or raise KeyError."""
    sym = symbol.strip().upper()
    if sym not in AUTHORITATIVE_INSTRUMENT_MAP:
        raise KeyError(f"Symbol '{sym}' is not in authoritative universe: {AUTHORITATIVE_UNIVERSE}")
    return AUTHORITATIVE_INSTRUMENT_MAP[sym]


def verify_pipeline_universe_consistency(pipeline_universe: Sequence[str]) -> bool:
    """Verify that a pipeline component uses the exact approved universe."""
    target = set(AUTHORITATIVE_UNIVERSE)
    current = set(pipeline_universe)
    if current != target:
        missing = target - current
        extra = current - target
        raise ValueError(
            f"Universe inconsistency detected! Missing: {missing}, Extra: {extra}. "
            f"Must match authoritative universe: {AUTHORITATIVE_UNIVERSE}"
        )
    return True

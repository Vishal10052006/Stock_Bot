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
INDIA_VIX_SYMBOL = "INDIA VIX"
INDIA_VIX_INSTRUMENT_KEY = "NSE_INDEX|India VIX"


def get_context_instrument_map() -> dict[str, str]:
    """Return context instrument keys (India VIX + optional UPSTOX_CONTEXT_INSTRUMENT_MAP futures)."""
    import os

    mapping: dict[str, str] = {
        INDIA_VIX_SYMBOL: INDIA_VIX_INSTRUMENT_KEY,
    }
    raw = os.getenv("UPSTOX_CONTEXT_INSTRUMENT_MAP", "").strip()
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, Mapping):
                for k, v in parsed.items():
                    ks = str(k).strip().upper()
                    vs = str(v).strip()
                    if ks and vs:
                        mapping[ks] = vs
        except Exception:
            pass
    return mapping

# Alias for Phase 4.x pilot universe
PILOT_5_UNIVERSE: tuple[str, ...] = AUTHORITATIVE_UNIVERSE
PILOT_5_INSTRUMENT_MAP: dict[str, str] = AUTHORITATIVE_INSTRUMENT_MAP

# Extended Evaluation Universes (Phases 5.x prospective validation)
EVALUATION_10_EQUITIES: tuple[str, ...] = (
    "AXISBANK",
    "BHARTIARTL",
    "HDFCBANK",
    "ICICIBANK",
    "INFY",
    "ITC",
    "LT",
    "RELIANCE",
    "SBIN",
    "TCS",
)

FULL_11_INSTRUMENT_UNIVERSE: tuple[str, ...] = (
    "NIFTY 50",
    "AXISBANK",
    "BHARTIARTL",
    "HDFCBANK",
    "ICICIBANK",
    "INFY",
    "ITC",
    "LT",
    "RELIANCE",
    "SBIN",
    "TCS",
)

FULL_INSTRUMENT_MAP: dict[str, str] = {
    "NIFTY 50": "NSE_INDEX|Nifty 50",
    "AXISBANK": "NSE_EQ|INE238A01034",
    "BHARTIARTL": "NSE_EQ|INE397D01024",
    "HDFCBANK": "NSE_EQ|INE040A01034",
    "ICICIBANK": "NSE_EQ|INE090A01021",
    "INFY": "NSE_EQ|INE009A01021",
    "ITC": "NSE_EQ|INE154A01025",
    "LT": "NSE_EQ|INE018A01030",
    "RELIANCE": "NSE_EQ|INE002A01018",
    "SBIN": "NSE_EQ|INE062A01020",
    "TCS": "NSE_EQ|INE467B01029",
}

# Standard 5-minute session bar counts (375 minutes per session = 75 bars/day/symbol)
BARS_PER_SESSION_PER_INSTRUMENT: int = 75
EXPECTED_BARS_PER_SESSION_PILOT_5: int = len(AUTHORITATIVE_UNIVERSE) * BARS_PER_SESSION_PER_INSTRUMENT  # 375
EXPECTED_BARS_PER_SESSION_10_EQUITIES: int = len(EVALUATION_10_EQUITIES) * BARS_PER_SESSION_PER_INSTRUMENT  # 750
EXPECTED_BARS_PER_SESSION_FULL_11: int = len(FULL_11_INSTRUMENT_UNIVERSE) * BARS_PER_SESSION_PER_INSTRUMENT  # 825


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


def validate_evaluation_symbol(symbol: str) -> bool:
    """Validate whether a symbol belongs to the 10-equity or benchmark evaluation universe."""
    return symbol.strip().upper() in FULL_INSTRUMENT_MAP


def get_evaluation_instrument_key(symbol: str) -> str:
    """Retrieve canonical Upstox instrument key from the extended evaluation universe."""
    sym = symbol.strip().upper()
    if sym not in FULL_INSTRUMENT_MAP:
        raise KeyError(f"Symbol '{sym}' is not in full evaluation universe: {FULL_11_INSTRUMENT_UNIVERSE}")
    return FULL_INSTRUMENT_MAP[sym]


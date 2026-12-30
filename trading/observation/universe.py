"""Authoritative Instrument Universe Governance for STOCK_BOT Prospective Observation.

Enforces strict, single-source-of-truth instrument universe definition:
1. Canonical symbols: HDFCBANK, BHARTIARTL, ITC, RELIANCE, TCS.
2. Authoritative Upstox V3 instrument keys.
3. Deterministic SHA-256 configuration hash.
4. Fail-closed validation across scheduler, WebSocket subscriptions, candle aggregator, and candidate evaluators.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import threading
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


_SAFE_LOB_TOKEN_RE = re.compile(r"[^A-Za-z0-9._-]+")
_CANONICAL_LOB_LOCK = threading.RLock()
_CANONICAL_LOB_MAP: dict[str, str] | None = None
_CTX_REVERSE_CACHE: tuple[str, dict[str, str]] | None = None


def _get_dynamic_context_reverse_map() -> dict[str, str]:
    """Return reverse mapping (instrument_key/token -> canonical alias) from UPSTOX_CONTEXT_INSTRUMENT_MAP."""
    global _CTX_REVERSE_CACHE
    raw = os.getenv("UPSTOX_CONTEXT_INSTRUMENT_MAP", "").strip()
    if not raw:
        return {}
    with _CANONICAL_LOB_LOCK:
        if _CTX_REVERSE_CACHE is not None and _CTX_REVERSE_CACHE[0] == raw:
            return _CTX_REVERSE_CACHE[1]
        rev: dict[str, str] = {}
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, Mapping):
                for alias, ikey in parsed.items():
                    alias_s = str(alias or "").strip()
                    ikey_s = str(ikey or "").strip()
                    if not alias_s or not ikey_s:
                        continue
                    canonical = _canonical_target_name(alias_s)
                    rev[ikey_s.upper()] = canonical
                    tok = _lob_token(ikey_s)
                    if tok:
                        rev[tok] = canonical
        except Exception:
            rev = {}
        _CTX_REVERSE_CACHE = (raw, rev)
        return rev


def _lob_token(raw: str) -> str:
    return _SAFE_LOB_TOKEN_RE.sub("_", raw.strip()).strip("_").upper()


def _canonical_target_name(sym: str) -> str:
    upper = sym.strip().upper()
    if upper in {"NIFTY 50", "NIFTY_50", "NSE_INDEX|NIFTY 50", "NSE_INDEX_NIFTY_50"}:
        return "NIFTY_50"
    if upper in {"INDIA VIX", "INDIA_VIX", "NSE_INDEX|INDIA VIX", "NSE_INDEX_INDIA_VIX"}:
        return "INDIA_VIX"
    if upper in {"NIFTY_FUT", "NSE_FO|58875", "NSE_FO_58875"}:
        return "NIFTY_FUT"
    return upper


def _get_canonical_lob_symbol_map() -> dict[str, str]:
    global _CANONICAL_LOB_MAP
    with _CANONICAL_LOB_LOCK:
        if _CANONICAL_LOB_MAP is not None:
            return _CANONICAL_LOB_MAP

        mapping: dict[str, str] = {}

        def _register(key_or_alias: str, target_sym: str) -> None:
            if not key_or_alias or not target_sym:
                return
            canonical = _canonical_target_name(target_sym)
            u_key = key_or_alias.strip().upper()
            t_key = _lob_token(key_or_alias)
            mapping[u_key] = canonical
            if t_key:
                mapping[t_key] = canonical

        # 1. Index & Future aliases
        _register("NSE_FO|58875", "NIFTY_FUT")
        _register("NIFTY_FUT", "NIFTY_FUT")
        _register("NSE_INDEX|Nifty 50", "NIFTY_50")
        _register("NIFTY 50", "NIFTY_50")
        _register("NIFTY_50", "NIFTY_50")
        _register("NSE_INDEX|India VIX", "INDIA_VIX")
        _register("INDIA VIX", "INDIA_VIX")
        _register("INDIA_VIX", "INDIA_VIX")

        # 2. Load Upstox NSE instrument master once if present on disk (non-EQ overwritten by EQ priority)
        nse_master = Path(__file__).resolve().parents[2] / "data" / "reference" / "upstox" / "NSE.json.gz"
        if nse_master.is_file():
            try:
                with gzip.open(nse_master, "rt", encoding="utf-8") as fh:
                    rows = json.load(fh)
                # Register non-EQ fallback first, then prioritize NSE_EQ EQ stocks
                for row in rows:
                    if row.get("segment") == "NSE_EQ" and row.get("instrument_type") != "EQ":
                        ikey = str(row.get("instrument_key") or "").strip()
                        tsym = str(row.get("trading_symbol") or "").strip()
                        if ikey and tsym:
                            _register(ikey, tsym)
                for row in rows:
                    if row.get("segment") == "NSE_EQ" and row.get("instrument_type") == "EQ":
                        ikey = str(row.get("instrument_key") or "").strip()
                        tsym = str(row.get("trading_symbol") or "").strip()
                        if ikey and tsym:
                            _register(ikey, tsym)
            except Exception:
                pass

        # 3. Static repo truth overlays (Authoritative + Full maps win on conflict)
        for sym, ikey in FULL_INSTRUMENT_MAP.items():
            _register(ikey, sym)
            _register(sym, sym)
        for sym, ikey in AUTHORITATIVE_INSTRUMENT_MAP.items():
            _register(ikey, sym)
            _register(sym, sym)

        _CANONICAL_LOB_MAP = mapping
        return mapping


def resolve_canonical_lob_symbol(
    symbol_or_key: str,
    *,
    extra_key_map: Mapping[str, str] | None = None,
) -> str:
    """Resolve an Upstox V3 instrument key or symbol alias into a canonical LOB symbol."""
    raw = str(symbol_or_key or "").strip()
    if not raw:
        return "UNKNOWN"

    upper = raw.upper()
    tok = _lob_token(raw)

    # Check dynamic NIFTY_FUT env override first so tests/deployments stay honored
    env_fut = os.getenv("NIFTY_FUT_INSTRUMENT_KEY", "NSE_FO|58875").strip()
    if env_fut and (upper == env_fut.upper() or tok == _lob_token(env_fut)):
        return "NIFTY_FUT"

    # Explicit caller overrides (e.g. pipeline reverse symbol map)
    if extra_key_map:
        for cand_k in (raw, upper, tok):
            hit = extra_key_map.get(cand_k)
            if hit:
                return _canonical_target_name(hit)
        for k, v in extra_key_map.items():
            ku = str(k).strip().upper()
            if upper == ku or tok == _lob_token(ku):
                return _canonical_target_name(str(v))

    # Dynamic reverse mapping from UPSTOX_CONTEXT_INSTRUMENT_MAP (alias -> instrument_key)
    ctx_rev = _get_dynamic_context_reverse_map()
    if upper in ctx_rev:
        return ctx_rev[upper]
    if tok in ctx_rev:
        return ctx_rev[tok]

    lob_map = _get_canonical_lob_symbol_map()
    if upper in lob_map:
        return lob_map[upper]
    if tok in lob_map:
        return lob_map[tok]
    return _canonical_target_name(upper)


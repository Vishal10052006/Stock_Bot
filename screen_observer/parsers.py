"""Optical and semantic parsing engine for Screen Observer (S01, S04, S06, S07, S08, S13).

Provides deterministic parsing, noise correction, unit/volume collision rejection,
field-specific bounds validation, semantic panel association, and ambiguity detection.
All observations remain non-authoritative.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from .contracts import (
    FieldUncertainty,
    IndicatorPanel,
    VisibleTradeFields,
)
from .evidence import IndicatorEvidence, TimeframeEvidence
from .ocr import OCRToken
from .timeframe import detect_timeframe_evidence, parse_timeframe_details
from .vision import INDICATORS

# UI control keywords and common desktop labels to reject as ticker symbols
_UI_CONTROL_WORDS = frozenset({
    "BUY", "SELL", "WATCHLIST", "ORDERS", "PORTFOLIO", "SETTINGS",
    "TRADINGVIEW", "UPSTOX", "MARKET", "LIMIT", "CHART", "ALERT",
    "ALERTS", "PUBLISH", "REPLAY", "LAYOUT", "SAVE", "CANDLE",
    "CANDLES", "INDICATOR", "INDICATORS", "TIMEFRAME", "POSITIONS",
    "HOLDINGS", "FUNDS", "DASHBOARD", "STATUS", "SEARCH", "MENU",
    "PROFILE", "SIGNOUT", "LOGOUT", "HELP", "NOTIFICATIONS", "TRADE",
    "QUANTITY", "PRICE", "TRIG", "TRIGGER", "DISCLOSED", "INTRADAY",
    "DELIVERY", "VALIDITY", "DAY", "IOC", "SL", "CANCEL", "MODIFY",
    "OVERVIEW", "ANALYTICS", "OPTION", "OPTIONS", "FUTURES", "DEPTH",
    "TERMINAL", "GROWW", "ZERODHA", "KITE", "FYERS", "ANGEL", "ANGELONE",
    "DHAN", "SHARE", "SHARING", "INVEST", "STOCKS", "EXPLORE", "MUTUAL",
})

# Suffixes and tokens that indicate volume, market cap, or currency counts rather than unit price
_VOLUME_OR_SCALE_PATTERNS = re.compile(
    r"(?:\b\d+(?:\.\d+)?\s*(?:CR|CRORE|CRORES|L|LAC|LAKH|LAKHS|K|M|B|BN|MN|TRADED|VOL|VOLUME|QTY|SHARES)\b)",
    re.IGNORECASE,
)

# Common OCR character substitutions in numeric strings
_OCR_NUMERIC_SUBSTITUTIONS = {
    "O": "0",
    "o": "0",
    "l": "1",
    "I": "1",
    "i": "1",
    "S": "5",
    "s": "5",
    "B": "8",
}


@functools.lru_cache(maxsize=1024)
def clean_ocr_numeric_text(raw_text: str) -> str:
    """Normalize common OCR misrecognitions in price strings when surrounded by digits."""
    s = raw_text.strip()
    # Replace comma used as decimal separator if exactly 2 decimals follow at the end: e.g. "2500,50" -> "2500.50"
    if re.search(r"^\d{1,7},\d{2}$", s):
        s = s.replace(",", ".")
    else:
        # Otherwise remove thousands comma separators (both standard 125,000 and Indian 1,25,000)
        s = s.replace(",", "")

    # Clean letter substitutions in numeric tokens if text is overwhelmingly digit-like
    if re.search(r"\d", s) and not re.search(r"[a-z]{3,}", s, re.IGNORECASE):
        cleaned_chars = []
        for ch in s:
            if ch in _OCR_NUMERIC_SUBSTITUTIONS:
                cleaned_chars.append(_OCR_NUMERIC_SUBSTITUTIONS[ch])
            else:
                cleaned_chars.append(ch)
        s = "".join(cleaned_chars)
    return s


def parse_currency_amount(
    text: str,
    *,
    min_value: float = 0.05,
    max_value: float = 1_000_000.0,
) -> tuple[float | None, float, dict[str, str]]:
    """Parse a visible price/rupee amount with strict noise and collision guards.

    Returns: (parsed_amount, confidence, diagnostics).
    """
    clean = text.strip()
    if not clean:
        return None, 0.0, {"reason": "empty_text"}

    diagnostics: dict[str, str] = {"raw_text": clean}

    # Reject percentage values: e.g. "+1.5%", "-0.25%"
    if "%" in clean or re.search(r"[-+]\s*\d+(?:\.\d+)?\s*%", clean):
        diagnostics["reason"] = "rejected_as_percentage"
        return None, 0.0, diagnostics

    # Reject volume or financial abbreviation collisions: e.g. "1.5M", "250K", "50Cr", "10L"
    if _VOLUME_OR_SCALE_PATTERNS.search(clean):
        diagnostics["reason"] = "rejected_as_volume_or_scale"
        return None, 0.0, diagnostics

    # Reject clock times / timestamps: e.g. "09:15:00", "15:30"
    if re.search(r"\b\d{1,2}:\d{2}(?::\d{2})?\b", clean):
        diagnostics["reason"] = "rejected_as_timestamp"
        return None, 0.0, diagnostics

    # Reject indicator parameter brackets: e.g. "(14)", "[20, 2]"
    if re.search(r"^\s*[\(\[]\s*\d+(?:[,\s]+\d+)*\s*[\)\]]\s*$", clean):
        diagnostics["reason"] = "rejected_as_indicator_params"
        return None, 0.0, diagnostics

    # Detect currency prefix or LTP keyword
    has_rupee = "₹" in clean
    has_rs = bool(re.search(r"\b(?:RS\.?|INR)\b", clean, re.IGNORECASE))
    has_ltp = bool(re.search(r"\b(?:LTP|LAST|PRICE)\b", clean, re.IGNORECASE))

    # Match numeric token following currency/LTP prefix, or standalone price token
    prefix_match = re.search(
        r"(?:(?:\b(?:RS\.?|INR|LTP|LAST|PRICE)|₹)\s*[:=]?\s*)([0-9IlOoSB,]+(?:\.[0-9IlOoSB]+)?)",
        clean,
        re.IGNORECASE,
    )
    if prefix_match:
        raw_num = prefix_match.group(1).rstrip(",.")
    else:
        # Standalone price token without currency/LTP prefix requires a decimal fraction
        standalone_match = re.search(
            r"(?:^|\s)([0-9IlOoSB]{1,7}(?:,[0-9IlOoSB]{2,3})*[.,][0-9IlOoSB]{1,4})(?:\s|$)",
            clean,
        )
        if standalone_match:
            raw_num = standalone_match.group(1).rstrip(",.")
        else:
            diagnostics["reason"] = "no_numeric_pattern_match"
            return None, 0.0, diagnostics

    cleaned_num = clean_ocr_numeric_text(raw_num)

    try:
        val = float(cleaned_num)
    except ValueError:
        diagnostics["reason"] = f"float_conversion_failed: {cleaned_num}"
        return None, 0.0, diagnostics

    # Validate reasonable price bounds
    if val < min_value or val > max_value:
        diagnostics["reason"] = f"value_out_of_bounds: {val} not in [{min_value}, {max_value}]"
        return None, 0.0, diagnostics

    # Determine confidence based on contextual indicators
    confidence = 0.60
    if has_rupee:
        confidence = 0.90
    elif has_rs or has_ltp:
        confidence = 0.85
    elif "." in cleaned_num:
        confidence = 0.70

    diagnostics["normalized"] = str(round(val, 4))
    diagnostics["has_prefix"] = str(has_rupee or has_rs or has_ltp)
    return round(val, 4), confidence, diagnostics


def parse_symbol_robust(
    lines: Iterable[str],
    tokens: Iterable[OCRToken] | None = None,
) -> tuple[str | None, float, FieldUncertainty]:
    """Extract and validate instrument symbol with conflict detection and UI word rejection."""
    candidates: list[tuple[str, float, str, str]] = []  # (symbol, conf, source_text, method)

    for line in lines:
        normalized = line.strip().upper()
        if not normalized:
            continue

        # Pattern 0: TradingView standard title format: e.g. "NIFTY 50 · 5 · NSE", "TCS · 5 · NSE", "RELIANCE · 1D · NSE"
        tv_title = re.search(
            r"\b([A-Z0-9.-]+(?:\s+[A-Z0-9]+)?)\s*[·•|\-]\s*([0-9]+[A-Za-z]?)\s*[·•|\-]\s*(NSE|BSE)\b",
            normalized,
        )
        if tv_title:
            ticker_raw, tf_raw, exch = tv_title.group(1).strip(), tv_title.group(2).strip(), tv_title.group(3).strip()
            ticker_clean = re.sub(r"[^A-Z0-9.-]", "", ticker_raw)
            if ticker_clean and ticker_clean not in _UI_CONTROL_WORDS:
                suffix = ".NS" if exch == "NSE" else ".BO"
                canonical = f"{ticker_clean}{suffix}"
                candidates.append((canonical, 0.95, line, "tradingview_title"))
                continue

        # Pattern 0b: Well-known Indian benchmark indices: e.g. "NIFTY 50", "BANK NIFTY", "SENSEX"
        idx_match = re.search(
            r"\b(NIFTY\s*50|NIFTY\s*BANK|BANK\s*NIFTY|BANKNIFTY|FINNIFTY|MIDCPNIFTY|SENSEX)\b",
            normalized,
        )
        if idx_match:
            idx_name = re.sub(r"\s+", "", idx_match.group(1))
            candidates.append((f"{idx_name}.NS", 0.90, line, "index_benchmark"))
            continue

        # Pattern 1: Exchange-prefixed symbol: e.g. "NSE:RELIANCE", "NSE : TCS", "BSE:INFY"
        prefixed = re.search(
            r"\b(NSE|BSE)\s*:\s*([A-Z0-9.-]{1,20})\b",
            normalized,
        )
        if prefixed:
            exch, ticker = prefixed.group(1), prefixed.group(2)
            ticker_clean = re.sub(r"[^A-Z0-9.-]", "", ticker)
            if ticker_clean and ticker_clean not in _UI_CONTROL_WORDS:
                suffix = ".NS" if exch == "NSE" else ".BO"
                canonical = f"{ticker_clean}{suffix}"
                candidates.append((canonical, 0.80, line, "exchange_prefix"))
                continue

        # Pattern 2: Suffix-notated ticker: e.g. "RELIANCE.NS", "TCS.BO"
        suffixed = re.search(
            r"\b([A-Z0-9-]{1,20}\.(?:NS|BO))\b",
            normalized,
        )
        if suffixed:
            cand = suffixed.group(1)
            base = cand.split(".")[0]
            if base not in _UI_CONTROL_WORDS:
                candidates.append((cand, 0.85, line, "suffix_notated"))
                continue

        # Pattern 3: Standalone equity symbol candidate (conservative)
        standalone = re.sub(r"[^A-Za-z0-9._-]", "", normalized)
        if re.fullmatch(r"[A-Z][A-Z0-9.-]{1,19}", standalone):
            if standalone not in _UI_CONTROL_WORDS and not re.search(r"^\d+$", standalone):
                candidates.append((standalone, 0.65, line, "standalone_token"))

    if not candidates:
        fu = FieldUncertainty(
            field_name="symbol",
            value=None,
            confidence=0.0,
            status="UNAVAILABLE",
            source="ocr",
            is_authoritative=False,
            diagnostics={"reason": "no_symbol_pattern_detected"},
        )
        return None, 0.0, fu

    # Detect conflicts between distinct equity symbols
    unique_symbols = {c[0] for c in candidates}
    if len(unique_symbols) > 1:
        # Check if one candidate has significantly higher confidence (e.g. exchange-prefixed vs standalone)
        best_cand = max(candidates, key=lambda c: c[1])
        runner_up = max((c for c in candidates if c[0] != best_cand[0]), key=lambda c: c[1])
        if best_cand[1] - runner_up[1] < 0.20:
            # Ambiguous conflict between different tickers
            fu = FieldUncertainty(
                field_name="symbol",
                value=None,
                confidence=0.30,
                status="AMBIGUOUS",
                source="ocr",
                is_authoritative=False,
                diagnostics={
                    "reason": "multiple_conflicting_symbols_detected",
                    "candidates": ", ".join(sorted(unique_symbols)),
                },
            )
            return None, 0.30, fu

    # Select best candidate
    best = max(candidates, key=lambda c: c[1])
    sym, conf, raw, method = best
    fu = FieldUncertainty(
        field_name="symbol",
        value=sym,
        confidence=conf,
        status="OK",
        source="ocr",
        is_authoritative=False,
        diagnostics={"raw_token": raw, "method": method},
    )
    return sym, conf, fu


def parse_trade_fields_robust(
    lines: Iterable[str],
    tokens: Iterable[OCRToken] | None = None,
) -> tuple[VisibleTradeFields, dict[str, FieldUncertainty]]:
    """Extract visible LTP, order status, quantity, and order type with full uncertainty contracts."""
    ltp_candidates: list[tuple[float, float, dict[str, str]]] = []
    order_status = "UNKNOWN"
    status_conf = 0.0
    quantity: float | None = None
    qty_conf = 0.0
    order_type: str | None = None
    type_conf = 0.0

    status_patterns = [
        (re.compile(r"\b(?:FILLED|EXECUTED|COMPLETED)\b", re.I), "FILLED", 0.90),
        (re.compile(r"\b(?:PENDING|OPEN|TRIGGER PENDING)\b", re.I), "PENDING", 0.85),
        (re.compile(r"\b(?:CANCELLED|CANCELED)\b", re.I), "CANCELLED", 0.85),
        (re.compile(r"\b(?:REJECTED)\b", re.I), "REJECTED", 0.85),
    ]

    for line in lines:
        line_clean = line.strip()
        if not line_clean:
            continue

        # Status detection
        for pat, stat, conf in status_patterns:
            if pat.search(line_clean) and conf > status_conf:
                order_status = stat
                status_conf = conf

        # Order type (BUY/SELL)
        has_buy = bool(re.search(r"\bBUY\b", line_clean, re.I))
        has_sell = bool(re.search(r"\bSELL\b", line_clean, re.I))
        if has_buy and not has_sell:
            order_type = "BUY"
            type_conf = 0.80
        elif has_sell and not has_buy:
            order_type = "SELL"
            type_conf = 0.80

        # Quantity detection
        qty_match = re.search(
            r"\b(?:QTY|QUANTITY|SHARES|LOTS?)\s*[:=]?\s*([0-9IlOoSB]{1,6}(?:\.[0-9IlOoSB]+)?)\b",
            line_clean,
            re.I,
        )
        if qty_match:
            cleaned_qty = clean_ocr_numeric_text(qty_match.group(1))
            try:
                q = float(cleaned_qty)
                if q > 0:
                    quantity = q
                    qty_conf = 0.85
            except ValueError:
                pass

        # Price / LTP detection
        amount, p_conf, p_diag = parse_currency_amount(line_clean)
        if amount is not None:
            ltp_candidates.append((amount, p_conf, p_diag))

    # Evaluate LTP candidates
    chosen_ltp: float | None = None
    chosen_conf = 0.0
    ltp_status = "UNKNOWN"
    ltp_diag: dict[str, str] = {}

    if not ltp_candidates:
        ltp_status = "UNAVAILABLE"
        ltp_diag = {"reason": "no_price_candidate_found"}
    else:
        # Check if multiple conflicting prices exist
        unique_prices = {c[0] for c in ltp_candidates}
        if len(unique_prices) > 1:
            # If one has explicit prefix (has_prefix="True") and others don't, prefer it
            prefixed = [c for c in ltp_candidates if c[2].get("has_prefix") == "True"]
            if len({p[0] for p in prefixed}) == 1:
                chosen_ltp, chosen_conf, ltp_diag = prefixed[0]
                ltp_status = "OK"
            else:
                ltp_status = "AMBIGUOUS"
                chosen_conf = 0.35
                ltp_diag = {
                    "reason": "conflicting_price_candidates",
                    "prices": ", ".join(str(p) for p in sorted(unique_prices)),
                }
        else:
            chosen_ltp, chosen_conf, ltp_diag = ltp_candidates[0]
            ltp_status = "OK"

    ltp_fu = FieldUncertainty(
        field_name="ltp",
        value=chosen_ltp,
        confidence=chosen_conf,
        status=ltp_status,
        source="ocr",
        is_authoritative=False,
        diagnostics=ltp_diag,
    )

    status_fu = FieldUncertainty(
        field_name="order_status",
        value=order_status,
        confidence=status_conf,
        status="OK" if order_status != "UNKNOWN" else "UNKNOWN",
        source="ocr",
        is_authoritative=False,
    )

    qty_fu = FieldUncertainty(
        field_name="quantity",
        value=quantity,
        confidence=qty_conf,
        status="OK" if quantity is not None else "UNAVAILABLE",
        source="ocr",
        is_authoritative=False,
    )

    type_fu = FieldUncertainty(
        field_name="order_type",
        value=order_type,
        confidence=type_conf,
        status="OK" if order_type is not None else "UNAVAILABLE",
        source="ocr",
        is_authoritative=False,
    )

    trade_fields = VisibleTradeFields(
        ltp=chosen_ltp,
        order_status=order_status,
        quantity=quantity,
        order_type=order_type,
        confidence=chosen_conf,
        provenance="OBSERVED_SCREEN",
    )

    uncertainties = {
        "ltp": ltp_fu,
        "order_status": status_fu,
        "quantity": qty_fu,
        "order_type": type_fu,
    }
    return trade_fields, uncertainties


def parse_indicator_evidence_robust(
    tokens: Iterable[OCRToken],
    panels: Sequence[IndicatorPanel] = (),
) -> tuple[tuple[IndicatorEvidence, ...], dict[str, FieldUncertainty]]:
    """Extract indicator evidence with parameter parsing, numerical reading extraction, and panel linking."""
    from .indicators import _ALIASES, _PARAM_PATTERNS, _extract_indicator_params, _find_panel_for_token

    tokens_tuple = tuple(tokens)
    evidences: list[IndicatorEvidence] = []
    uncertainties: dict[str, FieldUncertainty] = {}

    line_groups: dict[tuple[int, int], list[OCRToken]] = {}
    for token in tokens_tuple:
        line_groups.setdefault((token.block_num, token.line_num), []).append(token)

    line_strings: dict[tuple[int, int], str] = {
        key: " ".join(t.text for t in toks) for key, toks in line_groups.items()
    }

    for token in tokens_tuple:
        token_upper = token.text.upper()
        line_str = line_strings.get((token.block_num, token.line_num), token.text)

        for indicator in INDICATORS:
            aliases = _ALIASES.get(indicator, (indicator,))
            matched_alias = next(
                (alias for alias in aliases if re.search(rf"\b{re.escape(alias)}\b", token_upper)),
                None,
            )
            if not matched_alias:
                continue

            confidence = max(0.0, min(1.0, token.confidence / 100.0))
            params = _extract_indicator_params(indicator, line_str)
            panel_id = _find_panel_for_token(token, panels)
            diagnostics: dict[str, str] = {"raw_line": line_str}

            # Extract separate numerical reading following the indicator and its parameters
            # Strip the matched indicator name and parameters from line_str first
            remainder = line_str
            # Remove indicator name
            remainder = re.sub(rf"\b{re.escape(matched_alias)}\b", "", remainder, flags=re.I)
            # Remove parameter brackets like (14) or [20, 2]
            remainder = re.sub(r"[\(\[]\s*[\d,.\s]+\s*[\)\]]", "", remainder)

            num_val: float | None = None
            num_match = re.search(r"\b(\d+(?:\.\d+)?)\b", remainder)
            if num_match:
                try:
                    val = float(num_match.group(1))
                    # Field-specific bounds validation
                    if indicator in ("RSI", "STOCHASTIC"):
                        if 0.0 <= val <= 100.0:
                            num_val = val
                            diagnostics["reading_status"] = "OK"
                        else:
                            diagnostics["reading_status"] = f"INVALID: {val} not in [0, 100]"
                    elif val > 0:
                        num_val = val
                        diagnostics["reading_status"] = "OK"
                except ValueError:
                    pass

            ev = IndicatorEvidence(
                name=indicator,
                confidence=round(confidence, 4),
                source="ocr",
                bbox=token.bbox,
                params=params,
                raw_label=token.text,
                panel_id=panel_id,
                numerical_value=num_val,
                is_authoritative=False,
                diagnostics=diagnostics,
            )
            evidences.append(ev)
            break

    # Deduplicate keeping highest confidence occurrence per indicator name
    unique: dict[str, IndicatorEvidence] = {}
    for ev in evidences:
        if ev.name not in unique or ev.confidence > unique[ev.name].confidence:
            unique[ev.name] = ev

    # Build field uncertainties
    for name, ev in unique.items():
        uncertainties[f"indicator_{name.lower()}"] = FieldUncertainty(
            field_name=f"indicator_{name.lower()}",
            value={"params": list(ev.params), "value": ev.numerical_value, "panel_id": ev.panel_id},
            confidence=ev.confidence,
            status="OK",
            source="ocr",
            is_authoritative=False,
            diagnostics=dict(ev.diagnostics),
        )

    return tuple(unique.values()), uncertainties

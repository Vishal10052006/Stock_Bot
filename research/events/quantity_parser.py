"""Deterministic extraction of financial quantities, currencies, and units.

Supports Indian currency notations (Crores, Lakhs, INR/Rs/₹), percentages,
basis points, per-share values, and YoY/QoQ temporal context.
"""
from __future__ import annotations

import re
from typing import Sequence

from research.events.taxonomy import FinancialQuantity

# Pre-compiled regex patterns
_AMT_INR_PATTERN = re.compile(
    r"(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d+)?)\s*(crores?|cr\.?|lakhs?|lac|mn|million|billion|bn)?\b",
    re.IGNORECASE,
)
_AMT_USD_PATTERN = re.compile(
    r"(?:\$|usd)\s*([\d,]+(?:\.\d+)?)\s*(million|mn|billion|bn)?\b",
    re.IGNORECASE,
)
_PCT_PATTERN = re.compile(
    r"(?:(?:up|down|rose|fell|surged|dropped|grew|declined|by)\s+)?([\d]+(?:\.\d+)?)\s*%(?:\s*(yoy|qoq))?\b",
    re.IGNORECASE,
)
_PER_SHARE_PATTERN = re.compile(
    r"(?:rs\.?|inr|₹)\s*([\d]+(?:\.\d+)?)\s*(?:per\s+share|/\s*share)\b",
    re.IGNORECASE,
)
_BPS_PATTERN = re.compile(
    r"([\d]+(?:\.\d+)?)\s*bps\b",
    re.IGNORECASE,
)

_METRIC_KEYWORDS = (
    ("net_profit", re.compile(r"\b(net\s+profit|pat|net\s+income|bottomline)\b", re.I)),
    ("revenue", re.compile(r"\b(revenue|sales|turnover|topline)\b", re.I)),
    ("ebitda", re.compile(r"\b(ebitda|operating\s+profit)\b", re.I)),
    ("order_value", re.compile(r"\b(order|contract|deal|mandate|bagged|wins?)\b", re.I)),
    ("dividend", re.compile(r"\b(dividend|payout)\b", re.I)),
    ("target_price", re.compile(r"\b(target\s+price|target|price\s+target)\b", re.I)),
    ("capex", re.compile(r"\b(capex|capital\s+expenditure|investment)\b", re.I)),
    ("npa", re.compile(r"\b(gross\s+npa|net\s+npa|npa|slippages)\b", re.I)),
    ("stake", re.compile(r"\b(stake|equity|holding|pledge)\b", re.I)),
)

_DIRECTION_UP = re.compile(r"\b(up|rose|rise|jump|surged?|gain|higher|grew|growth|beat|expand)\b", re.I)
_DIRECTION_DOWN = re.compile(r"\b(down|fell|fall|drop|slumped?|decline|lower|miss|loss|narrow|contract)\b", re.I)
_DIRECTION_FLAT = re.compile(r"\b(flat|unchanged|steady)\b", re.I)

_ESTIMATE_PATTERN = re.compile(r"\b(estimate|forecast|expected|target|guidance|outlook|projected)\b", re.I)
_PERIOD_PATTERN = re.compile(r"\b(q[1-4](?:\s*fy\d{2,4})?|fy\d{2,4}|h[1-2])\b", re.I)


def _clean_number(raw: str) -> float:
    return float(raw.replace(",", "").strip())


def parse_financial_quantities(text: str) -> tuple[FinancialQuantity, ...]:
    """Deterministically parse financial quantities from text."""
    if not text or not text.strip():
        return ()

    quantities: list[FinancialQuantity] = []
    seen_keys: set[tuple[str, float, str]] = set()

    # 1. Per-share amounts (dividends, EPS, etc.)
    for match in _PER_SHARE_PATTERN.finditer(text):
        val = _clean_number(match.group(1))
        start = max(0, match.start() - 60)
        end = min(len(text), match.end() + 60)
        window = text[start:end]
        metric = "dividend_per_share" if "dividend" in window.lower() else "amount_per_share"
        key = (metric, val, "rs_per_share")
        if key not in seen_keys:
            seen_keys.add(key)
            quantities.append(
                FinancialQuantity(
                    metric=metric,
                    value=val,
                    unit="rs_per_share",
                    currency="INR",
                    is_estimate=bool(_ESTIMATE_PATTERN.search(window)),
                )
            )

    # 2. INR Amounts
    for match in _AMT_INR_PATTERN.finditer(text):
        raw_val = match.group(1)
        raw_unit = (match.group(2) or "").lower()
        val = _clean_number(raw_val)
        unit = "crore"
        if raw_unit in {"cr", "cr.", "crore", "crores"}:
            unit = "crore"
        elif raw_unit in {"lakh", "lakhs", "lac"}:
            unit = "lakh"
        elif raw_unit in {"mn", "million"}:
            unit = "million"
        elif raw_unit in {"bn", "billion"}:
            unit = "billion"
        else:
            unit = "inr"

        start = max(0, match.start() - 80)
        end = min(len(text), match.end() + 80)
        window = text[start:end]

        # Determine metric
        metric = "amount"
        for m_name, m_re in _METRIC_KEYWORDS:
            if m_re.search(window):
                metric = m_name
                break

        # Period & Direction
        period_match = _PERIOD_PATTERN.search(window)
        period = period_match.group(0).upper() if period_match else None

        direction = None
        if _DIRECTION_UP.search(window):
            direction = "UP"
        elif _DIRECTION_DOWN.search(window):
            direction = "DOWN"
        elif _DIRECTION_FLAT.search(window):
            direction = "FLAT"

        is_est = bool(_ESTIMATE_PATTERN.search(window))
        key = (metric, val, unit)
        if key not in seen_keys:
            seen_keys.add(key)
            quantities.append(
                FinancialQuantity(
                    metric=metric,
                    value=val,
                    unit=unit,
                    currency="INR",
                    period=period,
                    is_estimate=is_est,
                    direction=direction,
                )
            )

    # 3. USD Amounts
    for match in _AMT_USD_PATTERN.finditer(text):
        raw_val = match.group(1)
        raw_unit = (match.group(2) or "").lower()
        val = _clean_number(raw_val)
        unit = "million" if raw_unit in {"mn", "million"} else "billion" if raw_unit in {"bn", "billion"} else "usd"

        start = max(0, match.start() - 80)
        end = min(len(text), match.end() + 80)
        window = text[start:end]

        metric = "amount"
        for m_name, m_re in _METRIC_KEYWORDS:
            if m_re.search(window):
                metric = m_name
                break

        period_match = _PERIOD_PATTERN.search(window)
        period = period_match.group(0).upper() if period_match else None

        key = (metric, val, unit)
        if key not in seen_keys:
            seen_keys.add(key)
            quantities.append(
                FinancialQuantity(
                    metric=metric,
                    value=val,
                    unit=unit,
                    currency="USD",
                    period=period,
                    is_estimate=bool(_ESTIMATE_PATTERN.search(window)),
                )
            )

    # 4. Percentages
    for match in _PCT_PATTERN.finditer(text):
        val = float(match.group(1))
        temporal = (match.group(2) or "").upper() or None
        start = max(0, match.start() - 60)
        end = min(len(text), match.end() + 60)
        window = text[start:end]

        direction = None
        if _DIRECTION_UP.search(window):
            direction = "UP"
        elif _DIRECTION_DOWN.search(window):
            direction = "DOWN"

        metric = "growth_pct"
        for m_name, m_re in _METRIC_KEYWORDS:
            if m_re.search(window):
                metric = f"{m_name}_pct"
                break

        key = (metric, val, "%")
        if key not in seen_keys:
            seen_keys.add(key)
            quantities.append(
                FinancialQuantity(
                    metric=metric,
                    value=val,
                    unit="%",
                    period=temporal,
                    is_estimate=bool(_ESTIMATE_PATTERN.search(window)),
                    direction=direction,
                )
            )

    # 5. Basis points
    for match in _BPS_PATTERN.finditer(text):
        val = float(match.group(1))
        start = max(0, match.start() - 60)
        end = min(len(text), match.end() + 60)
        window = text[start:end]
        metric = "rate_change_bps"
        key = (metric, val, "bps")
        if key not in seen_keys:
            seen_keys.add(key)
            quantities.append(
                FinancialQuantity(
                    metric=metric,
                    value=val,
                    unit="bps",
                    is_estimate=bool(_ESTIMATE_PATTERN.search(window)),
                )
            )

    return tuple(quantities)


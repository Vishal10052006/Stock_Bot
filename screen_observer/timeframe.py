"""S08 timeframe recognition from structured OCR evidence.

Supports standard intraday and higher timeframes:
- Minutes: 1m, 3m, 5m, 15m, 30m, 45m (plus 60m, 120m, 240m)
- Hours: 1h, 2h, 4h (plus 6h, 12h, 24h)
- Days: 1D (plus 2D, 3D, 5D)
- Weeks: 1W (plus 2W)
- Months: 1M (plus 3M, 6M, 12M)

Precision safeguards:
- Distinguishes 1m (minute) vs 1M (month) using case and suffix indicators.
- Normalizes uppercase minute notation (e.g. "5M" -> "5m").
- Avoids substring collisions with volume numbers (e.g. "Vol 10M", "1.5M").
- Rejects unadorned digits or unsupported numbers without valid interval units.
- Preserves raw extracted text, interval unit, and normalized coordinates.
"""

from __future__ import annotations

import re
from typing import Iterable

from .evidence import TimeframeEvidence
from .ocr import OCRToken

# Indicators that denote volume, financial metrics, or UI counters rather than chart interval
_VOLUME_OR_FINANCIAL_INDICATORS = (
    "VOL", "VOLUME", "QTY", "QUANTITY", "SHARES", "MCAP", "CAP", "TRADED", "AVG", "TURNOVER"
)

# Standard supported numerical values per timeframe unit
_VALID_MINUTES = {1, 3, 5, 10, 15, 30, 45, 60, 75, 120, 240}
_VALID_HOURS = {1, 2, 3, 4, 6, 8, 12, 24}
_VALID_DAYS = {1, 2, 3, 5}
_VALID_WEEKS = {1, 2, 3, 4}
_VALID_MONTHS = {1, 3, 6, 12}


def parse_timeframe_details(value: str) -> tuple[str | None, str | None]:
    """Parse timeframe string into (canonical_value, unit).

    Returns (None, None) when the text is ambiguous, unsupported, or a financial figure.
    """
    clean = value.strip()
    if not clean:
        return None, None

    upper_clean = clean.upper()

    # Safeguard 1: Discard if volume or financial context is present
    if any(ind in upper_clean for ind in _VOLUME_OR_FINANCIAL_INDICATORS):
        return None, None

    # Safeguard 2: Discard floating point volume numbers like "1.5M", "2.4m"
    if re.search(r"\d+\.\d+\s*[a-zA-Z]", clean):
        return None, None

    # Month detection:
    # 1. Explicit words: "1 month", "1month", "1mo", "3mo", "Monthly"
    month_word = re.search(r"\b(\d+)\s*(?:mo|month|months)\b", clean, re.IGNORECASE)
    if month_word:
        num = int(month_word.group(1))
        if num in _VALID_MONTHS:
            return f"{num}M", "M"
        return None, None

    if re.fullmatch(r"monthly", clean, re.IGNORECASE):
        return "1M", "M"

    # 2. Exact '1M' interval button (TradingView uses capital 'M' for Month vs '1m' for Minute)
    if re.search(r"\b1\s*M\b", clean) and not re.search(r"\b1\s*m(?:in)?\b", clean):
        return "1M", "M"

    # Week detection:
    week_match = re.search(r"\b(\d+)\s*w(?:eek|eeks)?\b", clean, re.IGNORECASE)
    if week_match:
        num = int(week_match.group(1))
        if num in _VALID_WEEKS:
            return f"{num}W", "W"
        return None, None

    if re.fullmatch(r"weekly", clean, re.IGNORECASE):
        return "1W", "W"

    # Day detection:
    day_match = re.search(r"\b(\d+)\s*d(?:ay|ays)?\b", clean, re.IGNORECASE)
    if day_match:
        num = int(day_match.group(1))
        if num in _VALID_DAYS:
            return f"{num}D", "D"
        return None, None

    if re.fullmatch(r"daily", clean, re.IGNORECASE):
        return "1D", "D"

    # Hour detection:
    hour_match = re.search(r"\b(\d+)\s*h(?:r|rs|our|ours)?\b", clean, re.IGNORECASE)
    if hour_match:
        num = int(hour_match.group(1))
        if num in _VALID_HOURS:
            return f"{num}h", "h"
        return None, None

    # Minute detection (case-insensitive for m, e.g. 5m, 5M, 15m, 15M, 1m):
    minute_match = re.search(r"\b(\d+)\s*m(?:in|ins|inute|inutes)?\b", clean, re.IGNORECASE)
    if minute_match:
        num = int(minute_match.group(1))
        if num in _VALID_MINUTES:
            return f"{num}m", "m"
        return None, None

    return None, None


def normalize_timeframe(value: str) -> str | None:
    """Normalize timeframe string to canonical representation (e.g. 5m, 1h, 1D, 1W, 1M).

    Returns None if text cannot be reliably identified as a supported timeframe.
    """
    canonical, _ = parse_timeframe_details(value)
    return canonical


def detect_timeframe_evidence(
    tokens: Iterable[OCRToken],
    frame_dimensions: tuple[int, int] | None = None,
) -> TimeframeEvidence | None:
    """Extract timeframe evidence from OCR tokens with high precision and spatial provenance."""
    candidates: list[TimeframeEvidence] = []
    
    for token in tokens:
        canonical, unit = parse_timeframe_details(token.text)
        if canonical is not None and unit is not None:
            normalized_bbox: tuple[float, float, float, float] | None = None
            if frame_dimensions is not None:
                W, H = frame_dimensions
                if W > 0 and H > 0:
                    normalized_bbox = (
                        round(token.left / W, 4),
                        round(token.top / H, 4),
                        round(token.width / W, 4),
                        round(token.height / H, 4),
                    )

            candidates.append(
                TimeframeEvidence(
                    value=canonical,
                    confidence=round(max(0.0, min(1.0, token.confidence / 100.0)), 4),
                    source="ocr",
                    bbox=token.bbox,
                    raw_text=token.text,
                    unit=unit,
                    normalized_bbox=normalized_bbox,
                )
            )

    if not candidates:
        return None

    # Select candidate with highest OCR token confidence
    return max(candidates, key=lambda item: item.confidence)

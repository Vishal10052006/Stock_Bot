"""S07 indicator recognition from structured OCR evidence.

Supports indicator identification, parameter extraction, sub-panel association,
and strict distinction between visible labels and non-authoritative numerical values.
"""

from __future__ import annotations

import re
from typing import Iterable, Sequence

from .contracts import IndicatorPanel
from .evidence import IndicatorEvidence
from .ocr import OCRToken
from .vision import INDICATORS


_ALIASES = {
    "BOLLINGER": ("BOLLINGER", "BB"),
    "SUPERTREND": ("SUPERTREND",),
}

# Regex patterns for parameter extraction from indicator labels
_PARAM_PATTERNS = {
    "RSI": re.compile(r"\bRSI\s*(?:\((\d+)(?:,\s*[^)]+)?\)|\[(\d+)\]|\s+(\d+)\b)", re.IGNORECASE),
    "EMA": re.compile(r"\bEMA\s*(?:\((\d+)(?:,\s*[^)]+)?\)|\[(\d+)\]|\s+(\d+)\b)", re.IGNORECASE),
    "SMA": re.compile(r"\bSMA\s*(?:\((\d+)(?:,\s*[^)]+)?\)|\[(\d+)\]|\s+(\d+)\b)", re.IGNORECASE),
    "MACD": re.compile(r"\bMACD\s*(?:\((\d+),\s*(\d+),\s*(\d+)\)|\[(\d+),\s*(\d+),\s*(\d+)\])", re.IGNORECASE),
    "SUPERTREND": re.compile(r"\bSUPERTREND\s*(?:\((\d+),\s*(\d+(?:\.\d+)?)\)|\[(\d+),\s*(\d+(?:\.\d+)?)\])", re.IGNORECASE),
    "BOLLINGER": re.compile(r"\b(?:BOLLINGER|BB)\s*(?:\((\d+),\s*(\d+(?:\.\d+)?)\)|\[(\d+),\s*(\d+(?:\.\d+)?)\])", re.IGNORECASE),
}


def _extract_indicator_params(name: str, text: str) -> tuple[str, ...]:
    """Extract configuration parameters (e.g. length, multiplier) from indicator label text."""
    pattern = _PARAM_PATTERNS.get(name)
    if not pattern:
        return ()

    match = pattern.search(text)
    if not match:
        return ()

    groups = [g.strip() for g in match.groups() if g is not None and g.strip()]
    return tuple(groups)


def _find_panel_for_token(
    token: OCRToken,
    panels: Sequence[IndicatorPanel],
) -> str | None:
    """Find which indicator panel contains this OCR token."""
    cx = token.left + token.width / 2
    cy = token.top + token.height / 2
    for panel in panels:
        px, py, pw, ph = panel.bbox
        if px <= cx <= px + pw and py <= cy <= py + ph:
            return panel.panel_id
    return None


def detect_indicator_evidence(
    tokens: Iterable[OCRToken],
    panels: Sequence[IndicatorPanel] = (),
) -> tuple[IndicatorEvidence, ...]:
    """Extract indicator evidence with parameter parsing, sub-panel assignment, and label validation."""
    tokens_tuple = tuple(tokens)
    result: list[IndicatorEvidence] = []

    # Map line-level tokens to full line texts for robust multi-token parameter parsing
    line_groups: dict[tuple[int, int], list[OCRToken]] = {}
    for token in tokens_tuple:
        line_groups.setdefault((token.block_num, token.line_num), []).append(token)

    line_strings: dict[tuple[int, int], str] = {
        key: " ".join(t.text for t in toks) for key, toks in line_groups.items()
    }

    for token in tokens_tuple:
        token_text_upper = token.text.upper()
        line_str = line_strings.get((token.block_num, token.line_num), token.text)

        for indicator in INDICATORS:
            aliases = _ALIASES.get(indicator, (indicator,))
            matched_alias = next(
                (alias for alias in aliases if re.search(rf"\b{re.escape(alias)}\b", token_text_upper)),
                None,
            )
            if matched_alias:
                confidence = max(0.0, min(1.0, token.confidence / 100.0))
                params = _extract_indicator_params(indicator, line_str)
                panel_id = _find_panel_for_token(token, panels)

                # Look for a numerical value following the indicator on the same line
                # e.g., "RSI (14) 58.42" -> params=("14",), numerical_value=58.42
                remainder = line_str
                remainder = re.sub(rf"\b{re.escape(matched_alias)}\b", "", remainder, flags=re.I)
                remainder = re.sub(r"[\(\[]\s*[\d,.\s]+\s*[\)\]]", "", remainder)

                num_val: float | None = None
                num_match = re.search(r"\b(\d+(?:\.\d+)?)\b", remainder)
                if num_match:
                    try:
                        val = float(num_match.group(1))
                        if indicator in ("RSI", "STOCHASTIC"):
                            if 0.0 <= val <= 100.0:
                                num_val = val
                        elif 0.0 <= val <= 1000000.0:
                            num_val = val
                    except ValueError:
                        pass

                result.append(
                    IndicatorEvidence(
                        name=indicator,
                        confidence=round(confidence, 4),
                        source="ocr",
                        bbox=token.bbox,
                        params=params,
                        raw_label=token.text,
                        panel_id=panel_id,
                        numerical_value=num_val,
                        is_authoritative=False,
                    )
                )
                break

    # Preserve strongest occurrence of each indicator
    unique: dict[str, IndicatorEvidence] = {}
    for item in result:
        if item.name not in unique or item.confidence > unique[item.name].confidence:
            unique[item.name] = item

    return tuple(unique.values())

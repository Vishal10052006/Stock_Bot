"""Canonical indicator confirmation engine for the STOCK_BOT trading system.

This module evaluates technical indicators against candidate trade setups
to produce structured, timestamped confirmation evidence across independent
evidence groups (Trend, Momentum, Volume, Volatility, Market Context).

Correlated indicators (e.g., EMA alignment, VWAP, ADX in Trend; RSI, MACD in
Momentum) are grouped to prevent naive vote inflation.

Reference:
    Phases 1-6 — Advanced Intraday Indicator Dashboard & Confirmation Engine.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
import math
from typing import Any, Mapping
import numpy as np
import pandas as pd


class ConfirmationStatus(str, Enum):
    """Explicit status for an indicator confirmation item."""

    SUPPORTS = "SUPPORTS"
    CONTRADICTS = "CONTRADICTS"
    NEUTRAL = "NEUTRAL"
    UNAVAILABLE = "UNAVAILABLE"
    INVALID = "INVALID"
    WARMING_UP = "WARMING_UP"


class EvidenceGroup(str, Enum):
    """Independent evidence families."""

    TREND = "trend"
    MOMENTUM = "momentum"
    VOLUME = "volume"
    VOLATILITY = "volatility"
    MARKET_CONTEXT = "market_context"


@dataclass(frozen=True, slots=True)
class ConfirmationEvidenceItem:
    """One atomic piece of indicator confirmation evidence."""

    name: str
    group: EvidenceGroup
    status: ConfirmationStatus
    value: Any
    reference: str
    timestamp: str
    provenance: str
    reason: str
    details: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "group": self.group.value,
            "status": self.status.value,
            "value": self.value,
            "reference": self.reference,
            "timestamp": self.timestamp,
            "provenance": self.provenance,
            "reason": self.reason,
            "details": dict(self.details),
        }


@dataclass(frozen=True, slots=True)
class ConfirmationProfile:
    """Structured confirmation profile across all evidence groups."""

    timestamp: str
    symbol: str
    direction: str  # "BUY", "SELL", "WAIT"
    items: tuple[ConfirmationEvidenceItem, ...]
    group_statuses: Mapping[str, str]
    overall_status: str  # "CONFIRMED", "PARTIAL", "CONFLICTED", "UNCONFIRMED", "NEUTRAL"
    supporting_count: int
    contradicting_count: int
    neutral_count: int
    unavailable_count: int
    provenance: str = "market.indicators.confirmation:v1.0"

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "symbol": self.symbol,
            "direction": self.direction,
            "items": [item.to_dict() for item in self.items],
            "group_statuses": dict(self.group_statuses),
            "overall_status": self.overall_status,
            "supporting_count": self.supporting_count,
            "contradicting_count": self.contradicting_count,
            "neutral_count": self.neutral_count,
            "unavailable_count": self.unavailable_count,
            "provenance": self.provenance,
        }


def _is_valid_num(val: Any) -> bool:
    if val is None:
        return False
    try:
        f = float(val)
        return not (math.isnan(f) or math.isinf(f))
    except (ValueError, TypeError):
        return False


def build_confirmation_profile(
    *,
    symbol: str,
    direction: str,
    row: pd.Series | dict[str, Any],
    timestamp: str | pd.Timestamp,
    entry: float | None = None,
    stop_loss: float | None = None,
    target: float | None = None,
) -> ConfirmationProfile:
    """Evaluate indicator values against a proposed setup direction.

    Args:
        symbol: Instrument ticker.
        direction: Trade setup direction ('BUY', 'SELL', or 'WAIT').
        row: Series or dict containing latest candle and indicator values.
        timestamp: Evaluation timestamp.
        entry: Optional proposed entry price.
        stop_loss: Optional proposed stop-loss price.
        target: Optional proposed target price.

    Returns:
        ConfirmationProfile with grouped evidence items and group-level aggregation.
    """
    ts_str = str(timestamp)
    dir_upper = str(direction).strip().upper()
    is_long = dir_upper == "BUY"
    is_short = dir_upper == "SELL"

    items: list[ConfirmationEvidenceItem] = []

    def get_val(key: str) -> Any:
        if isinstance(row, pd.Series):
            return row.get(key, np.nan)
        return row.get(key, np.nan)

    close = float(get_val("close")) if _is_valid_num(get_val("close")) else None
    prov_base = "market.indicators:v1.0"

    # =========================================================================
    # 1. TREND GROUP
    # =========================================================================
    # 1.1 EMA Alignment (EMA 9, 20, 50)
    ema_9 = float(get_val("ema_9")) if _is_valid_num(get_val("ema_9")) else None
    ema_20 = float(get_val("ema_20")) if _is_valid_num(get_val("ema_20")) else None
    ema_50 = float(get_val("ema_50")) if _is_valid_num(get_val("ema_50")) else None

    if close is None or ema_9 is None or ema_20 is None:
        items.append(
            ConfirmationEvidenceItem(
                name="ema_alignment",
                group=EvidenceGroup.TREND,
                status=ConfirmationStatus.WARMING_UP,
                value={"close": close, "ema_9": ema_9, "ema_20": ema_20, "ema_50": ema_50},
                reference="EMA 9 > EMA 20",
                timestamp=ts_str,
                provenance=prov_base,
                reason="EMA series warming up or incomplete.",
            )
        )
    else:
        if is_long:
            if close >= ema_9 >= ema_20:
                status = ConfirmationStatus.SUPPORTS
                reason = f"Bullish ribbon: Close ({close:.2f}) >= EMA9 ({ema_9:.2f}) >= EMA20 ({ema_20:.2f})"
            elif close < ema_20:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Bearish alignment: Close ({close:.2f}) below EMA20 ({ema_20:.2f})"
            else:
                status = ConfirmationStatus.NEUTRAL
                reason = f"Mixed ribbon: Close between EMA9 ({ema_9:.2f}) and EMA20 ({ema_20:.2f})"
        elif is_short:
            if close <= ema_9 <= ema_20:
                status = ConfirmationStatus.SUPPORTS
                reason = f"Bearish ribbon: Close ({close:.2f}) <= EMA9 ({ema_9:.2f}) <= EMA20 ({ema_20:.2f})"
            elif close > ema_20:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Bullish alignment: Close ({close:.2f}) above EMA20 ({ema_20:.2f})"
            else:
                status = ConfirmationStatus.NEUTRAL
                reason = f"Mixed ribbon: Close between EMA9 ({ema_9:.2f}) and EMA20 ({ema_20:.2f})"
        else:
            status = ConfirmationStatus.NEUTRAL
            reason = "WAIT setup: Observing EMA positioning without bias."

        items.append(
            ConfirmationEvidenceItem(
                name="ema_alignment",
                group=EvidenceGroup.TREND,
                status=status,
                value={"close": close, "ema_9": ema_9, "ema_20": ema_20, "ema_50": ema_50},
                reference="EMA 9 / EMA 20 ribbon",
                timestamp=ts_str,
                provenance=prov_base,
                reason=reason,
            )
        )

    # 1.2 Session VWAP
    vwap_val = float(get_val("vwap")) if _is_valid_num(get_val("vwap")) else None
    if close is None or vwap_val is None:
        items.append(
            ConfirmationEvidenceItem(
                name="vwap_relation",
                group=EvidenceGroup.TREND,
                status=ConfirmationStatus.UNAVAILABLE if vwap_val is None else ConfirmationStatus.WARMING_UP,
                value=vwap_val,
                reference="Price vs VWAP",
                timestamp=ts_str,
                provenance=prov_base,
                reason="Session VWAP unavailable or zero volume.",
            )
        )
    else:
        diff_pct = ((close - vwap_val) / vwap_val) * 100.0
        if is_long:
            if close >= vwap_val:
                status = ConfirmationStatus.SUPPORTS
                reason = f"Price ({close:.2f}) holding above VWAP ({vwap_val:.2f}) by +{diff_pct:.2f}%"
            else:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Price ({close:.2f}) trapped below VWAP ({vwap_val:.2f}) by {diff_pct:.2f}%"
        elif is_short:
            if close <= vwap_val:
                status = ConfirmationStatus.SUPPORTS
                reason = f"Price ({close:.2f}) holding below VWAP ({vwap_val:.2f}) by {diff_pct:.2f}%"
            else:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Price ({close:.2f}) above VWAP ({vwap_val:.2f}) by +{diff_pct:.2f}%"
        else:
            status = ConfirmationStatus.NEUTRAL
            reason = f"Price at {close:.2f} relative to VWAP {vwap_val:.2f}"

        items.append(
            ConfirmationEvidenceItem(
                name="vwap_relation",
                group=EvidenceGroup.TREND,
                status=status,
                value=round(vwap_val, 2),
                reference="Session VWAP",
                timestamp=ts_str,
                provenance=prov_base,
                reason=reason,
                details={"vwap_distance_pct": round(diff_pct, 3)},
            )
        )

    # 1.3 ADX 14 / Trend Strength & Direction (+DI / -DI)
    adx_val = float(get_val("adx_14")) if _is_valid_num(get_val("adx_14")) else (
        float(get_val("adx")) if _is_valid_num(get_val("adx")) else None
    )
    plus_di = float(get_val("plus_di_14")) if _is_valid_num(get_val("plus_di_14")) else (
        float(get_val("plus_di")) if _is_valid_num(get_val("plus_di")) else None
    )
    minus_di = float(get_val("minus_di_14")) if _is_valid_num(get_val("minus_di_14")) else (
        float(get_val("minus_di")) if _is_valid_num(get_val("minus_di")) else None
    )

    if adx_val is None or plus_di is None or minus_di is None:
        items.append(
            ConfirmationEvidenceItem(
                name="adx_trend",
                group=EvidenceGroup.TREND,
                status=ConfirmationStatus.WARMING_UP,
                value={"adx": adx_val, "plus_di": plus_di, "minus_di": minus_di},
                reference="ADX >= 25 with DI alignment",
                timestamp=ts_str,
                provenance=prov_base,
                reason="ADX / Directional indicators warming up (requires 14 periods).",
            )
        )
    else:
        strong_trend = adx_val >= 25.0
        ranging = adx_val < 20.0
        if is_long:
            if plus_di > minus_di and strong_trend:
                status = ConfirmationStatus.SUPPORTS
                reason = f"Strong bullish trend: ADX={adx_val:.1f} >= 25, +DI ({plus_di:.1f}) > -DI ({minus_di:.1f})"
            elif minus_di > plus_di and strong_trend:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Strong bearish trend: -DI ({minus_di:.1f}) > +DI ({plus_di:.1f}) with ADX={adx_val:.1f}"
            elif ranging:
                status = ConfirmationStatus.NEUTRAL
                reason = f"Ranging / non-trending regime: ADX={adx_val:.1f} < 20"
            elif plus_di >= minus_di:
                status = ConfirmationStatus.SUPPORTS
                reason = f"Mild bullish slope: +DI ({plus_di:.1f}) >= -DI ({minus_di:.1f}), ADX={adx_val:.1f}"
            else:
                status = ConfirmationStatus.NEUTRAL
                reason = f"-DI ({minus_di:.1f}) > +DI ({plus_di:.1f}) but low ADX={adx_val:.1f}"
        elif is_short:
            if minus_di > plus_di and strong_trend:
                status = ConfirmationStatus.SUPPORTS
                reason = f"Strong bearish trend: ADX={adx_val:.1f} >= 25, -DI ({minus_di:.1f}) > +DI ({plus_di:.1f})"
            elif plus_di > minus_di and strong_trend:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Strong bullish trend: +DI ({plus_di:.1f}) > -DI ({minus_di:.1f}) with ADX={adx_val:.1f}"
            elif ranging:
                status = ConfirmationStatus.NEUTRAL
                reason = f"Ranging regime: ADX={adx_val:.1f} < 20"
            else:
                status = ConfirmationStatus.NEUTRAL
                reason = f"-DI={minus_di:.1f}, +DI={plus_di:.1f}, ADX={adx_val:.1f}"
        else:
            status = ConfirmationStatus.NEUTRAL
            reason = f"ADX={adx_val:.1f}, +DI={plus_di:.1f}, -DI={minus_di:.1f}"

        items.append(
            ConfirmationEvidenceItem(
                name="adx_trend",
                group=EvidenceGroup.TREND,
                status=status,
                value=round(adx_val, 1),
                reference="ADX(14) >= 25",
                timestamp=ts_str,
                provenance=prov_base,
                reason=reason,
                details={"plus_di": round(plus_di, 1), "minus_di": round(minus_di, 1)},
            )
        )

    # =========================================================================
    # 2. MOMENTUM GROUP
    # =========================================================================
    # 2.1 RSI 14
    rsi_val = float(get_val("rsi_14")) if _is_valid_num(get_val("rsi_14")) else (
        float(get_val("rsi")) if _is_valid_num(get_val("rsi")) else None
    )
    if rsi_val is None:
        items.append(
            ConfirmationEvidenceItem(
                name="rsi_momentum",
                group=EvidenceGroup.MOMENTUM,
                status=ConfirmationStatus.WARMING_UP,
                value=None,
                reference="RSI 14 in [40, 70]",
                timestamp=ts_str,
                provenance=prov_base,
                reason="RSI warming up (requires 14 periods).",
            )
        )
    else:
        if is_long:
            if 42.0 <= rsi_val <= 68.0:
                status = ConfirmationStatus.SUPPORTS
                reason = f"Healthy accumulation: RSI ({rsi_val:.1f}) in prime 42-68 bull momentum zone"
            elif rsi_val > 70.0:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Overbought warning: RSI ({rsi_val:.1f}) > 70 susceptible to exhaustion pullbacks"
            elif rsi_val < 38.0:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Weak momentum: RSI ({rsi_val:.1f}) depressed below 38"
            else:
                status = ConfirmationStatus.NEUTRAL
                reason = f"Neutral RSI reading at {rsi_val:.1f}"
        elif is_short:
            if 32.0 <= rsi_val <= 58.0:
                status = ConfirmationStatus.SUPPORTS
                reason = f"Healthy distribution: RSI ({rsi_val:.1f}) in 32-58 bear momentum zone"
            elif rsi_val < 30.0:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Oversold warning: RSI ({rsi_val:.1f}) < 30 susceptible to short-squeeze bounces"
            elif rsi_val > 62.0:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Strong bull momentum: RSI ({rsi_val:.1f}) > 62 contradicts short setup"
            else:
                status = ConfirmationStatus.NEUTRAL
                reason = f"Neutral RSI reading at {rsi_val:.1f}"
        else:
            status = ConfirmationStatus.NEUTRAL
            reason = f"RSI 14 at {rsi_val:.1f}"

        items.append(
            ConfirmationEvidenceItem(
                name="rsi_momentum",
                group=EvidenceGroup.MOMENTUM,
                status=status,
                value=round(rsi_val, 1),
                reference="RSI 14 zone",
                timestamp=ts_str,
                provenance=prov_base,
                reason=reason,
            )
        )

    # 2.2 MACD 12/26/9
    macd_line = float(get_val("macd")) if _is_valid_num(get_val("macd")) else None
    macd_sig = float(get_val("macd_signal")) if _is_valid_num(get_val("macd_signal")) else None
    macd_hist = float(get_val("macd_histogram")) if _is_valid_num(get_val("macd_histogram")) else None

    if macd_line is None or macd_sig is None:
        items.append(
            ConfirmationEvidenceItem(
                name="macd_momentum",
                group=EvidenceGroup.MOMENTUM,
                status=ConfirmationStatus.WARMING_UP,
                value=None,
                reference="MACD > Signal with positive histogram",
                timestamp=ts_str,
                provenance=prov_base,
                reason="MACD warming up (requires 26 periods).",
            )
        )
    else:
        hist_val = macd_hist if macd_hist is not None else (macd_line - macd_sig)
        if is_long:
            if macd_line >= macd_sig and hist_val >= 0:
                status = ConfirmationStatus.SUPPORTS
                reason = f"Bullish MACD crossover: MACD ({macd_line:.2f}) >= Signal ({macd_sig:.2f}), Hist=+{hist_val:.2f}"
            elif macd_line < macd_sig and hist_val < 0:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Bearish MACD: MACD ({macd_line:.2f}) < Signal ({macd_sig:.2f}), Hist={hist_val:.2f}"
            else:
                status = ConfirmationStatus.NEUTRAL
                reason = f"MACD line and histogram diverging: Hist={hist_val:.2f}"
        elif is_short:
            if macd_line <= macd_sig and hist_val <= 0:
                status = ConfirmationStatus.SUPPORTS
                reason = f"Bearish MACD crossover: MACD ({macd_line:.2f}) <= Signal ({macd_sig:.2f}), Hist={hist_val:.2f}"
            elif macd_line > macd_sig and hist_val > 0:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Bullish MACD: MACD ({macd_line:.2f}) > Signal ({macd_sig:.2f}), Hist=+{hist_val:.2f}"
            else:
                status = ConfirmationStatus.NEUTRAL
                reason = f"MACD line and histogram diverging: Hist={hist_val:.2f}"
        else:
            status = ConfirmationStatus.NEUTRAL
            reason = f"MACD={macd_line:.2f}, Signal={macd_sig:.2f}, Hist={hist_val:.2f}"

        items.append(
            ConfirmationEvidenceItem(
                name="macd_momentum",
                group=EvidenceGroup.MOMENTUM,
                status=status,
                value={"macd": round(macd_line, 2), "signal": round(macd_sig, 2), "hist": round(hist_val, 2)},
                reference="MACD(12,26,9)",
                timestamp=ts_str,
                provenance=prov_base,
                reason=reason,
            )
        )

    # =========================================================================
    # 3. VOLUME GROUP
    # =========================================================================
    rvol = float(get_val("rvol_20")) if _is_valid_num(get_val("rvol_20")) else (
        float(get_val("rvol")) if _is_valid_num(get_val("rvol")) else None
    )
    raw_vol = float(get_val("volume")) if _is_valid_num(get_val("volume")) else None

    if rvol is None and raw_vol is None:
        items.append(
            ConfirmationEvidenceItem(
                name="volume_participation",
                group=EvidenceGroup.VOLUME,
                status=ConfirmationStatus.UNAVAILABLE,
                value=None,
                reference="RVOL >= 1.0",
                timestamp=ts_str,
                provenance=prov_base,
                reason="Volume data unavailable from feed.",
            )
        )
    elif rvol is None:
        items.append(
            ConfirmationEvidenceItem(
                name="volume_participation",
                group=EvidenceGroup.VOLUME,
                status=ConfirmationStatus.WARMING_UP,
                value=raw_vol,
                reference="RVOL 20-period baseline",
                timestamp=ts_str,
                provenance=prov_base,
                reason="Relative volume baseline warming up.",
            )
        )
    else:
        if is_long or is_short:
            if rvol >= 1.2:
                status = ConfirmationStatus.SUPPORTS
                reason = f"Institutional participation: RVOL ({rvol:.2f}x) exceeds 1.2x baseline"
            elif rvol >= 0.8:
                status = ConfirmationStatus.NEUTRAL
                reason = f"Normal volume participation: RVOL ({rvol:.2f}x) near baseline"
            else:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Low liquidity / volume participation: RVOL ({rvol:.2f}x) below 0.8x"
        else:
            status = ConfirmationStatus.NEUTRAL
            reason = f"RVOL at {rvol:.2f}x"

        items.append(
            ConfirmationEvidenceItem(
                name="volume_participation",
                group=EvidenceGroup.VOLUME,
                status=status,
                value=round(rvol, 2),
                reference="RVOL(20) >= 1.0",
                timestamp=ts_str,
                provenance=prov_base,
                reason=reason,
            )
        )

    # =========================================================================
    # 4. VOLATILITY GROUP
    # =========================================================================
    atr_val = float(get_val("atr_14")) if _is_valid_num(get_val("atr_14")) else (
        float(get_val("atr")) if _is_valid_num(get_val("atr")) else None
    )
    bb_upper = float(get_val("bb_upper")) if _is_valid_num(get_val("bb_upper")) else None
    bb_lower = float(get_val("bb_lower")) if _is_valid_num(get_val("bb_lower")) else None
    bb_middle = float(get_val("bb_middle")) if _is_valid_num(get_val("bb_middle")) else None

    if atr_val is None:
        items.append(
            ConfirmationEvidenceItem(
                name="volatility_regime",
                group=EvidenceGroup.VOLATILITY,
                status=ConfirmationStatus.WARMING_UP,
                value=None,
                reference="ATR 14 within risk bounds",
                timestamp=ts_str,
                provenance=prov_base,
                reason="ATR 14 warming up.",
            )
        )
    else:
        # Check risk bounds against ATR if entry and stop_loss provided
        risk_per_share = abs(entry - stop_loss) if (entry is not None and stop_loss is not None) else None
        if risk_per_share is not None and risk_per_share > 0:
            atr_ratio = risk_per_share / atr_val
            if 0.5 <= atr_ratio <= 3.5:
                status = ConfirmationStatus.SUPPORTS
                reason = f"Risk geometry compatible with ATR ({atr_val:.2f}): Stop distance {risk_per_share:.2f} is {atr_ratio:.1f}x ATR"
            elif atr_ratio < 0.5:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Stop distance ({risk_per_share:.2f}) too tight for ATR ({atr_val:.2f}) ({atr_ratio:.1f}x ATR)"
            else:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Stop distance ({risk_per_share:.2f}) excessively wide for ATR ({atr_val:.2f}) ({atr_ratio:.1f}x ATR)"
        else:
            status = ConfirmationStatus.NEUTRAL
            reason = f"ATR 14 at ₹{atr_val:.2f} price units"

        items.append(
            ConfirmationEvidenceItem(
                name="volatility_regime",
                group=EvidenceGroup.VOLATILITY,
                status=status,
                value=round(atr_val, 2),
                reference="ATR(14) Risk Fit",
                timestamp=ts_str,
                provenance=prov_base,
                reason=reason,
                details={
                    "atr": round(atr_val, 2),
                    "bb_width": round((bb_upper - bb_lower) / bb_middle, 4) if (bb_upper and bb_lower and bb_middle) else None,
                },
            )
        )

    # =========================================================================
    # 5. MARKET CONTEXT GROUP
    # =========================================================================
    market_ret = float(get_val("market_return_1")) if _is_valid_num(get_val("market_return_1")) else None
    sector_ret = float(get_val("sector_return_1")) if _is_valid_num(get_val("sector_return_1")) else None

    if market_ret is None and sector_ret is None:
        items.append(
            ConfirmationEvidenceItem(
                name="market_context",
                group=EvidenceGroup.MARKET_CONTEXT,
                status=ConfirmationStatus.UNAVAILABLE,
                value=None,
                reference="Index / Sector 1-bar Return",
                timestamp=ts_str,
                provenance=prov_base,
                reason="Market/Sector context feed not present in current snapshot.",
            )
        )
    else:
        ref_ret = market_ret if market_ret is not None else sector_ret
        if is_long:
            if ref_ret is not None and ref_ret > 0.0005:
                status = ConfirmationStatus.SUPPORTS
                reason = f"Supportive market tailwind: Index return {ref_ret*100:+.2f}%"
            elif ref_ret is not None and ref_ret < -0.001:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Market headwind: Index return {ref_ret*100:+.2f}% opposes long trade"
            else:
                status = ConfirmationStatus.NEUTRAL
                reason = f"Neutral market context ({ref_ret*100:+.2f}%)"
        elif is_short:
            if ref_ret is not None and ref_ret < -0.0005:
                status = ConfirmationStatus.SUPPORTS
                reason = f"Supportive market headwind for short: Index return {ref_ret*100:+.2f}%"
            elif ref_ret is not None and ref_ret > 0.001:
                status = ConfirmationStatus.CONTRADICTS
                reason = f"Market tailwind: Index return {ref_ret*100:+.2f}% opposes short trade"
            else:
                status = ConfirmationStatus.NEUTRAL
                reason = f"Neutral market context ({ref_ret*100:+.2f}%)"
        else:
            status = ConfirmationStatus.NEUTRAL
            reason = "WAIT setup."

        items.append(
            ConfirmationEvidenceItem(
                name="market_context",
                group=EvidenceGroup.MARKET_CONTEXT,
                status=status,
                value=round(ref_ret * 100, 3) if ref_ret is not None else 0.0,
                reference="Index Return %",
                timestamp=ts_str,
                provenance=prov_base,
                reason=reason,
            )
        )

    # =========================================================================
    # Group Aggregation (Avoid Naive Voting Inflation)
    # =========================================================================
    group_map: dict[str, list[ConfirmationEvidenceItem]] = {}
    for item in items:
        group_map.setdefault(item.group.value, []).append(item)

    group_statuses: dict[str, str] = {}
    for g_name, g_items in group_map.items():
        has_contra = any(i.status == ConfirmationStatus.CONTRADICTS for i in g_items)
        has_supp = any(i.status == ConfirmationStatus.SUPPORTS for i in g_items)
        all_unavail = all(i.status in (ConfirmationStatus.UNAVAILABLE, ConfirmationStatus.WARMING_UP) for i in g_items)

        if all_unavail:
            group_statuses[g_name] = "UNAVAILABLE"
        elif has_contra and has_supp:
            group_statuses[g_name] = "CONFLICTED"
        elif has_contra:
            group_statuses[g_name] = "CONTRADICTS"
        elif has_supp:
            group_statuses[g_name] = "SUPPORTS"
        else:
            group_statuses[g_name] = "NEUTRAL"

    # Counts
    supp_count = sum(1 for i in items if i.status == ConfirmationStatus.SUPPORTS)
    contra_count = sum(1 for i in items if i.status == ConfirmationStatus.CONTRADICTS)
    neut_count = sum(1 for i in items if i.status == ConfirmationStatus.NEUTRAL)
    unavail_count = sum(1 for i in items if i.status in (ConfirmationStatus.UNAVAILABLE, ConfirmationStatus.WARMING_UP))

    # Overall Status based on GROUP statuses (not raw voting count)
    supp_groups = sum(1 for s in group_statuses.values() if s == "SUPPORTS")
    contra_groups = sum(1 for s in group_statuses.values() if s in ("CONTRADICTS", "CONFLICTED"))

    if dir_upper == "WAIT":
        overall = "NEUTRAL"
    elif contra_groups >= 2:
        overall = "CONFLICTED"
    elif supp_groups >= 3 and contra_groups == 0:
        overall = "CONFIRMED"
    elif supp_groups >= 2 and contra_groups <= 1:
        overall = "PARTIAL"
    elif supp_groups == 0 and contra_groups > 0:
        overall = "UNCONFIRMED"
    else:
        overall = "NEUTRAL"

    return ConfirmationProfile(
        timestamp=ts_str,
        symbol=symbol,
        direction=dir_upper,
        items=tuple(items),
        group_statuses=group_statuses,
        overall_status=overall,
        supporting_count=supp_count,
        contradicting_count=contra_count,
        neutral_count=neut_count,
        unavailable_count=unavail_count,
    )


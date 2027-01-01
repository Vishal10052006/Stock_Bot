"""Support & Resistance Zone Detection & Management Engine.

Identifies:
- Major and Minor Support Zones
- Major and Minor Resistance Zones
- Historical Swing Highs and Lows (Pivots)
- Previous Session High and Low
- Opening Range High and Low
- Supply & Demand Zones
- VWAP & Moving Average References
- Ingestion & Management of User-Drawn Chart Annotations
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import json
import logging
import math
from pathlib import Path
import threading
from typing import Any, Mapping, Sequence
from uuid import uuid4

from trading.market_structure.contracts import (
    BreakoutStatus,
    MarketStructureZoneType,
    SupportResistanceZone,
    ZoneOrigin,
)

logger = logging.getLogger(__name__)

DEFAULT_ANNOTATIONS_PATH = Path(".stock_bot_runtime/market_structure/user_annotations.json")


class SupportResistanceDetector:
    """Thread-safe detector and repository of market structure zones."""

    def __init__(self, annotations_storage_path: Path | str | None = None) -> None:
        self.annotations_path = Path(annotations_storage_path or DEFAULT_ANNOTATIONS_PATH)
        self.annotations_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._user_annotations: dict[str, list[SupportResistanceZone]] = defaultdict(list)
        self._load_annotations()

    def _load_annotations(self) -> None:
        """Load user-drawn annotations from disk."""
        with self._lock:
            self._user_annotations.clear()
            if not self.annotations_path.exists():
                return
            try:
                data = json.loads(self.annotations_path.read_text(encoding="utf-8"))
                for sym, zones in data.items():
                    for z in zones:
                        zone = SupportResistanceZone(
                            zone_id=z["zone_id"],
                            symbol=sym,
                            zone_type=MarketStructureZoneType(z["zone_type"]),
                            origin=ZoneOrigin(z.get("origin", ZoneOrigin.USER_DRAWN_ANNOTATION.value)),
                            timeframe=z.get("timeframe", "15m"),
                            lower_boundary=float(z["lower_boundary"]),
                            upper_boundary=float(z["upper_boundary"]),
                            reference_price=float(z.get("reference_price", (float(z["lower_boundary"]) + float(z["upper_boundary"])) / 2.0)),
                            creation_timestamp=z.get("creation_timestamp", datetime.now(timezone.utc).isoformat()),
                            touch_count=int(z.get("touch_count", 1)),
                            strength_score=float(z.get("strength_score", 0.8)),
                            strength_calculation_details=z.get("strength_calculation_details", {}),
                            freshness_score=float(z.get("freshness_score", 1.0)),
                            breakout_status=BreakoutStatus(z.get("breakout_status", BreakoutStatus.IN_TACT.value)),
                            supporting_market_data_references=tuple(z.get("supporting_market_data_references", ())),
                            annotation_metadata=z.get("annotation_metadata", {}),
                        )
                        self._user_annotations[sym].append(zone)
            except Exception as exc:
                logger.warning("Error loading user-drawn annotations: %s", exc)

    def _persist_annotations(self) -> None:
        """Persist user annotations atomically."""
        with self._lock:
            payload = {
                sym: [z.to_dict() for z in zones]
                for sym, zones in self._user_annotations.items()
            }
            tmp = self.annotations_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            tmp.replace(self.annotations_path)

    def register_user_annotation(
        self,
        symbol: str,
        lower_boundary: float,
        upper_boundary: float,
        zone_type: MarketStructureZoneType | str = MarketStructureZoneType.USER_DRAWN_ZONE,
        timeframe: str = "15m",
        notes: str = "",
        user_id: str = "operator",
    ) -> SupportResistanceZone:
        """Explicitly register a user-drawn chart annotation.

        Strict Invariant: origin is ALWAYS USER_DRAWN_ANNOTATION. Never claim auto-detection.
        """
        sym_clean = symbol.strip().upper()
        low = min(float(lower_boundary), float(upper_boundary))
        high = max(float(lower_boundary), float(upper_boundary))
        ref = round((low + high) / 2.0, 2)
        now_iso = datetime.now(timezone.utc).isoformat()

        z_type = MarketStructureZoneType(zone_type) if isinstance(zone_type, str) else zone_type

        zone = SupportResistanceZone(
            zone_id=f"USER-ZONE-{sym_clean}-{uuid4().hex[:8].upper()}",
            symbol=sym_clean,
            zone_type=z_type,
            origin=ZoneOrigin.USER_DRAWN_ANNOTATION,
            timeframe=timeframe,
            lower_boundary=low,
            upper_boundary=high,
            reference_price=ref,
            creation_timestamp=now_iso,
            touch_count=1,
            strength_score=0.85,  # High operator priority
            strength_calculation_details={
                "source": "Operator Chart Annotation",
                "user_id": user_id,
                "notes": notes,
                "confidence_override": 0.85,
            },
            freshness_score=1.0,
            breakout_status=BreakoutStatus.IN_TACT,
            supporting_market_data_references=(f"User Annotation by {user_id}: {notes}",),
            annotation_metadata={"notes": notes, "user_id": user_id, "created_at": now_iso},
        )

        with self._lock:
            self._user_annotations[sym_clean].append(zone)
            self._persist_annotations()

        logger.info("Registered user-drawn %s zone for %s [₹%.2f – ₹%.2f]", z_type.value, sym_clean, low, high)
        return zone

    def get_user_annotations(self, symbol: str) -> list[SupportResistanceZone]:
        """Retrieve user-drawn annotations for a symbol."""
        sym_clean = symbol.strip().upper()
        with self._lock:
            return list(self._user_annotations.get(sym_clean, []))

    def detect_all_zones(
        self,
        symbol: str,
        current_price: float,
        candles_5m: Sequence[Mapping[str, Any]] | None = None,
        candles_15m: Sequence[Mapping[str, Any]] | None = None,
        candles_1h: Sequence[Mapping[str, Any]] | None = None,
        candles_daily: Sequence[Mapping[str, Any]] | None = None,
        vwap: float | None = None,
        include_user_annotations: bool = True,
    ) -> list[SupportResistanceZone]:
        """Detect all quantitative and annotated market structure zones across timeframes."""
        sym_clean = symbol.strip().upper()
        zones: list[SupportResistanceZone] = []

        now_iso = datetime.now(timezone.utc).isoformat()
        atr_ref = current_price * 0.015  # Fallback 1.5%
        for c_seq in (candles_5m, candles_15m, candles_1h, candles_daily):
            if c_seq and len(c_seq) > 0 and isinstance(c_seq[-1], Mapping):
                c_val = c_seq[-1].get("atr_14")
                if c_val is not None:
                    try:
                        parsed_atr = float(c_val)
                        if parsed_atr > 0 and math.isfinite(parsed_atr):
                            atr_ref = parsed_atr
                            break
                    except (ValueError, TypeError):
                        pass

        # 1. User-Drawn Annotations
        if include_user_annotations:
            user_zones = self.get_user_annotations(sym_clean)
            zones.extend(user_zones)

        # 2. Previous Session High & Low (from Daily or 1h)
        if candles_daily and len(candles_daily) >= 2:
            prev_day = candles_daily[-2]
            pdh = float(prev_day.get("high", 0.0))
            pdl = float(prev_day.get("low", 0.0))
            if pdh > 0:
                zones.append(self._create_level_zone(
                    sym_clean, MarketStructureZoneType.PREVIOUS_SESSION_HIGH, "1D", pdh, atr_ref * 0.2, now_iso, "Previous Session High"
                ))
            if pdl > 0:
                zones.append(self._create_level_zone(
                    sym_clean, MarketStructureZoneType.PREVIOUS_SESSION_LOW, "1D", pdl, atr_ref * 0.2, now_iso, "Previous Session Low"
                ))

        # 3. Opening Range High & Low (first 15m or 30m of intraday session)
        if candles_15m and len(candles_15m) >= 2:
            first_c = candles_15m[0]
            orh = float(first_c.get("high", 0.0))
            orl = float(first_c.get("low", 0.0))
            if orh > 0:
                zones.append(self._create_level_zone(
                    sym_clean, MarketStructureZoneType.OPENING_RANGE_HIGH, "15m", orh, atr_ref * 0.15, now_iso, "Opening Range (15m) High"
                ))
            if orl > 0:
                zones.append(self._create_level_zone(
                    sym_clean, MarketStructureZoneType.OPENING_RANGE_LOW, "15m", orl, atr_ref * 0.15, now_iso, "Opening Range (15m) Low"
                ))

        # 4. 1-Hour Major Swing Highs & Lows (Major Structure)
        if candles_1h and len(candles_1h) >= 5:
            h1_zones = self._detect_pivot_zones(sym_clean, candles_1h, "1h", is_major=True)
            zones.extend(h1_zones)

        # 5. 15-Minute Intraday Structure & Supply/Demand Zones
        if candles_15m and len(candles_15m) >= 5:
            m15_zones = self._detect_pivot_zones(sym_clean, candles_15m, "15m", is_major=False)
            zones.extend(m15_zones)
            sd_zones = self._detect_supply_demand_zones(sym_clean, candles_15m, "15m")
            zones.extend(sd_zones)

        # 6. 5-Minute Micro Structure
        if candles_5m and len(candles_5m) >= 5:
            m5_zones = self._detect_pivot_zones(sym_clean, candles_5m, "5m", is_major=False)
            zones.extend(m5_zones)

        # 7. VWAP & Moving Average References
        if vwap and vwap > 0:
            zones.append(self._create_level_zone(
                sym_clean, MarketStructureZoneType.VWAP_REFERENCE, "5m", vwap, atr_ref * 0.1, now_iso, "Intraday VWAP Benchmark"
            ))

        # Deduplicate overlapping zones and sort by distance to current price
        consolidated = self._consolidate_zones(zones, current_price, atr=atr_ref)
        return consolidated

    def _create_level_zone(
        self,
        symbol: str,
        zone_type: MarketStructureZoneType,
        timeframe: str,
        level: float,
        buffer_pts: float,
        creation_time: str,
        description: str,
    ) -> SupportResistanceZone:
        """Create a zone around a single quantitative reference level."""
        low = round(level - buffer_pts, 2)
        high = round(level + buffer_pts, 2)
        score = 0.9 if "PREVIOUS" in zone_type.value else 0.75

        return SupportResistanceZone(
            zone_id=f"AUTO-{zone_type.value[:5]}-{symbol}-{int(level)}",
            symbol=symbol,
            zone_type=zone_type,
            origin=ZoneOrigin.AUTOMATIC_CALCULATED,
            timeframe=timeframe,
            lower_boundary=low,
            upper_boundary=high,
            reference_price=round(level, 2),
            creation_timestamp=creation_time,
            touch_count=1,
            strength_score=score,
            strength_calculation_details={"level": level, "buffer": buffer_pts, "description": description},
            freshness_score=1.0,
            breakout_status=BreakoutStatus.IN_TACT,
            supporting_market_data_references=(f"{description}: ₹{level:.2f}",),
        )

    def _detect_pivot_zones(
        self,
        symbol: str,
        candles: Sequence[Mapping[str, Any]],
        timeframe: str,
        is_major: bool = False,
    ) -> list[SupportResistanceZone]:
        """Detect swing highs and swing lows via fractal pivot detection."""
        zones: list[SupportResistanceZone] = []
        n = len(candles)
        if n < 5:
            return zones

        atr = float(candles[-1].get("atr_14") or (float(candles[-1].get("close", 1000.0)) * 0.01))
        buffer_pts = atr * (0.25 if is_major else 0.15)
        now_iso = datetime.now(timezone.utc).isoformat()

        # Look for 3-bar or 5-bar swing pivots
        window = 2
        for i in range(window, n - window):
            curr_h = float(candles[i].get("high", 0.0))
            curr_l = float(candles[i].get("low", 0.0))

            # Swing High
            is_swing_high = all(curr_h >= float(candles[i + j].get("high", 0.0)) for j in range(-window, window + 1) if j != 0)
            if is_swing_high:
                ztype = MarketStructureZoneType.MAJOR_RESISTANCE if is_major else MarketStructureZoneType.MINOR_RESISTANCE
                # Count subsequent touches
                touches = sum(1 for k in range(i + 1, n) if abs(float(candles[k].get("high", 0.0)) - curr_h) <= buffer_pts)
                strength = min(0.95, 0.5 + (0.1 * touches) + (0.2 if is_major else 0.0))

                zones.append(
                    SupportResistanceZone(
                        zone_id=f"PIVOT-H-{timeframe}-{symbol}-{int(curr_h)}-{i}",
                        symbol=symbol,
                        zone_type=ztype,
                        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
                        timeframe=timeframe,
                        lower_boundary=round(curr_h - buffer_pts, 2),
                        upper_boundary=round(curr_h + buffer_pts, 2),
                        reference_price=round(curr_h, 2),
                        creation_timestamp=str(candles[i].get("timestamp", now_iso)),
                        touch_count=touches + 1,
                        strength_score=round(strength, 2),
                        strength_calculation_details={"pivot_index": i, "touches": touches + 1, "is_major": is_major},
                        freshness_score=round(max(0.2, 1.0 - (n - i) * 0.02), 2),
                        breakout_status=BreakoutStatus.IN_TACT,
                        supporting_market_data_references=(f"{timeframe} Swing High pivot at ₹{curr_h:.2f} ({touches+1} touches)",),
                    )
                )

            # Swing Low
            is_swing_low = all(curr_l <= float(candles[i + j].get("low", 0.0)) for j in range(-window, window + 1) if j != 0)
            if is_swing_low:
                ztype = MarketStructureZoneType.MAJOR_SUPPORT if is_major else MarketStructureZoneType.MINOR_SUPPORT
                touches = sum(1 for k in range(i + 1, n) if abs(float(candles[k].get("low", 0.0)) - curr_l) <= buffer_pts)
                strength = min(0.95, 0.5 + (0.1 * touches) + (0.2 if is_major else 0.0))

                zones.append(
                    SupportResistanceZone(
                        zone_id=f"PIVOT-L-{timeframe}-{symbol}-{int(curr_l)}-{i}",
                        symbol=symbol,
                        zone_type=ztype,
                        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
                        timeframe=timeframe,
                        lower_boundary=round(curr_l - buffer_pts, 2),
                        upper_boundary=round(curr_l + buffer_pts, 2),
                        reference_price=round(curr_l, 2),
                        creation_timestamp=str(candles[i].get("timestamp", now_iso)),
                        touch_count=touches + 1,
                        strength_score=round(strength, 2),
                        strength_calculation_details={"pivot_index": i, "touches": touches + 1, "is_major": is_major},
                        freshness_score=round(max(0.2, 1.0 - (n - i) * 0.02), 2),
                        breakout_status=BreakoutStatus.IN_TACT,
                        supporting_market_data_references=(f"{timeframe} Swing Low pivot at ₹{curr_l:.2f} ({touches+1} touches)",),
                    )
                )

        return zones

    def _detect_supply_demand_zones(
        self,
        symbol: str,
        candles: Sequence[Mapping[str, Any]],
        timeframe: str,
    ) -> list[SupportResistanceZone]:
        """Detect institutional supply and demand imbalance origin bases."""
        zones: list[SupportResistanceZone] = []
        n = len(candles)
        if n < 4:
            return zones

        now_iso = datetime.now(timezone.utc).isoformat()
        atr = float(candles[-1].get("atr_14") or (float(candles[-1].get("close", 1000.0)) * 0.01))

        # Look for strong imbalance moves (marubozu / large displacement candle)
        for i in range(1, n - 1):
            c_curr = candles[i]
            c_prev = candles[i - 1]
            c_body = abs(float(c_curr.get("close", 0)) - float(c_curr.get("open", 0)))

            if c_body >= 1.5 * atr:
                # Bullish Displacement -> Demand zone at previous base
                if float(c_curr.get("close", 0)) > float(c_curr.get("open", 0)):
                    base_low = float(c_prev.get("low", 0))
                    base_high = float(c_prev.get("high", 0))
                    zones.append(
                        SupportResistanceZone(
                            zone_id=f"DEMAND-{timeframe}-{symbol}-{int(base_low)}-{i}",
                            symbol=symbol,
                            zone_type=MarketStructureZoneType.DEMAND_ZONE,
                            origin=ZoneOrigin.AUTOMATIC_CALCULATED,
                            timeframe=timeframe,
                            lower_boundary=round(base_low, 2),
                            upper_boundary=round(base_high, 2),
                            reference_price=round((base_low + base_high) / 2.0, 2),
                            creation_timestamp=str(c_prev.get("timestamp", now_iso)),
                            touch_count=1,
                            strength_score=0.82,
                            strength_calculation_details={"displacement_ratio": round(c_body / atr, 2), "base_index": i - 1},
                            freshness_score=round(max(0.3, 1.0 - (n - i) * 0.03), 2),
                            breakout_status=BreakoutStatus.IN_TACT,
                            supporting_market_data_references=(f"{timeframe} Demand Zone origin before +{c_body:.2f}pt expansion",),
                        )
                    )
                # Bearish Displacement -> Supply zone at previous base
                else:
                    base_low = float(c_prev.get("low", 0))
                    base_high = float(c_prev.get("high", 0))
                    zones.append(
                        SupportResistanceZone(
                            zone_id=f"SUPPLY-{timeframe}-{symbol}-{int(base_high)}-{i}",
                            symbol=symbol,
                            zone_type=MarketStructureZoneType.SUPPLY_ZONE,
                            origin=ZoneOrigin.AUTOMATIC_CALCULATED,
                            timeframe=timeframe,
                            lower_boundary=round(base_low, 2),
                            upper_boundary=round(base_high, 2),
                            reference_price=round((base_low + base_high) / 2.0, 2),
                            creation_timestamp=str(c_prev.get("timestamp", now_iso)),
                            touch_count=1,
                            strength_score=0.82,
                            strength_calculation_details={"displacement_ratio": round(c_body / atr, 2), "base_index": i - 1},
                            freshness_score=round(max(0.3, 1.0 - (n - i) * 0.03), 2),
                            breakout_status=BreakoutStatus.IN_TACT,
                            supporting_market_data_references=(f"{timeframe} Supply Zone origin before -{c_body:.2f}pt drop",),
                        )
                    )

        return zones

    def _consolidate_zones(
        self,
        zones: list[SupportResistanceZone],
        current_price: float,
        atr: float | None = None,
    ) -> list[SupportResistanceZone]:
        """Consolidate overlapping zones with ATR-normalized tolerances, preserving structural role identity."""
        if not zones:
            return []

        # Keep user annotations unmerged
        user_zones = [z for z in zones if z.origin == ZoneOrigin.USER_DRAWN_ANNOTATION]
        auto_zones = [z for z in zones if z.origin != ZoneOrigin.USER_DRAWN_ANNOTATION]

        atr_val = atr if (atr is not None and atr > 0 and math.isfinite(atr)) else (current_price * 0.01)
        merge_tolerance = max(0.25 * atr_val, current_price * 0.001)

        def is_support_type(zt: MarketStructureZoneType) -> bool:
            v = zt.value
            return "SUPPORT" in v or "DEMAND" in v or "LOW" in v

        def is_resistance_type(zt: MarketStructureZoneType) -> bool:
            v = zt.value
            return "RESISTANCE" in v or "SUPPLY" in v or "HIGH" in v

        # Separate auto zones by role to avoid mashing support and resistance together
        support_group = [z for z in auto_zones if is_support_type(z.zone_type)]
        resistance_group = [z for z in auto_zones if is_resistance_type(z.zone_type)]
        other_group = [z for z in auto_zones if not is_support_type(z.zone_type) and not is_resistance_type(z.zone_type)]

        def merge_group(group: list[SupportResistanceZone]) -> list[SupportResistanceZone]:
            if not group:
                return []
            group.sort(key=lambda z: z.reference_price)
            merged: list[SupportResistanceZone] = []
            for z in group:
                if not merged:
                    merged.append(z)
                    continue
                last = merged[-1]
                # Check overlap or proximity within ATR-based merge tolerance
                if z.lower_boundary <= last.upper_boundary or abs(z.reference_price - last.reference_price) <= merge_tolerance:
                    combined_low = min(last.lower_boundary, z.lower_boundary)
                    combined_high = max(last.upper_boundary, z.upper_boundary)
                    combined_touches = last.touch_count + z.touch_count
                    combined_strength = min(1.0, max(last.strength_score, z.strength_score) + 0.05)
                    # Keep the more major zone type within the same role
                    favored_type = last.zone_type if "MAJOR" in last.zone_type.value else z.zone_type

                    merged[-1] = SupportResistanceZone(
                        zone_id=last.zone_id,
                        symbol=last.symbol,
                        zone_type=favored_type,
                        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
                        timeframe=last.timeframe,
                        lower_boundary=round(combined_low, 2),
                        upper_boundary=round(combined_high, 2),
                        reference_price=round((combined_low + combined_high) / 2.0, 2),
                        creation_timestamp=last.creation_timestamp,
                        touch_count=combined_touches,
                        strength_score=round(combined_strength, 2),
                        strength_calculation_details={"merged": True, "sources": [last.zone_id, z.zone_id]},
                        freshness_score=max(last.freshness_score, z.freshness_score),
                        breakout_status=last.breakout_status,
                        supporting_market_data_references=last.supporting_market_data_references + z.supporting_market_data_references,
                    )
                else:
                    merged.append(z)
            return merged

        merged_supports = merge_group(support_group)
        merged_resistances = merge_group(resistance_group)
        merged_others = merge_group(other_group)

        all_res = user_zones + merged_supports + merged_resistances + merged_others
        # Sort by distance to current price
        all_res.sort(key=lambda x: x.distance_to_price(current_price))
        return all_res

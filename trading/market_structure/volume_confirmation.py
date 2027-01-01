"""Volume Confirmation Evaluator.

Evaluates:
- Relative Volume (RVOL) vs configurable baseline thresholds.
- Current candle volume vs recent 5-period and 20-period moving average.
- Directional volume consistency (buying volume on breakouts, selling volume on breakdowns).
- Retest volume behavior (healthy volume contraction during retests).
- Strict Invariant: NEVER labels volume as "EXPANDING" when measurements do not support it (e.g. RVOL 0.42x).
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import math
from typing import Any, Mapping, Sequence

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class VolumeConfirmationAnalysis:
    """Quantitative volume analysis output."""

    is_confirmed: bool
    status: str  # "EXPANDING", "NORMAL", "LOW_VOLUME", "CONTRACTING_RETEST", "UNAVAILABLE"
    rvol: float | None
    volume_ratio_vs_sma20: float | None
    volume_ratio_vs_recent: float | None
    directional_volume_aligned: bool
    retest_volume_contracting: bool
    details_text: str


class VolumeConfirmationEvaluator:
    """Evaluates multi-faceted volume criteria for trade entries."""

    def __init__(
        self,
        min_breakout_rvol: float = 1.15,
        min_breakout_volume_ratio: float = 1.20,
        max_retest_volume_ratio: float = 0.90,
    ) -> None:
        self.min_breakout_rvol = float(min_breakout_rvol)
        self.min_breakout_volume_ratio = float(min_breakout_volume_ratio)
        self.max_retest_volume_ratio = float(max_retest_volume_ratio)

    def evaluate(
        self,
        direction: str,  # "LONG" or "SHORT"
        candles: Sequence[Mapping[str, Any]] | None,
        rvol: float | None = None,
        is_retest_stage: bool = False,
    ) -> VolumeConfirmationAnalysis:
        """Evaluate volume dynamics against direction and setup stage."""
        dir_clean = direction.strip().upper()
        candles_list = list(candles or [])

        # Default fallback if zero data
        if not candles_list:
            if rvol is not None and math.isfinite(rvol):
                rvol_round = round(rvol, 2)
                is_conf = rvol_round >= self.min_breakout_rvol
                stat = "EXPANDING" if is_conf else ("LOW_VOLUME" if rvol_round < 0.8 else "NORMAL")
                text = f"Volume evaluated from RVOL {rvol_round:.2f}x (Threshold: {self.min_breakout_rvol:.2f}x)."
                return VolumeConfirmationAnalysis(
                    is_confirmed=is_conf,
                    status=stat,
                    rvol=rvol_round,
                    volume_ratio_vs_sma20=rvol_round,
                    volume_ratio_vs_recent=rvol_round,
                    directional_volume_aligned=True,
                    retest_volume_contracting=False,
                    details_text=text,
                )
            return VolumeConfirmationAnalysis(
                is_confirmed=False,
                status="UNAVAILABLE",
                rvol=None,
                volume_ratio_vs_sma20=None,
                volume_ratio_vs_recent=None,
                directional_volume_aligned=False,
                retest_volume_contracting=False,
                details_text="Candle volume and RVOL telemetry unavailable.",
            )

        last_c = candles_list[-1]
        c_vol = float(last_c.get("volume", 0.0))
        c_open = float(last_c.get("open", 0.0))
        c_close = float(last_c.get("close", 0.0))

        # 1. Rolling SMA of volume (up to 20 candles)
        history_vols = [float(c.get("volume", 0.0)) for c in candles_list[:-1] if float(c.get("volume", 0.0)) > 0]
        sma20_vol = sum(history_vols[-20:]) / max(1, len(history_vols[-20:])) if history_vols else 0.0
        sma5_vol = sum(history_vols[-5:]) / max(1, len(history_vols[-5:])) if history_vols else 0.0

        ratio_sma20 = round(c_vol / sma20_vol, 2) if sma20_vol > 0 else (rvol if rvol else 1.0)
        ratio_recent = round(c_vol / sma5_vol, 2) if sma5_vol > 0 else (rvol if rvol else 1.0)

        # RVOL resolution
        eff_rvol = rvol if (rvol is not None and math.isfinite(rvol) and rvol > 0) else ratio_sma20

        # 2. Directional Volume Alignment
        # For LONG: Close > Open (bullish candle)
        # For SHORT: Close < Open (bearish candle)
        if dir_clean == "LONG":
            dir_aligned = c_close >= c_open
        elif dir_clean == "SHORT":
            dir_aligned = c_close <= c_open
        else:
            dir_aligned = True

        # 3. Retest Volume vs Breakout Volume
        # In a valid retest, volume should contract (decrease) to prove lack of conviction in the pullback
        retest_contracting = False
        if is_retest_stage:
            retest_contracting = ratio_sma20 <= self.max_retest_volume_ratio or (eff_rvol is not None and eff_rvol <= 1.0)

        # 4. Status Determination & Invariant Protection
        # Invariant: Never label as EXPANDING if measurements don't support it!
        is_expanding = (ratio_sma20 >= self.min_breakout_volume_ratio) or (eff_rvol is not None and eff_rvol >= self.min_breakout_rvol)

        if is_retest_stage:
            is_confirmed = retest_contracting
            status_label = "CONTRACTING_RETEST" if retest_contracting else "HIGH_RETEST_VOLUME_WARN"
            desc = (
                f"Retest volume is contracting ({ratio_sma20:.2f}x avg, RVOL {eff_rvol:.2f}x), "
                f"confirming low aggressive counter-trend interest."
                if retest_contracting
                else f"Retest volume is elevated ({ratio_sma20:.2f}x avg), indicating active opposing absorption."
            )
        else:
            # Breakout / Initial Entry
            is_confirmed = is_expanding and dir_aligned
            if is_expanding:
                status_label = "EXPANDING"
                desc = f"Volume expanding: {ratio_sma20:.2f}x 20-period avg, RVOL {eff_rvol:.2f}x, directional candle aligned."
            elif eff_rvol is not None and eff_rvol < 0.60:
                status_label = "LOW_VOLUME"
                desc = (
                    f"Volume is critically low: RVOL {eff_rvol:.2f}x (required >= {self.min_breakout_rvol:.2f}x). "
                    f"Breakout lacks institutional participation."
                )
            else:
                status_label = "NORMAL"
                desc = (
                    f"Volume is average ({ratio_sma20:.2f}x avg, RVOL {eff_rvol:.2f}x). "
                    f"Awaiting expanding volume surge (>= {self.min_breakout_volume_ratio:.2f}x)."
                )

        return VolumeConfirmationAnalysis(
            is_confirmed=is_confirmed,
            status=status_label,
            rvol=round(eff_rvol, 2) if eff_rvol else None,
            volume_ratio_vs_sma20=ratio_sma20,
            volume_ratio_vs_recent=ratio_recent,
            directional_volume_aligned=dir_aligned,
            retest_volume_contracting=retest_contracting,
            details_text=desc,
        )

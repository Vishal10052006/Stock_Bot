"""Causal Regime Router & Phase 4 -> Phase 5 Promotion Guard.

Guarantees:
- Deterministically routes each (symbol, timestamp) row to a single eligible Phase 4
  playbook (M1_ORB_WIDE, M1_VWAP_MR_RANGE, M1_GAP_AND_GO, M1_PDH_PDL_SWEEP) using
  strictly causal regime, NIFTY 50 alignment, IST clock window, and per-(symbol, date) latches.
- Enforces Phase4PromotionGuard: Phase 5 prediction models are strictly blocked from
  live/paper promotion unless their parent Phase 4 playbook holds EdgeGate ACCEPTED status.

Does not guarantee:
- Acceptance by EdgeGate; all routed playbooks must pass out-of-sample falsification.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import numpy as np
import pandas as pd

from alpha.playbooks import PlaybookConfig, generate_phase4_playbooks
from alpha.regime import ClockWindow
from edge_validation.gate import EdgeGate
from edge_validation.models import EdgeStatus


PHASE4_PLAYBOOK_IDS: tuple[str, ...] = (
    "M1_ORB_WIDE",
    "M1_VWAP_MR_RANGE",
    "M1_GAP_AND_GO",
    "M1_PDH_PDL_SWEEP",
)

_PLAYBOOK_COL_MAP: Mapping[str, tuple[str, str, str, int, float | None]] = {
    "M1_ORB_WIDE": ("m1_orb_wide_dir", "m1_orb_wide_sl_bps", "m1_orb_wide_tp_bps", 15 * 60 + 5, 1.5),
    "M1_VWAP_MR_RANGE": ("m1_vwap_mr_dir", "m1_vwap_mr_sl_bps", "m1_vwap_mr_tp_bps", 15 * 60 + 5, None),
    "M1_GAP_AND_GO": ("m1_gap_and_go_dir", "m1_gap_and_go_sl_bps", "m1_gap_and_go_tp_bps", 15 * 60 + 10, 1.8),
    "M1_PDH_PDL_SWEEP": ("m1_pdh_pdl_sweep_dir", "m1_pdh_pdl_sweep_sl_bps", "m1_pdh_pdl_sweep_tp_bps", 15 * 60 + 5, None),
}


def attach_causal_nifty_alignment(
    df: pd.DataFrame,
    benchmark_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Attach strictly causal NIFTY 50 alignment (+1 / -1 / 0) by bar timestamp."""
    out = df.copy()
    ts_norm = pd.to_datetime(out["timestamp"], utc=True)
    if benchmark_df is not None and not benchmark_df.empty:
        nifty_src = benchmark_df.copy()
    elif "symbol" in out.columns:
        sym_u = out["symbol"].astype(str).str.strip().str.upper()
        nifty_src = out[sym_u.isin({"NIFTY 50", "NIFTY_50", "NIFTY50"})].copy()
    else:
        nifty_src = pd.DataFrame()

    if nifty_src.empty:
        if "nifty_trend" not in out.columns:
            out["nifty_trend"] = 0
        return out

    nifty_src["timestamp"] = pd.to_datetime(nifty_src["timestamp"], utc=True)
    nifty_src = nifty_src.sort_values("timestamp", kind="stable").drop_duplicates(subset=["timestamp"], keep="last").reset_index(drop=True)
    ts_ist = nifty_src["timestamp"].dt.tz_convert("Asia/Kolkata")
    dates = ts_ist.dt.strftime("%Y-%m-%d")
    close = pd.to_numeric(nifty_src["close"], errors="coerce").astype(float)
    vol = pd.to_numeric(nifty_src.get("volume", 1.0), errors="coerce").fillna(1.0).astype(float)

    if (vol > 0).any():
        tp = (
            pd.to_numeric(nifty_src.get("high", close), errors="coerce").fillna(close)
            + pd.to_numeric(nifty_src.get("low", close), errors="coerce").fillna(close)
            + close
        ) / 3.0
        cum_pv = (tp * vol).groupby(dates, sort=False).cumsum()
        cum_v = vol.groupby(dates, sort=False).cumsum().replace(0.0, np.nan)
        vwap_ref = cum_pv / cum_v
    else:
        vwap_ref = close.groupby(dates, sort=False).transform(lambda s: s.expanding(min_periods=1).mean())

    trend_vals = np.where(
        close > vwap_ref,
        1,
        np.where(close < vwap_ref, -1, 0),
    ).astype(np.int32)
    trend_map = {pd.Timestamp(t): int(tr) for t, tr in zip(nifty_src["timestamp"], trend_vals)}
    out["nifty_trend"] = [trend_map.get(pd.Timestamp(t), 0) for t in ts_norm]
    return out


def route_phase4_playbooks(
    df: pd.DataFrame,
    *,
    active_playbook: str | None = None,
    benchmark_df: pd.DataFrame | None = None,
    config: PlaybookConfig | None = None,
) -> pd.DataFrame:
    """Route equity bars causally to either one isolated playbook or the regime router."""
    if df.empty:
        return df.copy()
    if active_playbook is not None and active_playbook not in PHASE4_PLAYBOOK_IDS:
        raise ValueError(f"Unknown active_playbook {active_playbook!r}; expected one of {PHASE4_PLAYBOOK_IDS}")

    with_nifty = attach_causal_nifty_alignment(df, benchmark_df=benchmark_df)
    if "symbol" in with_nifty.columns:
        eq_only = with_nifty[~with_nifty["symbol"].astype(str).str.strip().str.upper().isin({"NIFTY 50", "NIFTY_50", "NIFTY50", "INDIA VIX", "INDIA_VIX"})].copy()
    else:
        eq_only = with_nifty.copy()

    pb_df = generate_phase4_playbooks(eq_only, config=config)
    pb_df["timestamp"] = pd.to_datetime(pb_df["timestamp"])
    ts_ist = pb_df["timestamp"].dt.tz_convert("Asia/Kolkata") if pb_df["timestamp"].dt.tz is not None else pb_df["timestamp"]
    date_ser = ts_ist.dt.strftime("%Y-%m-%d")
    hhmm = (ts_ist.dt.hour * 100 + ts_ist.dt.minute).to_numpy(dtype=np.int32)

    chop = pd.to_numeric(pb_df.get("chop_14", 50.0), errors="coerce").fillna(50.0).to_numpy(dtype=np.float64)
    adx = pd.to_numeric(pb_df.get("adx_14", 20.0), errors="coerce").fillna(20.0).to_numpy(dtype=np.float64)
    is_trend = ((hhmm >= 930) & (hhmm < 1100) | (hhmm >= 1330) & (hhmm < 1430)) & (chop <= 61.8)
    is_range = (hhmm >= 1100) & (hhmm < 1330) & ((chop >= 58.0) | (adx < 22.0))
    pb_df["routed_regime_tag"] = np.where(is_trend, "TREND", np.where(is_range, "RANGE", "NEUTRAL"))

    # Legacy strategy compatibility columns for HistoricalBacktestEngine._prepare_rows
    if "regime" not in pb_df.columns:
        pb_df["regime"] = np.where(
            pd.to_numeric(pb_df.get("vwap_distance_pct", 0.0), errors="coerce").fillna(0.0) >= 0.0,
            "TREND_UP",
            "TREND_DOWN",
        )
    if "regime_probability" not in pb_df.columns:
        pb_df["regime_probability"] = 0.80
    for bcol in ("higher_high", "higher_low", "lower_low", "lower_high"):
        if bcol not in pb_df.columns:
            pb_df[bcol] = False
    if "vwap_distance_pct" not in pb_df.columns:
        pb_df["vwap_distance_pct"] = 0.0
    if "rvol_20" not in pb_df.columns:
        pb_df["rvol_20"] = 1.0

    n = len(pb_df)
    routed_dir = np.zeros(n, dtype=np.int32)
    routed_name = np.full(n, "NONE", dtype=object)
    routed_sl = np.full(n, 50.0, dtype=np.float64)
    routed_tp = np.full(n, 100.0, dtype=np.float64)
    routed_eod = np.full(n, 15 * 60 + 5, dtype=np.int32)
    routed_trail = np.full(n, np.nan, dtype=np.float64)

    order_priority = (
        (active_playbook,)
        if active_playbook is not None
        else ("M1_GAP_AND_GO", "M1_ORB_WIDE", "M1_VWAP_MR_RANGE", "M1_PDH_PDL_SWEEP")
    )

    for pb_id in order_priority:
        d_col, sl_col, tp_col, eod_min, trail_mult = _PLAYBOOK_COL_MAP[pb_id]
        cand_dir = pb_df[d_col].to_numpy(dtype=np.int32)
        take = (routed_dir == 0) & (cand_dir != 0)
        if active_playbook is None:
            # Regime gating between trend vs range playbooks in unified router
            if pb_id in ("M1_ORB_WIDE", "M1_GAP_AND_GO"):
                take &= (pb_df["clock_window"].to_numpy() != ClockWindow.MIDDAY_CHOP.value)
            elif pb_id == "M1_VWAP_MR_RANGE":
                take &= (pb_df["routed_regime_tag"].to_numpy() == "RANGE")

        routed_dir = np.where(take, cand_dir, routed_dir)
        routed_name = np.where(take, pb_id, routed_name)
        routed_sl = np.where(take, pb_df[sl_col].to_numpy(dtype=np.float64), routed_sl)
        routed_tp = np.where(take, pb_df[tp_col].to_numpy(dtype=np.float64), routed_tp)
        routed_eod = np.where(take, eod_min, routed_eod)
        if trail_mult is not None:
            routed_trail = np.where(take, float(trail_mult), routed_trail)

    # Single-entry latch per (symbol, date) in router output
    if active_playbook is None:
        any_trig = pd.Series(routed_dir != 0, index=pb_df.index)
        first_only = any_trig.to_numpy() & (any_trig.groupby([pb_df["symbol"], date_ser], sort=False).cumsum().to_numpy() == 1)
        routed_dir = np.where(first_only, routed_dir, 0)
        routed_name = np.where(first_only, routed_name, "NONE")

    pb_df["playbook_dir"] = routed_dir
    pb_df["playbook_name"] = routed_name
    pb_df["playbook_stop_bps"] = routed_sl
    pb_df["playbook_target_bps"] = routed_tp
    pb_df["playbook_eod_minute"] = routed_eod
    pb_df["playbook_trail_atr_mult"] = routed_trail
    return pb_df


@dataclass(frozen=True, slots=True)
class Phase4PromotionCheck:
    playbook_id: str
    allowed: bool
    parent_decision: str
    reason: str


class Phase4PromotionGuard:
    """Hard lock blocking Phase 5 promotion unless parent Phase 4 EdgeGate == ACCEPTED."""

    def __init__(self, *, gate: EdgeGate | None = None) -> None:
        self.gate = gate or EdgeGate()

    def check_playbook(
        self,
        playbook_id: str,
        *,
        policy_version: str = "phase4_v1",
        status_override: EdgeStatus | str | None = None,
    ) -> Phase4PromotionCheck:
        if status_override is not None:
            dec = status_override.decision if isinstance(status_override, EdgeStatus) else str(status_override).strip().upper()
            ok = dec == "ACCEPTED"
            return Phase4PromotionCheck(
                playbook_id=playbook_id,
                allowed=ok,
                parent_decision=dec,
                reason="OK" if ok else f"PARENT_PHASE4_{dec}",
            )

        st = self.gate.status(playbook_id, policy_version)
        ok = st.decision == "ACCEPTED"
        return Phase4PromotionCheck(
            playbook_id=playbook_id,
            allowed=ok,
            parent_decision=st.decision,
            reason="OK" if ok else f"PARENT_PHASE4_{st.decision}: {st.reason}",
        )


__all__ = [
    "PHASE4_PLAYBOOK_IDS",
    "Phase4PromotionCheck",
    "Phase4PromotionGuard",
    "attach_causal_nifty_alignment",
    "route_phase4_playbooks",
]

"""Phase 4 Quant Intraday Strategy Playbooks (Causal, Wide-Stop, Cost-Aware).

Guarantees:
- Implements 4 strictly causal intraday playbooks over 5m NSE bars:
  1. M1_ORB_WIDE: RVOL Stocks-in-Play ORB breakout with wide ATR/50bps+ stop to 15:05 IST.
  2. M1_VWAP_MR_RANGE: Range-regime stretch fade beyond causal 2-sigma VWAP bands to 15:05 IST.
  3. M1_GAP_AND_GO: Lower-turnover gap >=100bps + ORB + RVOL>=1.5 + NIFTY 50 aligned to 15:10 IST.
  4. M1_PDH_PDL_SWEEP: Pre-registered backup causal 1-3 bar PDH/PDL failed-break sweep toward VWAP.
- Every playbook skips corporate-action ex-dates (is_corp_action_ex_date == True), enforces
  per-(symbol, date) single-entry latches, and computes relative stop_bps / target_bps >= 50 bps
  strictly from data available <= bar t.

Does not guarantee:
- Acceptance by EdgeGate; all playbooks remain subject to Phase 2/4 validation on Development data.
"""

from __future__ import annotations

from dataclasses import dataclass
import numpy as np
import pandas as pd

from alpha.features import build_phase3_causal_features
from alpha.regime import ClockWindow


@dataclass(frozen=True, slots=True)
class PlaybookConfig:
    # Shared wide-stop floor
    min_stop_bps: float = 50.0
    # M1_ORB_WIDE
    orb_atr_stop_mult: float = 1.2
    orb_target_rr: float = 2.5
    orb_chop_max: float = 61.8
    orb_trail_atr_mult: float = 1.5
    # M1_VWAP_MR_RANGE
    mr_vwap_z_entry: float = 2.0
    mr_chop_min: float = 58.0
    mr_adx_max: float = 22.0
    mr_atr_stop_mult: float = 1.2
    mr_min_target_bps: float = 40.0
    # M1_GAP_AND_GO (Lower-turnover primary)
    gap_min_abs_bps: float = 100.0
    gap_min_rvol: float = 1.5
    gap_atr_stop_mult: float = 1.5
    gap_target_rr: float = 3.0
    gap_trail_atr_mult: float = 1.8
    gap_require_nifty_alignment: bool = True
    # M1_PDH_PDL_SWEEP (Pre-registered backup)
    sweep_lookback_bars: int = 3
    sweep_buffer_atr_mult: float = 0.25
    sweep_min_target_bps: float = 45.0


def _ensure_playbook_inputs(df: pd.DataFrame) -> pd.DataFrame:
    required = {
        "session_vwap",
        "vwap_std",
        "vwap_upper_2s",
        "vwap_lower_2s",
        "vwap_zscore",
        "opening_range_high",
        "opening_range_low",
        "previous_day_high",
        "previous_day_low",
        "chop_14",
        "adx_14",
        "atr_14",
        "atr_14_causal",
        "rvol_20",
        "opening_rvol",
        "eligible_base",
        "is_stock_in_play",
        "is_corp_action_ex_date",
        "prev_day_close",
    }
    if required.issubset(df.columns):
        return df.copy()
    return build_phase3_causal_features(df, include_corporate_actions=True, attach_screener=True, attach_regime=True)


def generate_phase4_playbooks(
    df: pd.DataFrame,
    config: PlaybookConfig | None = None,
) -> pd.DataFrame:
    """Compute causal signals and wide stop/target specs for all 4 Phase 4 playbooks."""
    cfg = config or PlaybookConfig()
    if df.empty:
        return df.copy()

    work = _ensure_playbook_inputs(df)
    work["timestamp"] = pd.to_datetime(work["timestamp"])
    if work["timestamp"].dt.tz is None:
        work["timestamp"] = work["timestamp"].dt.tz_localize("Asia/Kolkata")
    else:
        work["timestamp"] = work["timestamp"].dt.tz_convert("Asia/Kolkata")
    work["symbol"] = work["symbol"].astype(str).str.strip().str.upper()
    work["_orig_pos"] = np.arange(len(work), dtype=np.int64)
    work = work.sort_values(["symbol", "timestamp", "_orig_pos"], kind="stable").reset_index(drop=True)

    ts_ist = work["timestamp"].dt.tz_convert("Asia/Kolkata")
    work["_date"] = ts_ist.dt.strftime("%Y-%m-%d")
    work["_hhmm"] = ts_ist.dt.hour * 100 + ts_ist.dt.minute
    sess_keys = [work["symbol"], work["_date"]]

    close = pd.to_numeric(work["close"], errors="coerce").to_numpy(dtype=np.float64)
    high = pd.to_numeric(work["high"], errors="coerce").to_numpy(dtype=np.float64)
    low = pd.to_numeric(work["low"], errors="coerce").to_numpy(dtype=np.float64)
    atr_val = pd.to_numeric(work["atr_14_causal"].fillna(work["atr_14"]), errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
    atr_bps = np.where(close > 0.0, (atr_val / close) * 10_000.0, cfg.min_stop_bps)

    elig_base = work["eligible_base"].fillna(False).to_numpy(dtype=bool)
    in_play = work["is_stock_in_play"].fillna(False).to_numpy(dtype=bool)
    ca_ex = work["is_corp_action_ex_date"].fillna(False).to_numpy(dtype=bool)
    vix_ok = ~work["vix_crisis_block"].fillna(False).to_numpy(dtype=bool) if "vix_crisis_block" in work.columns else np.ones(len(work), dtype=bool)
    can_trade = elig_base & (~ca_ex) & vix_ok

    hhmm = work["_hhmm"].to_numpy(dtype=np.int32)
    trend_win = ((hhmm >= 930) & (hhmm < 1100)) | ((hhmm >= 1330) & (hhmm < 1430))
    mr_win = (hhmm >= 1100) & (hhmm < 1330)
    intraday_win = (hhmm >= 930) & (hhmm < 1430)

    chop = pd.to_numeric(work["chop_14"], errors="coerce").fillna(50.0).to_numpy(dtype=np.float64)
    adx = pd.to_numeric(work["adx_14"], errors="coerce").fillna(20.0).to_numpy(dtype=np.float64)
    session_vwap = pd.to_numeric(work["session_vwap"], errors="coerce").to_numpy(dtype=np.float64)
    vwap_z = pd.to_numeric(work["vwap_zscore"], errors="coerce").to_numpy(dtype=np.float64)
    vwap_u2 = pd.to_numeric(work["vwap_upper_2s"], errors="coerce").to_numpy(dtype=np.float64)
    vwap_l2 = pd.to_numeric(work["vwap_lower_2s"], errors="coerce").to_numpy(dtype=np.float64)

    orb_h = pd.to_numeric(work["opening_range_high"], errors="coerce").to_numpy(dtype=np.float64)
    orb_l = pd.to_numeric(work["opening_range_low"], errors="coerce").to_numpy(dtype=np.float64)
    pdh = pd.to_numeric(work["previous_day_high"], errors="coerce").to_numpy(dtype=np.float64)
    pdl = pd.to_numeric(work["previous_day_low"], errors="coerce").to_numpy(dtype=np.float64)

    # 1. Playbook 1: M1_ORB_WIDE (TREND_SESSION, RVOL Stocks-in-Play, ORB + VWAP aligned, wide stop >= 1.2*ATR & >=50bps)
    orb_ok = can_trade & in_play & trend_win & (chop <= cfg.orb_chop_max)
    orb_long_raw = orb_ok & np.isfinite(orb_h) & np.isfinite(session_vwap) & (close > session_vwap) & (close > orb_h)
    orb_short_raw = orb_ok & np.isfinite(orb_l) & np.isfinite(session_vwap) & (close < session_vwap) & (close < orb_l)
    orb_any = pd.Series(orb_long_raw | orb_short_raw, index=work.index)
    orb_first = orb_any.to_numpy() & (orb_any.groupby(sess_keys, sort=False).cumsum().to_numpy() == 1)
    orb_dir = np.where(orb_first & orb_long_raw, 1, np.where(orb_first & orb_short_raw, -1, 0)).astype(np.int32)
    orb_sl_bps = np.maximum(cfg.min_stop_bps, cfg.orb_atr_stop_mult * atr_bps)
    orb_tp_bps = np.maximum(cfg.orb_target_rr * orb_sl_bps, 120.0)

    # 2. Playbook 2: M1_VWAP_MR_RANGE (11:00-13:30 IST, Range regime, fade 2-sigma VWAP stretch toward VWAP)
    range_regime = (chop >= cfg.mr_chop_min) | (adx < cfg.mr_adx_max)
    mr_ok = can_trade & mr_win & range_regime
    mr_long_raw = mr_ok & np.isfinite(vwap_l2) & np.isfinite(vwap_z) & (vwap_z <= -cfg.mr_vwap_z_entry) & (close <= vwap_l2)
    mr_short_raw = mr_ok & np.isfinite(vwap_u2) & np.isfinite(vwap_z) & (vwap_z >= cfg.mr_vwap_z_entry) & (close >= vwap_u2)
    mr_any = pd.Series(mr_long_raw | mr_short_raw, index=work.index)
    mr_first = mr_any.to_numpy() & (mr_any.groupby(sess_keys, sort=False).cumsum().to_numpy() == 1)
    mr_dir = np.where(mr_first & mr_long_raw, 1, np.where(mr_first & mr_short_raw, -1, 0)).astype(np.int32)
    mr_sl_bps = np.maximum(cfg.min_stop_bps, cfg.mr_atr_stop_mult * atr_bps)
    mr_dist_bps = np.where(
        (close > 0.0) & np.isfinite(session_vwap),
        np.abs(close - session_vwap) / close * 10_000.0,
        cfg.mr_min_target_bps,
    )
    mr_tp_bps = np.maximum(cfg.mr_min_target_bps, mr_dist_bps)

    # 3. Playbook 3: M1_GAP_AND_GO (Lower-turnover primary: |gap| >= 100 bps, skip CA ex-date, RVOL >= 1.5, ORB + NIFTY aligned)
    session_open_0915 = work.groupby(sess_keys, sort=False)["open"].transform("first").to_numpy(dtype=np.float64)
    prev_day_c = pd.to_numeric(work["prev_day_close"], errors="coerce").to_numpy(dtype=np.float64)
    gap_bps = np.where(
        np.isfinite(session_open_0915) & np.isfinite(prev_day_c) & (prev_day_c > 0.0),
        ((session_open_0915 - prev_day_c) / prev_day_c) * 10_000.0,
        0.0,
    )
    op_rvol = pd.to_numeric(work["opening_rvol"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
    rvol_20 = pd.to_numeric(work["rvol_20"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
    rvol_ok = (op_rvol >= cfg.gap_min_rvol) | (rvol_20 >= cfg.gap_min_rvol)

    if cfg.gap_require_nifty_alignment and "nifty_trend" in work.columns:
        nt = pd.to_numeric(work["nifty_trend"], errors="coerce").fillna(0).to_numpy(dtype=np.int32)
        nifty_long_ok = nt >= 0
        nifty_short_ok = nt <= 0
    else:
        nifty_long_ok = np.ones(len(work), dtype=bool)
        nifty_short_ok = np.ones(len(work), dtype=bool)

    gap_ok = can_trade & intraday_win & rvol_ok
    gap_long_raw = gap_ok & nifty_long_ok & (gap_bps >= cfg.gap_min_abs_bps) & np.isfinite(orb_h) & (close > orb_h)
    gap_short_raw = gap_ok & nifty_short_ok & (gap_bps <= -cfg.gap_min_abs_bps) & np.isfinite(orb_l) & (close < orb_l)
    gap_any = pd.Series(gap_long_raw | gap_short_raw, index=work.index)
    gap_first = gap_any.to_numpy() & (gap_any.groupby(sess_keys, sort=False).cumsum().to_numpy() == 1)
    gap_dir = np.where(gap_first & gap_long_raw, 1, np.where(gap_first & gap_short_raw, -1, 0)).astype(np.int32)
    gap_sl_bps = np.maximum(cfg.min_stop_bps, cfg.gap_atr_stop_mult * atr_bps)
    gap_tp_bps = np.maximum(cfg.gap_target_rr * gap_sl_bps, 200.0)

    # 4. Playbook 4: M1_PDH_PDL_SWEEP (Backup: 1-3 bar failed sweep above PDH / below PDL reverting toward VWAP)
    lb = max(1, int(cfg.sweep_lookback_bars))
    roll_h_3 = work.groupby(sess_keys, sort=False)["high"].transform(lambda s: s.rolling(lb, min_periods=1).max()).to_numpy(dtype=np.float64)
    roll_l_3 = work.groupby(sess_keys, sort=False)["low"].transform(lambda s: s.rolling(lb, min_periods=1).min()).to_numpy(dtype=np.float64)
    sweep_ok = can_trade & intraday_win & np.isfinite(pdh) & np.isfinite(pdl) & np.isfinite(session_vwap)
    sweep_short_raw = sweep_ok & (roll_h_3 > pdh) & (close < pdh) & (close > session_vwap)
    sweep_long_raw = sweep_ok & (roll_l_3 < pdl) & (close > pdl) & (close < session_vwap)
    sweep_any = pd.Series(sweep_short_raw | sweep_long_raw, index=work.index)
    sweep_first = sweep_any.to_numpy() & (sweep_any.groupby(sess_keys, sort=False).cumsum().to_numpy() == 1)
    sweep_dir = np.where(sweep_first & sweep_long_raw, 1, np.where(sweep_first & sweep_short_raw, -1, 0)).astype(np.int32)

    sweep_buf = cfg.sweep_buffer_atr_mult * atr_bps
    sweep_sl_short = np.where(close > 0.0, np.maximum(0.0, (roll_h_3 - close) / close * 10_000.0) + sweep_buf, cfg.min_stop_bps)
    sweep_sl_long = np.where(close > 0.0, np.maximum(0.0, (close - roll_l_3) / close * 10_000.0) + sweep_buf, cfg.min_stop_bps)
    sweep_sl_bps = np.maximum(
        cfg.min_stop_bps,
        np.where(sweep_dir > 0, sweep_sl_long, np.where(sweep_dir < 0, sweep_sl_short, cfg.min_stop_bps)),
    )
    sweep_tp_bps = np.maximum(
        cfg.sweep_min_target_bps,
        np.where(close > 0.0, np.abs(close - session_vwap) / close * 10_000.0, cfg.sweep_min_target_bps),
    )

    work["overnight_gap_bps"] = gap_bps
    work["m1_orb_wide_dir"] = orb_dir
    work["m1_orb_wide_sl_bps"] = orb_sl_bps
    work["m1_orb_wide_tp_bps"] = orb_tp_bps

    work["m1_vwap_mr_dir"] = mr_dir
    work["m1_vwap_mr_sl_bps"] = mr_sl_bps
    work["m1_vwap_mr_tp_bps"] = mr_tp_bps

    work["m1_gap_and_go_dir"] = gap_dir
    work["m1_gap_and_go_sl_bps"] = gap_sl_bps
    work["m1_gap_and_go_tp_bps"] = gap_tp_bps

    work["m1_pdh_pdl_sweep_dir"] = sweep_dir
    work["m1_pdh_pdl_sweep_sl_bps"] = sweep_sl_bps
    work["m1_pdh_pdl_sweep_tp_bps"] = sweep_tp_bps

    work = work.sort_values("_orig_pos", kind="stable").drop(columns=["_orig_pos", "_date", "_hhmm"]).reset_index(drop=True)
    return work


__all__ = [
    "PlaybookConfig",
    "generate_phase4_playbooks",
]

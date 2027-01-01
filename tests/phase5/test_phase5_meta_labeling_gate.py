"""Phase 5 tests: Triple-Barrier, PurgedDateKFold, Calibrated LGBM, OOS Abstention & Hard Gate."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from alpha.router import Phase4PromotionGuard
from core.costs import BrokerPreset
from core.fills import IntrabarOrder
from ml.labeling.triple_barrier import TripleBarrierConfig, build_triple_barrier_events
from ml.meta_gate import MetaGateRules, evaluate_phase5_meta_gate
from ml.meta_pipeline import (
    MetaPipelineConfig,
    PurgedDateKFoldCV,
    run_consolidated_meta_pipeline,
    select_oos_abstention_threshold,
)

IST = ZoneInfo("Asia/Kolkata")


def test_triple_barrier_gap_through_stop_first_and_strict_tp_label() -> None:
    d0 = datetime(2026, 5, 4, 9, 15, tzinfo=IST)
    # Row 0: signal LONG -> enters at Row 1 open = 1000.0 (SL = -50bps = 995.0, TP = +75bps = 1007.5)
    # Case A: Row 2 hits BOTH SL (994) and TP (1010) -> STOP_FIRST exits SL -> y_meta == 0
    df_ambig = pd.DataFrame(
        [
            {"timestamp": d0, "symbol": "RELIANCE", "open": 1000.0, "high": 1001.0, "low": 999.0, "close": 1000.0, "volume": 10000.0, "sig": 1},
            {"timestamp": d0 + timedelta(minutes=5), "symbol": "RELIANCE", "open": 1000.0, "high": 1002.0, "low": 998.0, "close": 1001.0, "volume": 10000.0, "sig": 0},
            {"timestamp": d0 + timedelta(minutes=10), "symbol": "RELIANCE", "open": 1001.0, "high": 1012.0, "low": 992.0, "close": 1009.0, "volume": 10000.0, "sig": 0},
            {"timestamp": d0 + timedelta(minutes=15), "symbol": "RELIANCE", "open": 1009.0, "high": 1010.0, "low": 1008.0, "close": 1009.0, "volume": 10000.0, "sig": 0},
        ]
    )
    ev_sf = build_triple_barrier_events(
        df_ambig,
        signal_col="sig",
        config=TripleBarrierConfig(min_stop_bps=50.0, reward_risk_ratio=1.5, intrabar_mode=IntrabarOrder.STOP_FIRST, preset=BrokerPreset.NAVIA_ZERO),
    )
    assert len(ev_sf) == 1
    assert ev_sf.loc[0, "exit_reason"] == "STOP_LOSS"
    assert ev_sf.loc[0, "y_meta"] == 0

    # Case B: Gap-through open past SL (row 1 open 1000 -> row 2 open 990 < SL 995) fills at open 990 (not limit 995)
    df_gap = df_ambig.copy()
    df_gap.loc[2, ["open", "high", "low", "close"]] = [990.0, 991.0, 989.0, 990.0]
    ev_gap = build_triple_barrier_events(
        df_gap,
        signal_col="sig",
        config=TripleBarrierConfig(min_stop_bps=50.0, reward_risk_ratio=1.5, preset=BrokerPreset.NAVIA_ZERO),
    )
    assert ev_gap.loc[0, "exit_price"] == 990.0
    assert ev_gap.loc[0, "y_meta"] == 0

    # Case C: Positive TIME_STOP (+20 bps gross, TP never reached) MUST get y_meta == 0!
    df_ts = pd.DataFrame(
        [
            {"timestamp": d0, "symbol": "RELIANCE", "open": 1000.0, "high": 1001.0, "low": 999.0, "close": 1000.0, "volume": 10000.0, "sig": 1},
            {"timestamp": d0 + timedelta(minutes=5), "symbol": "RELIANCE", "open": 1000.0, "high": 1003.0, "low": 998.0, "close": 1002.0, "volume": 10000.0, "sig": 0},
            {"timestamp": d0 + timedelta(minutes=10), "symbol": "RELIANCE", "open": 1002.0, "high": 1004.0, "low": 1000.0, "close": 1003.0, "volume": 10000.0, "sig": 0},
            {"timestamp": d0 + timedelta(minutes=15), "symbol": "RELIANCE", "open": 1003.0, "high": 1004.0, "low": 1001.0, "close": 1003.0, "volume": 10000.0, "sig": 0},
        ]
    )
    ev_ts = build_triple_barrier_events(
        df_ts,
        signal_col="sig",
        config=TripleBarrierConfig(min_stop_bps=50.0, reward_risk_ratio=1.5, horizon_bars=2, preset=BrokerPreset.NAVIA_ZERO),
    )
    assert ev_ts.loc[0, "exit_reason"] == "TIME_STOP"
    assert ev_ts.loc[0, "net_bps"] > 0.0
    assert ev_ts.loc[0, "y_meta"] == 0


def test_purged_date_kfold_and_oos_abstention_selector_non_hardcoded() -> None:
    d0 = datetime(2026, 2, 2, 9, 15, tzinfo=IST)
    dates = [(d0 + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(30) for _ in range(4)]
    entry_ts = [d0 + timedelta(days=i, minutes=15 * k) for i in range(30) for k in range(4)]
    exit_ts = [t + timedelta(minutes=30) for t in entry_ts]
    ev = pd.DataFrame({"date": dates, "entry_ts": entry_ts, "exit_ts": exit_ts})

    cv = PurgedDateKFoldCV(n_splits=5, embargo_days=1)
    splits = list(cv.split(ev))
    assert len(splits) == 5
    for tr_idx, val_idx in splits:
        tr_dates = set(ev.iloc[tr_idx]["date"])
        val_dates = set(ev.iloc[val_idx]["date"])
        assert tr_dates.isdisjoint(val_dates)

    # OOS abstention threshold selector chooses ~0.40 cleanly rather than hardcoded 0.65
    probs = np.linspace(0.20, 0.80, 200)
    net_r = np.where(probs >= 0.41, 35.0, -45.0)
    sel = select_oos_abstention_threshold(probs, net_r, min_remaining_trades=40, min_retention_ratio=0.25)
    assert sel.feasible is True
    assert 0.35 <= sel.chosen_threshold <= 0.50
    assert sel.chosen_threshold != 0.65
    assert sel.ev_net_bps == 35.0


def test_phase5_end_to_end_planted_edge_acceptance_and_hard_blocks() -> None:
    # Build 120 trading days x 24 bars/day, 4 non-overlapping signals/day (~480 signals) with realistic
    # calibrated conditional probability P(TP | alpha_f) so Platt scaling achieves low ECE and beats base EV.
    rng = np.random.default_rng(314)
    rows = []
    d0 = datetime(2026, 1, 5, 9, 15, tzinfo=IST)
    day_idx = 0
    cur = d0
    sig_bars = {1, 6, 11, 16}
    out_bars = {2, 7, 12, 17}
    while day_idx < 120:
        if cur.weekday() < 5:
            for b in range(24):
                ts = cur + timedelta(minutes=5 * b)
                is_sig = b in sig_bars
                alpha_f = float(rng.normal(0.0, 1.0)) if is_sig else 0.0
                noise_f = float(rng.normal(0.0, 1.0))
                o = h = l = c = 1000.0
                if b in out_bars:
                    prev_alpha = float(rows[-1]["vwap_zscore"])
                    # Smooth logistic TP probability -> ~44% unconditional win rate (unfiltered negative EV),
                    # strong monotonic separation when alpha_f > 0 -> >75% win rate (+45 bps EV)!
                    prob_tp = 1.0 / (1.0 + float(np.exp(-2.6 * (prev_alpha + 0.1))))
                    hit_tp = float(rng.uniform()) < prob_tp
                    o = 1000.0
                    if hit_tp:
                        h, l, c = 1011.0, 998.0, 1009.5
                    else:
                        h, l, c = 1002.0, 992.0, 993.0
                rows.append(
                    {
                        "timestamp": ts,
                        "symbol": "RELIANCE",
                        "open": o,
                        "high": h,
                        "low": l,
                        "close": c,
                        "volume": 50_000.0,
                        "playbook_dir": 1 if is_sig else 0,
                        "playbook_stop_bps": 55.0,
                        "playbook_target_bps": 90.0,
                        "vwap_zscore": alpha_f,
                        "cvd_5m_zscore": noise_f,
                        "rvol_20": 1.5 + 0.3 * alpha_f,
                    }
                )
            day_idx += 1
        cur += timedelta(days=1)

    df = pd.DataFrame(rows)
    res = run_consolidated_meta_pipeline(
        df,
        signal_col="playbook_dir",
        stop_bps_col="playbook_stop_bps",
        target_bps_col="playbook_target_bps",
        tb_config=TripleBarrierConfig(min_stop_bps=50.0, horizon_bars=2, preset=BrokerPreset.NAVIA_ZERO),
        meta_config=MetaPipelineConfig(n_splits=5, embargo_days=1, min_remaining_trades=80, min_retention_ratio=0.25),
        candidate_features=("vwap_zscore", "cvd_5m_zscore", "rvol_20"),
    )
    assert res.total_trades >= 300
    assert res.oof_ece <= 0.05
    assert res.oof_brier < res.base_rate_brier
    assert res.meta_oos_net_exp_bps > res.base_oos_net_exp_bps

    # 1. Accepted when parent Phase 4 is ACCEPTED
    rep_ok = evaluate_phase5_meta_gate(
        res,
        parent_playbook_id="M1_GAP_AND_GO",
        parent_phase4_status="ACCEPTED",
        rules=MetaGateRules(max_ece=0.05, min_remaining_trades=80, min_retention_ratio=0.25),
    )
    assert rep_ok.decision == "ACCEPTED", f"Unexpected rejection: {rep_ok.failed_rules}"

    # 2. Hard blocked when parent Phase 4 is REJECTED
    rep_blocked = evaluate_phase5_meta_gate(
        res,
        parent_playbook_id="M1_GAP_AND_GO",
        parent_phase4_status="REJECTED",
        rules=MetaGateRules(max_ece=0.05, min_remaining_trades=80, min_retention_ratio=0.25),
    )
    assert rep_blocked.decision == "REJECTED"
    assert any("PARENT_PHASE4_REJECTED" in r for r in rep_blocked.failed_rules)

    # 3. Rejection of higher win rate alone when net expectancy degrades or trade count collapses
    fake_higher_wr_lower_ev = replace(
        res,
        base_oos_net_exp_bps=12.0,
        meta_oos_net_exp_bps=8.0,
        base_win_rate=0.45,
        meta_win_rate=0.72,
    )
    rep_illusion = evaluate_phase5_meta_gate(
        fake_higher_wr_lower_ev,
        parent_playbook_id="M1_GAP_AND_GO",
        parent_phase4_status="ACCEPTED",
        rules=MetaGateRules(max_ece=0.05, min_remaining_trades=80, min_retention_ratio=0.25),
    )
    assert rep_illusion.decision == "REJECTED"
    assert "HIGHER_WIN_RATE_WITHOUT_NET_EXP_IMPROVEMENT" in rep_illusion.failed_rules

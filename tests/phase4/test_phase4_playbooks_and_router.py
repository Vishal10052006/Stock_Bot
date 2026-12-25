"""Phase 4 tests: Playbooks (ORB Wide, VWAP MR, Gap-and-Go, PDH/PDL Sweep), CA skip & Router."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from alpha.playbooks import PlaybookConfig, generate_phase4_playbooks
from alpha.router import Phase4PromotionGuard, route_phase4_playbooks
from edge_validation.models import EdgeState, EdgeStatus
from edge_validation.runner import run_phase2_validation
from edge_validation.store import EdgeValidationStore
from research.hypothesis.store import HypothesisStore, UnregisteredHypothesisError

IST = ZoneInfo("Asia/Kolkata")


def _build_synthetic_session(
    day: datetime,
    *,
    symbol: str = "RELIANCE",
    n_bars: int = 75,
    base_px: float = 1500.0,
    vol: float = 20_000.0,
) -> list[dict]:
    rows = []
    for b in range(n_bars):
        ts = day + timedelta(minutes=5 * b)
        rows.append(
            {
                "timestamp": ts,
                "symbol": symbol,
                "open": base_px,
                "high": base_px + 2.0,
                "low": base_px - 2.0,
                "close": base_px,
                "volume": vol,
                "regime": "TREND_UP",
                "regime_probability": 0.85,
                "higher_high": False,
                "higher_low": False,
                "lower_low": False,
                "lower_high": False,
                "vwap_distance_pct": 0.0,
                "rvol_20": 1.0,
            }
        )
    return rows


def test_all_four_playbooks_and_corporate_action_ex_date_skip() -> None:
    # Build 10 history days so 14d rolling baseline (ADV, ATR bps, RVOL, PDH/PDL) is ready
    rows: list[dict] = []
    d0 = datetime(2026, 4, 1, 9, 15, tzinfo=IST)
    for d_idx in range(10):
        day_dt = d0 + timedelta(days=d_idx)
        for b in range(75):
            # Smooth daily sweep (low 985 -> high 1015 -> close 1000.0) so ATR_14 >= 100 bps AND CHOP stays low
            if b < 25:
                px = 1000.0 - 15.0 * (b / 24.0)
            elif b < 55:
                px = 985.0 + 30.0 * ((b - 25) / 29.0)
            else:
                px = 1015.0 - 15.0 * ((b - 55) / 19.0)
            rows.append(
                {
                    "timestamp": day_dt + timedelta(minutes=5 * b),
                    "symbol": "RELIANCE",
                    "open": px,
                    "high": px + 1.5,
                    "low": px - 1.5,
                    "close": px,
                    "volume": 20_000.0,  # 75 * 20k = 1.5M daily ADV >= 200k
                }
            )

    # Target test Day 10: inject Gap >= 100 bps (1018 vs 1000), RVOL spike at open, ORB break at 09:30,
    # PLUS midday range stretch beyond +2s VWAP at 11:25
    d_test = d0 + timedelta(days=10)
    for b in range(75):
        ts = d_test + timedelta(minutes=5 * b)
        o, h, l, c, v = 1018.0, 1021.0, 1016.0, 1018.0, 20_000.0
        if b < 3:  # 09:15-09:25 ORB: high=1022, low=1016, massive opening RVOL (4x normal)
            v = 90_000.0
            h = 1022.0
            l = 1016.0
        elif b == 4:  # 09:35: break above ORB high (1022) and VWAP -> fires M1_GAP_AND_GO & M1_ORB_WIDE!
            o, h, l, c, v = 1022.0, 1030.0, 1021.0, 1028.0, 40_000.0
        elif 21 <= b <= 26:  # 11:00..11:25 MIDDAY: sharp dip well below 2-sigma VWAP band -> fires M1_VWAP_MR_RANGE
            if b == 26:
                o, h, l, c, v = 995.0, 996.0, 985.0, 986.0, 25_000.0
        rows.append({"timestamp": ts, "symbol": "RELIANCE", "open": o, "high": h, "low": l, "close": c, "volume": v})

    # Target Day 11: PDH sweep & failed-break reversal at 09:40 (prev_day high was 1030.0)
    d_sweep = d0 + timedelta(days=11)
    for b in range(75):
        ts = d_sweep + timedelta(minutes=5 * b)
        o, h, l, c, v = 1010.0, 1014.0, 1005.0, 1010.0, 20_000.0
        if b == 4:  # 09:35 sweeps above PDH (1030) to 1036
            o, h, l, c = 1026.0, 1036.0, 1025.0, 1032.0
        elif b == 5:  # 09:40 closes back below PDH (1024 < 1030) above VWAP (~1012) -> fires M1_PDH_PDL_SWEEP SHORT!
            o, h, l, c = 1032.0, 1033.0, 1022.0, 1024.0
        rows.append({"timestamp": ts, "symbol": "RELIANCE", "open": o, "high": h, "low": l, "close": c, "volume": v})

    # Target Day 12: Exact same Gap+ORB setup EXCEPT corporate-action ex-date == True -> MUST be skipped!
    d_ca = d0 + timedelta(days=12)
    for b in range(75):
        ts = d_ca + timedelta(minutes=5 * b)
        o, h, l, c, v = 1050.0, 1055.0, 1045.0, 1050.0, 90_000.0 if b < 3 else 25_000.0
        if b == 4:
            o, h, l, c = 1056.0, 1070.0, 1055.0, 1068.0
        rows.append({"timestamp": ts, "symbol": "RELIANCE", "open": o, "high": h, "low": l, "close": c, "volume": v, "is_corp_action_ex_date": True})

    df = pd.DataFrame(rows)
    if "is_corp_action_ex_date" not in df.columns:
        df["is_corp_action_ex_date"] = False
    else:
        df["is_corp_action_ex_date"] = df["is_corp_action_ex_date"].fillna(False).astype(bool)

    from alpha.features import build_phase3_causal_features
    feat = build_phase3_causal_features(df, include_corporate_actions=False)
    pb = generate_phase4_playbooks(feat, config=PlaybookConfig(mr_chop_min=20.0))

    ts_ist = pd.to_datetime(pb["timestamp"]).dt.tz_convert("Asia/Kolkata").dt.strftime("%Y-%m-%d")
    d_test_mask = ts_ist == d_test.strftime("%Y-%m-%d")
    d_sweep_mask = ts_ist == d_sweep.strftime("%Y-%m-%d")
    d_ca_mask = ts_ist == d_ca.strftime("%Y-%m-%d")

    assert (pb.loc[d_test_mask, "m1_gap_and_go_dir"] == 1).sum() == 1
    assert (pb.loc[d_test_mask, "m1_orb_wide_dir"] == 1).sum() == 1
    assert (pb.loc[d_test_mask, "m1_vwap_mr_dir"] == 1).sum() == 1
    assert (pb.loc[d_test_mask & (pb["m1_orb_wide_dir"] != 0), "m1_orb_wide_sl_bps"] >= 50.0).all()

    assert (pb.loc[d_sweep_mask, "m1_pdh_pdl_sweep_dir"] == -1).sum() == 1
    assert (pb.loc[d_sweep_mask & (pb["m1_pdh_pdl_sweep_dir"] != 0), "m1_pdh_pdl_sweep_sl_bps"] >= 50.0).all()

    # Corporate action ex-date MUST suppress all playbook triggers cleanly!
    for col in ("m1_orb_wide_dir", "m1_vwap_mr_dir", "m1_gap_and_go_dir", "m1_pdh_pdl_sweep_dir"):
        assert (pb.loc[d_ca_mask, col] == 0).all()

    # Router determinism & single-entry latch per (symbol, date)
    routed_1 = route_phase4_playbooks(df, config=PlaybookConfig(mr_chop_min=20.0))
    routed_2 = route_phase4_playbooks(df, config=PlaybookConfig(mr_chop_min=20.0))
    pd.testing.assert_series_equal(routed_1["playbook_dir"], routed_2["playbook_dir"])
    trig_per_day = routed_1[routed_1["playbook_dir"] != 0].groupby(pd.to_datetime(routed_1["timestamp"]).dt.strftime("%Y-%m-%d")).size()
    assert (trig_per_day <= 1).all()


def test_phase4_registration_requirement_and_promotion_guard(tmp_path: Path) -> None:
    guard = Phase4PromotionGuard()
    rej = guard.check_playbook("M1_ORB_WIDE", status_override="REJECTED")
    assert rej.allowed is False
    assert "REJECTED" in rej.reason

    acc = guard.check_playbook(
        "M1_GAP_AND_GO",
        status_override=EdgeStatus(
            strategy_id="M1_GAP_AND_GO",
            policy_version="phase4_v1",
            state=EdgeState.CANDIDATE,
            reason="Passed all gates",
            run_id="EV-1",
            valid_as_of="2026-07-17T10:00:00Z",
        ),
    )
    assert acc.allowed is True

    # Unregistered hypothesis raises UnregisteredHypothesisError before touching backtest
    hstore = HypothesisStore(tmp_path / "hypo.jsonl")
    estore = EdgeValidationStore(tmp_path / "edge")
    df = pd.DataFrame(_build_synthetic_session(datetime(2026, 4, 1, 9, 15, tzinfo=IST), n_bars=15))
    with pytest.raises(UnregisteredHypothesisError):
        run_phase2_validation(
            df,
            hypothesis_id="MISSING-PHASE4-HYPO",
            hypothesis_store_path=hstore.path,
            store=estore,
            trial_ledger_path=tmp_path / "ledger.jsonl",
        )

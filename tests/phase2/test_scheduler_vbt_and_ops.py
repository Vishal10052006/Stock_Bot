"""Phase 2 tests for scheduler compute/market guards, VectorBT sweep, PF gate, and ops readiness."""

from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from core.costs import BrokerPreset
from research.hypothesis.store import HypothesisStore
from research.vbt_sweep import register_best_sweep_hypothesis, run_causal_vbt_sensitivity_sweep
from scripts.check_lob_capture_ready import run_lob_capture_readiness_check
import scripts.run_phase2_backtest_scheduler as sched
from tests.phase2.test_phase2_falsification_harness import _build_multi_symbol_5m_dataset
from validation.suite import evaluate_promotion_gates

_IST = ZoneInfo("Asia/Kolkata")


def test_scheduler_defers_during_market_hours_and_low_headroom(tmp_path: Path) -> None:
    health_dir = tmp_path / "health"
    hstore = HypothesisStore(tmp_path / "hypo.jsonl")

    # 1. Inside 08:55-15:40 IST on NSE trading weekday -> DEFERRED_MARKET_HOURS
    in_mkt = datetime(2026, 12, 24, 10, 15, tzinfo=_IST)
    res_mkt = sched.run_scheduler_once(
        now_ist=in_mkt,
        hypothesis_store_path=hstore.path,
        edge_store_dir=tmp_path / "edge",
        trial_ledger_path=tmp_path / "ledger.jsonl",
        health_dir=health_dir,
        headroom_checker=lambda **kw: sched.ComputeHeadroomStatus(True, 5.0, 1.5, 0.2, 8, 0.025, 0.85, "HEADROOM_OK"),
    )
    assert res_mkt["status"] == "DEFERRED_MARKET_HOURS"
    assert (health_dir / "latest_phase2_health.json").is_file()
    assert (health_dir / "latest_phase2_health.md").is_file()
    assert os.environ["OMP_NUM_THREADS"] == "4"
    assert os.environ["OPENBLAS_NUM_THREADS"] == "4"
    assert os.environ["POLARS_MAX_THREADS"] == "4"
    assert os.environ["STOCK_BOT_LIVE_BROKER_ENABLED"] == "false"

    # 2. Low RAM headroom -> DEFERRED_LOW_HEADROOM
    after_close = datetime(2026, 12, 24, 16, 10, tzinfo=_IST)
    low_hr = sched.check_compute_headroom(
        min_available_ram_gb=2.0,
        mem_reader=lambda: 0.75,
        load_reader=lambda: 0.5,
        cpu_count_fn=lambda: 8,
    )
    assert low_hr.ok is False and "LOW_AVAILABLE_RAM" in low_hr.reason

    res_ram = sched.run_scheduler_once(
        now_ist=after_close,
        hypothesis_store_path=hstore.path,
        edge_store_dir=tmp_path / "edge",
        trial_ledger_path=tmp_path / "ledger.jsonl",
        health_dir=health_dir,
        headroom_checker=lambda **kw: low_hr,
    )
    assert res_ram["status"] == "DEFERRED_LOW_HEADROOM"

    # 3. --offline-test bypasses market guard & runs pending registered hypothesis end-to-end
    df = _build_multi_symbol_5m_dataset(n_days=20, mode="planted_edge", seed=5)
    hypo = hstore.register_phase2_hypothesis(
        hypothesis_id="HYPO-SCHED-SMOKE",
        title="Scheduler Smoke Hypothesis",
        target_symbol="RELIANCE",
        universe=("RELIANCE", "INFY"),
        signal_spec={
            "strategy_id": "BaselineStrategy_v1.0",
            "policy_version": "structure_atr_v1.1",
            "fill_timing_mode": "NEXT_BAR_OPEN",
            "folds": 3,
        },
    )
    res_ok = sched.run_scheduler_once(
        now_ist=in_mkt,
        offline_test=True,
        hypothesis_id=hypo.hypothesis_id,
        hypothesis_store_path=hstore.path,
        edge_store_dir=tmp_path / "edge",
        trial_ledger_path=tmp_path / "ledger.jsonl",
        health_dir=health_dir,
        headroom_checker=lambda **kw: sched.ComputeHeadroomStatus(True, 5.0, 1.5, 0.2, 8, 0.025, 0.85, "HEADROOM_OK"),
        null_replications=50,
        dataframe_override=df,
    )
    assert res_ok["status"] == "COMPLETED"
    assert len(res_ok["results"]) == 1
    assert res_ok["results"][0]["hypothesis_id"] == "HYPO-SCHED-SMOKE"
    health_payload = json.loads((health_dir / "latest_phase2_health.json").read_text(encoding="utf-8"))
    assert health_payload["safety"]["holdout_untouched"] is True


def test_vectorbt_fast_sweep_causal_costs_and_holdout_block(tmp_path: Path) -> None:
    pytest.importorskip("vectorbt")
    df = _build_multi_symbol_5m_dataset(n_days=12, mode="planted_edge", seed=31)
    max_date = pd.to_datetime(df["timestamp"], utc=True).max()

    def _sig_builder(sdf: pd.DataFrame, params: dict) -> tuple[pd.Series, pd.Series]:
        rvol_min = float(params["rvol_min"])
        entries = (sdf["regime"] == "TREND_UP") & (sdf["rvol_20"] >= rvol_min)
        exits = pd.Series(False, index=sdf.index)
        return entries, exits

    with pytest.raises(PermissionError, match="Holdout"):
        run_causal_vbt_sensitivity_sweep(
            df,
            signal_builder=_sig_builder,
            param_grid={"rvol_min": [1.2]},
            allow_holdout=True,
        )

    with pytest.raises(ValueError, match="Development boundary"):
        run_causal_vbt_sensitivity_sweep(
            df,
            signal_builder=_sig_builder,
            param_grid={"rvol_min": [1.2]},
            max_dev_date="2026-01-03",
        )

    rep = run_causal_vbt_sensitivity_sweep(
        df,
        signal_builder=_sig_builder,
        param_grid={"rvol_min": [1.2, 1.5]},
        preset=BrokerPreset.NAVIA_ZERO,
        slippage_tier="high",
        max_dev_date=max_date,
        sl_stop_grid=[0.006],
        tp_stop_grid=[0.009, 0.012],
    )
    assert rep.research_diagnostic_only is True
    assert rep.requires_stop_first_verification is True
    assert rep.total_grid_points == 4
    assert rep.cost_profile == "navia_zero"
    assert rep.slippage_source == "CONSERVATIVE_FALLBACK_LIQUIDITY_TIER"
    assert rep.best_point() is not None

    hstore = HypothesisStore(tmp_path / "hypo_vbt.jsonl")
    registered = register_best_sweep_hypothesis(
        rep,
        hypothesis_id="HYPO-VBT-SWEEP-1",
        target_symbol="RELIANCE",
        universe=("RELIANCE", "INFY"),
        store=hstore,
    )
    assert registered.signal_spec["requires_stop_first_verification"] is True
    assert hstore.require_registered("HYPO-VBT-SWEEP-1").cost_preset == "navia_intraday_equity"


def test_evaluate_promotion_gates_enforces_pf_gt_1_3_and_dual_placebo(tmp_path: Path) -> None:
    rng = np.random.default_rng(10)
    dates = [f"2026-{1 + d // 25:02d}-{1 + (d % 25):02d}" for d in range(120)]
    rows = []
    for d_str in dates:
        for k in range(3):
            # Mild positive drift but low Profit Factor ~1.12 (< 1.3)
            ret = 30.0 if k < 2 else -54.0
            rows.append(
                {
                    "date": d_str,
                    "entry_ts": f"{d_str} {10 + k}:10:00+05:30",
                    "exit_ts": f"{d_str} {10 + k}:25:00+05:30",
                    "net_bps": float(ret + rng.normal(0.0, 1.0)),
                }
            )
    ev = pd.DataFrame(rows)
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text('{"sr_daily_unannualized": 0.01, "trial_category": "strategy_search"}\n', encoding="utf-8")

    sc = evaluate_promotion_gates(
        dev_events=ev,
        dev_dates=dates,
        placebo_net_exp_bps=-5.0,
        shifted_placebo_net_exp_bps=-4.0,
        null_p_value=0.01,
        leakage_tests_passed=True,
        chaos_tests_passed=True,
        ledger_path=ledger,
        allow_holdout_unlock=False,
    )
    assert sc.profit_factor < 1.3
    assert sc.pf_pass is False
    assert sc.gates["profit_factor_gt_1_3"] is False
    assert "NO_GO_BLOCKED_AT_DEV_GATE" in sc.status


def test_check_lob_capture_ready_checks_user_systemd_unit(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[list[str]] = []

    def _fake_run(cmd, **kwargs):
        calls.append(list(cmd))
        rc = 0 if "--user" in cmd else 3
        return subprocess.CompletedProcess(cmd, rc)

    monkeypatch.setattr("scripts.check_lob_capture_ready.subprocess.run", _fake_run)
    monkeypatch.setenv("UPSTOX_FEED_MODE", "full")
    monkeypatch.setenv("NIFTY_FUT_INSTRUMENT_KEY", "NSE_FO|58875")
    monkeypatch.setenv("HOST_PUBLIC_IP", "1.2.3.4")

    res = run_lob_capture_readiness_check(
        parquet_dir=tmp_path / "lob_logs",
        ip_fetcher=lambda: "1.2.3.4",
        upstox_checker=lambda _tok: (True, "OK"),
    )
    assert calls and "--user" in calls[0]
    assert res.service_active is True
    assert res.ready is True


def test_check_lob_capture_ready_uses_ipv4_transport_and_2027_official_holidays(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datetime import date
    import httpx
    import scripts.check_lob_capture_ready as ready_mod
    from trading.observation.session_scheduler import NSE_HOLIDAYS_2027

    transports: list[str] = []
    real_transport = httpx.HTTPTransport

    class _RecordingTransport(real_transport):
        def __init__(self, *args, **kwargs):
            transports.append(str(kwargs.get("local_address")))
            super().__init__(*args, **kwargs)

    class _FakeResp:
        def __init__(self, status_code: int, text: str):
            self.status_code = status_code
            self.text = text

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise httpx.HTTPStatusError("err", request=None, response=None)  # type: ignore[arg-type]

    class _FakeClient:
        def __init__(self, transport=None, timeout=None):
            self.transport = transport

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def get(self, url, headers=None):
            if "ipify" in url:
                return _FakeResp(200, "1.2.3.4")
            return _FakeResp(200, '{"status": "success"}')

    monkeypatch.setattr(ready_mod.httpx, "HTTPTransport", _RecordingTransport)
    monkeypatch.setattr(ready_mod.httpx, "Client", _FakeClient)

    ip = ready_mod._default_fetch_ip()
    ok, msg = ready_mod._default_check_upstox("dummy-tok")
    assert ip == "1.2.3.4"
    assert ok is True and msg == "OK"
    assert transports == ["0.0.0.0", "0.0.0.0"]

    expected_2027 = {
        date(2027, 1, 26),
        date(2027, 3, 10),
        date(2027, 3, 22),
        date(2027, 3, 26),
        date(2027, 4, 14),
        date(2027, 4, 15),
        date(2027, 4, 19),
        date(2027, 5, 17),
        date(2027, 6, 16),
        date(2027, 10, 29),
    }
    assert NSE_HOLIDAYS_2027 == expected_2027
    assert len(NSE_HOLIDAYS_2027) == 10


def _build_phase4_dev_and_holdout_5m() -> pd.DataFrame:
    """Build 5m OHLCV spanning Dev (<= 2026-07-17) + Holdout (2026-07-20..24) with ORB signals."""
    from datetime import timedelta

    rows: list[dict] = []
    # 15 Dev weekdays: 2026-06-29 .. 2026-07-17, plus 5 Holdout weekdays: 2026-07-20 .. 2026-07-24
    dev_days = [d for d in pd.bdate_range("2026-06-29", "2026-07-17")]
    holdout_days = [d for d in pd.bdate_range("2026-07-20", "2026-07-24")]

    for idx, day_ts in enumerate(dev_days + holdout_days):
        day_dt = datetime(day_ts.year, day_ts.month, day_ts.day, 9, 15, tzinfo=_IST)
        is_holdout = day_ts in holdout_days
        for b in range(75):
            ts = day_dt + timedelta(minutes=5 * b)
            if idx < 8:
                # Warmup sessions with ~300 bps daily range and 1.5M ADV
                if b < 25:
                    px = 1000.0 - 15.0 * (b / 24.0)
                elif b < 55:
                    px = 985.0 + 30.0 * ((b - 25) / 29.0)
                else:
                    px = 1015.0 - 15.0 * ((b - 55) / 19.0)
                o, h, l, c, v = px, px + 1.5, px - 1.5, px, 20_000.0
            else:
                # Dev OOS + Holdout trigger days: fire M1_ORB_WIDE cleanly at 09:35 IST
                o, h, l, c, v = 1018.0, 1020.0, 1016.0, 1018.0, 20_000.0
                if b < 3:
                    v = 90_000.0
                    h = 1022.0
                    l = 1016.0
                elif b == 4:
                    o, h, l, c, v = 1022.0, 1030.0, 1021.0, 1028.0, 40_000.0
                elif b >= 5:
                    drift = (1030.0 + (b - 5) * 0.4) if not is_holdout else 900.0
                    o, h, l, c = drift, drift + 1.5, drift - 1.5, drift + 0.2
            rows.append(
                {
                    "timestamp": ts,
                    "symbol": "RELIANCE",
                    "open": float(o),
                    "high": float(h),
                    "low": float(l),
                    "close": float(c),
                    "volume": float(v),
                }
            )
    return pd.DataFrame(rows)


def test_scheduler_enforces_dev_end_date_cap_phase4_dispatch_dedupe_and_unwired_error(
    tmp_path: Path,
) -> None:
    df_with_holdout = _build_phase4_dev_and_holdout_5m()
    dev_end = sched.load_dev_end_date()
    assert dev_end == "2026-07-17"

    capped_only, max_d = sched.enforce_dev_date_cap(df_with_holdout, dev_end_date=dev_end)
    assert max_d == "2026-07-17"
    assert len(capped_only) < len(df_with_holdout)

    # Disallow requesting a cutoff past experiments/holdout_split.json dev_end
    with pytest.raises(PermissionError, match="exceeds dev_end_date"):
        sched.enforce_dev_date_cap(df_with_holdout, dev_end_date=dev_end, max_dev_timestamp="2026-08-01")

    hstore = HypothesisStore(tmp_path / "hypo.jsonl")
    hstore.register_phase2_hypothesis(
        hypothesis_id="HYPO-PHASE4-M1_ORB_WIDE-V1",
        title="Phase 4 ORB Wide Dispatch Test",
        target_symbol="RELIANCE",
        universe=("RELIANCE",),
        signal_spec={
            "strategy_id": "M1_ORB_WIDE",
            "playbook_id": "M1_ORB_WIDE",
            "policy_version": "phase4_v1",
            "fill_timing_mode": "NEXT_BAR_OPEN",
            "starting_equity": 20_000.0,
            "train_ratio": 0.45,
            "folds": 2,
            "allow_internal_gaps": True,
        },
    )

    health_dir = tmp_path / "health"
    ledger = tmp_path / "trial_ledger.jsonl"
    edge_dir = tmp_path / "edge_store"
    after_close = datetime(2026, 12, 25, 16, 10, tzinfo=_IST)
    ok_hr = sched.ComputeHeadroomStatus(True, 5.0, 1.5, 0.2, 8, 0.025, 0.85, "HEADROOM_OK")

    # 1. Run with full dataset containing Holdout dates: scheduler MUST cap <= 2026-07-17 and dispatch ORB
    res1 = sched.run_scheduler_once(
        now_ist=after_close,
        hypothesis_id="HYPO-PHASE4-M1_ORB_WIDE-V1",
        hypothesis_store_path=hstore.path,
        edge_store_dir=edge_dir,
        trial_ledger_path=ledger,
        health_dir=health_dir,
        headroom_checker=lambda **kw: ok_hr,
        null_replications=30,
        dataframe_override=df_with_holdout,
        force=False,
    )
    assert res1["status"] == "COMPLETED"
    assert res1["dev_end_date_cap"] == "2026-07-17"
    assert res1["max_bar_date"] == "2026-07-17"
    r0 = res1["results"][0]
    assert r0["entries"] > 0, "Phase 4 playbook dispatch must produce non-zero entries on Dev slice"
    assert r0["max_bar_date"] == "2026-07-17"
    assert r0["skipped_already_evaluated"] is False
    assert len(ledger.read_text(encoding="utf-8").splitlines()) == 1

    # 2. Re-run without --force on identical snapshot -> skipped, zero duplicate ledger lines
    res2 = sched.run_scheduler_once(
        now_ist=after_close,
        hypothesis_id="HYPO-PHASE4-M1_ORB_WIDE-V1",
        hypothesis_store_path=hstore.path,
        edge_store_dir=edge_dir,
        trial_ledger_path=ledger,
        health_dir=health_dir,
        headroom_checker=lambda **kw: ok_hr,
        null_replications=30,
        dataframe_override=df_with_holdout,
        force=False,
    )
    assert res2["status"] == "COMPLETED"
    assert res2["results"][0]["skipped_already_evaluated"] is True
    assert len(ledger.read_text(encoding="utf-8").splitlines()) == 1

    # 3. Unknown signal builder must fail loudly with UNWIRED_HYPOTHESIS_ERROR and log ZERO fake trials
    hstore.register_phase2_hypothesis(
        hypothesis_id="HYPO-UNWIRED-UNKNOWN-V1",
        title="Unwired Signal Builder Test",
        target_symbol="RELIANCE",
        universe=("RELIANCE",),
        signal_spec={"strategy_id": "UNKNOWN_MAGIC_ALPHA_99"},
    )
    res_bad = sched.run_scheduler_once(
        now_ist=after_close,
        hypothesis_id="HYPO-UNWIRED-UNKNOWN-V1",
        hypothesis_store_path=hstore.path,
        edge_store_dir=edge_dir,
        trial_ledger_path=ledger,
        health_dir=health_dir,
        headroom_checker=lambda **kw: ok_hr,
        dataframe_override=df_with_holdout,
    )
    assert res_bad["status"] == "UNWIRED_HYPOTHESIS_ERROR"
    assert len(ledger.read_text(encoding="utf-8").splitlines()) == 1


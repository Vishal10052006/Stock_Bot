"""Unit tests for Phase 4 Institutional Validation Suite & Holdout Vault."""

from __future__ import annotations

from datetime import datetime, timedelta
import math
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from validation.suite import (
    compute_cscv_pbo,
    compute_dsr_and_min_trl,
    evaluate_promotion_gates,
    load_trial_ledger_stats,
    run_cpcv_validation,
    run_wfa_validation,
)


def _make_synthetic_events(n_days: int = 120, mean_bps: float = 15.0, seed: int = 42) -> tuple[pd.DataFrame, list[str]]:
    rng = np.random.default_rng(seed)
    ist = ZoneInfo("Asia/Kolkata")
    dates: list[str] = []
    rows = []
    for d in range(n_days):
        day_dt = datetime(2026, 1, 1, 10, 0, tzinfo=ist) + timedelta(days=d)
        d_str = day_dt.strftime("%Y-%m-%d")
        dates.append(d_str)
        for k in range(2):
            en = day_dt + timedelta(minutes=30 * k)
            ex = en + timedelta(minutes=25)
            ret = float(rng.normal(mean_bps, 20.0))
            rows.append(
                {
                    "date": d_str,
                    "entry_ts": en,
                    "exit_ts": ex,
                    "net_bps": ret,
                }
            )
    return pd.DataFrame(rows), dates


def test_cpcv_6_2_produces_15_splits_and_5_paths() -> None:
    events, dates = _make_synthetic_events(n_days=120, mean_bps=10.0)
    res = run_cpcv_validation(events, dates, n_blocks=6, k_test=2, embargo_days=1)
    assert res.n_splits == 15
    assert res.n_paths == 5
    assert len(res.path_daily_sharpes) == 5
    assert res.leakage_free_verified is True

    # CSCV PBO over 2 configs
    is_m = np.array([[2.0, 1.0], [2.0, 1.0], [2.0, 1.0]])
    oos_m = np.array([[1.5, 0.5], [1.2, 0.8], [1.8, 0.2]])
    assert compute_cscv_pbo(is_m, oos_m) == 0.0


def test_dsr_unannualized_daily_and_pearson_kurtosis() -> None:
    rng = np.random.default_rng(7)
    raw = rng.normal(0.0, 1.0, size=252)
    # Standardize to exact annualized Sharpe = 2.0 (daily SR = 2.0 / sqrt(252) = 0.126)
    z = (raw - np.mean(raw)) / np.std(raw, ddof=1)
    daily_rets = (z + (2.0 / math.sqrt(252.0))) * 0.01

    # N=1 reduces cleanly to PSR (hurdle = 0.0)
    res_n1 = compute_dsr_and_min_trl(daily_rets, n_trials=1, cross_trial_var_daily=0.0)
    assert res_n1.sr_daily_hurdle == 0.0
    assert res_n1.dsr > 0.90
    assert 2.0 <= res_n1.pearson_kurtosis <= 4.5  # Pearson raw kurtosis (~3.0 for Gaussian)

    # N=100 trials with realistic cross-trial daily variance sharply deflates a 2.0 ann Sharpe
    res_n100 = compute_dsr_and_min_trl(daily_rets, n_trials=100, cross_trial_var_daily=0.005)
    assert res_n100.sr_daily_hurdle > 0.10
    assert res_n100.dsr < res_n1.dsr
    assert res_n100.dsr < 0.50

    # N=30 realistic strategy search (annualized Sharpe std ~ 0.8 => daily std ~ 0.05 => V ~ 0.0025)
    res_n30 = compute_dsr_and_min_trl(daily_rets, n_trials=30, cross_trial_var_daily=0.0025)
    assert 0.08 <= res_n30.sr_daily_hurdle <= 0.18
    ann_hurdle = res_n30.sr_daily_hurdle * math.sqrt(252.0)
    assert 1.3 <= ann_hurdle <= 2.8


def test_ledger_experiment_family_scoping(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(
        "\n".join(
            [
                '{"trial_id":"old_1","sr_daily_unannualized":-0.68,"trial_category":"strategy_search"}',
                '{"trial_id":"old_2","sr_daily_unannualized":0.0,"trial_category":"strategy_search"}',
                '{"trial_id":"lob_diag","sr_daily_unannualized":-1.5,"trial_category":"diagnostic_baseline","experiment_family":"lob_v1"}',
                '{"trial_id":"lob_1","sr_daily_unannualized":0.05,"trial_category":"strategy_search","experiment_family":"lob_v1"}',
                '{"trial_id":"lob_2","sr_daily_unannualized":0.10,"trial_category":"strategy_search","experiment_family":"lob_v1"}',
                '{"trial_id":"lob_3","sr_daily_unannualized":-0.02,"trial_category":"strategy_search","experiment_family":"lob_v1"}',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    n_ohlcv, v_ohlcv = load_trial_ledger_stats(ledger, experiment_family="ohlcv_v1")
    assert n_ohlcv == 2 and v_ohlcv > 0.10

    n_lob, v_lob = load_trial_ledger_stats(ledger, experiment_family="lob_v1")
    assert n_lob == 3
    assert 0.001 <= v_lob <= 0.01  # Uncontaminated by old_1 (-0.68) or lob_diag (-1.5)


def test_wfa_rejects_negative_sign_cancellation() -> None:
    events, dates = _make_synthetic_events(n_days=100, mean_bps=-25.0)
    wfa = run_wfa_validation(events, dates, n_cycles=5)
    assert wfa.mean_ann_is_return < 0.0
    assert wfa.mean_ann_oos_return < 0.0
    assert wfa.wfe_pct == 0.0
    assert wfa.passed is False
    assert wfa.reason == "WFE_FAIL_NON_POSITIVE_IS_OR_OOS"


def test_holdout_vault_blocks_on_dev_failure_and_locks_after_single_use(tmp_path: Path) -> None:
    # 1. Failing dev candidate must NEVER unlock or call holdout_eval_fn
    bad_events, bad_dates = _make_synthetic_events(n_days=120, mean_bps=-15.0)
    called = {"count": 0}

    def _mock_ho() -> dict[str, float]:
        called["count"] += 1
        return {"net_exp_bps": 10.0}

    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text('{"daily_sharpe": -2.0}\n{"daily_sharpe": 0.5}\n', encoding="utf-8")
    consumed = tmp_path / "holdout_consumed.json"

    sc_fail = evaluate_promotion_gates(
        dev_events=bad_events,
        dev_dates=bad_dates,
        placebo_net_exp_bps=-10.0,
        leakage_tests_passed=True,
        chaos_tests_passed=True,
        ledger_path=ledger,
        allow_holdout_unlock=True,
        holdout_eval_fn=_mock_ho,
        holdout_consumed_path=consumed,
    )
    assert "NO_GO_BLOCKED_AT_DEV_GATE" in sc_fail.status
    assert sc_fail.holdout_untouched is True
    assert called["count"] == 0
    assert not consumed.exists()

    # 2. Strong synthetic dev candidate unlocks synthetic Holdout once & writes lockfile
    good_events, good_dates = _make_synthetic_events(n_days=250, mean_bps=40.0, seed=99)
    sc_pass = evaluate_promotion_gates(
        dev_events=good_events,
        dev_dates=good_dates,
        placebo_net_exp_bps=0.0,
        leakage_tests_passed=True,
        chaos_tests_passed=True,
        ledger_path=ledger,
        allow_holdout_unlock=True,
        holdout_eval_fn=lambda: {"net_exp_bps": 32.0},  # 20% degradation < 35%
        holdout_consumed_path=consumed,
    )
    assert sc_pass.status == "GO_PROMOTE_TO_PAPER"
    assert sc_pass.holdout_untouched is False
    assert sc_pass.holdout_degradation_pct is not None and sc_pass.holdout_degradation_pct < 35.0
    assert consumed.exists()

    # Second call must refuse because Holdout Vault is already consumed
    with pytest.raises(RuntimeError, match="already consumed"):
        evaluate_promotion_gates(
            dev_events=good_events,
            dev_dates=good_dates,
            placebo_net_exp_bps=0.0,
            leakage_tests_passed=True,
            chaos_tests_passed=True,
            ledger_path=ledger,
            allow_holdout_unlock=True,
            holdout_eval_fn=_mock_ho,
            holdout_consumed_path=consumed,
        )

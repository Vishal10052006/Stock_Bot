"""Step 3 Certification Tests: Bounded Weekly Variant Queue & Scheduler Resume."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from edge_validation.fingerprint import dataset_content_hash
from research.hypothesis.store import HypothesisStore
from research.hypothesis.variant_queue import (
    MAX_WEEKLY_VARIANTS,
    BoundedVariantQueue,
    VariantQueuePolicyError,
    WeeklyQuotaExceededError,
    get_display_name,
    iso_week_key,
)
import scripts.run_phase2_backtest_scheduler as sched
from tests.phase2.test_phase2_falsification_harness import _build_multi_symbol_5m_dataset

_IST = ZoneInfo("Asia/Kolkata")


def _ok_headroom(**_kw) -> sched.ComputeHeadroomStatus:
    return sched.ComputeHeadroomStatus(True, 6.0, 1.5, 0.2, 8, 0.025, 0.85, "HEADROOM_OK")


def test_display_aliases_and_auto_versioned_names_and_policy_guards(tmp_path: Path) -> None:
    assert get_display_name("M1_ORB_WIDE") == "Morning Falcon"
    assert get_display_name("M1_VWAP_MR_RANGE") == "Anchor Pulse"
    assert get_display_name("M1_GAP_AND_GO") == "Gap Runner"
    assert get_display_name("M1_PDH_PDL_SWEEP") == "Level Sweep"
    assert get_display_name("BaselineStrategy_v1.0") == "Old Guard"
    assert get_display_name("COIN_TOSS") == "Coin Toss"
    assert get_display_name("M1_ORB_WIDE", version=2) == "Morning Falcon v2"

    hstore = HypothesisStore(tmp_path / "hypo.jsonl")
    vq = BoundedVariantQueue(tmp_path / "vq.json", hypothesis_store=hstore)
    now_w = datetime(2026, 12, 25, 16, 30, tzinfo=_IST)

    j1 = vq.enqueue_variant("Morning Falcon", now_ist=now_w)
    j2 = vq.enqueue_variant("M1_ORB_WIDE", now_ist=now_w)
    j3 = vq.enqueue_variant("Gap Runner", now_ist=now_w)

    assert j1["display_name"] == "Morning Falcon v2"
    assert j1["hypothesis_id"] == "HYPO-Q-M1_ORB_WIDE-V2"
    assert j2["display_name"] == "Morning Falcon v3"
    assert j2["hypothesis_id"] == "HYPO-Q-M1_ORB_WIDE-V3"
    assert j3["display_name"] == "Gap Runner v2"
    assert j3["hypothesis_id"] == "HYPO-Q-M1_GAP_AND_GO-V2"
    assert hstore.get("HYPO-Q-M1_ORB_WIDE-V2") is not None

    # Forbidden submissions fail closed
    with pytest.raises(VariantQueuePolicyError, match="use_ml=True"):
        vq.enqueue_variant("M1_ORB_WIDE", use_ml=True, now_ist=now_w)
    with pytest.raises(VariantQueuePolicyError, match="Coin Toss"):
        vq.enqueue_variant("Coin Toss", now_ist=now_w)
    with pytest.raises(VariantQueuePolicyError, match="Coin Toss"):
        vq.enqueue_variant("M1_GAP_AND_GO", is_benchmark_only=True, now_ist=now_w)
    with pytest.raises(VariantQueuePolicyError, match="holdout_allowed=True"):
        vq.enqueue_variant("M1_GAP_AND_GO", holdout_allowed=True, now_ist=now_w)
    with pytest.raises(VariantQueuePolicyError, match="not an allowed rule-based template"):
        vq.enqueue_variant("UNKNOWN_MAGIC_ALGO", source="auto_queue", now_ist=now_w)


def test_weekly_quota_allows_10_blocks_11th_and_resets_next_iso_week(tmp_path: Path) -> None:
    hstore = HypothesisStore(tmp_path / "hypo.jsonl")
    vq = BoundedVariantQueue(tmp_path / "vq.json", hypothesis_store=hstore)
    wk1_dt = datetime(2026, 12, 25, 17, 0, tzinfo=_IST)  # Friday 2026-W52
    wk2_dt = datetime(2026, 12, 28, 17, 0, tzinfo=_IST)  # Monday 2026-W53
    assert iso_week_key(wk1_dt) != iso_week_key(wk2_dt)

    templates = ("M1_ORB_WIDE", "M1_VWAP_MR_RANGE", "M1_GAP_AND_GO", "M1_PDH_PDL_SWEEP")
    for i in range(MAX_WEEKLY_VARIANTS):
        job = vq.enqueue_variant(templates[i % len(templates)], source="auto_queue", now_ist=wk1_dt)
        assert job["iso_week"] == iso_week_key(wk1_dt)

    snap1 = vq.status_snapshot(now_ist=wk1_dt)
    assert snap1["weekly_used"] == 10
    assert snap1["weekly_cap"] == 10

    with pytest.raises(WeeklyQuotaExceededError, match=r"WEEKLY_QUOTA_EXCEEDED \(10/10\)"):
        vq.enqueue_variant("M1_ORB_WIDE", source="auto_queue", now_ist=wk1_dt)

    # Explicit owner_idea submission still permitted (tracked distinctly from auto_queue quota)
    owner_job = vq.enqueue_variant("Old Guard", source="owner_idea", now_ist=wk1_dt)
    assert owner_job["source"] == "owner_idea"
    assert owner_job["display_name"] == "Old Guard v2"
    assert vq.weekly_auto_used(now_ist=wk1_dt) == 10

    # Next ISO week resets auto_queue quota cleanly
    j_next = vq.enqueue_variant("M1_ORB_WIDE", source="auto_queue", now_ist=wk2_dt)
    assert j_next["iso_week"] == iso_week_key(wk2_dt)
    assert vq.weekly_auto_used(now_ist=wk2_dt) == 1


def test_crash_recovery_resumes_interrupted_without_duplicate_ledger_rows(tmp_path: Path) -> None:
    df = _build_multi_symbol_5m_dataset(n_days=14, mode="planted_edge", seed=21)
    hstore = HypothesisStore(tmp_path / "hypo.jsonl")
    vq_path = tmp_path / "vq.json"
    ledger = tmp_path / "trial_ledger.jsonl"
    health_dir = tmp_path / "health"
    edge_dir = tmp_path / "edge"
    vq = BoundedVariantQueue(vq_path, hypothesis_store=hstore)

    now_after = datetime(2026, 12, 25, 16, 20, tzinfo=_IST)

    # Job 1: simulate crash BEFORE ledger write -> left RUNNING -> recovered & executed once
    j1 = vq.enqueue_variant("Old Guard", source="owner_idea", params={"folds": 3, "train_ratio": 0.50, "allow_internal_gaps": True}, now_ist=now_after)
    vq.mark_running(j1["job_id"], now_ist=now_after)

    res1 = sched.run_variant_queue_cycle(
        now_ist=now_after,
        offline_test=True,
        variant_queue_path=vq_path,
        hypothesis_store_path=hstore.path,
        edge_store_dir=edge_dir,
        trial_ledger_path=ledger,
        health_dir=health_dir,
        headroom_checker=_ok_headroom,
        null_replications=30,
        dataframe_override=df,
    )
    assert res1["status"] == "COMPLETED"
    assert len(res1["results"]) == 1
    assert res1["results"][0]["resumed_without_duplicate"] is False

    ledger_rows_1 = [json.loads(ln) for ln in ledger.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(ledger_rows_1) == 1
    assert ledger_rows_1[0]["trial_category"] == "strategy_search"
    assert ledger_rows_1[0]["use_ml"] is False
    assert ledger_rows_1[0]["source"] == "owner_idea"
    assert ledger_rows_1[0]["dataset_sha256"]

    # Job 2: simulate crash AFTER ledger write (RUNNING state with existing matching ledger entry)
    j2 = vq.enqueue_variant("Old Guard", source="owner_idea", params={"folds": 3, "train_ratio": 0.50, "allow_internal_gaps": True}, now_ist=now_after)
    vq.mark_running(j2["job_id"], now_ist=now_after)
    capped_df, _ = sched.enforce_dev_date_cap(df, dev_end_date=sched.load_dev_end_date())
    ds_sha = dataset_content_hash(capped_df)
    with ledger.open("a", encoding="utf-8") as fh:
        fh.write(
            json.dumps(
                {
                    "trial_id": "EV-EXISTING-CRASHED",
                    "hypothesis_id": j2["hypothesis_id"],
                    "dataset_sha256": ds_sha,
                    "trial_category": "strategy_search",
                    "decision": "REJECTED",
                    "status": "REJECTED",
                    "oos_trades": 42,
                    "oos_days": 10,
                    "net_expectancy_bps": -3.2,
                    "profit_factor": 0.85,
                    "use_ml": False,
                    "source": "owner_idea",
                }
            )
            + "\n"
        )

    res2 = sched.run_variant_queue_cycle(
        now_ist=now_after,
        offline_test=True,
        variant_queue_path=vq_path,
        hypothesis_store_path=hstore.path,
        edge_store_dir=edge_dir,
        trial_ledger_path=ledger,
        health_dir=health_dir,
        headroom_checker=_ok_headroom,
        null_replications=30,
        dataframe_override=df,
    )
    assert res2["status"] == "COMPLETED"
    assert len(res2["results"]) == 1
    assert res2["results"][0]["run_id"] == "EV-EXISTING-CRASHED"
    assert res2["results"][0]["resumed_without_duplicate"] is True

    # Must NOT duplicate the ledger entry on resume!
    ledger_rows_2 = [json.loads(ln) for ln in ledger.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(ledger_rows_2) == 2

    health_json = json.loads((health_dir / "latest_phase2_health.json").read_text(encoding="utf-8"))
    vq_snap = health_json["variant_queue"]
    assert vq_snap["completed_count"] == 2
    assert vq_snap["pending_count"] == 0
    assert vq_snap["running_job"] is None
    assert vq_snap["weekly_cap"] == 10


def test_pause_resume_and_holdout_stripping_in_variant_queue(tmp_path: Path) -> None:
    # Build dataset spanning across dev_end (2026-07-17) into Holdout (2026-07-20, 2026-08-03)
    dev_df = _build_multi_symbol_5m_dataset(n_days=10, mode="planted_edge", seed=33)
    shift_delta = pd.Timestamp("2026-07-08 09:15:00+05:30") - pd.to_datetime(dev_df["timestamp"].min()).tz_convert(_IST)
    mixed_df = dev_df.copy()
    mixed_df["timestamp"] = pd.to_datetime(mixed_df["timestamp"], utc=True) + shift_delta
    assert str(mixed_df["timestamp"].dt.tz_convert(_IST).dt.strftime("%Y-%m-%d").max()) > "2026-07-17"

    hstore = HypothesisStore(tmp_path / "hypo.jsonl")
    vq_path = tmp_path / "vq.json"
    ledger = tmp_path / "ledger.jsonl"
    health_dir = tmp_path / "health"
    edge_dir = tmp_path / "edge"
    vq = BoundedVariantQueue(vq_path, hypothesis_store=hstore)
    now_after = datetime(2026, 12, 25, 16, 40, tzinfo=_IST)

    j = vq.enqueue_variant(
        "Old Guard",
        source="owner_idea",
        params={"folds": 3, "train_ratio": 0.50, "allow_internal_gaps": True},
        now_ist=now_after,
    )

    # Pause halts execution cleanly
    vq.pause()
    res_paused = sched.run_variant_queue_cycle(
        now_ist=now_after,
        offline_test=True,
        variant_queue_path=vq_path,
        hypothesis_store_path=hstore.path,
        edge_store_dir=edge_dir,
        trial_ledger_path=ledger,
        health_dir=health_dir,
        headroom_checker=_ok_headroom,
        null_replications=20,
        dataframe_override=mixed_df,
    )
    assert res_paused["status"] == "QUEUE_PAUSED"
    assert res_paused["results"] == []
    assert res_paused["variant_queue"]["queue_paused"] is True
    assert res_paused["variant_queue"]["pending_count"] == 1

    # Resume runs job and hard-strips Holdout rows > 2026-07-17
    vq.resume()
    res_run = sched.run_variant_queue_cycle(
        now_ist=now_after,
        offline_test=True,
        variant_queue_path=vq_path,
        hypothesis_store_path=hstore.path,
        edge_store_dir=edge_dir,
        trial_ledger_path=ledger,
        health_dir=health_dir,
        headroom_checker=_ok_headroom,
        null_replications=20,
        dataframe_override=mixed_df,
    )
    assert res_run["status"] == "COMPLETED"
    assert res_run["dev_end_date_cap"] == "2026-07-17"
    assert res_run["max_bar_date"] is not None and res_run["max_bar_date"] <= "2026-07-17"
    assert res_run["results"][0]["job_id"] == j["job_id"]
    assert res_run["results"][0]["max_bar_date"] <= "2026-07-17"
    assert not Path("experiments/holdout_consumed.json").exists()

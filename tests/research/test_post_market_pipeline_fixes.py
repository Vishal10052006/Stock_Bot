"""Unit tests for post-market autonomous pipeline fixes:
- Alpha R&D CLI IST market guard (16:30 IST passes, 10:30 IST defers).
- LLMClient 503 UNAVAILABLE single fallback from gemini-3.8-flash to gemini-3.5-flash-lite.
- Phase 2 scheduler --process-variant-queue --rules-profile v2 transitioning PENDING -> COMPLETED.
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
from pathlib import Path
import time
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from edge_validation.runner import apply_playbook_target_rr_override
from llm.client import LLMClient, LLMConfig
from research.hypothesis.store import HypothesisStore
from research.hypothesis.variant_queue import BoundedVariantQueue
from scripts import run_alpha_rd_cycle
from scripts.run_phase2_backtest_scheduler import (
    main as phase2_main,
    run_variant_queue_cycle,
)

IST = ZoneInfo("Asia/Kolkata")


def test_alpha_rd_cli_market_guard_allows_1630_ist_and_defers_1030_ist(monkeypatch, capsys) -> None:
    calls: list[dict] = []

    class FakeAgent:
        def run_cycle(self, **kwargs):
            calls.append(kwargs)
            return {"status": "OK", "accepted_count": 0}

    monkeypatch.setattr(run_alpha_rd_cycle, "AlphaRDAgent", FakeAgent)

    # 10:30 IST on Monday 2026-12-28 -> deferred
    rc_morning = run_alpha_rd_cycle.main(
        ["--offline", "--no-arxiv"],
        now_ist=datetime(2026, 12, 28, 10, 30, 0, tzinfo=IST),
    )
    assert rc_morning == 0
    out_morning = json.loads(capsys.readouterr().out)
    assert out_morning["status"] == "DEFERRED_MARKET_GUARD"
    assert calls == []

    # 16:30:25 IST on Monday 2026-12-28 -> NOT deferred, runs cycle
    rc_post = run_alpha_rd_cycle.main(
        ["--offline", "--no-arxiv"],
        now_ist=datetime(2026, 12, 28, 16, 30, 25, tzinfo=IST),
    )
    assert rc_post == 0
    out_post = json.loads(capsys.readouterr().out)
    assert out_post["status"] == "OK"
    assert len(calls) == 1


def test_llm_client_503_unavailable_falls_back_once_to_maahi_model(tmp_path) -> None:
    attempted_models: list[str] = []

    class FakeModels:
        def generate_content(self, *, model: str, contents: str, config):
            attempted_models.append(model)
            if model == "gemini-3.8-flash":
                raise RuntimeError("503 UNAVAILABLE: model overloaded")
            return SimpleNamespace(text='{"proposals": []}')

    fake_factory = lambda _key: SimpleNamespace(models=FakeModels())
    cfg = LLMConfig(
        provider="gemini",
        gemini_api_key="AIzaSyFakeTestKeyForUnitTestOnly",
        rd_agent_model="gemini-3.8-flash",
        maahi_model="gemini-3.5-flash-lite",
        usage_log_path=tmp_path / "usage.json",
    )
    client = LLMClient(cfg, sleep_fn=lambda _s: None, gemini_client_factory=fake_factory, max_retries=0)
    resp = client.generate(
        "Propose bounded variant",
        model="gemini-3.8-flash",
        json_schema={"type": "object"},
        thinking_level="MEDIUM",
    )

    assert resp.ok is True
    assert resp.fallback_used is False
    assert resp.model == "gemini-3.5-flash-lite"
    assert attempted_models == ["gemini-3.8-flash", "gemini-3.5-flash-lite"]


def test_phase2_process_variant_queue_v2_transitions_pending_to_completed(tmp_path, monkeypatch, capsys) -> None:
    # Build minimal synthetic 5m OHLCV dataset under dev_end_date
    ts_idx = pd.date_range("2026-07-01 09:15:00+05:30", periods=120, freq="5min")
    rows = []
    for sym in ("INFY", "RELIANCE"):
        base = 1500.0 if sym == "INFY" else 2500.0
        for i, ts in enumerate(ts_idx):
            px = base + np.sin(i / 5.0) * 5.0
            rows.append(
                {
                    "timestamp": ts,
                    "symbol": sym,
                    "open": px - 0.5,
                    "high": px + 1.5,
                    "low": px - 1.5,
                    "close": px,
                    "volume": 10000 + i * 50,
                }
            )
    ds_path = tmp_path / "pit_nifty50_synth.parquet"
    pd.DataFrame(rows).to_parquet(ds_path, index=False)

    holdout_path = tmp_path / "holdout_split.json"
    holdout_path.write_text(json.dumps({"dev_end": "2026-07-31"}), encoding="utf-8")

    hstore_path = tmp_path / "hypothesis_registry.jsonl"
    vq_path = tmp_path / "variant_queue.json"
    hstore = HypothesisStore(hstore_path)
    vq = BoundedVariantQueue(vq_path, hypothesis_store=hstore)
    job = vq.enqueue_variant(
        "M1_GAP_AND_GO",
        params={"gap_min_pct": 0.008, "sl_atr_mult": 1.5},
        source="auto_queue",
        now_ist=datetime(2026, 12, 28, 16, 0, 0, tzinfo=IST),
    )
    assert job["status"] == "PENDING"

    # Mock run_phase2_validation so test runs fast without full CPCV compute
    def fake_run_phase2(df, *, hypothesis_id, rules, **kwargs):
        assert rules.rules_version == "edge_gate_rules_v2"
        return (
            SimpleNamespace(
                run_id="TRIAL-VQ-TEST-001",
                hypothesis_id=hypothesis_id,
                entries=550,
                days=75,
                net_expectancy_per_entry=12.5,
                net_expectancy_bps=18.2,
                ci_lower_bps=4.5,
                profit_factor=1.45,
                wfe_pct=62.0,
                cpcv_pbo=0.15,
                dsr=0.80,
                beats_null=True,
                beats_shifted_placebo=True,
                ambiguous_bar_count=0,
                ambiguous_bar_rate=0.0,
                fill_mode_expectancy_gap_bps=1.2,
            ),
            SimpleNamespace(
                state=SimpleNamespace(value="PROMOTED_DEV"),
                decision="PROMOTED_DEV",
                reason="PASS_V2_DEV",
            ),
        )

    monkeypatch.setattr("scripts.run_phase2_backtest_scheduler.run_phase2_validation", fake_run_phase2)

    rc = phase2_main(
        [
            "--process-variant-queue",
            "--rules-profile",
            "v2",
            "--ignore-market-guard",
            "--offline-test",
            "--dataset",
            str(ds_path),
            "--holdout-split",
            str(holdout_path),
            "--hypothesis-store",
            str(hstore_path),
            "--variant-queue-path",
            str(vq_path),
            "--edge-store-dir",
            str(tmp_path / "edge_store"),
            "--trial-ledger",
            str(tmp_path / "trial_ledger.jsonl"),
            "--health-dir",
            str(tmp_path / "health"),
            "--lock-file",
            str(tmp_path / "phase2.lock"),
        ]
    )
    assert rc == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["status"] == "COMPLETED"
    assert summary["rules_version"] == "edge_gate_rules_v2"

    updated_state = json.loads(vq_path.read_text(encoding="utf-8"))
    jobs = updated_state["jobs"]
    assert len(jobs) == 1
    assert jobs[0]["job_id"] == job["job_id"]
    assert jobs[0]["status"] == "COMPLETED"
    assert jobs[0]["decision"] == "PROMOTED_DEV"
    assert jobs[0]["trial_id"] == "TRIAL-VQ-TEST-001"
    assert jobs[0]["completed_at_ist"]


def test_cached_phase4_target_rr_override_and_per_job_timestamps(tmp_path, monkeypatch) -> None:
    ts_idx = pd.date_range("2026-07-01 09:15:00+05:30", periods=6, freq="5min")
    sl_vals = np.array([60.0, 80.0, 50.0, 100.0, 70.0, np.nan], dtype=np.float64)
    stale_tp_vals = np.array([200.0, 200.0, 200.0, 200.0, 200.0, np.nan], dtype=np.float64)
    base_df = pd.DataFrame(
        {
            "timestamp": ts_idx,
            "symbol": ["INFY"] * len(ts_idx),
            "open": np.linspace(1500.0, 1505.0, len(ts_idx)),
            "high": np.linspace(1501.0, 1506.0, len(ts_idx)),
            "low": np.linspace(1499.0, 1504.0, len(ts_idx)),
            "close": np.linspace(1500.5, 1505.5, len(ts_idx)),
            "volume": [10_000] * len(ts_idx),
            "m1_gap_and_go_dir": np.array([0, 1, 0, -1, 0, 0], dtype=np.int32),
            "m1_gap_and_go_sl_bps": sl_vals,
            "m1_gap_and_go_tp_bps": stale_tp_vals,
        }
    )

    src_path = tmp_path / "pit_nifty50_synth.parquet"
    base_df[["timestamp", "symbol", "open", "high", "low", "close", "volume"]].to_parquet(src_path, index=False)
    ds_sha = hashlib.sha256(src_path.read_bytes()).hexdigest()

    cache_dir = tmp_path / "phase4_cache"
    cache_dir.mkdir()
    cache_pq = cache_dir / f"phase4_dev_playbooks_{ds_sha[:12]}_20220101_20260731.parquet"
    base_df.to_parquet(cache_pq, index=False)

    holdout_path = tmp_path / "holdout_split.json"
    holdout_path.write_text(json.dumps({"dev_end": "2026-07-31"}), encoding="utf-8")

    hstore_path = tmp_path / "hypothesis_registry.jsonl"
    vq_path = tmp_path / "variant_queue.json"
    hstore = HypothesisStore(hstore_path)
    vq = BoundedVariantQueue(vq_path, hypothesis_store=hstore)
    job_1 = vq.enqueue_variant(
        "M1_GAP_AND_GO",
        params={"target_reward_risk": 2.5, "max_holding_minutes": 120.0},
        source="auto_queue",
        now_ist=datetime(2026, 12, 31, 15, 45, 0, tzinfo=IST),
    )
    job_2 = vq.enqueue_variant(
        "M1_GAP_AND_GO",
        params={"target_reward_risk": 1.5, "max_holding_minutes": 120.0},
        source="auto_queue",
        now_ist=datetime(2026, 12, 31, 15, 45, 1, tzinfo=IST),
    )

    captured: list[dict] = []

    def fake_run_phase2(df, *, hypothesis_id, **kwargs):
        time.sleep(0.01)
        captured.append(
            {
                "hypothesis_id": hypothesis_id,
                "tp_bps": df["m1_gap_and_go_tp_bps"].to_numpy(dtype=np.float64).copy(),
                "sl_bps": df["m1_gap_and_go_sl_bps"].to_numpy(dtype=np.float64).copy(),
            }
        )
        return (
            SimpleNamespace(
                run_id=f"TRIAL-CACHE-{len(captured)}",
                hypothesis_id=hypothesis_id,
                entries=100,
                days=20,
                net_expectancy_per_entry=5.0,
                net_expectancy_bps=6.0,
                ci_lower_bps=-1.0,
                profit_factor=1.2,
                wfe_pct=40.0,
                cpcv_pbo=0.30,
                dsr=0.40,
                beats_null=False,
                beats_shifted_placebo=False,
                ambiguous_bar_count=0,
                ambiguous_bar_rate=0.0,
                fill_mode_expectancy_gap_bps=0.0,
            ),
            SimpleNamespace(
                state=SimpleNamespace(value="REJECTED"),
                decision="REJECTED",
                reason="TEST_ONLY",
            ),
        )

    monkeypatch.setattr("scripts.run_phase2_backtest_scheduler.run_phase2_validation", fake_run_phase2)

    summary = run_variant_queue_cycle(
        ignore_market_guard=True,
        offline_test=True,
        variant_queue_path=vq_path,
        hypothesis_store_path=hstore_path,
        edge_store_dir=tmp_path / "edge_store",
        trial_ledger_path=tmp_path / "trial_ledger.jsonl",
        health_dir=tmp_path / "health",
        dataset_path=src_path,
        holdout_split_path=holdout_path,
        phase4_cache_dir=cache_dir,
        rules_profile="v2",
        max_jobs=2,
        headroom_checker=lambda **_: SimpleNamespace(
            ok=True,
            reason="OK",
            to_dict=lambda: {"ok": True, "available_ram_gb": 8.0, "load_per_cpu": 0.1},
        ),
    )
    assert summary["status"] == "COMPLETED"
    assert len(captured) == 2

    # Job 1 (RR=2.5) and Job 2 (RR=1.5) must recompute TP from SL * RR instead of stale 200.0
    np.testing.assert_allclose(captured[0]["tp_bps"], sl_vals * 2.5, equal_nan=True)
    np.testing.assert_allclose(captured[1]["tp_bps"], sl_vals * 1.5, equal_nan=True)
    assert not np.allclose(captured[0]["tp_bps"][:5], captured[1]["tp_bps"][:5])
    assert not np.allclose(captured[0]["tp_bps"][:5], stale_tp_vals[:5])

    # Cached parquet file on disk remains unmutated
    reloaded = pd.read_parquet(cache_pq)
    np.testing.assert_allclose(reloaded["m1_gap_and_go_tp_bps"].to_numpy(), stale_tp_vals, equal_nan=True)

    # Per-job timestamps must reflect each job's actual start and completion
    jobs = json.loads(vq_path.read_text(encoding="utf-8"))["jobs"]
    by_id = {j["job_id"]: j for j in jobs}
    j1_start = datetime.fromisoformat(by_id[job_1["job_id"]]["started_at_ist"])
    j1_end = datetime.fromisoformat(by_id[job_1["job_id"]]["completed_at_ist"])
    j2_start = datetime.fromisoformat(by_id[job_2["job_id"]]["started_at_ist"])
    j2_end = datetime.fromisoformat(by_id[job_2["job_id"]]["completed_at_ist"])
    assert j1_end > j1_start
    assert j2_end > j2_start
    assert j2_start >= j1_end


def test_apply_playbook_target_rr_override_shallow_and_phase4_routed() -> None:
    df = pd.DataFrame(
        {
            "close": np.array([100.0, 101.0, 102.0], dtype=np.float32),
            "playbook_stop_bps": np.array([50.0, 80.0, np.nan], dtype=np.float32),
            "playbook_target_bps": np.array([200.0, 200.0, np.nan], dtype=np.float32),
        }
    )
    out = apply_playbook_target_rr_override(df, playbook_id="PHASE4_ROUTED", target_reward_risk=2.4)
    assert out["playbook_target_bps"].dtype == np.float32
    np.testing.assert_allclose(
        out["playbook_target_bps"].to_numpy(),
        np.array([120.0, 192.0, np.nan], dtype=np.float32),
        equal_nan=True,
    )
    # Input DataFrame unmutated and untouched columns share memory (shallow replacement)
    np.testing.assert_allclose(
        df["playbook_target_bps"].to_numpy(),
        np.array([200.0, 200.0, np.nan], dtype=np.float32),
        equal_nan=True,
    )
    assert np.shares_memory(out["close"].to_numpy(), df["close"].to_numpy())


def test_alpha_rd_timer_scheduled_at_1715_ist() -> None:
    timer_path = Path(__file__).resolve().parents[2] / "systemd" / "stock-bot-alpha-rd.timer"
    content = timer_path.read_text(encoding="utf-8")
    assert "OnCalendar=Mon..Fri *-*-* 17:15:00 Asia/Kolkata" in content
    assert "16:30:00" not in content

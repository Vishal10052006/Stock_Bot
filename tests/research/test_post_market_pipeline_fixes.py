"""Unit tests for post-market autonomous pipeline fixes:
- Alpha R&D CLI IST market guard (16:30 IST passes, 10:30 IST defers).
- LLMClient 503 UNAVAILABLE single fallback from gemini-3.8-flash to gemini-3.5-flash-lite.
- Phase 2 scheduler --process-variant-queue --rules-profile v2 transitioning PENDING -> COMPLETED.
"""

from __future__ import annotations

from datetime import datetime
import json
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from llm.client import LLMClient, LLMConfig
from research.hypothesis.store import HypothesisStore
from research.hypothesis.variant_queue import BoundedVariantQueue
from scripts import run_alpha_rd_cycle
from scripts.run_phase2_backtest_scheduler import main as phase2_main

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

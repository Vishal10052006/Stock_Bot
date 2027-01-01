"""Tests for NodeReceipt proof-of-work, worker wiring, Model Telemetry, and read-only workflow UI."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from desktop.workflow_read_model import build_daily_workflow_state
from edge_validation.runner import run_validation
from edge_validation.store import EdgeValidationStore
from market.indicators.engine import IndicatorEngine
from ml.prediction.contracts import PredictionProvenance
from ml.prediction.inference import PredictionInferenceRequest, PredictionInferenceService
from monitoring.model_telemetry import build_model_telemetry, check_leakage_alarm
from monitoring.receipts import ReceiptReader, ReceiptStore, ReceiptWriter


IST = ZoneInfo("Asia/Kolkata")


def test_receipt_append_only_and_hash_chain_tamper_detection(tmp_path: Path) -> None:
    store = ReceiptStore(runtime_dir=tmp_path)
    writer = ReceiptWriter(store)

    r1 = writer.start("feature_building", "RUN-1", trigger="test", expected_every=60.0)
    r2 = writer.progress("feature_building", "RUN-1", stage="indicators", progress=0.5)
    r3 = writer.finish("feature_building", "RUN-1", outputs={"counters": {"rows": 10}})

    assert r1.prev_hash is None
    assert r2.prev_hash == r1.record_hash
    assert r3.prev_hash == r2.record_hash

    all_recs, err = store.read_all_with_integrity("feature_building")
    assert err is None
    assert len(all_recs) == 3

    # Tamper with line 2 on disk -> integrity check must fail
    path = store.path_for("feature_building")
    lines = path.read_text(encoding="utf-8").splitlines()
    tampered = json.loads(lines[1])
    tampered["progress"] = 0.99
    lines[1] = json.dumps(tampered)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    _, err_after = store.read_all_with_integrity("feature_building")
    assert err_after is not None
    assert "hash mismatch" in err_after

    reader = ReceiptReader(store)
    eff = reader.effective_status("feature_building")
    assert eff.integrity_ok is False
    assert eff.effective_state == "FAILED"


def test_effective_state_heartbeat_timeout_and_kill_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Pin to a trading weekday (Friday 2026-12-18 10:00 IST) so test is deterministic on weekends
    frozen_utc = datetime(2026, 12, 18, 4, 30, tzinfo=timezone.utc)
    monkeypatch.setattr("monitoring.receipts.utc_now", lambda: frozen_utc)
    monkeypatch.setattr("monitoring.receipts.utc_now_iso", lambda: frozen_utc.isoformat())

    store = ReceiptStore(runtime_dir=tmp_path)
    writer = ReceiptWriter(store)
    reader = ReceiptReader(store)

    rec = writer.start("data_collecting", "RUN-KILL", trigger="scheduler", expected_every=10.0)
    t0 = datetime.fromisoformat(rec.last_heartbeat)

    # Within 3x expected_every (25s <= 30s) -> still RUNNING (green)
    eff_ok = reader.effective_status("data_collecting", now=t0 + timedelta(seconds=25))
    assert eff_ok.effective_state == "RUNNING"

    # Worker killed / stops heartbeating: > 3x expected_every (31s > 30s) -> STALE (red)
    eff_stale = reader.effective_status("data_collecting", now=t0 + timedelta(seconds=31))
    assert eff_stale.effective_state == "STALE"
    assert "Heartbeat timeout" in (eff_stale.reason or "")

    # Verify in workflow read model that node leaves green and turns red
    wf_stale = build_daily_workflow_state(
        runtime_root=tmp_path,
        paper_dir=tmp_path / "paper",
        snapshot_path=tmp_path / "snap.json",
        now=(t0 + timedelta(seconds=31)).astimezone(IST),
    )
    dc_node = next(n for n in wf_stale["nodes"] if n["id"] == "data_collecting")
    assert dc_node["effective_state"] == "STALE"
    assert dc_node["badge_tone"] == "red"
    assert dc_node["is_active"] is False


def test_missed_expected_run_becomes_stale_and_clock_never_green(tmp_path: Path) -> None:
    store = ReceiptStore(runtime_dir=tmp_path)
    writer = ReceiptWriter(store)
    reader = ReceiptReader(store)

    # Empty store during active market hours -> never green from clock alone!
    wf_empty = build_daily_workflow_state(
        runtime_root=tmp_path,
        paper_dir=tmp_path / "paper",
        snapshot_path=tmp_path / "snap.json",
        now=datetime(2026, 11, 25, 11, 30, tzinfo=IST),
    )
    for node in wf_empty["nodes"]:
        assert node["badge_tone"] != "green"
        assert node["is_active"] is False
        assert node["effective_state"] in ("SCHEDULED", "NOT_INSTRUMENTED", "NOT_IMPLEMENTED")

    # NOT_INSTRUMENTED shown explicitly for uninstrumented nodes
    am = next(n for n in wf_empty["nodes"] if n["id"] == "active_market")
    pm = next(n for n in wf_empty["nodes"] if n["id"] == "post_market")
    assert am["effective_state"] == "NOT_INSTRUMENTED"
    assert pm["effective_state"] == "NOT_INSTRUMENTED"

    # SUCCEEDED run whose expected_every has elapsed -> STALE
    fin = writer.finish(
        "self_learning",
        "RUN-SL-1",
        state="SUCCEEDED",
        expected_every=60.0,
        trigger="cron",
    )
    t_fin = datetime.fromisoformat(fin.finished_at)
    eff_missed = reader.effective_status("self_learning", now=t_fin + timedelta(seconds=61))
    assert eff_missed.effective_state == "STALE"
    assert "Expected run missed" in (eff_missed.reason or "")


def test_ui_payload_has_no_execution_or_live_unlock_action(tmp_path: Path) -> None:
    wf = build_daily_workflow_state(
        runtime_root=tmp_path,
        paper_dir=tmp_path / "paper",
        snapshot_path=tmp_path / "snap.json",
        now=datetime(2026, 11, 25, 11, 30, tzinfo=IST),
    )
    assert wf["authority"] == "OBSERVATION_ONLY"
    assert wf["live_broker_locked"] is True
    assert wf["backtest_monitor"]["read_only"] is True
    assert wf["model_telemetry"]["read_only"] is True
    assert wf["model_telemetry"]["retrain_supported"] is False

    serialized = json.dumps(wf).lower()
    for forbidden in ("place_order", "unlock_live", "retrain_now", "trigger_retrain"):
        assert forbidden not in serialized


def test_worker_wiring_feature_and_prediction_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("STOCK_BOT_RUNTIME_DIR", str(tmp_path))

    # 1. IndicatorEngine -> feature_building receipt
    n = 40
    ts = pd.date_range("2026-11-25 09:15:00+05:30", periods=n, freq="5min")
    df = pd.DataFrame(
        {
            "timestamp": ts,
            "open": np.linspace(100.0, 105.0, n),
            "high": np.linspace(101.0, 106.0, n),
            "low": np.linspace(99.0, 104.0, n),
            "close": np.linspace(100.5, 105.5, n),
            "volume": np.full(n, 1000.0),
        }
    )
    out = IndicatorEngine().calculate(df)
    assert len(out) == n
    feat_eff = ReceiptReader(ReceiptStore(tmp_path)).effective_status("feature_building")
    assert feat_eff.effective_state == "SUCCEEDED"
    assert feat_eff.outputs["counters"]["rows"] == n

    # 2. PredictionInferenceService -> prediction_inference receipt
    class _DummyPredictor:
        def predict(self, features: pd.DataFrame, *, identifiers: pd.DataFrame) -> pd.DataFrame:
            return pd.DataFrame(
                {
                    "timestamp": identifiers["timestamp"],
                    "symbol": identifiers["symbol"],
                    "long_probability": [0.55] * len(features),
                    "short_probability": [0.20] * len(features),
                    "no_edge_probability": [0.25] * len(features),
                    "model_version": ["test-v1"] * len(features),
                }
            )

    svc = PredictionInferenceService(_DummyPredictor())
    req = PredictionInferenceRequest(
        features=pd.DataFrame({"f1": [1.0, 2.0]}),
        identifiers=pd.DataFrame(
            {"timestamp": ts[:2], "symbol": ["RELIANCE", "TCS"]}
        ),
        provenance=PredictionProvenance(
            model_version="test-v1",
            model_family="logistic",
            dataset_version="ds-1",
            feature_version="fv-1",
            target_version="v1",
            calibration_version="iso-1",
            code_version="abc",
        ),
    )
    preds = svc.predict(req)
    assert len(preds) == 2
    pred_eff = ReceiptReader(ReceiptStore(tmp_path)).effective_status("prediction_inference")
    assert pred_eff.effective_state == "SUCCEEDED"
    assert pred_eff.outputs["counters"]["predictions"] == 2

    # 3. EdgeValidation runner -> backtest_validation receipt (SUCCEEDED then SKIPPED on cache hit)
    ev_store = EdgeValidationStore(runtime_dir=tmp_path)
    bars = df.copy()
    bars["symbol"] = "RELIANCE"
    run_validation(
        bars,
        strategy_id="baseline",
        policy_version="structure_atr_v1.0",
        store=ev_store,
        folds=1,
        allow_internal_gaps=True,
    )
    bv_eff1 = ReceiptReader(ReceiptStore(tmp_path)).effective_status("backtest_validation")
    assert bv_eff1.effective_state in ("SUCCEEDED", "FAILED")  # calendar or run finished

    # Second call hits cache -> SKIPPED
    run_validation(
        bars,
        strategy_id="baseline",
        policy_version="structure_atr_v1.0",
        store=ev_store,
        folds=1,
        allow_internal_gaps=True,
    )
    bv_eff2 = ReceiptReader(ReceiptStore(tmp_path)).effective_status("backtest_validation")
    assert bv_eff2.effective_state == "SKIPPED"
    assert bv_eff2.stage == "cache_hit"


def test_model_telemetry_leakage_alarm(tmp_path: Path) -> None:
    alarm, reasons = check_leakage_alarm(
        train_cutoff="2026-09-01T15:30:00+05:30",
        preprocessor_fit_time="2026-09-02T10:00:00+05:30",
        preprocessor_window_end="2026-09-01T15:30:00+05:30",
    )
    assert alarm is True
    assert len(reasons) == 1

    tel = build_model_telemetry(
        runtime_dir=tmp_path,
        model_meta_override={
            "model_version": "phase9-logistic-v1",
            "train_cutoff": "2026-09-01T15:30:00+05:30",
            "preprocessor_fit_time": "2026-09-05T15:30:00+05:30",
        },
        eval_meta_override={},
    )
    assert tel["leakage_alarm"] is True
    assert tel["feature_count"] == 40
    assert len(tel["feature_schema_hash"]) == 16
    assert tel["retrain_supported"] is False

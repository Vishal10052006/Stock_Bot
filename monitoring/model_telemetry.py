"""Read-only Model Telemetry & Leakage Alarm for Desktop observability.

Display-only: never triggers training, retraining, or model promotion.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from market.features.builder import FEATURE_COLUMNS
from monitoring.receipts import ReceiptReader, ReceiptStore, parse_iso_ts, utc_now


def feature_schema_hash(columns: tuple[str, ...] | list[str] = FEATURE_COLUMNS) -> str:
    joined = "|".join(str(c) for c in columns)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def check_leakage_alarm(
    *,
    train_cutoff: str | None,
    preprocessor_fit_time: str | None,
    preprocessor_window_end: str | None,
) -> tuple[bool, list[str]]:
    """Flag leakage if preprocessor fit time or window exceeds the training cutoff."""
    reasons: list[str] = []
    cutoff_dt = parse_iso_ts(train_cutoff)
    if cutoff_dt is None:
        return False, reasons

    fit_dt = parse_iso_ts(preprocessor_fit_time)
    if fit_dt is not None and fit_dt > cutoff_dt:
        reasons.append(
            f"Preprocessor fit_time ({fit_dt.isoformat()}) exceeds training cutoff ({cutoff_dt.isoformat()})"
        )

    win_end_dt = parse_iso_ts(preprocessor_window_end)
    if win_end_dt is not None and win_end_dt > cutoff_dt:
        reasons.append(
            f"Preprocessor window_end ({win_end_dt.isoformat()}) exceeds training cutoff ({cutoff_dt.isoformat()})"
        )

    return bool(reasons), reasons


def _load_json_safe(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def build_model_telemetry(
    *,
    repo_root: str | Path = ".",
    runtime_dir: str | Path | None = None,
    model_meta_override: dict[str, Any] | None = None,
    eval_meta_override: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    root = Path(repo_root)
    ref_now = (now or utc_now()).astimezone(timezone.utc)

    bundle_meta = (
        dict(model_meta_override)
        if model_meta_override is not None
        else _load_json_safe(root / "data/models/live_prediction_bundle.pkl.json")
        or _load_json_safe(root / "data/models/phase9/phase9_logistic_v1.pkl.json")
    )
    eval_meta = (
        dict(eval_meta_override)
        if eval_meta_override is not None
        else _load_json_safe(root / "data/models/phase9/phase9_logistic_v1_evaluation.json")
    )

    provenance = dict(bundle_meta.get("provenance") or {})
    eval_prov = dict(eval_meta.get("evaluation_dataset_provenance") or {})
    metrics = dict(eval_meta.get("metrics") or {})

    train_window = bundle_meta.get("train_window") or {
        "start": bundle_meta.get("train_start") or eval_prov.get("start_timestamp"),
        "end": bundle_meta.get("train_end") or eval_prov.get("end_timestamp"),
        "cutoff": bundle_meta.get("train_cutoff") or eval_prov.get("start_timestamp"),
    }
    fit_time = bundle_meta.get("fit_time") or bundle_meta.get("created_at")
    preprocessor_fit_time = bundle_meta.get("preprocessor_fit_time") or fit_time
    preprocessor_window_end = bundle_meta.get("preprocessor_window_end")

    leakage_alarm, leakage_reasons = check_leakage_alarm(
        train_cutoff=train_window.get("cutoff") if isinstance(train_window, dict) else None,
        preprocessor_fit_time=preprocessor_fit_time,
        preprocessor_window_end=preprocessor_window_end,
    )

    reader = ReceiptReader(ReceiptStore(runtime_dir=runtime_dir))
    feat_status = reader.effective_status("feature_building", now=ref_now)
    pred_status = reader.effective_status("prediction_inference", now=ref_now)

    last_bar_ts = (feat_status.outputs or {}).get("last_bar_timestamp")
    feature_lag_seconds: float | None = None
    last_bar_dt = parse_iso_ts(last_bar_ts)
    if last_bar_dt is not None:
        feature_lag_seconds = round(max(0.0, (ref_now - last_bar_dt).total_seconds()), 2)

    pred_counters = dict((pred_status.outputs or {}).get("counters") or {})
    today_pred_count = int(pred_counters.get("predictions", 0))

    return {
        "read_only": True,
        "retrain_supported": False,
        "model_id": bundle_meta.get("model_version") or eval_meta.get("model_version") or "UNAVAILABLE",
        "model_version": bundle_meta.get("model_version") or eval_meta.get("model_version") or "UNAVAILABLE",
        "artifact_sha256": bundle_meta.get("artifact_sha256") or eval_meta.get("artifact_sha256"),
        "feature_schema_hash": feature_schema_hash(FEATURE_COLUMNS),
        "feature_count": len(FEATURE_COLUMNS),
        "feature_version": provenance.get("feature_version"),
        "calibration_version": provenance.get("calibration_version"),
        "train_window": train_window,
        "fit_time": fit_time,
        "preprocessor_fit_time": preprocessor_fit_time,
        "preprocessor_window_end": preprocessor_window_end,
        "refit_trigger": bundle_meta.get("refit_trigger") or "offline_manual_only",
        "row_count": bundle_meta.get("row_count") or eval_prov.get("sample_count"),
        "class_balance": bundle_meta.get("class_balance") or {},
        "val_metrics": bundle_meta.get("val_metrics") or {},
        "test_metrics": metrics,
        "per_feature_psi_drift": bundle_meta.get("per_feature_psi_drift") or [],
        "today_prediction_count": today_pred_count,
        "probability_distribution": bundle_meta.get("probability_distribution") or {},
        "last_bar_timestamp_used": last_bar_ts,
        "feature_lag_seconds": feature_lag_seconds,
        "feature_null_rate": bundle_meta.get("feature_null_rate"),
        "leakage_alarm": leakage_alarm,
        "leakage_reasons": leakage_reasons,
    }

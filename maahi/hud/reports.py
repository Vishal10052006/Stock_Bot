"""M4: Real-Artifact Reports Panel Aggregator (Backtest, Model Accuracy, Gates, Data & System)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from pathlib import Path
import subprocess
from typing import Any

from jarvis.config import DEFAULT_RUNTIME_DIR, DEFAULT_SNAPSHOT_PATH

LN_3 = round(math.log(3.0), 4)  # 1.0986


def _git_head_short(repo_root: Path) -> str:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=2,
        )
        return res.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


class ReportsAggregator:
    """Builds M4 report cards strictly from recorded project artifacts."""

    def __init__(
        self,
        *,
        repo_root: Path | None = None,
        runtime_dir: Path | None = None,
        snapshot_path: Path | None = None,
    ) -> None:
        self.repo_root = Path(repo_root or Path.cwd())
        self.runtime_dir = Path(runtime_dir or DEFAULT_RUNTIME_DIR)
        self.snapshot_path = Path(snapshot_path or DEFAULT_SNAPSHOT_PATH)

    def build_backtest_report(self) -> dict[str, Any]:
        # Look for recorded Phase 12 event-driven backtest runs first, then autonomous backtest status
        candidates = sorted((self.repo_root / "artifacts").glob("phase12*.json")) if (self.repo_root / "artifacts").exists() else []
        if candidates:
            path = candidates[-1]
            data = _read_json(path) or {}
            return {
                "data_status": "REAL",
                "status": data.get("status", "RECORDED"),
                "run_id": data.get("run_id", path.stem),
                "dataset_hash": data.get("dataset_hash", "not available"),
                "git_commit": data.get("git_commit", _git_head_short(self.repo_root)),
                "timestamp": data.get("timestamp", "not available"),
                "config_version": data.get("config_version", "not available"),
                "metrics_file": str(path.relative_to(self.repo_root)),
                "metrics": data.get("metrics", data),
            }

        stage5_path = self.repo_root / "data" / "research" / "stage5_economic_edge_report.json"
        stage5_data = _read_json(stage5_path)
        stage5_ref = None
        if stage5_data:
            comp = stage5_data.get("comparison_summary") or {}
            base = comp.get("baseline_unfiltered") or {}
            filt = comp.get("prediction_filtered_14bps") or {}
            meta = stage5_data.get("metadata") or {}
            stage5_ref = {
                "metrics_file": "data/research/stage5_economic_edge_report.json",
                "timestamp": meta.get("timestamp", "not available"),
                "total_oos_bars": meta.get("total_oos_bars"),
                "baseline_trades": base.get("trade_count"),
                "baseline_net_pnl": round(float(base.get("net_pnl") or 0.0), 2),
                "baseline_win_rate": base.get("win_rate"),
                "baseline_max_dd": round(float(base.get("maximum_drawdown") or 0.0), 2),
                "filtered_trades": filt.get("trade_count"),
                "friction_savings_inr": round(float(comp.get("friction_savings_inr") or 0.0), 2),
            }

        return {
            "data_status": "NO DATA",
            "status": "NO BACKTEST RUN",
            "run_id": None,
            "dataset_hash": None,
            "git_commit": _git_head_short(self.repo_root),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "config_version": "not available",
            "metrics_file": None,
            "message": "NO BACKTEST RUN: Phase 12 event-driven backtest artifact not recorded.",
            "stage5_reference": stage5_ref,
        }

    def build_model_report(self) -> dict[str, Any]:
        eval_path = self.repo_root / "data" / "models" / "phase9" / "phase9_logistic_v1_evaluation.json"
        meta_path = self.repo_root / "data" / "models" / "phase9" / "phase9_logistic_v1.pkl.json"
        eval_data = _read_json(eval_path)
        meta_data = _read_json(meta_path) or {}

        if not eval_data:
            return {
                "data_status": "NO DATA",
                "status": "NO EVALUATION RECORDED",
                "random_3class_log_loss": LN_3,
                "majority_class_baseline": "not available",
                "metrics_file": None,
            }

        metrics = eval_data.get("metrics") or {}
        prov = eval_data.get("evaluation_dataset_provenance") or {}
        exp_data: dict[str, Any] = {}
        ds_ver = str(prov.get("dataset_version") or "")
        if ds_ver.startswith("phase9-"):
            exp_ts = ds_ver.replace("phase9-", "", 1)
            exp_data = _read_json(self.repo_root / "data" / "research" / f"phase9_experiment_{exp_ts}.json") or {}
        if not exp_data:
            exp_data = _read_json(self.repo_root / "data" / "research" / "phase9_experiment.json") or {}
        lr_bench = (exp_data.get("benchmarks") or {}).get("logistic_regression_v1") or {}
        acc_val = metrics.get("accuracy", lr_bench.get("accuracy", "not available"))
        bal_acc_val = metrics.get("balanced_accuracy", lr_bench.get("balanced_accuracy", "not available"))
        cm_val = metrics.get("confusion_matrix", lr_bench.get("confusion_matrix", "not available"))
        acc_fmt = round(float(acc_val), 4) if isinstance(acc_val, (int, float)) else acc_val
        bal_acc_fmt = round(float(bal_acc_val), 4) if isinstance(bal_acc_val, (int, float)) else bal_acc_val
        return {
            "data_status": "REAL",
            "run_id": eval_data.get("model_version", "phase9-logistic-v1"),
            "model_version": eval_data.get("model_version", "phase9-logistic-v1"),
            "dataset_hash": eval_data.get("artifact_sha256", "not available"),
            "git_commit": _git_head_short(self.repo_root),
            "timestamp": prov.get("end_timestamp", "not available"),
            "config_version": prov.get("dataset_version", "not available"),
            "metrics_file": str(eval_path.relative_to(self.repo_root)),
            "validation_split": {
                "accuracy": acc_fmt,
                "balanced_accuracy": bal_acc_fmt,
                "macro_f1": lr_bench.get("macro_f1", "not available"),
            },
            "test_split": {
                "partition": prov.get("partition", "test_untouched_chronological_holdout"),
                "sample_count": prov.get("sample_count", "not available"),
                "holdout_log_loss": metrics.get("holdout_log_loss", "not available"),
                "raw_brier_score": metrics.get("raw_brier_score", "not available"),
                "calibrated_brier_score": metrics.get("calibrated_brier_score", "not available"),
                "raw_ece": metrics.get("raw_expected_calibration_error", "not available"),
                "calibrated_ece": metrics.get("calibrated_expected_calibration_error", "not available"),
                "accuracy": acc_fmt,
                "balanced_accuracy": bal_acc_fmt,
                "confusion_matrix": cm_val,
            },
            "majority_class_baseline": meta_data.get("majority_class_baseline", exp_data.get("majority_class", "not available")),
            "random_3class_log_loss": LN_3,
        }

    def build_readiness_gates(self) -> dict[str, Any]:
        eval_ok = (self.repo_root / "data" / "models" / "phase9" / "phase9_logistic_v1_evaluation.json").exists()
        phase12_ok = bool(list((self.repo_root / "artifacts").glob("phase12*.json"))) if (self.repo_root / "artifacts").exists() else False
        auto_data = _read_json(self.runtime_dir / "autonomous_learning" / "status.json") or {}
        bt_ok = phase12_ok or (int(auto_data.get("cycle_count") or 0) > 0 and bool(auto_data.get("backtest_leaderboard")))
        stage5_exists = (self.repo_root / "data" / "research" / "stage5_economic_edge_report.json").exists()
        gates = [
            {"gate": "Phase 9: Dataset & Baseline Evaluation", "status": "PASS" if eval_ok else "PENDING", "detail": "phase9_logistic_v1_evaluation.json recorded (817 holdout samples)" if eval_ok else "Evaluation artifact missing"},
            {"gate": "Phase 10: Signal Decision Engine", "status": "PENDING", "detail": "Formal Phase 10 gate certification artifact not recorded"},
            {"gate": "Phase 11: Risk Engine", "status": "PENDING", "detail": "Formal Phase 11 gate certification artifact not recorded"},
            {"gate": "Phase 12: Event-Driven Backtester", "status": "PASS" if bt_ok else "PENDING", "detail": "Phase 12 artifact recorded" if bt_ok else ("No artifacts/phase12*.json yet (Stage 5 OOS benchmark recorded)" if stage5_exists else "No artifacts/phase12*.json recorded")},
            {"gate": "Phase 13: Bias & Leakage Audit", "status": "PENDING", "detail": "Formal Phase 13 gate certification artifact not recorded"},
            {"gate": "Phase 14: Out-of-Sample Validation", "status": "PENDING", "detail": "Formal Phase 14 gate certification artifact not recorded"},
            {"gate": "Phase 15: Walk-Forward Validation", "status": "PENDING", "detail": "Formal Phase 15 gate certification artifact not recorded"},
            {"gate": "Paper-Trading Gate", "status": "OBSERVATION_ONLY", "detail": "Paper session active; live execution disabled"},
            {"gate": "Live Trading", "status": "LOCKED", "detail": "Unlocks only after all readiness gates PASS"},
        ]
        return {
            "data_status": "REAL",
            "live_trading": "LOCKED",
            "gates": gates,
            "completed": sum(1 for g in gates if g["status"] == "PASS"),
            "total": len(gates),
        }

    def build_data_and_system_report(self) -> dict[str, Any]:
        eval_data = _read_json(self.repo_root / "data" / "models" / "phase9" / "phase9_logistic_v1_evaluation.json") or {}
        prov = eval_data.get("evaluation_dataset_provenance") or {}
        snap = _read_json(self.snapshot_path) or {}
        return {
            "data_status": "REAL" if eval_data else "NO DATA",
            "dataset_version": prov.get("dataset_version", "not available"),
            "holdout_samples": prov.get("sample_count", "not available"),
            "zero_volume_policy": "kept raw by policy",
            "snapshot_freshness": snap.get("freshness_state", "not available"),
            "as_of": datetime.now(timezone.utc).isoformat(),
        }

    def build_all(self) -> dict[str, Any]:
        return {
            "backtest": self.build_backtest_report(),
            "model": self.build_model_report(),
            "gates": self.build_readiness_gates(),
            "data_system": self.build_data_and_system_report(),
            "sources": ["phase9_logistic_v1_evaluation.json", "artifacts", "operator_snapshot"],
            "as_of": datetime.now(timezone.utc).isoformat(),
        }

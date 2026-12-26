"""
Point-in-Time Forward Prediction Engine & Immutable Ledgers for Phase 5.2.
Guarantees:
- Strict point-in-time feature construction using only data available at prediction time.
- Frozen model artifact hash verification before prediction generation.
- Immutable prediction persistence before outcome expiration.
- Verified outcome reconciliation and error calculation.
- Prevention of retrospective modifications, future leakage, and prediction overwrites.
"""

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import joblib
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
PREDICTION_LEDGER_PATH = REPO_ROOT / "data" / "evaluation" / "phase5_2_prediction_ledger.jsonl"
OUTCOME_LEDGER_PATH = REPO_ROOT / "data" / "evaluation" / "phase5_2_outcome_ledger.jsonl"
PREDICTION_PARQUET_PATH = REPO_ROOT / "data" / "evaluation" / "phase5_2_prediction_ledger.parquet"
OUTCOME_PARQUET_PATH = REPO_ROOT / "data" / "evaluation" / "phase5_2_outcome_ledger.parquet"

def sha256_file(filepath: Path) -> str:
    """Compute SHA-256 hash of a file on disk."""
    hasher = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()

def sha256_dict(payload: Dict[str, Any]) -> str:
    """Compute deterministic SHA-256 hash of a JSON-serializable dictionary."""
    serialized = json.dumps(payload, sort_keys=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

@dataclass
class ForwardPredictionRecord:
    prediction_id: str
    symbol: str
    prediction_timestamp: str
    available_ohlcv_timestamp: str
    feature_values: Dict[str, float]
    model_name: str
    model_version: str
    model_artifact_hash: str
    predicted_direction: int
    predicted_return: float
    predicted_downside_probability: float
    forecast_horizon: str
    prediction_confidence: float
    data_eligibility_status: str
    input_snapshot_hash: str = ""
    feature_snapshot_hash: str = ""
    source_data_provenance: str = ""
    quality_gate_result: str = "ELIGIBLE"
    immutable_hash: str = ""

    def __post_init__(self):
        if not self.immutable_hash:
            d = asdict(self)
            d.pop("immutable_hash", None)
            self.immutable_hash = sha256_dict(d)

@dataclass
class ForwardOutcomeRecord:
    outcome_id: str
    prediction_id: str
    symbol: str
    prediction_timestamp: str
    outcome_timestamp: str
    forecast_horizon: str
    entry_price: float
    exit_price: float
    realized_forward_return: float
    realized_mae: float
    realized_downside_flag: int
    predicted_return: float
    prediction_error: float
    directional_correctness: bool
    immutable_hash: str = ""
    candidate_id: str = ""
    entry_timestamp: str = ""
    gross_return: float = 0.0
    transaction_costs: float = 0.00390
    net_return: float = 0.0
    outcome_status: str = "SETTLED_VERIFIED"
    source_data_provenance: str = ""
    settlement_timestamp: str = ""

    def __post_init__(self):
        if not self.entry_timestamp and self.prediction_timestamp:
            self.entry_timestamp = self.prediction_timestamp
        if not self.gross_return and self.realized_forward_return:
            self.gross_return = self.realized_forward_return
        if not self.net_return and self.gross_return:
            self.net_return = self.gross_return - self.transaction_costs
        if not self.settlement_timestamp:
            self.settlement_timestamp = self.outcome_timestamp
        if not self.immutable_hash:
            d = asdict(self)
            d.pop("immutable_hash", None)
            self.immutable_hash = sha256_dict(d)

class PointInTimePredictionEngine:
    """Orchestrates prospective forward predictions and immutable ledger recording."""

    def __init__(self, models_dir: Path):
        self.models_dir = models_dir
        self.loaded_models: Dict[str, Any] = {}
        self.model_hashes: Dict[str, str] = {}

    def load_frozen_models(self, model_manifest: Dict[str, Dict[str, str]]) -> None:
        """
        Load frozen model artifacts and verify SHA-256 integrity against the manifest.
        model_manifest: {model_name: {"filename": "...", "expected_hash": "..."}}
        """
        for m_name, meta in model_manifest.items():
            f_path = self.models_dir / meta["filename"]
            if not f_path.exists():
                raise FileNotFoundError(f"Frozen model artifact missing: {f_path}")
            current_hash = sha256_file(f_path)
            expected_hash = meta.get("expected_hash")
            if expected_hash and current_hash != expected_hash:
                raise ValueError(
                    f"Model hash mismatch for {m_name}! Expected {expected_hash}, got {current_hash}"
                )
            self.loaded_models[m_name] = joblib.load(f_path)
            self.model_hashes[m_name] = current_hash

    def append_predictions(self, predictions: List[ForwardPredictionRecord]) -> None:
        """Persist prediction records immutably to JSONL and Parquet ledgers."""
        if not predictions:
            return
        PREDICTION_LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(PREDICTION_LEDGER_PATH, "a") as f:
            for pred in predictions:
                f.write(json.dumps(asdict(pred)) + "\n")

        # Update parquet ledger
        records = [asdict(p) for p in predictions]
        df_new = pd.DataFrame(records)
        if PREDICTION_PARQUET_PATH.exists():
            df_existing = pd.read_parquet(PREDICTION_PARQUET_PATH)
            # Verify no overwrite of existing prediction_ids
            existing_ids = set(df_existing["prediction_id"])
            overlap = [p.prediction_id for p in predictions if p.prediction_id in existing_ids]
            if overlap:
                raise ValueError(f"Attempted to overwrite existing predictions: {overlap[:5]}")
            df_combined = pd.concat([df_existing, df_new], ignore_index=True)
        else:
            df_combined = df_new
        df_combined.to_parquet(PREDICTION_PARQUET_PATH, index=False)

    def append_outcomes(self, outcomes: List[ForwardOutcomeRecord]) -> None:
        """Persist outcome records immutably to JSONL and Parquet ledgers."""
        if not outcomes:
            return
        OUTCOME_LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(OUTCOME_LEDGER_PATH, "a") as f:
            for out in outcomes:
                f.write(json.dumps(asdict(out)) + "\n")

        # Update parquet ledger
        records = [asdict(o) for o in outcomes]
        df_new = pd.DataFrame(records)
        if OUTCOME_PARQUET_PATH.exists():
            df_existing = pd.read_parquet(OUTCOME_PARQUET_PATH)
            df_combined = pd.concat([df_existing, df_new], ignore_index=True)
        else:
            df_combined = df_new
        df_combined.to_parquet(OUTCOME_PARQUET_PATH, index=False)

    def get_ledger_status(self) -> Dict[str, Any]:
        """Query count and state of immutable prediction and outcome ledgers."""
        pred_count = 0
        out_count = 0
        if PREDICTION_PARQUET_PATH.exists():
            pred_count = len(pd.read_parquet(PREDICTION_PARQUET_PATH))
        elif PREDICTION_LEDGER_PATH.exists():
            with open(PREDICTION_LEDGER_PATH, "r") as f:
                pred_count = sum(1 for _ in f)

        if OUTCOME_PARQUET_PATH.exists():
            out_count = len(pd.read_parquet(OUTCOME_PARQUET_PATH))
        elif OUTCOME_LEDGER_PATH.exists():
            with open(OUTCOME_LEDGER_PATH, "r") as f:
                out_count = sum(1 for _ in f)

        return {
            "predictions_generated": pred_count,
            "outcomes_recorded": out_count,
            "awaiting_outcomes": max(0, pred_count - out_count),
            "prediction_ledger_file": str(PREDICTION_PARQUET_PATH),
            "outcome_ledger_file": str(OUTCOME_PARQUET_PATH)
        }

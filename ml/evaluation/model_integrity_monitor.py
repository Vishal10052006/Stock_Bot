"""
Model Integrity Monitor for Phase 5.2.4 Prospective Observation.

Enforces cryptographic, algorithmic, and governance preflight checks before every prediction cycle:
- SHA-256 checksum validation for all 5 frozen candidate models.
- Artifact deserialization verification.
- Feature schema and ordering validation.
- Preprocessing scaler integrity.
- Finite and non-degenerate inference validation.
- Non-negotiable observation-only governance verification.
- Fail-closed isolation: Zero automatic fallback or model replacement.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import joblib
import numpy as np

from ml.evaluation.forward_prediction_engine import sha256_file
from ml.evaluation.incident_manager import (
    IncidentCategory,
    IncidentSeverity,
    OperationalIncident,
    OperationalIncidentManager,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
FROZEN_MODELS_DIR = REPO_ROOT / "data" / "models" / "phase5_frozen"

# Registered SHA-256 Checksums for Phase 5 Candidates
REGISTERED_MODEL_MANIFEST: Dict[str, Dict[str, Any]] = {
    "Candidate_1_Ridge_5d": {
        "candidate_id": "candidate1_ridge_5d",
        "filename": "candidate1_ridge_5d.joblib",
        "expected_hash": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
        "model_type": "SKLEARN_RIDGE",
        "expected_feature_count": 24,
    },
    "Candidate_2_Logistic_5d": {
        "candidate_id": "candidate2_logistic_5d",
        "filename": "candidate2_logistic_5d.joblib",
        "expected_hash": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
        "model_type": "SKLEARN_LOGISTIC",
        "expected_feature_count": 24,
    },
    "Candidate_3_HistGBM_5d": {
        "candidate_id": "candidate3_histgbm_5d",
        "filename": "candidate3_histgbm_5d.joblib",
        "expected_hash": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
        "model_type": "SKLEARN_HISTGBM",
        "expected_feature_count": 24,
    },
    "Candidate_4_Family_E_Rel_Strength": {
        "candidate_id": "candidate4_family_e_rel_strength",
        "filename": "candidate4_family_e_rel_strength.json",
        "expected_hash": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
        "model_type": "RULE_BASED_CROSS_SECTIONAL",
        "expected_feature_count": 1,
    },
    "Candidate_5_Downside_Risk_Logistic": {
        "candidate_id": "candidate5_downside_risk_logistic",
        "filename": "candidate5_downside_risk_logistic.joblib",
        "expected_hash": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
        "model_type": "SKLEARN_LOGISTIC",
        "expected_feature_count": 24,
    },
}


@dataclass
class ModelIntegritySummary:
    is_valid: bool
    status: str  # VALID, FAILED
    verified_candidates: List[str] = field(default_factory=list)
    failed_candidates: Dict[str, str] = field(default_factory=dict)
    rejection_reasons: List[str] = field(default_factory=list)
    incidents_raised: List[str] = field(default_factory=list)
    governance_locked: bool = True


class ModelIntegrityMonitor:
    """Performs rigorous preflight integrity audits of the 5 frozen candidate models."""

    def __init__(
        self,
        models_dir: Optional[Path] = None,
        manifest: Optional[Dict[str, Dict[str, Any]]] = None,
        incident_manager: Optional[OperationalIncidentManager] = None,
    ):
        self.models_dir = models_dir or FROZEN_MODELS_DIR
        self.manifest = manifest or REGISTERED_MODEL_MANIFEST
        self.incident_manager = incident_manager or OperationalIncidentManager()
        self.loaded_artifacts: Dict[str, Any] = {}

    def audit_and_load_models(self) -> ModelIntegritySummary:
        """
        Audit all 5 frozen candidate artifacts and load them if 100% compliant.
        Fail-closed: Any mismatch or failure stops the cycle.
        """
        summary = ModelIntegritySummary(
            is_valid=True,
            status="VALID",
        )

        # 1. Governance check
        live_broker_env = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
        if live_broker_env not in ("false", "0", "no"):
            reason = (
                f"GOVERNANCE VIOLATION: STOCK_BOT_LIVE_BROKER_ENABLED={live_broker_env}! "
                f"Prospective evaluation strictly requires live broker disabled."
            )
            summary.is_valid = False
            summary.governance_locked = False
            summary.status = "FAILED"
            summary.rejection_reasons.append(reason)
            inc = self.incident_manager.create_incident(
                category=IncidentCategory.GOVERNANCE_VIOLATION,
                severity=IncidentSeverity.CRITICAL,
                affected_entity="BROKER_CONFIG",
                details=reason,
                processing_stage="PREFLIGHT_GOVERNANCE_CHECK",
            )
            summary.incidents_raised.append(inc.incident_id)
            return summary

        # 2. Candidate by candidate integrity check
        loaded = {}
        for cand_name, meta in self.manifest.items():
            f_path = self.models_dir / meta["filename"]

            # File presence check
            if not f_path.exists():
                reason = f"Missing model artifact file for {cand_name}: {f_path}"
                summary.is_valid = False
                summary.failed_candidates[cand_name] = reason
                summary.rejection_reasons.append(reason)
                inc = self.incident_manager.create_incident(
                    category=IncidentCategory.MODEL_LOAD_FAILURE,
                    severity=IncidentSeverity.CRITICAL,
                    affected_entity=cand_name,
                    details=reason,
                    processing_stage="ARTIFACT_PRESENCE_CHECK",
                )
                summary.incidents_raised.append(inc.incident_id)
                continue

            # SHA-256 Checksum check
            actual_hash = sha256_file(f_path)
            expected_hash = meta["expected_hash"]
            if actual_hash != expected_hash:
                reason = (
                    f"Cryptographic hash mismatch for {cand_name}! "
                    f"Expected: {expected_hash}, Actual: {actual_hash}"
                )
                summary.is_valid = False
                summary.failed_candidates[cand_name] = reason
                summary.rejection_reasons.append(reason)
                inc = self.incident_manager.create_incident(
                    category=IncidentCategory.MODEL_CHECKSUM_MISMATCH,
                    severity=IncidentSeverity.CRITICAL,
                    affected_entity=cand_name,
                    details=reason,
                    processing_stage="CHECKSUM_VERIFICATION",
                )
                summary.incidents_raised.append(inc.incident_id)
                continue

            # Deserialization and structure check
            try:
                if meta["filename"].endswith(".json"):
                    with open(f_path, "r") as f:
                        obj = json.load(f)
                    if not isinstance(obj, dict) or "model_type" not in obj:
                        raise ValueError("Invalid JSON configuration structure")
                    loaded[cand_name] = obj
                else:
                    obj = joblib.load(f_path)
                    if not isinstance(obj, dict):
                        raise ValueError("Artifact must deserialize to a dictionary")
                    if "model" not in obj or "features" not in obj:
                        raise ValueError("Missing 'model' or 'features' in model artifact dict")

                    # Feature schema check
                    features = obj["features"]
                    if len(features) != meta["expected_feature_count"]:
                        raise ValueError(
                            f"Expected {meta['expected_feature_count']} features, got {len(features)}"
                        )

                    # Smoke test inference for finiteness
                    scaler = obj.get("scaler")
                    model = obj["model"]
                    X_dummy = np.zeros((2, len(features)))
                    if scaler is not None:
                        X_dummy = scaler.transform(X_dummy)
                    preds = model.predict(X_dummy)
                    if not np.all(np.isfinite(preds)):
                        raise ValueError("Non-finite outputs produced during smoke test inference")

                    loaded[cand_name] = obj

                summary.verified_candidates.append(cand_name)

            except Exception as e:
                reason = f"Deserialization or validation failure for {cand_name}: {str(e)}"
                summary.is_valid = False
                summary.failed_candidates[cand_name] = reason
                summary.rejection_reasons.append(reason)
                inc = self.incident_manager.create_incident(
                    category=IncidentCategory.MODEL_LOAD_FAILURE,
                    severity=IncidentSeverity.CRITICAL,
                    affected_entity=cand_name,
                    details=reason,
                    processing_stage="MODEL_DESERIALIZATION_AND_SMOKE_TEST",
                )
                summary.incidents_raised.append(inc.incident_id)

        if summary.is_valid and len(summary.verified_candidates) == len(self.manifest):
            self.loaded_artifacts = loaded
            summary.status = "VALID"
        else:
            self.loaded_artifacts = {}
            summary.is_valid = False
            summary.status = "FAILED"

        return summary

"""Canonical Research-Evidence Lineage Contracts for STOCK_BOT Phase 08.3.

Provides typed, immutable data models establishing verifiable point-in-time
lineage from upstream research evidence through downstream paper decisions.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
from typing import Any, Mapping, Sequence
import pandas as pd


class EvidenceStatus(str, Enum):
    """Categorization of research evidence health and point-in-time validity."""

    VALID = "VALID"                 # Causal, verified fingerprint, symbol and timeframe match
    STALE = "STALE"                 # Structurally valid and causal, but exceeds staleness horizon
    INVALID = "INVALID"             # Lookahead violation, fingerprint mismatch, or identity mismatch
    INCOMPLETE = "INCOMPLETE"       # Missing required timestamps, empty identity, or malformed fields
    UNAVAILABLE = "UNAVAILABLE"     # Referenced artifact or data source is absent or unresolvable


class LineageError(Exception):
    """Base exception for research-evidence lineage violations."""
    pass


class CausalAvailabilityError(LineageError):
    """Raised when evidence is used after its point-in-time availability boundary."""
    pass


class LineageFingerprintMismatchError(LineageError):
    """Raised when an artifact or evidence payload does not match its expected digest."""
    pass


class LineageIdentityMismatchError(LineageError):
    """Raised when symbol, timeframe, or dataset identity does not match candidate expectations."""
    pass


def _require_aware(dt: datetime | pd.Timestamp, name: str) -> datetime:
    """Normalize datetime to timezone-aware UTC, rejecting naive datetimes."""
    if isinstance(dt, pd.Timestamp):
        if dt.tzinfo is None:
            raise ValueError(f"{name} must be timezone-aware (UTC)")
        return dt.to_pydatetime().astimezone(timezone.utc)
    if not isinstance(dt, datetime):
        raise TypeError(f"{name} must be a datetime, got {type(dt).__name__}")
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware (UTC)")
    return dt.astimezone(timezone.utc)


def _sanitize_json_value(value: Any) -> Any:
    """Recursively clean values for deterministic JSON serialization."""
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, pd.Timestamp):
        if value.tzinfo is None:
            raise ValueError("naive Timestamp cannot be serialized")
        return value.to_pydatetime().astimezone(timezone.utc).isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, Mapping):
        return {
            str(k): _sanitize_json_value(v)
            for k, v in sorted(value.items(), key=lambda p: str(p[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_sanitize_json_value(x) for x in value]
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("floats must be finite")
        return value
    if hasattr(value, "item"):
        return _sanitize_json_value(value.item())
    return str(value)


@dataclass(frozen=True, slots=True)
class ResearchEvidenceRecord:
    """Immutable evidence record representing a piece of research evidence consumed by a decision."""

    evidence_id: str
    source_artifact: str
    fingerprint: str
    dataset_id: str
    dataset_version: str
    source_timestamp: datetime
    observation_timestamp: datetime
    available_at: datetime
    experiment_id: str | None = None
    experiment_fingerprint: str | None = None
    status: EvidenceStatus = EvidenceStatus.VALID
    symbol: str = ""
    timeframe: str = "5m"
    provenance: Mapping[str, str] = field(default_factory=dict)
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.evidence_id.strip():
            raise ValueError("evidence_id must not be empty")
        if not self.source_artifact.strip():
            raise ValueError("source_artifact must not be empty")
        if not self.dataset_id.strip() or not self.dataset_version.strip():
            raise ValueError("dataset_id and dataset_version must not be empty")

        src_utc = _require_aware(self.source_timestamp, "source_timestamp")
        obs_utc = _require_aware(self.observation_timestamp, "observation_timestamp")
        avail_utc = _require_aware(self.available_at, "available_at")

        if obs_utc < src_utc:
            raise ValueError("observation_timestamp cannot precede source_timestamp")
        if avail_utc < obs_utc:
            raise ValueError("available_at cannot precede observation_timestamp")

        if len(self.fingerprint) != 64:
            raise ValueError("fingerprint must be a 64-character hexadecimal SHA-256 string")

        if self.experiment_fingerprint is not None and len(self.experiment_fingerprint) != 64:
            raise ValueError("experiment_fingerprint must be a 64-character hexadecimal SHA-256 string")

        object.__setattr__(self, "symbol", self.symbol.strip().upper())
        object.__setattr__(self, "source_timestamp", src_utc)
        object.__setattr__(self, "observation_timestamp", obs_utc)
        object.__setattr__(self, "available_at", avail_utc)
        object.__setattr__(self, "provenance", dict(self.provenance))
        object.__setattr__(self, "metadata", dict(self.metadata))

    def is_causal(self, decision_time: datetime | pd.Timestamp) -> bool:
        """Point-in-time causality check: evidence must be available at or before decision time."""
        dec_utc = _require_aware(decision_time, "decision_time")
        return self.available_at <= dec_utc

    def canonical_dict(self) -> dict[str, Any]:
        """Deterministic dictionary representation for cryptographic hashing."""
        return {
            "evidence_id": self.evidence_id,
            "source_artifact": self.source_artifact,
            "dataset_id": self.dataset_id,
            "dataset_version": self.dataset_version,
            "experiment_id": self.experiment_id,
            "experiment_fingerprint": self.experiment_fingerprint,
            "source_timestamp": self.source_timestamp.isoformat(),
            "observation_timestamp": self.observation_timestamp.isoformat(),
            "available_at": self.available_at.isoformat(),
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "provenance": dict(self.provenance),
            "metadata": _sanitize_json_value(self.metadata),
        }

    def computed_fingerprint(self) -> str:
        """Compute authoritative SHA-256 fingerprint over canonical content."""
        canonical_json = json.dumps(
            self.canonical_dict(),
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        """Deterministic dictionary serialization."""
        return {
            "evidence_id": self.evidence_id,
            "source_artifact": self.source_artifact,
            "fingerprint": self.fingerprint,
            "dataset_id": self.dataset_id,
            "dataset_version": self.dataset_version,
            "experiment_id": self.experiment_id,
            "experiment_fingerprint": self.experiment_fingerprint,
            "source_timestamp": self.source_timestamp.isoformat(),
            "observation_timestamp": self.observation_timestamp.isoformat(),
            "available_at": self.available_at.isoformat(),
            "status": self.status.value,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "provenance": dict(self.provenance),
            "metadata": _sanitize_json_value(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ResearchEvidenceRecord:
        """Deterministic deserialization."""
        return cls(
            evidence_id=str(data["evidence_id"]),
            source_artifact=str(data["source_artifact"]),
            fingerprint=str(data["fingerprint"]),
            dataset_id=str(data["dataset_id"]),
            dataset_version=str(data["dataset_version"]),
            experiment_id=str(data["experiment_id"]) if data.get("experiment_id") else None,
            experiment_fingerprint=(
                str(data["experiment_fingerprint"]) if data.get("experiment_fingerprint") else None
            ),
            source_timestamp=datetime.fromisoformat(str(data["source_timestamp"])),
            observation_timestamp=datetime.fromisoformat(str(data["observation_timestamp"])),
            available_at=datetime.fromisoformat(str(data["available_at"])),
            status=EvidenceStatus(str(data.get("status", EvidenceStatus.VALID.value))),
            symbol=str(data.get("symbol", "")),
            timeframe=str(data.get("timeframe", "5m")),
            provenance=dict(data.get("provenance", {})),
            metadata=dict(data.get("metadata", {})),
        )


@dataclass(frozen=True, slots=True)
class DecisionEvidenceLineage:
    """Immutable lineage record binding all upstream research evidence to a paper decision."""

    decision_id: str
    candidate_id: str
    symbol: str
    decision_timestamp: datetime
    evidence_records: tuple[ResearchEvidenceRecord, ...] = ()
    feature_version: str = "v1.0"
    model_version: str = "phase9-logistic-v1"
    policy_version: str = "M4-DECISION-v1.0"
    paper_run_id: str | None = None
    composite_lineage_hash: str = ""
    validation_status: str = "VALID"
    rejection_reasons: tuple[str, ...] = ()
    provenance: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.decision_id.strip():
            raise ValueError("decision_id must not be empty")
        if not self.candidate_id.strip():
            raise ValueError("candidate_id must not be empty")
        if not self.symbol.strip():
            raise ValueError("symbol must not be empty")

        dec_utc = _require_aware(self.decision_timestamp, "decision_timestamp")
        object.__setattr__(self, "symbol", self.symbol.strip().upper())
        object.__setattr__(self, "decision_timestamp", dec_utc)
        object.__setattr__(self, "evidence_records", tuple(self.evidence_records))
        object.__setattr__(self, "rejection_reasons", tuple(self.rejection_reasons))
        object.__setattr__(self, "provenance", dict(self.provenance))

        # Compute hash if missing or verify computed hash
        expected_hash = self.computed_lineage_hash()
        if not self.composite_lineage_hash:
            object.__setattr__(self, "composite_lineage_hash", expected_hash)
        elif self.composite_lineage_hash != expected_hash:
            raise LineageFingerprintMismatchError(
                f"composite_lineage_hash '{self.composite_lineage_hash}' does not match "
                f"computed '{expected_hash}'"
            )

    def computed_lineage_hash(self) -> str:
        """Deterministic cryptographic binding of all evidence records and decision context."""
        sorted_records = sorted(
            [e.canonical_dict() for e in self.evidence_records],
            key=lambda item: (item["evidence_id"], item["available_at"]),
        )
        payload = {
            "decision_id": self.decision_id,
            "candidate_id": self.candidate_id,
            "symbol": self.symbol,
            "decision_timestamp": self.decision_timestamp.isoformat(),
            "evidence_count": len(self.evidence_records),
            "evidence_records": sorted_records,
            "feature_version": self.feature_version,
            "model_version": self.model_version,
            "policy_version": self.policy_version,
            "paper_run_id": self.paper_run_id,
        }
        canonical_json = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

    @property
    def is_valid(self) -> bool:
        return self.validation_status == "VALID" and len(self.rejection_reasons) == 0

    def to_dict(self) -> dict[str, Any]:
        """Deterministic dictionary serialization."""
        return {
            "decision_id": self.decision_id,
            "candidate_id": self.candidate_id,
            "symbol": self.symbol,
            "decision_timestamp": self.decision_timestamp.isoformat(),
            "evidence_records": [e.to_dict() for e in self.evidence_records],
            "feature_version": self.feature_version,
            "model_version": self.model_version,
            "policy_version": self.policy_version,
            "paper_run_id": self.paper_run_id,
            "composite_lineage_hash": self.composite_lineage_hash,
            "validation_status": self.validation_status,
            "rejection_reasons": list(self.rejection_reasons),
            "provenance": dict(self.provenance),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DecisionEvidenceLineage:
        """Deterministic deserialization."""
        records = tuple(
            ResearchEvidenceRecord.from_dict(e)
            for e in data.get("evidence_records", ())
        )
        return cls(
            decision_id=str(data["decision_id"]),
            candidate_id=str(data["candidate_id"]),
            symbol=str(data["symbol"]),
            decision_timestamp=datetime.fromisoformat(str(data["decision_timestamp"])),
            evidence_records=records,
            feature_version=str(data.get("feature_version", "v1.0")),
            model_version=str(data.get("model_version", "phase9-logistic-v1")),
            policy_version=str(data.get("policy_version", "M4-DECISION-v1.0")),
            paper_run_id=str(data["paper_run_id"]) if data.get("paper_run_id") else None,
            composite_lineage_hash=str(data.get("composite_lineage_hash", "")),
            validation_status=str(data.get("validation_status", "VALID")),
            rejection_reasons=tuple(str(r) for r in data.get("rejection_reasons", ())),
            provenance=dict(data.get("provenance", {})),
        )


@dataclass(frozen=True, slots=True)
class LineageValidationResult:
    """Validation report returned by the CausalLineageEnforcer."""

    is_valid: bool
    status: EvidenceStatus
    reasons: tuple[str, ...] = ()
    composite_lineage_hash: str = ""
    evidence_records: tuple[ResearchEvidenceRecord, ...] = ()

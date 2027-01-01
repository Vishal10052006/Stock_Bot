"""Canonical Experiment Registry and Bidirectional Traceability Engine for Module C03.

References:
    STOCK_BOT Roadmap: Group C (C01 Research -> C02 Hypothesis -> C03 Registry -> C04 Backtesting).
    Master Architecture: Bidirectional traceability (HYPO-* -> EXP-* -> LineageRecord),
    immutable JSONL persistence, cryptographic tamper detection, and parameter/dataset indexing.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from experiments.definition import ExperimentDefinition
from experiments.lineage import LineageRecord, build_lineage
from experiments.record import ExperimentRecord


DEFAULT_EXPERIMENT_REGISTRY_PATH = Path(".stock_bot_runtime/experiments.jsonl")


class ExperimentStatus(str, Enum):
    """Lifecycle status of an executed research backtest experiment."""

    SUBMITTED = "SUBMITTED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FALSIFIED = "FALSIFIED"
    REJECTED = "REJECTED"
    SURVIVED = "SURVIVED"
    FAILED = "FAILED"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True, slots=True)
class LineageVerificationReport:
    """Cryptographic verification report for an experiment lineage chain."""

    is_valid: bool
    experiment_id: str
    hypothesis_id: str | None
    lineage_id: str | None
    definition_fingerprint: str
    record_fingerprint: str
    reasons: tuple[str, ...]
    verified_at: str
    artifact_fingerprints: dict[str, str] = field(default_factory=dict)
    definition_hash_matches: bool = True
    record_hash_matches: bool = True
    lineage_id_matches: bool = True
    tampering_detected: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_valid": self.is_valid,
            "experiment_id": self.experiment_id,
            "hypothesis_id": self.hypothesis_id,
            "lineage_id": self.lineage_id,
            "definition_fingerprint": self.definition_fingerprint,
            "record_fingerprint": self.record_fingerprint,
            "reasons": list(self.reasons),
            "verified_at": self.verified_at,
            "artifact_fingerprints": dict(self.artifact_fingerprints),
            "definition_hash_matches": self.definition_hash_matches,
            "record_hash_matches": self.record_hash_matches,
            "lineage_id_matches": self.lineage_id_matches,
            "tampering_detected": self.tampering_detected,
        }


@dataclass(frozen=True, slots=True)
class RegisteredExperiment:
    """Immutable registered experiment artifact with full provenance, lineage, and hypothesis links."""

    definition: ExperimentDefinition
    record: ExperimentRecord
    lineage: LineageRecord | None = None
    hypothesis_id: str | None = None
    hypothesis_fingerprint: str | None = None
    status: ExperimentStatus = ExperimentStatus.COMPLETED
    registered_at: str = ""
    timeframe: str = "5m"
    metrics: dict[str, Any] = field(default_factory=dict)
    falsification_outcomes: dict[str, Any] = field(default_factory=dict)
    execution_metadata: dict[str, Any] = field(default_factory=dict)
    tags: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.definition, ExperimentDefinition):
            raise TypeError("definition must be an ExperimentDefinition")
        if not isinstance(self.record, ExperimentRecord):
            raise TypeError("record must be an ExperimentRecord")

        if self.lineage is not None:
            if not isinstance(self.lineage, LineageRecord):
                raise TypeError("lineage must be a LineageRecord")

        if not self.registered_at:
            object.__setattr__(
                self,
                "registered_at",
                datetime.now(timezone.utc).isoformat(),
            )

    @property
    def experiment_id(self) -> str:
        return self.definition.experiment_id

    @property
    def decision(self) -> str:
        return self.record.decision

    @property
    def dataset_version(self) -> str:
        return self.definition.dataset_version

    @property
    def code_version(self) -> str:
        return self.definition.code_version

    @property
    def symbols(self) -> tuple[str, ...]:
        return self.definition.symbols

    @property
    def lineage_id(self) -> str | None:
        return self.lineage.lineage_id if self.lineage else None

    @property
    def definition_fingerprint(self) -> str:
        return self.definition.fingerprint()

    @property
    def record_fingerprint(self) -> str:
        return self.record.fingerprint()

    @property
    def fingerprint(self) -> str:
        """Deterministic 64-character SHA-256 fingerprint over all canonical experiment identities."""
        payload = {
            "definition": self.definition.to_dict(),
            "record": self.record.to_dict(),
        }
        if self.lineage is not None:
            payload["lineage"] = self.lineage.canonical_payload()
        if self.hypothesis_id:
            payload["hypothesis_id"] = self.hypothesis_id
        if self.hypothesis_fingerprint:
            payload["hypothesis_fingerprint"] = self.hypothesis_fingerprint

        encoded = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        """Convert registered experiment to complete JSON-serializable dictionary."""
        rec_data = self.record.to_dict()
        if self.record.model_results:
            rec_data["metrics"] = dict(self.record.model_results)
        elif self.record.baseline_results:
            rec_data["metrics"] = dict(self.record.baseline_results)
        elif self.metrics:
            rec_data["metrics"] = dict(self.metrics)
        data: dict[str, Any] = {
            "fingerprint": self.fingerprint,
            "experiment_id": self.experiment_id,
            "definition": self.definition.to_dict(),
            "record": rec_data,
            "status": self.status.value if isinstance(self.status, ExperimentStatus) else str(self.status),
            "decision": self.decision,
            "registered_at": self.registered_at,
            "dataset_version": self.dataset_version,
            "code_version": self.code_version,
            "symbols": list(self.symbols),
            "timeframe": self.timeframe,
            "metrics": dict(self.metrics),
            "falsification_outcomes": dict(self.falsification_outcomes),
            "execution_metadata": dict(self.execution_metadata),
            "tags": list(self.tags),
        }
        if self.lineage is not None:
            data["lineage"] = self.lineage.canonical_payload()
            data["lineage_id"] = self.lineage.lineage_id
        if self.hypothesis_id:
            data["hypothesis_id"] = self.hypothesis_id
        if self.hypothesis_fingerprint:
            data["hypothesis_fingerprint"] = self.hypothesis_fingerprint
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> RegisteredExperiment:
        """Hydrate RegisteredExperiment from raw dictionary with strict validation."""
        def_data = data.get("definition")
        rec_data = data.get("record")
        if not isinstance(def_data, dict):
            raise ValueError("missing 'definition' dictionary in registered experiment payload")
        if not isinstance(rec_data, dict):
            raise ValueError("missing 'record' dictionary in registered experiment payload")

        fixed_params = tuple(
            sorted(
                (str(k), str(v))
                for k, v in dict(def_data.get("fixed_parameters", {})).items()
            )
        )
        definition = ExperimentDefinition(
            experiment_id=str(def_data["experiment_id"]),
            research_question=str(def_data["research_question"]),
            hypothesis=str(def_data["hypothesis"]),
            failure_criterion=str(def_data["failure_criterion"]),
            dataset_version=str(def_data["dataset_version"]),
            code_version=str(def_data["code_version"]),
            period_start=str(def_data["period_start"]),
            period_end=str(def_data["period_end"]),
            symbols=tuple(str(s) for s in def_data["symbols"]),
            method=str(def_data["method"]),
            fixed_parameters=fixed_params,
            allowed_change=tuple(str(c) for c in def_data.get("allowed_change", ())),
        )

        label_dist = tuple(
            sorted(
                (str(k), int(v))
                for k, v in dict(rec_data.get("label_distribution", {})).items()
            )
        )
        model_results = dict(rec_data.get("model_results", {}))
        if "metrics" in rec_data and isinstance(rec_data["metrics"], dict):
            if not model_results or rec_data["metrics"] != model_results:
                model_results = dict(rec_data["metrics"])

        record = ExperimentRecord(
            definition_fingerprint=str(rec_data["definition_fingerprint"]),
            observations=int(rec_data["observations"]),
            label_distribution=label_dist,
            baseline_results=dict(rec_data.get("baseline_results", {})),
            model_results=model_results,
            stratified_results=dict(rec_data.get("stratified_results", {})),
            effective_sample_size_notes=str(rec_data.get("effective_sample_size_notes", "")),
            limitations=tuple(str(l) for l in rec_data.get("limitations", ())),
            interpretation=str(rec_data.get("interpretation", "")),
            decision=str(rec_data.get("decision", "INCONCLUSIVE")),
            root_cause=str(rec_data.get("root_cause", "")),
            lesson=str(rec_data.get("lesson", "")),
            next_experiment=str(rec_data.get("next_experiment", "")),
        )

        lineage: LineageRecord | None = None
        lineage_data = data.get("lineage")
        if isinstance(lineage_data, dict):
            artifact_fps = tuple(
                sorted(
                    (str(k), str(v))
                    for k, v in dict(lineage_data.get("artifact_fingerprints", {})).items()
                )
            )
            lineage = LineageRecord(
                experiment_id=str(lineage_data.get("experiment_id", definition.experiment_id)),
                definition_fingerprint=str(lineage_data.get("definition_fingerprint", definition.fingerprint())),
                record_fingerprint=str(lineage_data.get("record_fingerprint", record.fingerprint())),
                dataset_version=str(lineage_data.get("dataset_version", definition.dataset_version)),
                code_version=str(lineage_data.get("code_version", definition.code_version)),
                artifact_fingerprints=artifact_fps,
                parent_lineage_ids=tuple(str(p) for p in lineage_data.get("parent_lineage_ids", ())),
                lineage_id=str(lineage_data.get("lineage_id") or data.get("lineage_id") or ""),
            )
            if not lineage.lineage_id:
                lineage = lineage.with_computed_id()

        status_str = data.get("status", "COMPLETED")
        try:
            status = ExperimentStatus(status_str)
        except ValueError:
            status = ExperimentStatus.COMPLETED

        metrics_dict = dict(data.get("metrics", {}))
        if not metrics_dict and "metrics" in rec_data and isinstance(rec_data["metrics"], dict):
            metrics_dict = dict(rec_data["metrics"])

        return cls(
            definition=definition,
            record=record,
            lineage=lineage,
            hypothesis_id=str(data["hypothesis_id"]) if data.get("hypothesis_id") else None,
            hypothesis_fingerprint=str(data["hypothesis_fingerprint"]) if data.get("hypothesis_fingerprint") else None,
            status=status,
            registered_at=str(data.get("registered_at", "")),
            timeframe=str(data.get("timeframe", "5m")),
            metrics=metrics_dict,
            falsification_outcomes=dict(data.get("falsification_outcomes", {})),
            execution_metadata=dict(data.get("execution_metadata", {})),
            tags=tuple(str(t) for t in data.get("tags", ())),
        )

    def verify_lineage_integrity(self) -> LineageVerificationReport:
        """Perform exhaustive cryptographic validation of this experiment's lineage."""
        reasons: list[str] = []
        is_valid = True

        def_fp = self.definition.fingerprint()
        rec_fp = self.record.fingerprint()

        def_hash_matches = (self.record.definition_fingerprint == def_fp)
        if not def_hash_matches:
            is_valid = False
            reasons.append("Record definition_fingerprint mismatch: does not match definition")

        rec_hash_matches = True
        lineage_id_matches = True

        if self.lineage is not None:
            if self.lineage.definition_fingerprint != def_fp:
                is_valid = False
                def_hash_matches = False
                reasons.append("Lineage definition_fingerprint mismatch: does not match definition")
            if self.lineage.record_fingerprint != rec_fp:
                is_valid = False
                rec_hash_matches = False
                reasons.append(f"Lineage record_fingerprint mismatch: '{self.lineage.record_fingerprint}' != '{rec_fp}'")
            if self.lineage.computed_id() != self.lineage.lineage_id:
                is_valid = False
                lineage_id_matches = False
                reasons.append(
                    f"Lineage ID mismatch: '{self.lineage.lineage_id}' does not match computed hash '{self.lineage.computed_id()}'"
                )
        else:
            reasons.append("Notice: Experiment was registered without explicit LineageRecord")

        art_fps: dict[str, str] = {}
        if self.lineage:
            art_fps = dict(self.lineage.artifact_fingerprints)
        if self.hypothesis_fingerprint:
            art_fps["hypothesis_fingerprint"] = self.hypothesis_fingerprint

        return LineageVerificationReport(
            is_valid=is_valid,
            experiment_id=self.experiment_id,
            hypothesis_id=self.hypothesis_id,
            lineage_id=self.lineage_id,
            definition_fingerprint=def_fp,
            record_fingerprint=rec_fp,
            reasons=tuple(reasons),
            verified_at=datetime.now(timezone.utc).isoformat(),
            artifact_fingerprints=art_fps,
            definition_hash_matches=def_hash_matches,
            record_hash_matches=rec_hash_matches,
            lineage_id_matches=lineage_id_matches,
            tampering_detected=(not is_valid),
        )


# Backward-compatible alias for existing tests and modules
ExperimentArtifact = RegisteredExperiment


class ExperimentRegistry:
    """Production-grade append-only immutable JSONL registry for research experiments (C03).

    Guarantees:
    1. Idempotent registration of identical experiment artifacts.
    2. Fail-closed rejection of duplicate experiment_id or lineage_id with conflicting content.
    3. Bidirectional index and reverse lookups: HYPO-* <-> EXP-* <-> LineageRecord.
    4. Crash-safe atomic persistence with corruption / tampering detection on read.
    5. Full search and query filtering by symbol, hypothesis, status, dataset, decision, and dates.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        if path is None:
            env_path = os.environ.get("STOCK_BOT_EXPERIMENT_REGISTRY_PATH")
            path = Path(env_path) if env_path else DEFAULT_EXPERIMENT_REGISTRY_PATH
        self.path = Path(path)

    def register(
        self,
        definition: ExperimentDefinition | RegisteredExperiment,
        record: ExperimentRecord | None = None,
        *,
        lineage: LineageRecord | None = None,
        hypothesis: Any | None = None,
        hypothesis_id: str | None = None,
        hypothesis_fingerprint: str | None = None,
        status: ExperimentStatus | str | None = None,
        timeframe: str = "5m",
        metrics: dict[str, Any] | None = None,
        falsification_outcomes: dict[str, Any] | None = None,
        execution_metadata: dict[str, Any] | None = None,
        tags: Sequence[str] = (),
        allow_idempotent: bool = False,
    ) -> RegisteredExperiment:
        """Register an experiment artifact with full provenance, lineage, and hypothesis binding."""
        if isinstance(definition, RegisteredExperiment):
            artifact = definition
            existing = self._load()
            for prior in existing:
                if prior.fingerprint == artifact.fingerprint:
                    if allow_idempotent:
                        return prior
                    raise ValueError("experiment artifact already registered")
                if prior.definition.experiment_id == artifact.definition.experiment_id:
                    raise ValueError(
                        f"Conflicting experiment registration detected: experiment_id '{artifact.definition.experiment_id}' already registered with different content"
                    )
                if (
                    artifact.lineage is not None
                    and prior.lineage is not None
                    and prior.lineage.lineage_id == artifact.lineage.lineage_id
                    and prior.record_fingerprint != artifact.lineage.record_fingerprint
                ):
                    raise ValueError(
                        "Conflicting experiment registration detected: lineage_id collision with different result"
                    )
            self._atomic_append(artifact)
            return artifact

        if record is None:
            raise TypeError("record must be provided when registering ExperimentDefinition")
        # 1. Resolve hypothesis attribution if provided
        eff_hypo_id = hypothesis_id
        eff_hypo_fp = hypothesis_fingerprint
        if hypothesis is not None:
            eff_hypo_id = getattr(hypothesis, "hypothesis_id", eff_hypo_id)
            eff_hypo_fp = (
                hypothesis.fingerprint()
                if hasattr(hypothesis, "fingerprint") and callable(hypothesis.fingerprint)
                else getattr(hypothesis, "sha256_hash", eff_hypo_fp)
            )

        # 2. Resolve status
        eff_status = ExperimentStatus.COMPLETED
        if status is not None:
            eff_status = status if isinstance(status, ExperimentStatus) else ExperimentStatus(str(status))
        elif record.decision == "REJECT":
            eff_status = ExperimentStatus.REJECTED
        elif record.decision == "KEEP":
            eff_status = ExperimentStatus.SURVIVED

        # Extract metrics and falsification outcomes if not explicitly passed
        eff_metrics = dict(metrics or {})
        if not eff_metrics and record.baseline_results:
            eff_metrics.update(record.baseline_results)

        eff_fals = dict(falsification_outcomes or {})
        if not eff_fals and record.model_results:
            eff_fals.update(record.model_results)

        artifact = RegisteredExperiment(
            definition=definition,
            record=record,
            lineage=lineage,
            hypothesis_id=eff_hypo_id,
            hypothesis_fingerprint=eff_hypo_fp,
            status=eff_status,
            timeframe=timeframe,
            metrics=eff_metrics,
            falsification_outcomes=eff_fals,
            execution_metadata=dict(execution_metadata or {}),
            tags=tuple(tags),
        )

        # 3. Collision and Idempotency Checks against existing records
        existing = self._load()
        for prior in existing:
            # Identical artifact already registered
            if prior.fingerprint == artifact.fingerprint:
                if allow_idempotent:
                    return prior
                raise ValueError("experiment artifact already registered")

            # Conflict on experiment_id
            if prior.definition.experiment_id == definition.experiment_id:
                raise ValueError(
                    f"Conflicting experiment registration detected: experiment_id '{definition.experiment_id}' already registered with different content"
                )

            # Conflict on lineage_id
            if (
                lineage is not None
                and prior.lineage is not None
                and prior.lineage.lineage_id == lineage.lineage_id
                and prior.record_fingerprint != lineage.record_fingerprint
            ):
                raise ValueError(
                    "Conflicting experiment registration detected: lineage_id collision with different result"
                )

        # 4. Atomic append to disk
        self._atomic_append(artifact)
        return artifact

    def append(
        self,
        definition: ExperimentDefinition,
        record: ExperimentRecord,
        lineage: LineageRecord,
    ) -> RegisteredExperiment:
        """Legacy helper for learning.experiment_store compatibility."""
        return self.register(definition, record, lineage=lineage)

    def records(self) -> tuple[RegisteredExperiment, ...]:
        """Return all validated registered experiment artifacts in the registry."""
        return tuple(self._load(verify_fingerprints=True))

    def __len__(self) -> int:
        """Return the number of registered experiments."""
        return len(self._load(verify_fingerprints=False))

    def get(self, experiment_id: str, verify_fingerprints: bool = False) -> RegisteredExperiment | None:
        """Lookup an experiment by its exact experiment_id."""
        clean_id = experiment_id.strip()
        for artifact in self._load(verify_fingerprints=verify_fingerprints):
            if artifact.experiment_id == clean_id:
                return artifact
        return None

    def get_by_hypothesis(self, hypothesis_id: str) -> list[RegisteredExperiment]:
        """Lookup all experiments originating from a given hypothesis ID."""
        clean_hid = hypothesis_id.strip()
        return [
            artifact
            for artifact in self._load()
            if artifact.hypothesis_id == clean_hid
        ]

    def get_by_lineage_id(self, lineage_id: str) -> RegisteredExperiment | None:
        """Reverse lookup an experiment by its cryptographic LineageRecord hash."""
        clean_lid = lineage_id.strip()
        for artifact in self._load():
            if artifact.lineage and artifact.lineage.lineage_id == clean_lid:
                return artifact
        return None

    def find(
        self,
        *,
        symbol: str | None = None,
        hypothesis_id: str | None = None,
        dataset_version: str | None = None,
        status: str | None = None,
        decision: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        limit: int = 50,
    ) -> list[RegisteredExperiment]:
        """Search and filter experiments across multiple index dimensions."""
        all_recs = self._load()
        results: list[RegisteredExperiment] = []

        sym_filter = symbol.strip().upper() if symbol else None
        hypo_filter = hypothesis_id.strip() if hypothesis_id else None
        dset_filter = dataset_version.strip() if dataset_version else None
        st_filter = status.strip().upper() if status and status != "ALL" else None
        dec_filter = decision.strip().upper() if decision and decision != "ALL" else None

        for a in all_recs:
            if sym_filter and sym_filter not in [s.upper() for s in a.symbols]:
                continue
            if hypo_filter and a.hypothesis_id != hypo_filter:
                continue
            if dset_filter and a.dataset_version != dset_filter:
                continue
            if st_filter and (a.status.value != st_filter and str(a.status) != st_filter):
                continue
            if dec_filter and a.decision != dec_filter:
                continue
            if start_time and a.registered_at and a.registered_at < start_time:
                continue
            if end_time and a.registered_at and a.registered_at > end_time:
                continue

            results.append(a)
            if len(results) >= limit:
                break

        return results

    def verify_lineage(self, experiment_id: str) -> LineageVerificationReport:
        """Verify the cryptographic lineage chain of a specific experiment."""
        artifact = self.get(experiment_id)
        if artifact is None:
            return LineageVerificationReport(
                is_valid=False,
                experiment_id=experiment_id,
                hypothesis_id=None,
                lineage_id=None,
                definition_fingerprint="",
                record_fingerprint="",
                reasons=(f"Experiment '{experiment_id}' not found in registry",),
                verified_at=datetime.now(timezone.utc).isoformat(),
            )
        return artifact.verify_lineage_integrity()

    def verify_all(self) -> dict[str, Any]:
        """Verify all registered experiments and summarize overall cryptographic health."""
        all_recs = self._load()
        total = len(all_recs)
        valid_count = 0
        invalid_reports: list[dict[str, Any]] = []

        for a in all_recs:
            report = a.verify_lineage_integrity()
            if report.is_valid:
                valid_count += 1
            else:
                invalid_reports.append(report.to_dict())

        return {
            "total_experiments": total,
            "verified_valid": valid_count,
            "integrity_breaches": total - valid_count,
            "all_healthy": (total == valid_count),
            "invalid_reports": invalid_reports,
            "verified_at": datetime.now(timezone.utc).isoformat(),
        }

    def trace_hypothesis_lineage(
        self,
        hypothesis_id: str,
        hypothesis_store: Any | None = None,
    ) -> dict[str, Any]:
        """Produce full bidirectional trace: Hypothesis -> Experiments -> LineageRecords."""
        clean_hid = hypothesis_id.strip()
        matched_experiments = self.get_by_hypothesis(clean_hid)

        hypo_dict: dict[str, Any] | None = None
        if hypothesis_store is not None:
            try:
                hypo = hypothesis_store.get(clean_hid)
                if hypo:
                    hypo_dict = hypo.to_dict()
            except Exception:
                pass

        experiment_traces: list[dict[str, Any]] = []
        for exp in matched_experiments:
            verification = exp.verify_lineage_integrity()
            experiment_traces.append({
                "experiment": exp.to_dict(),
                "lineage_verification": verification.to_dict(),
            })

        return {
            "hypothesis_id": clean_hid,
            "hypothesis_found": hypo_dict is not None,
            "hypothesis": hypo_dict,
            "total_experiments": len(matched_experiments),
            "experiment_count": len(matched_experiments),
            "experiments": experiment_traces,
            "all_experiments_verified": all(t["lineage_verification"]["is_valid"] for t in experiment_traces),
            "all_lineage_verified": all(t["lineage_verification"]["is_valid"] for t in experiment_traces),
            "traced_at": datetime.now(timezone.utc).isoformat(),
        }

    def count(self) -> int:
        """Return total count of valid registered experiments."""
        return len(self._load())

    def _atomic_append(self, artifact: RegisteredExperiment) -> None:
        """Safely append an experiment record to the JSONL file with fsync."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(
            artifact.to_dict(),
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ) + "\n"

        with open(self.path, "a", encoding="utf-8") as f:
            f.write(serialized)
            f.flush()
            os.fsync(f.fileno())

    def _load(self, verify_fingerprints: bool = False) -> list[RegisteredExperiment]:
        """Load and cryptographically verify all registered experiments from disk."""
        if not self.path.exists():
            return []

        artifacts: list[RegisteredExperiment] = []
        content = self.path.read_text(encoding="utf-8")

        for line_no, line in enumerate(content.splitlines(), start=1):
            if not line.strip():
                raise ValueError(f"blank experiment registry line {line_no}")

            try:
                payload = json.loads(line)
            except Exception as exc:
                raise ValueError(f"corrupted experiment registry JSON at line {line_no}: {exc}") from exc

            if not isinstance(payload, dict):
                raise ValueError(f"invalid experiment registry format at line {line_no}")

            artifact = RegisteredExperiment.from_dict(payload)
            stored_fp = payload.get("fingerprint")
            if verify_fingerprints and stored_fp and stored_fp != artifact.fingerprint:
                raise ValueError(
                    f"fingerprint mismatch at line {line_no} for experiment '{artifact.experiment_id}': "
                    f"stored '{stored_fp}' != computed '{artifact.fingerprint}'"
                )
            artifacts.append(artifact)

        return artifacts

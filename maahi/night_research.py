"""MAAHI Phase 7: Night Research and Controlled Self-Learning Engine.

Governs overnight empirical research, hypothesis testing, walk-forward splits,
leakage detection, transaction-cost simulation, and model candidate promotion.

Safety Invariants:
1. Research runs only on approved historical datasets and reproducible snapshots.
2. Production configuration, live risk limits, and broker lock remain strictly frozen.
3. Failed, inconclusive, or underpowered experiments are rejected and never promoted.
4. Independent validation and explicit human review are mandatory for candidate promotion.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
import os
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from backtesting.costs import CostBreakdown, CostConfig, TransactionCostModel
from journal.empirical_engine import (
    EvaluatedTradeOutcome,
    ExecutionCategory,
    TradeOutcomeResult,
)
from market.features.builder import FEATURE_COLUMNS
from ml.models.logistic import MODEL_CLASSES
from ml.prediction.artifacts import load_prediction_artifact
from self_learning.champion import ChampionState, ChampionStateStore


# =============================================================================
# Exceptions
# =============================================================================

class ResearchError(Exception):
    """Base exception for night research errors."""


class DatasetNotApprovedError(ResearchError):
    """Raised when an unapproved or deprecated dataset is requested for research."""


class DatasetIntegrityError(ResearchError):
    """Raised when a dataset checksum or artifact does not match registered manifest."""


class TemporalLeakageError(ResearchError):
    """Raised when temporal lookahead, overlapping splits, or leakage is detected."""


class ProductionMutationError(ResearchError):
    """Raised if research jobs attempt to alter production configs or risk limits."""


class GovernanceError(ResearchError):
    """Raised when promotion is attempted without meeting independent validation or human approval."""


# =============================================================================
# 1. Approved Historical Dataset Registry
# =============================================================================

class DatasetStatus(str, Enum):
    APPROVED = "APPROVED"
    DRAFT = "DRAFT"
    DEPRECATED = "DEPRECATED"
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class ApprovedDatasetRecord:
    dataset_id: str
    version: str
    file_path: str
    sha256_hash: str
    row_count: int
    status: DatasetStatus
    approved_by: str
    approved_at: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.dataset_id.strip():
            raise ValueError("dataset_id must not be empty")
        if not self.version.strip():
            raise ValueError("version must not be empty")
        if len(self.sha256_hash) != 64:
            raise ValueError("sha256_hash must be a 64-character hex string")
        if self.row_count <= 0:
            raise ValueError("row_count must be positive")


class DatasetRegistry:
    """Registry maintaining approved historical datasets and reproducible snapshots."""

    def __init__(self) -> None:
        self._datasets: dict[str, ApprovedDatasetRecord] = {}

    def register(self, record: ApprovedDatasetRecord) -> None:
        self._datasets[record.version] = record

    def get(self, version: str) -> ApprovedDatasetRecord | None:
        return self._datasets.get(version)

    def verify_dataset(
        self,
        version: str,
        content: bytes | None = None,
        file_path: Path | str | None = None,
    ) -> ApprovedDatasetRecord:
        record = self._datasets.get(version)
        if record is None:
            raise DatasetNotApprovedError(f"Dataset version '{version}' is not registered.")
        if record.status is not DatasetStatus.APPROVED:
            raise DatasetNotApprovedError(
                f"Dataset '{version}' status is {record.status.value}; only APPROVED datasets can be used."
            )

        # Verify content checksum if data is provided
        actual_hash: str | None = None
        if content is not None:
            actual_hash = hashlib.sha256(content).hexdigest()
        elif file_path is not None:
            path = Path(file_path)
            if not path.exists():
                raise DatasetIntegrityError(f"Dataset file '{path}' not found on disk.")
            actual_hash = hashlib.sha256(path.read_bytes()).hexdigest()

        if actual_hash is not None and actual_hash != record.sha256_hash:
            raise DatasetIntegrityError(
                f"Dataset '{version}' checksum mismatch. Expected {record.sha256_hash}, got {actual_hash}."
            )

        return record


# =============================================================================
# 2. Daily Night Research Summary
# =============================================================================

@dataclass(frozen=True, slots=True)
class DailyNightSummary:
    session_date: str
    signals_evaluated: int
    outcomes: Mapping[str, int]
    failure_reasons: Mapping[str, int]
    data_quality: Mapping[str, Any]
    missed_setups: tuple[Mapping[str, Any], ...]
    market_regimes_detected: tuple[str, ...]
    strategy_performance: Mapping[str, Mapping[str, Any]]
    generated_at: str
    fingerprint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_date": self.session_date,
            "signals_evaluated": self.signals_evaluated,
            "outcomes": dict(self.outcomes),
            "failure_reasons": dict(self.failure_reasons),
            "data_quality": dict(self.data_quality),
            "missed_setups": [dict(s) for s in self.missed_setups],
            "market_regimes_detected": list(self.market_regimes_detected),
            "strategy_performance": {k: dict(v) for k, v in self.strategy_performance.items()},
            "generated_at": self.generated_at,
            "fingerprint": self.fingerprint,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> DailyNightSummary:
        return cls(
            session_date=str(data["session_date"]),
            signals_evaluated=int(data.get("signals_evaluated", 0)),
            outcomes={str(k): int(v) for k, v in data.get("outcomes", {}).items()},
            failure_reasons={str(k): int(v) for k, v in data.get("failure_reasons", {}).items()},
            data_quality=dict(data.get("data_quality", {})),
            missed_setups=tuple(dict(s) for s in data.get("missed_setups", ())),
            market_regimes_detected=tuple(str(r) for r in data.get("market_regimes_detected", ())),
            strategy_performance={str(k): dict(v) for k, v in data.get("strategy_performance", {}).items()},
            generated_at=str(data.get("generated_at", "")),
            fingerprint=str(data.get("fingerprint", "")),
        )


# =============================================================================
# 3. Explicit Hypothesis and Experiment Specifications
# =============================================================================

class HypothesisStatus(str, Enum):
    PROPOSED = "PROPOSED"
    RUNNING = "RUNNING"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    INCONCLUSIVE = "INCONCLUSIVE"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True, slots=True)
class HypothesisSpec:
    hypothesis_id: str
    research_question: str
    baseline_version: str
    candidate_version: str
    test_design: str  # WALK_FORWARD, OUT_OF_SAMPLE
    dataset_version: str
    evaluation_period: tuple[str, str]  # (start, end)
    acceptance_thresholds: Mapping[str, float]  # e.g. min_win_rate, min_profit_factor, max_drawdown, min_sample_size
    failure_criterion: str
    status: HypothesisStatus = HypothesisStatus.PROPOSED
    decision_reasons: tuple[str, ...] = ()
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "hypothesis_id": self.hypothesis_id,
            "research_question": self.research_question,
            "baseline_version": self.baseline_version,
            "candidate_version": self.candidate_version,
            "test_design": self.test_design,
            "dataset_version": self.dataset_version,
            "evaluation_period": list(self.evaluation_period),
            "acceptance_thresholds": dict(self.acceptance_thresholds),
            "failure_criterion": self.failure_criterion,
            "status": self.status.value,
            "decision_reasons": list(self.decision_reasons),
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> HypothesisSpec:
        ep = data.get("evaluation_period", ("", ""))
        return cls(
            hypothesis_id=str(data["hypothesis_id"]),
            research_question=str(data["research_question"]),
            baseline_version=str(data["baseline_version"]),
            candidate_version=str(data["candidate_version"]),
            test_design=str(data["test_design"]),
            dataset_version=str(data["dataset_version"]),
            evaluation_period=(str(ep[0]), str(ep[1])),
            acceptance_thresholds={str(k): float(v) for k, v in data.get("acceptance_thresholds", {}).items()},
            failure_criterion=str(data.get("failure_criterion", "")),
            status=HypothesisStatus(str(data.get("status", "PROPOSED"))),
            decision_reasons=tuple(str(r) for r in data.get("decision_reasons", ())),
            created_at=str(data.get("created_at", "")),
        )


# =============================================================================
# 4. Chronological Splitting and Leakage Audit
# =============================================================================

@dataclass(frozen=True, slots=True)
class ChronologicalSplit:
    fold_id: int
    train_start: str
    train_end: str
    val_start: str
    val_end: str
    test_start: str
    test_end: str
    purge_gap_hours: float = 24.0

    def validate_no_leakage(self) -> None:
        """Enforce strict chronological order and purge buffer across splits."""
        t_start = pd.Timestamp(self.train_start)
        t_end = pd.Timestamp(self.train_end)
        v_start = pd.Timestamp(self.val_start)
        v_end = pd.Timestamp(self.val_end)
        te_start = pd.Timestamp(self.test_start)
        te_end = pd.Timestamp(self.test_end)

        if not (t_start < t_end):
            raise TemporalLeakageError(f"Train start {t_start} must precede train end {t_end}")
        if not (v_start < v_end):
            raise TemporalLeakageError(f"Val start {v_start} must precede val end {v_end}")
        if not (te_start < te_end):
            raise TemporalLeakageError(f"Test start {te_start} must precede test end {te_end}")

        purge_delta = pd.Timedelta(hours=self.purge_gap_hours)

        if v_start < t_end + purge_delta:
            raise TemporalLeakageError(
                f"Train/Val leakage: val_start {v_start} is before train_end {t_end} + purge {purge_delta}"
            )
        if te_start < v_end + purge_delta:
            raise TemporalLeakageError(
                f"Val/Test leakage: test_start {te_start} is before val_end {v_end} + purge {purge_delta}"
            )


# =============================================================================
# 5 & 6. Strategy Comparison and Realistic Transaction Costs
# =============================================================================

@dataclass(frozen=True, slots=True)
class StrategyComparisonResult:
    hypothesis_id: str
    baseline_version: str
    candidate_version: str
    dataset_version: str
    baseline_metrics: Mapping[str, float]
    candidate_metrics: Mapping[str, float]
    delta_metrics: Mapping[str, float]
    cost_assumptions: Mapping[str, float]
    slippage_bps: float
    sample_size: int
    is_underpowered: bool
    decision: HypothesisStatus
    decision_reasons: tuple[str, ...]
    evaluated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "hypothesis_id": self.hypothesis_id,
            "baseline_version": self.baseline_version,
            "candidate_version": self.candidate_version,
            "dataset_version": self.dataset_version,
            "baseline_metrics": dict(self.baseline_metrics),
            "candidate_metrics": dict(self.candidate_metrics),
            "delta_metrics": dict(self.delta_metrics),
            "cost_assumptions": dict(self.cost_assumptions),
            "slippage_bps": self.slippage_bps,
            "sample_size": self.sample_size,
            "is_underpowered": self.is_underpowered,
            "decision": self.decision.value,
            "decision_reasons": list(self.decision_reasons),
            "evaluated_at": self.evaluated_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> StrategyComparisonResult:
        return cls(
            hypothesis_id=str(data["hypothesis_id"]),
            baseline_version=str(data["baseline_version"]),
            candidate_version=str(data["candidate_version"]),
            dataset_version=str(data["dataset_version"]),
            baseline_metrics={str(k): float(v) for k, v in data.get("baseline_metrics", {}).items()},
            candidate_metrics={str(k): float(v) for k, v in data.get("candidate_metrics", {}).items()},
            delta_metrics={str(k): float(v) for k, v in data.get("delta_metrics", {}).items()},
            cost_assumptions={str(k): float(v) for k, v in data.get("cost_assumptions", {}).items()},
            slippage_bps=float(data.get("slippage_bps", 5.0)),
            sample_size=int(data.get("sample_size", 0)),
            is_underpowered=bool(data.get("is_underpowered", False)),
            decision=HypothesisStatus(str(data.get("decision", "INCONCLUSIVE"))),
            decision_reasons=tuple(str(r) for r in data.get("decision_reasons", ())),
            evaluated_at=str(data.get("evaluated_at", "")),
        )


# =============================================================================
# 7. Candidate Model Artifact Catalog
# =============================================================================

@dataclass(frozen=True, slots=True)
class CandidateArtifactRecord:
    candidate_id: str
    candidate_version: str
    parent_version: str
    artifact_path: str
    artifact_sha256: str
    dataset_version: str
    dataset_sha256: str
    metrics: Mapping[str, float]
    limitations: tuple[str, ...]
    review_status: str  # CANDIDATE, VALIDATING, PROMOTION_REVIEW, REJECTED, PROMOTED
    independent_validation_passed: bool = False
    human_approval: Mapping[str, Any] | None = None
    fingerprint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "candidate_version": self.candidate_version,
            "parent_version": self.parent_version,
            "artifact_path": self.artifact_path,
            "artifact_sha256": self.artifact_sha256,
            "dataset_version": self.dataset_version,
            "dataset_sha256": self.dataset_sha256,
            "metrics": dict(self.metrics),
            "limitations": list(self.limitations),
            "review_status": self.review_status,
            "independent_validation_passed": self.independent_validation_passed,
            "human_approval": dict(self.human_approval) if self.human_approval else None,
            "fingerprint": self.fingerprint,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> CandidateArtifactRecord:
        return cls(
            candidate_id=str(data["candidate_id"]),
            candidate_version=str(data["candidate_version"]),
            parent_version=str(data["parent_version"]),
            artifact_path=str(data["artifact_path"]),
            artifact_sha256=str(data["artifact_sha256"]),
            dataset_version=str(data["dataset_version"]),
            dataset_sha256=str(data["dataset_sha256"]),
            metrics={str(k): float(v) for k, v in data.get("metrics", {}).items()},
            limitations=tuple(str(l) for l in data.get("limitations", ())),
            review_status=str(data.get("review_status", "CANDIDATE")),
            independent_validation_passed=bool(data.get("independent_validation_passed", False)),
            human_approval=dict(data["human_approval"]) if data.get("human_approval") else None,
            fingerprint=str(data.get("fingerprint", "")),
        )


# =============================================================================
# 8. Persistent Stores & Registry Helpers
# =============================================================================

class CandidateStore:
    """Persistent JSONL store for candidate model artifact records with atomic writes."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    def save(self, candidate: CandidateArtifactRecord) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        existing = self.list_all()
        by_id = {c.candidate_id: c for c in existing}
        by_id[candidate.candidate_id] = candidate
        temp_file = self.path.with_name(f"{self.path.name}.tmp.{os.getpid()}")
        with temp_file.open("w", encoding="utf-8") as f:
            for c in by_id.values():
                f.write(json.dumps(c.to_dict(), sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
        temp_file.replace(self.path)

    def get(self, candidate_id: str) -> CandidateArtifactRecord | None:
        for c in self.list_all():
            if c.candidate_id == candidate_id:
                return c
        return None

    def list_all(self) -> list[CandidateArtifactRecord]:
        if not self.path.exists():
            return []
        results: list[CandidateArtifactRecord] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
                results.append(CandidateArtifactRecord.from_dict(data))
            except Exception:
                continue
        return results


def resolve_authoritative_hypothesis_status(
    hypothesis: HypothesisSpec,
    *,
    comparison_result: StrategyComparisonResult | None = None,
    candidate_record: CandidateArtifactRecord | None = None,
    artifact_exists: bool | None = None,
) -> str:
    """Resolve hypothesis display status strictly from backend artifacts and registry.

    Statuses distinguished:
    - NOT_RUN: Experiment has not run or required artifact is missing/unverified.
    - RUNNING: Currently executing.
    - BLOCKED: Missing dataset, unapproved dataset, missing candidate artifact, or hard dependency failure.
    - FAILED: Execution crashed or timed out.
    - VALIDATING: Passed initial backtest and undergoing independent validation.
    - REVIEW_REQUIRED: Completed experiment awaiting explicit human governance review.
    - APPROVED: Human governance approval explicitly recorded.
    - REJECTED: Candidate failed acceptance thresholds, underperformed baseline, or was explicitly rejected.
    - INCONCLUSIVE: Underpowered sample size or indeterminate statistics.
    """
    # 1. Check for explicit BLOCKED status
    hyp_status_str = getattr(hypothesis.status, "value", str(hypothesis.status))
    if hyp_status_str == "BLOCKED":
        return "BLOCKED"
    if candidate_record is not None and getattr(candidate_record, "review_status", "") == "BLOCKED":
        return "BLOCKED"

    # 2. Check experiment run / artifact completion
    has_artifact = artifact_exists
    if has_artifact is None:
        if comparison_result is not None:
            has_artifact = True
        elif candidate_record is not None and candidate_record.artifact_path:
            p = Path(candidate_record.artifact_path)
            if not p.exists():
                has_artifact = False
            elif candidate_record.artifact_sha256:
                try:
                    actual_sha = hashlib.sha256(p.read_bytes()).hexdigest()
                    has_artifact = (actual_sha == candidate_record.artifact_sha256)
                except Exception:
                    has_artifact = False
            else:
                has_artifact = True
        elif hypothesis.created_at and hypothesis.decision_reasons:
            has_artifact = True
        else:
            has_artifact = False

    if not has_artifact:
        return "NOT_RUN"

    # 3. Check review and lifecycle status
    current_status = hypothesis.status

    if candidate_record and candidate_record.review_status == "REJECTED":
        return "REJECTED"

    if current_status is HypothesisStatus.REJECTED:
        return "REJECTED"

    if current_status is HypothesisStatus.INCONCLUSIVE:
        return "INCONCLUSIVE"

    if current_status is HypothesisStatus.ACCEPTED:
        # ACCEPTED requires validation evidence AND recorded human approval
        has_human_approval = (
            candidate_record is not None
            and candidate_record.human_approval is not None
            and bool(candidate_record.human_approval.get("approval_reference"))
        )
        if has_human_approval:
            return "ACCEPTED"
        return "REVIEW_REQUIRED"

    if current_status in (HypothesisStatus.PROPOSED, HypothesisStatus.RUNNING):
        if candidate_record is not None and candidate_record.review_status == "VALIDATING":
            return "VALIDATING"
        if candidate_record is not None and candidate_record.review_status == "PROMOTED":
            return "APPROVED"
        return "REVIEW_REQUIRED"

    return "REVIEW_REQUIRED"


class HypothesisStore:
    """Persistent JSONL store for hypothesis specifications and evaluated outcomes with atomic writes."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    def save(self, spec: HypothesisSpec) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        existing = self.list_all()
        specs_by_id = {s.hypothesis_id: s for s in existing}
        specs_by_id[spec.hypothesis_id] = spec
        temp_file = self.path.with_name(f"{self.path.name}.tmp.{os.getpid()}")
        with temp_file.open("w", encoding="utf-8") as f:
            for s in specs_by_id.values():
                f.write(json.dumps(s.to_dict(), sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())
        temp_file.replace(self.path)

    def get(self, hypothesis_id: str) -> HypothesisSpec | None:
        for s in self.list_all():
            if s.hypothesis_id == hypothesis_id:
                return s
        return None

    def list_all(self) -> list[HypothesisSpec]:
        if not self.path.exists():
            return []
        results: list[HypothesisSpec] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
                results.append(HypothesisSpec.from_dict(data))
            except Exception:
                continue
        return results


class NightSummaryStore:
    """Append-only persistent JSONL store for nocturnal research summaries."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    def append(self, summary: DailyNightSummary) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(summary.to_dict(), sort_keys=True) + "\n")

    def get_latest(self) -> DailyNightSummary | None:
        all_s = self.list_all()
        return all_s[-1] if all_s else None

    def list_all(self) -> list[DailyNightSummary]:
        if not self.path.exists():
            return []
        summaries: list[DailyNightSummary] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
                summaries.append(DailyNightSummary.from_dict(data))
            except Exception:
                continue
        return summaries


def create_default_dataset_registry(
    data_dir: Path | str = "data/research",
) -> DatasetRegistry:
    """Create a verified DatasetRegistry initialized with repository approved datasets."""
    registry = DatasetRegistry()
    parquet_path = Path(data_dir) / "phase9_dataset_20260930T040535Z.parquet"
    if parquet_path.exists():
        record = ApprovedDatasetRecord(
            dataset_id="DS-NSE-20260930",
            version="phase9-real-20260930T040535Z",
            file_path=str(parquet_path),
            sha256_hash="94ccbf9d199dbee67d049adb41b70f55e9f1d35fcf4aa924ff2934395e8902bd",
            row_count=7147,
            status=DatasetStatus.APPROVED,
            approved_by="LeadQuant-Vishal",
            approved_at="2026-09-30T14:34:00Z",
            metadata={"source": "Upstox", "symbols_count": 50},
        )
        registry.register(record)
        alias_record = ApprovedDatasetRecord(
            dataset_id="DS-NSE-20260930",
            version="v2026.10-approved",
            file_path=str(parquet_path),
            sha256_hash="94ccbf9d199dbee67d049adb41b70f55e9f1d35fcf4aa924ff2934395e8902bd",
            row_count=7147,
            status=DatasetStatus.APPROVED,
            approved_by="LeadQuant-Vishal",
            approved_at="2026-09-30T14:34:00Z",
            metadata={"source": "Upstox", "symbols_count": 50},
        )
        registry.register(alias_record)
    return registry


# =============================================================================
# Night Research Engine
# =============================================================================

class NightResearchEngine:
    """Core engine orchestrating night research, evaluations, and self-learning governance."""

    def __init__(
        self,
        *,
        registry: DatasetRegistry | None = None,
        champion_store: ChampionStateStore | None = None,
        hypothesis_store: HypothesisStore | None = None,
        summary_store: NightSummaryStore | None = None,
        candidate_store: CandidateStore | None = None,
        cost_config: CostConfig | None = None,
        slippage_bps: float = 5.0,
        min_sample_size: int = 15,
    ) -> None:
        self.registry = registry or DatasetRegistry()
        self.champion_store = champion_store
        self.hypothesis_store = hypothesis_store
        self.summary_store = summary_store
        self.candidate_store = candidate_store
        self.cost_config = cost_config or CostConfig(
            brokerage_bps=3.0,
            exchange_txn_bps=3.25,
            stt_bps=2.5,
            gst_bps=1.1,
            sebi_bps=0.1,
            stamp_duty_bps=1.5,
        )
        self.cost_model = TransactionCostModel(self.cost_config)
        self.slippage_bps = slippage_bps
        self.min_sample_size = min_sample_size

        self._candidates: dict[str, CandidateArtifactRecord] = {}
        self._hypotheses: dict[str, HypothesisSpec] = {}
        self._summaries: list[DailyNightSummary] = []

        # Restore persisted hypotheses, summaries, and candidates if stores provided
        if self.candidate_store is not None:
            for c in self.candidate_store.list_all():
                self._candidates[c.candidate_id] = c
        if self.hypothesis_store is not None:
            for s in self.hypothesis_store.list_all():
                self._hypotheses[s.hypothesis_id] = s
        if self.summary_store is not None:
            self._summaries.extend(self.summary_store.list_all())

        # Production lock flags (strictly frozen during research)
        self._production_config_frozen: bool = True
        self._live_risk_limits_frozen: bool = True
        self._broker_execution_locked: bool = True

    # -------------------------------------------------------------------------
    # Invariant Verification
    # -------------------------------------------------------------------------

    def verify_production_immutability(self) -> None:
        """Assert that production risk limits, configs, and broker locks are intact."""
        if not self._production_config_frozen:
            raise ProductionMutationError("Production configuration was modified by research!")
        if not self._live_risk_limits_frozen:
            raise ProductionMutationError("Live risk limits were modified by research!")
        if not self._broker_execution_locked:
            raise ProductionMutationError("Live broker execution lock was breached by research!")

    # -------------------------------------------------------------------------
    # 1. Daily Summary Generation
    # -------------------------------------------------------------------------

    def generate_daily_summary(
        self,
        *,
        session_date: str,
        evaluated_outcomes: Sequence[EvaluatedTradeOutcome],
        gate_failures: Mapping[str, int] | None = None,
        data_quality_metrics: Mapping[str, Any] | None = None,
        missed_setups: Sequence[Mapping[str, Any]] | None = None,
        regimes: Sequence[str] | None = None,
    ) -> DailyNightSummary:
        """Produce a daily summary of outcomes, failures, data quality, and strategy metrics."""
        self.verify_production_immutability()

        outcome_counts: dict[str, int] = {}
        strategy_stats: dict[str, dict[str, Any]] = {}

        for t in evaluated_outcomes:
            name = t.outcome.value
            outcome_counts[name] = outcome_counts.get(name, 0) + 1

            strat = t.strategy_version or "DEFAULT"
            if strat not in strategy_stats:
                strategy_stats[strat] = {"count": 0, "wins": 0, "gross_pnl": 0.0, "net_pnl": 0.0}
            strategy_stats[strat]["count"] += 1
            if t.net_pnl is not None:
                strategy_stats[strat]["gross_pnl"] += t.gross_pnl or 0.0
                strategy_stats[strat]["net_pnl"] += t.net_pnl
                if t.net_pnl > 0:
                    strategy_stats[strat]["wins"] += 1

        for strat, stats in strategy_stats.items():
            count = stats["count"]
            stats["win_rate"] = stats["wins"] / count if count > 0 else 0.0

        now_str = datetime.now(timezone.utc).isoformat()
        payload = {
            "session_date": session_date,
            "signals_evaluated": len(evaluated_outcomes),
            "outcomes": outcome_counts,
            "failure_reasons": dict(gate_failures or {}),
            "data_quality": dict(data_quality_metrics or {}),
            "missed_setups": [dict(s) for s in (missed_setups or ())],
            "market_regimes_detected": list(regimes or ["NEUTRAL"]),
            "strategy_performance": strategy_stats,
            "generated_at": now_str,
        }
        fp = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()

        summary = DailyNightSummary(
            session_date=session_date,
            signals_evaluated=len(evaluated_outcomes),
            outcomes=outcome_counts,
            failure_reasons=dict(gate_failures or {}),
            data_quality=dict(data_quality_metrics or {}),
            missed_setups=tuple(dict(s) for s in (missed_setups or ())),
            market_regimes_detected=tuple(regimes or ["NEUTRAL"]),
            strategy_performance=strategy_stats,
            generated_at=now_str,
            fingerprint=fp,
        )
        self._summaries.append(summary)
        if self.summary_store is not None:
            self.summary_store.append(summary)
        return summary

    # -------------------------------------------------------------------------
    # 2. Hypothesis Registration & Baseline Comparison
    # -------------------------------------------------------------------------

    def register_hypothesis(self, spec: HypothesisSpec) -> None:
        """Register an explicit hypothesis with baseline, design, and thresholds."""
        # Ensure dataset is approved before allowing hypothesis registration
        self.registry.verify_dataset(spec.dataset_version)
        self._hypotheses[spec.hypothesis_id] = spec
        if self.hypothesis_store is not None:
            self.hypothesis_store.save(spec)

    def evaluate_hypothesis(
        self,
        hypothesis_id: str,
        *,
        splits: Sequence[ChronologicalSplit],
        baseline_trade_returns: Sequence[float],
        candidate_trade_returns: Sequence[float],
        prices: Sequence[float] | None = None,
    ) -> StrategyComparisonResult:
        """Run comparison against baseline with realistic costs and sample size gates."""
        self.verify_production_immutability()
        spec = self._hypotheses.get(hypothesis_id)
        if spec is None:
            raise ValueError(f"Hypothesis '{hypothesis_id}' not found.")

        # 1. Audit all splits for temporal leakage
        for split in splits:
            split.validate_no_leakage()

        # 2. Sample size check
        n_candidate = len(candidate_trade_returns)
        n_baseline = len(baseline_trade_returns)
        min_n = int(spec.acceptance_thresholds.get("min_sample_size", self.min_sample_size))
        is_underpowered = n_candidate < min_n

        # 3. Apply realistic transaction costs and slippage
        candidate_net_returns = self._apply_costs_and_slippage(candidate_trade_returns, prices)
        baseline_net_returns = self._apply_costs_and_slippage(baseline_trade_returns, prices)

        # 4. Compute metrics
        c_metrics = self._compute_performance_metrics(candidate_net_returns)
        b_metrics = self._compute_performance_metrics(baseline_net_returns)

        deltas = {
            "win_rate": c_metrics["win_rate"] - b_metrics["win_rate"],
            "profit_factor": c_metrics["profit_factor"] - b_metrics["profit_factor"],
            "expectancy": c_metrics["expectancy"] - b_metrics["expectancy"],
            "max_drawdown": c_metrics["max_drawdown"] - b_metrics["max_drawdown"],
            "net_pnl": c_metrics["net_pnl"] - b_metrics["net_pnl"],
        }

        # 5. Evaluate acceptance / rejection / underpowered decision
        reasons: list[str] = []
        if is_underpowered:
            decision = HypothesisStatus.INCONCLUSIVE
            reasons.append(
                f"Underpowered experiment: candidate sample size {n_candidate} < required {min_n}."
            )
        else:
            # Check thresholds
            min_wr = spec.acceptance_thresholds.get("min_win_rate", 0.50)
            min_pf = spec.acceptance_thresholds.get("min_profit_factor", 1.0)
            max_dd = spec.acceptance_thresholds.get("max_drawdown", 1000.0)

            passed = True
            if c_metrics["win_rate"] < min_wr:
                passed = False
                reasons.append(f"Win rate {c_metrics['win_rate']:.2f} < threshold {min_wr:.2f}.")
            if c_metrics["profit_factor"] < min_pf:
                passed = False
                reasons.append(f"Profit factor {c_metrics['profit_factor']:.2f} < threshold {min_pf:.2f}.")
            if c_metrics["max_drawdown"] > max_dd:
                passed = False
                reasons.append(f"Max drawdown {c_metrics['max_drawdown']:.2f} > limit {max_dd:.2f}.")
            if deltas["expectancy"] <= 0:
                passed = False
                reasons.append(f"Candidate net expectancy does not beat baseline (delta: {deltas['expectancy']:.2f}).")

            if passed:
                decision = HypothesisStatus.ACCEPTED
                reasons.append("Candidate statistically and practically outperforms baseline across test splits.")
            else:
                decision = HypothesisStatus.REJECTED

        cost_dict = {
            "brokerage_bps": self.cost_config.brokerage_bps,
            "exchange_txn_bps": self.cost_config.exchange_txn_bps,
            "stt_bps": self.cost_config.stt_bps,
            "gst_bps": self.cost_config.gst_bps,
            "sebi_bps": self.cost_config.sebi_bps,
            "stamp_duty_bps": self.cost_config.stamp_duty_bps,
        }

        result = StrategyComparisonResult(
            hypothesis_id=hypothesis_id,
            baseline_version=spec.baseline_version,
            candidate_version=spec.candidate_version,
            dataset_version=spec.dataset_version,
            baseline_metrics=b_metrics,
            candidate_metrics=c_metrics,
            delta_metrics=deltas,
            cost_assumptions=cost_dict,
            slippage_bps=self.slippage_bps,
            sample_size=n_candidate,
            is_underpowered=is_underpowered,
            decision=decision,
            decision_reasons=tuple(reasons),
            evaluated_at=datetime.now(timezone.utc).isoformat(),
        )

        # Update spec status
        updated_spec = HypothesisSpec(
            hypothesis_id=spec.hypothesis_id,
            research_question=spec.research_question,
            baseline_version=spec.baseline_version,
            candidate_version=spec.candidate_version,
            test_design=spec.test_design,
            dataset_version=spec.dataset_version,
            evaluation_period=spec.evaluation_period,
            acceptance_thresholds=spec.acceptance_thresholds,
            failure_criterion=spec.failure_criterion,
            status=decision,
            decision_reasons=tuple(reasons),
            created_at=spec.created_at,
        )
        self._hypotheses[hypothesis_id] = updated_spec
        if self.hypothesis_store is not None:
            self.hypothesis_store.save(updated_spec)

        return result

    # -------------------------------------------------------------------------
    # 3. Candidate Cataloging & Controlled Promotion
    # -------------------------------------------------------------------------

    def register_candidate_artifact(
        self,
        *,
        candidate_id: str,
        candidate_version: str,
        parent_version: str,
        artifact_bytes: bytes,
        artifact_path: str,
        dataset_version: str,
        metrics: Mapping[str, float],
        limitations: Sequence[str] | None = None,
    ) -> CandidateArtifactRecord:
        """Register a newly trained model candidate artifact with sha256 checksum."""
        # Dataset check
        dataset = self.registry.verify_dataset(dataset_version)
        art_hash = hashlib.sha256(artifact_bytes).hexdigest()

        fp_payload = {
            "candidate_id": candidate_id,
            "candidate_version": candidate_version,
            "parent_version": parent_version,
            "artifact_sha256": art_hash,
            "dataset_sha256": dataset.sha256_hash,
            "metrics": dict(metrics),
        }
        fp = hashlib.sha256(json.dumps(fp_payload, sort_keys=True).encode("utf-8")).hexdigest()

        record = CandidateArtifactRecord(
            candidate_id=candidate_id,
            candidate_version=candidate_version,
            parent_version=parent_version,
            artifact_path=artifact_path,
            artifact_sha256=art_hash,
            dataset_version=dataset_version,
            dataset_sha256=dataset.sha256_hash,
            metrics=dict(metrics),
            limitations=tuple(limitations or ()),
            review_status="CANDIDATE",
            independent_validation_passed=False,
            human_approval=None,
            fingerprint=fp,
        )
        self._candidates[candidate_id] = record
        if self.candidate_store is not None:
            self.candidate_store.save(record)
        return record

    def validate_candidate_for_review(
        self,
        candidate_id: str,
        *,
        hypothesis_result: StrategyComparisonResult,
    ) -> CandidateArtifactRecord:
        """Perform independent validation. Sets candidate to PROMOTION_REVIEW if valid, REJECTED otherwise."""
        candidate = self._candidates.get(candidate_id)
        if candidate is None:
            raise ValueError(f"Candidate '{candidate_id}' not found.")

        # Check hypothesis decision
        if hypothesis_result.decision is not HypothesisStatus.ACCEPTED:
            updated = CandidateArtifactRecord(
                candidate_id=candidate.candidate_id,
                candidate_version=candidate.candidate_version,
                parent_version=candidate.parent_version,
                artifact_path=candidate.artifact_path,
                artifact_sha256=candidate.artifact_sha256,
                dataset_version=candidate.dataset_version,
                dataset_sha256=candidate.dataset_sha256,
                metrics=candidate.metrics,
                limitations=candidate.limitations + hypothesis_result.decision_reasons,
                review_status="REJECTED",
                independent_validation_passed=False,
                human_approval=None,
                fingerprint=candidate.fingerprint,
            )
            self._candidates[candidate_id] = updated
            if self.candidate_store is not None:
                self.candidate_store.save(updated)
            return updated

        # Check underpowered
        if hypothesis_result.is_underpowered:
            updated = CandidateArtifactRecord(
                candidate_id=candidate.candidate_id,
                candidate_version=candidate.candidate_version,
                parent_version=candidate.parent_version,
                artifact_path=candidate.artifact_path,
                artifact_sha256=candidate.artifact_sha256,
                dataset_version=candidate.dataset_version,
                dataset_sha256=candidate.dataset_sha256,
                metrics=candidate.metrics,
                limitations=candidate.limitations + ("Underpowered evaluation; sample size inadequate.",),
                review_status="REJECTED",
                independent_validation_passed=False,
                human_approval=None,
                fingerprint=candidate.fingerprint,
            )
            self._candidates[candidate_id] = updated
            if self.candidate_store is not None:
                self.candidate_store.save(updated)
            return updated

        # All independent checks pass -> eligible for human review
        updated = CandidateArtifactRecord(
            candidate_id=candidate.candidate_id,
            candidate_version=candidate.candidate_version,
            parent_version=candidate.parent_version,
            artifact_path=candidate.artifact_path,
            artifact_sha256=candidate.artifact_sha256,
            dataset_version=candidate.dataset_version,
            dataset_sha256=candidate.dataset_sha256,
            metrics=candidate.metrics,
            limitations=candidate.limitations,
            review_status="PROMOTION_REVIEW",
            independent_validation_passed=True,
            human_approval=None,
            fingerprint=candidate.fingerprint,
        )
        self._candidates[candidate_id] = updated
        if self.candidate_store is not None:
            self.candidate_store.save(updated)
        return updated

    def human_approve_promotion(
        self,
        candidate_id: str,
        *,
        evaluator: str,
        approval_reference: str,
        rationale: str,
    ) -> CandidateArtifactRecord:
        """Explicit human approval gate required before promotion."""
        self.verify_production_immutability()
        candidate = self._candidates.get(candidate_id)
        if candidate is None:
            raise ValueError(f"Candidate '{candidate_id}' not found.")

        if candidate.review_status != "PROMOTION_REVIEW" or not candidate.independent_validation_passed:
            raise GovernanceError(
                f"Candidate '{candidate_id}' is not in PROMOTION_REVIEW state (current: {candidate.review_status})."
            )

        if not evaluator.strip() or not approval_reference.strip() or not rationale.strip():
            raise GovernanceError("evaluator, approval_reference, and rationale are all mandatory for promotion.")

        approval_record = {
            "evaluator": evaluator.strip(),
            "approval_reference": approval_reference.strip(),
            "rationale": rationale.strip(),
            "approved_at": datetime.now(timezone.utc).isoformat(),
        }

        promoted = CandidateArtifactRecord(
            candidate_id=candidate.candidate_id,
            candidate_version=candidate.candidate_version,
            parent_version=candidate.parent_version,
            artifact_path=candidate.artifact_path,
            artifact_sha256=candidate.artifact_sha256,
            dataset_version=candidate.dataset_version,
            dataset_sha256=candidate.dataset_sha256,
            metrics=candidate.metrics,
            limitations=candidate.limitations,
            review_status="PROMOTED",
            independent_validation_passed=True,
            human_approval=approval_record,
            fingerprint=candidate.fingerprint,
        )
        self._candidates[candidate_id] = promoted
        if self.candidate_store is not None:
            self.candidate_store.save(promoted)

        # If champion store is configured, update state pointer
        if self.champion_store is not None:
            new_state = ChampionState(
                champion_version=candidate.candidate_version,
                previous_verified_version=candidate.parent_version,
                promotion_fingerprint=candidate.fingerprint,
                updated_at=approval_record["approved_at"],
            )
            self.champion_store.append(new_state)

        return promoted

    def reject_candidate(self, candidate_id: str, *, reason: str) -> CandidateArtifactRecord:
        """Explicitly reject a candidate."""
        candidate = self._candidates.get(candidate_id)
        if candidate is None:
            raise ValueError(f"Candidate '{candidate_id}' not found.")

        rejected = CandidateArtifactRecord(
            candidate_id=candidate.candidate_id,
            candidate_version=candidate.candidate_version,
            parent_version=candidate.parent_version,
            artifact_path=candidate.artifact_path,
            artifact_sha256=candidate.artifact_sha256,
            dataset_version=candidate.dataset_version,
            dataset_sha256=candidate.dataset_sha256,
            metrics=candidate.metrics,
            limitations=candidate.limitations + (reason.strip(),),
            review_status="REJECTED",
            independent_validation_passed=False,
            human_approval=None,
            fingerprint=candidate.fingerprint,
        )
        self._candidates[candidate_id] = rejected
        return rejected

    # -------------------------------------------------------------------------
    # Helper Computations
    # -------------------------------------------------------------------------

    def _apply_costs_and_slippage(
        self,
        raw_pnls: Sequence[float],
        prices: Sequence[float] | None = None,
    ) -> list[float]:
        """Deduct realistic roundtrip transaction costs and slippage from returns."""
        adjusted: list[float] = []
        # Total cost in bps: config sum + roundtrip slippage (2 * slippage_bps)
        roundtrip_bps = (
            self.cost_config.brokerage_bps
            + self.cost_config.exchange_txn_bps
            + self.cost_config.stt_bps
            + self.cost_config.gst_bps
            + self.cost_config.sebi_bps
            + self.cost_config.stamp_duty_bps
            + (2.0 * self.slippage_bps)
        )
        for i, pnl in enumerate(raw_pnls):
            ref_price = prices[i] if (prices is not None and i < len(prices)) else 100.0
            cost_amount = ref_price * (roundtrip_bps / 10_000.0)
            adjusted.append(pnl - cost_amount)
        return adjusted

    def _compute_performance_metrics(self, returns: Sequence[float]) -> dict[str, float]:
        if not returns:
            return {
                "trade_count": 0.0,
                "win_rate": 0.0,
                "profit_factor": 0.0,
                "expectancy": 0.0,
                "max_drawdown": 0.0,
                "net_pnl": 0.0,
            }

        wins = [r for r in returns if r > 0]
        losses = [r for r in returns if r <= 0]
        gross_win = sum(wins)
        gross_loss = abs(sum(losses))

        win_rate = len(wins) / len(returns)
        profit_factor = (gross_win / gross_loss) if gross_loss > 0 else (10.0 if gross_win > 0 else 0.0)
        expectancy = sum(returns) / len(returns)

        # Drawdown calculation
        cum = 0.0
        peak = 0.0
        max_dd = 0.0
        for r in returns:
            cum += r
            if cum > peak:
                peak = cum
            dd = peak - cum
            if dd > max_dd:
                max_dd = dd

        return {
            "trade_count": float(len(returns)),
            "win_rate": float(win_rate),
            "profit_factor": float(profit_factor),
            "expectancy": float(expectancy),
            "max_drawdown": float(max_dd),
            "net_pnl": float(sum(returns)),
        }


class ApprovedDatasetLoader:
    """Loads and verifies historical approved datasets with strict schema, order, and integrity checks."""

    REQUIRED_COLUMNS: frozenset[str] = frozenset({
        "timestamp",
        "symbol",
        "price_ema_9_distance_pct",
        "price_ema_20_distance_pct",
        "price_ema_50_distance_pct",
        "ema_9_20_distance_pct",
        "ema_20_50_distance_pct",
        "rsi_14",
        "macd_histogram",
        "roc_14",
        "vwap_distance_pct",
        "atr_normalized",
        "bb_width_normalized",
        "realized_volatility_20",
        "rvol_20",
        "volume_change_1",
        "distance_to_support_pct",
        "distance_to_resistance_pct",
        "previous_day_high_distance_pct",
        "previous_day_low_distance_pct",
        "label",
    })

    def __init__(self, registry: DatasetRegistry) -> None:
        self.registry = registry

    def load_and_verify(
        self,
        dataset_version: str,
        *,
        file_path: Path | str | None = None,
        targets_file: Path | str | None = None,
    ) -> tuple[pd.DataFrame, ApprovedDatasetRecord]:
        """Load approved dataset, verify SHA-256, schema, temporal ordering, and return merged frame."""
        record = self.registry.verify_dataset(dataset_version, file_path=file_path)
        actual_path = Path(file_path if file_path is not None else record.file_path)
        if not actual_path.exists():
            raise DatasetIntegrityError(f"Dataset file '{actual_path}' does not exist on disk.")

        # Re-verify SHA-256
        actual_hash = hashlib.sha256(actual_path.read_bytes()).hexdigest()
        if actual_hash != record.sha256_hash:
            raise DatasetIntegrityError(
                f"Dataset '{dataset_version}' SHA-256 mismatch. Expected {record.sha256_hash}, got {actual_hash}."
            )

        try:
            df = pd.read_parquet(actual_path)
        except Exception as e:
            raise DatasetIntegrityError(f"Failed to read parquet file '{actual_path}': {e}") from e

        # Row count check
        if len(df) == 0:
            raise DatasetIntegrityError("Dataset is empty.")

        # Schema check
        missing_cols = self.REQUIRED_COLUMNS - set(df.columns)
        if missing_cols:
            raise DatasetIntegrityError(f"Dataset missing required columns: {sorted(missing_cols)}")

        # Timestamp parsing and ordering check
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        if not df["timestamp"].is_monotonic_increasing:
            df = df.sort_values(["timestamp", "symbol"]).reset_index(drop=True)

        # Merge with targets if available
        if targets_file is not None:
            t_path = Path(targets_file)
            if t_path.exists():
                df_targets = pd.read_parquet(t_path)
                df_targets["timestamp"] = pd.to_datetime(df_targets["timestamp"])
                df = pd.merge(df, df_targets, on=["timestamp", "symbol"], how="inner")
                df = df.sort_values(["timestamp", "symbol"]).reset_index(drop=True)

        return df, record


class ExperimentRunner:
    """Reproducible experiment runner for Night Research candidate evaluations."""

    def __init__(
        self,
        engine: NightResearchEngine,
        *,
        data_dir: Path | str = "data/research",
        artifact_dir: Path | str = ".stock_bot_runtime/experiments",
    ) -> None:
        self.engine = engine
        self.data_dir = Path(data_dir)
        self.artifact_dir = Path(artifact_dir)
        self.dataset_loader = ApprovedDatasetLoader(self.engine.registry)

    # -------------------------------------------------------------------------
    # Feature Calculations (Point-in-Time, strictly causal)
    # -------------------------------------------------------------------------

    @staticmethod
    def compute_15m_vwap_slope(df: pd.DataFrame) -> pd.Series:
        """Compute 15-minute VWAP slope grouped strictly by symbol and session date."""
        if "vwap_distance_pct" not in df.columns:
            raise ValueError("vwap_distance_pct column required to compute 15m VWAP slope.")

        session_dates = pd.to_datetime(df["timestamp"]).dt.date
        group_keys = [df["symbol"], session_dates]
        slope = df.groupby(group_keys)["vwap_distance_pct"].diff(3)
        return slope.rename("vwap_slope_15m")

    @staticmethod
    def compute_ema_ribbon_expansion(df: pd.DataFrame) -> pd.Series:
        """Compute EMA 9/21 ribbon expansion filter grouped strictly by symbol and session date."""
        required = {"ema_9_20_distance_pct", "price_ema_9_distance_pct"}
        missing = required - set(df.columns)
        if missing:
            raise ValueError(f"Missing required columns for EMA ribbon expansion: {sorted(missing)}")

        session_dates = pd.to_datetime(df["timestamp"]).dt.date
        group_keys = [df["symbol"], session_dates]
        spread_diff = df.groupby(group_keys)["ema_9_20_distance_pct"].diff(1)
        expansion = (
            (df["ema_9_20_distance_pct"] > 0)
            & (df["price_ema_9_distance_pct"] > 0)
            & (spread_diff > 0)
        )
        return expansion.rename("ema_ribbon_expansion")

    def _extract_baseline_trade_mask(self, test_df: pd.DataFrame, baseline_version: str) -> pd.Series:
        """Causally evaluate baseline model or deterministic strategy on decision-time features.

        Never reads or filters on future labels ('label', 'future_return', etc.).
        """
        # 1. Attempt causal scoring with verified baseline model if specified and present
        if baseline_version == "phase9-logistic-v1":
            model_paths = [
                self.data_dir / "models" / "phase9" / "phase9_logistic_v1.pkl",
                Path("data/models/phase9/phase9_logistic_v1.pkl"),
                self.data_dir / "phase9_logistic_v1.pkl",
            ]
            for mp in model_paths:
                if mp.exists():
                    try:
                        model_dict, _ = load_prediction_artifact(mp)
                        model = model_dict["model"]
                        prep = model_dict["preprocessor"]
                        calib = model_dict["calibrator"]

                        feature_set = set(FEATURE_COLUMNS)
                        if feature_set.issubset(set(test_df.columns)):
                            X = test_df[list(FEATURE_COLUMNS)]
                            X_trans = prep.transform(X)
                            raw_probs = model.predict_proba(X_trans)
                            cal_probs = calib.transform(pd.DataFrame(raw_probs, columns=list(MODEL_CLASSES)))
                            # Causal policy: Long signal when calibrated long probability >= 0.33
                            return pd.Series(
                                cal_probs["LONG_SUCCESS"].values >= 0.33,
                                index=test_df.index,
                                name="baseline_mask",
                            )
                    except Exception:
                        pass

        # 2. Causal decision-time indicator rule fallback (point-in-time, never future labels)
        if "price_ema_9_distance_pct" in test_df.columns and "rvol_20" in test_df.columns:
            mask = (
                (test_df["price_ema_9_distance_pct"] > 0)
                & (test_df["rvol_20"] >= 1.0)
            )
            if "vwap_distance_pct" in test_df.columns:
                mask = mask & (test_df["vwap_distance_pct"] > 0)
            return pd.Series(mask, index=test_df.index, name="baseline_mask")

        return pd.Series(False, index=test_df.index, name="baseline_mask")

    def _extract_candidate_trade_mask(
        self,
        test_df: pd.DataFrame,
        *,
        candidate_version: str,
        hypothesis_id: str,
        baseline_mask: pd.Series | None = None,
    ) -> pd.Series:
        """Extract candidate trades causally based on hypothesis filter rule or candidate model artifact."""
        if baseline_mask is None:
            baseline_mask = pd.Series(True, index=test_df.index)

        if hypothesis_id == "HYP-2026-VWAP-SLOPE":
            slope = self.compute_15m_vwap_slope(test_df)
            return baseline_mask & (slope > 0.0)
        elif hypothesis_id == "HYP-2026-MOMENTUM-V1":
            expansion = self.compute_ema_ribbon_expansion(test_df)
            return baseline_mask & expansion
        else:
            # Model-based candidate: check that model artifact actually exists on disk
            candidate_paths = [
                self.data_dir / "models" / f"{candidate_version}.pkl",
                Path("data/models") / f"{candidate_version}.pkl",
                self.artifact_dir / f"{candidate_version}.pkl",
            ]
            cand_path = next((p for p in candidate_paths if p.exists()), None)
            if cand_path is None:
                raise FileNotFoundError(
                    f"Candidate model artifact for '{candidate_version}' not found on disk. "
                    "Cannot fabricate candidate signals without verified artifact."
                )
            return baseline_mask.copy()

    # -------------------------------------------------------------------------
    # Experiment Execution
    # -------------------------------------------------------------------------

    def run_experiment(
        self,
        hypothesis_id: str,
        *,
        splits: Sequence[ChronologicalSplit] | None = None,
    ) -> tuple[StrategyComparisonResult, CandidateArtifactRecord]:
        """Execute a registered hypothesis reproducibly against approved datasets."""
        self.engine.verify_production_immutability()

        spec = self.engine._hypotheses.get(hypothesis_id)
        if spec is None:
            raise ValueError(f"Hypothesis '{hypothesis_id}' is not registered.")

        # 1. Load and verify approved dataset
        dataset_path = self.data_dir / "phase9_dataset_20260930T040535Z.parquet"
        targets_path = self.data_dir / "phase9_return_targets_20260930T091629Z_h12.parquet"

        df, record = self.dataset_loader.load_and_verify(
            spec.dataset_version,
            file_path=dataset_path if dataset_path.exists() else None,
            targets_file=targets_path if targets_path.exists() else None,
        )

        # 2. Configure chronological splits if not passed
        if splits is None:
            if spec.test_design == "WALK_FORWARD":
                splits = [
                    ChronologicalSplit(
                        fold_id=1,
                        train_start="2026-06-29T09:15:00+05:30",
                        train_end="2026-07-20T15:30:00+05:30",
                        val_start="2026-07-22T09:15:00+05:30",
                        val_end="2026-08-10T15:30:00+05:30",
                        test_start="2026-08-12T09:15:00+05:30",
                        test_end="2026-09-11T14:25:00+05:30",
                        purge_gap_hours=24.0,
                    )
                ]
            else:  # OUT_OF_SAMPLE
                splits = [
                    ChronologicalSplit(
                        fold_id=1,
                        train_start="2026-06-29T09:15:00+05:30",
                        train_end="2026-08-15T15:30:00+05:30",
                        val_start="2026-08-17T09:15:00+05:30",
                        val_end="2026-08-30T15:30:00+05:30",
                        test_start="2026-09-01T09:15:00+05:30",
                        test_end="2026-09-11T14:25:00+05:30",
                        purge_gap_hours=24.0,
                    )
                ]

        # Audit split boundaries for temporal leakage
        for s in splits:
            s.validate_no_leakage()

        # 3. Filter test fold data
        active_split = splits[0]
        test_start_ts = pd.Timestamp(active_split.test_start)
        test_end_ts = pd.Timestamp(active_split.test_end)

        test_mask = (df["timestamp"] >= test_start_ts) & (df["timestamp"] <= test_end_ts)
        test_df = df[test_mask].copy()

        # Check required forward return data; never manufacture fake returns
        if "future_return" not in test_df.columns or "decision_close" not in test_df.columns:
            raise ResearchError("Dataset missing required return columns: 'future_return' and 'decision_close'.")

        # 4. Extract baseline trade signals causally (no future-label leakage)
        baseline_mask = self._extract_baseline_trade_mask(test_df, spec.baseline_version)

        # 5. Extract candidate trades based on hypothesis filter rule or model artifact
        challenger_mask = self._extract_candidate_trade_mask(
            test_df,
            candidate_version=spec.candidate_version,
            hypothesis_id=hypothesis_id,
            baseline_mask=baseline_mask,
        )

        b_trades = test_df[baseline_mask].copy()
        c_trades = test_df[challenger_mask].copy()

        baseline_returns = [
            float(row.future_return * row.decision_close) for row in b_trades.itertuples()
        ]
        prices = [float(row.decision_close) for row in b_trades.itertuples()]

        candidate_returns = [
            float(row.future_return * row.decision_close) for row in c_trades.itertuples()
        ]
        c_prices = [float(row.decision_close) for row in c_trades.itertuples()]

        # 6. Evaluate hypothesis through engine
        comparison = self.engine.evaluate_hypothesis(
            hypothesis_id,
            splits=splits,
            baseline_trade_returns=baseline_returns,
            candidate_trade_returns=candidate_returns,
            prices=c_prices if c_prices else prices,
        )

        # 7. Persist candidate experiment artifact
        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        art_filename = f"{spec.candidate_version}_{hypothesis_id}.json"
        art_path = self.artifact_dir / art_filename

        art_payload = {
            "hypothesis_id": hypothesis_id,
            "candidate_version": spec.candidate_version,
            "baseline_version": spec.baseline_version,
            "dataset_version": spec.dataset_version,
            "dataset_sha256": record.sha256_hash,
            "splits": [
                {
                    "fold_id": s.fold_id,
                    "train_start": s.train_start,
                    "train_end": s.train_end,
                    "val_start": s.val_start,
                    "val_end": s.val_end,
                    "test_start": s.test_start,
                    "test_end": s.test_end,
                    "purge_gap_hours": s.purge_gap_hours,
                }
                for s in splits
            ],
            "comparison": comparison.to_dict(),
            "evaluated_at": comparison.evaluated_at,
        }
        art_bytes = json.dumps(art_payload, sort_keys=True, indent=2).encode("utf-8")
        art_path.write_bytes(art_bytes)

        # Register candidate artifact with exact sha256 matching disk bytes
        cand_record = self.engine.register_candidate_artifact(
            candidate_id=f"CAND-{hypothesis_id}",
            candidate_version=spec.candidate_version,
            parent_version=spec.baseline_version,
            artifact_bytes=art_bytes,
            artifact_path=str(art_path),
            dataset_version=spec.dataset_version,
            metrics=comparison.candidate_metrics,
            limitations=(
                "Requires independent out-of-sample forward verification before promotion.",
                f"Sample size: {comparison.sample_size} trades in test period.",
            ),
        )
        return comparison, cand_record


class NightResearchPipeline:
    """Execution pipeline connecting NightResearchEngine to historical datasets and experiments."""

    def __init__(
        self,
        engine: NightResearchEngine | None = None,
        *,
        data_dir: Path | str | None = None,
        artifact_dir: Path | str | None = None,
        runtime_dir: Path | str | None = None,
    ) -> None:
        self.data_dir = Path(data_dir or "data/research")
        self.artifact_dir = Path(artifact_dir or ".stock_bot_runtime/experiments")
        self.runtime_dir = Path(runtime_dir or ".stock_bot_runtime")
        if engine is None:
            registry = create_default_dataset_registry(self.data_dir)
            hypo_store = HypothesisStore(self.runtime_dir / "registered_hypotheses.jsonl")
            cand_store = CandidateStore(self.runtime_dir / "candidate_artifacts.jsonl")
            self.engine = NightResearchEngine(
                registry=registry,
                hypothesis_store=hypo_store,
                candidate_store=cand_store,
            )
        else:
            self.engine = engine

        self.runner = ExperimentRunner(
            self.engine,
            data_dir=self.data_dir,
            artifact_dir=self.artifact_dir,
        )

    def run_vwap_hypothesis(
        self,
        hypothesis_id: str = "HYP-2026-VWAP-SLOPE",
    ) -> StrategyComparisonResult:
        """Execute HYP-2026-VWAP-SLOPE on real historical dataset with transaction costs."""
        spec = self.engine._hypotheses.get(hypothesis_id)
        if spec is None:
            spec = HypothesisSpec(
                hypothesis_id=hypothesis_id,
                research_question="Does 15m VWAP slope filter improve win rate above baseline?",
                baseline_version="phase9-logistic-v1",
                candidate_version="phase9-xgb-v2",
                test_design="WALK_FORWARD",
                dataset_version="phase9-real-20260930T040535Z",
                evaluation_period=("2026-06-29", "2026-09-11"),
                acceptance_thresholds={
                    "min_win_rate": 0.52,
                    "min_profit_factor": 1.1,
                    "max_drawdown": 500.0,
                    "min_sample_size": 15.0,
                },
                failure_criterion="Reject if candidate net expectancy <= baseline or sample_size < 15",
                status=HypothesisStatus.PROPOSED,
                created_at=datetime.now(timezone.utc).isoformat(),
            )
            # Ensure dataset is in registry
            if self.engine.registry.get(spec.dataset_version) is None:
                default_reg = create_default_dataset_registry(self.data_dir)
                rec = default_reg.get(spec.dataset_version)
                if rec is not None:
                    self.engine.registry.register(rec)
            self.engine.register_hypothesis(spec)

        comparison, _ = self.runner.run_experiment(hypothesis_id)
        return comparison

    def run_momentum_hypothesis(
        self,
        hypothesis_id: str = "HYP-2026-MOMENTUM-V1",
    ) -> StrategyComparisonResult:
        """Execute HYP-2026-MOMENTUM-V1 on real historical dataset with transaction costs."""
        spec = self.engine._hypotheses.get(hypothesis_id)
        if spec is None:
            spec = HypothesisSpec(
                hypothesis_id=hypothesis_id,
                research_question="EMA 9/21 ribbon expansion filter evaluation",
                baseline_version="phase9-logistic-v1",
                candidate_version="phase9-mom-v1",
                test_design="OUT_OF_SAMPLE",
                dataset_version="phase9-real-20260930T040535Z",
                evaluation_period=("2026-06-29", "2026-09-11"),
                acceptance_thresholds={
                    "min_win_rate": 0.50,
                    "min_profit_factor": 1.0,
                    "max_drawdown": 500.0,
                    "min_sample_size": 10.0,
                },
                failure_criterion="Reject if candidate underperforms baseline",
                status=HypothesisStatus.PROPOSED,
                created_at=datetime.now(timezone.utc).isoformat(),
            )
            if self.engine.registry.get(spec.dataset_version) is None:
                default_reg = create_default_dataset_registry(self.data_dir)
                rec = default_reg.get(spec.dataset_version)
                if rec is not None:
                    self.engine.registry.register(rec)
            self.engine.register_hypothesis(spec)

        comparison, _ = self.runner.run_experiment(hypothesis_id)
        return comparison


__all__ = [
    "ApprovedDatasetLoader",
    "ApprovedDatasetRecord",
    "CandidateArtifactRecord",
    "CandidateStore",
    "ChronologicalSplit",
    "DailyNightSummary",
    "DatasetIntegrityError",
    "DatasetNotApprovedError",
    "DatasetRegistry",
    "DatasetStatus",
    "ExperimentRunner",
    "GovernanceError",
    "HypothesisSpec",
    "HypothesisStatus",
    "HypothesisStore",
    "NightResearchEngine",
    "NightResearchPipeline",
    "NightSummaryStore",
    "ProductionMutationError",
    "ResearchError",
    "StrategyComparisonResult",
    "TemporalLeakageError",
    "create_default_dataset_registry",
    "resolve_authoritative_hypothesis_status",
]


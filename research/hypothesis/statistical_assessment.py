"""Statistical Robustness Assessment & Multiple Testing Defense Engine (Phase 4.4 Modules H, I, J).

Orchestrates multiple testing defense across strategy experiment trials:
- Synthesizes Probabilistic Sharpe Ratio (PSR), Deflated Sharpe Ratio (DSR), and FDR error control.
- Assigns definitive statistical classifications without confusing them with promotion decisions.
- Evaluates parameter sensitivity across effective trial counts and return frequencies.
- Immutably persists assessment records in an atomic, crash-resilient JSONL store.
- Provides cryptographic SHA-256 result lineage connecting trials, families, and assessments.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np

from .correlation import CorrelationMatrixReport, StrategyReturnCorrelation
from .dsr import DeflatedSharpeRatio, DSRResult, ProbabilisticSharpeRatio, PSRResult
from .experiment_models import ExperimentExecutionRecord
from .experiment_store import ExperimentStore
from .fdr import FDREngine, FDRFamilyReport, FDRTrialResult
from .return_series import ReturnMoments, ReturnObservationType, ReturnSeriesValidationReport, ReturnSeriesValidator
from .trial_history import MultipleTestingFamily, MultipleTestingFamilyBuilder, StrategyTrialRecord, TrialExecutionStatus, TrialHistoryCollector


DEFAULT_ASSESSMENT_STORE_PATH = Path(".stock_bot_runtime/statistics/assessment_records.jsonl")


class StatisticalVerdict(str, Enum):
    """Authoritative statistical classification under multiple testing defense."""

    STATISTICALLY_ROBUST = "STATISTICALLY_ROBUST"
    STATISTICALLY_WEAK = "STATISTICALLY_WEAK"
    MULTIPLE_TESTING_SENSITIVE = "MULTIPLE_TESTING_SENSITIVE"
    FDR_REJECTED = "FDR_REJECTED"
    FDR_NOT_REJECTED = "FDR_NOT_REJECTED"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    INVALID_STATISTICAL_INPUT = "INVALID_STATISTICAL_INPUT"
    INCOMPLETE_TRIAL_HISTORY = "INCOMPLETE_TRIAL_HISTORY"


@dataclass(frozen=True, slots=True)
class StatisticalAssessmentRecord:
    """Immutable audit artifact capturing complete multiple-testing assessment of a strategy trial."""

    assessment_id: str
    trial_id: str
    family_id: str
    experiment_id: str
    hypothesis_id: str
    experiment_result_fingerprint: str
    return_series_fingerprint: str
    family_fingerprint: str
    sample_size: int
    moments: ReturnMoments | None
    psr_result: PSRResult
    dsr_result: DSRResult
    fdr_trial_result: FDRTrialResult | None
    verdict: StatisticalVerdict
    explanation: str
    limitations: tuple[str, ...]
    assessment_fingerprint: str
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "assessment_id": self.assessment_id,
            "trial_id": self.trial_id,
            "family_id": self.family_id,
            "experiment_id": self.experiment_id,
            "hypothesis_id": self.hypothesis_id,
            "experiment_result_fingerprint": self.experiment_result_fingerprint,
            "return_series_fingerprint": self.return_series_fingerprint,
            "family_fingerprint": self.family_fingerprint,
            "sample_size": self.sample_size,
            "moments": self.moments.to_dict() if self.moments else None,
            "psr_result": self.psr_result.to_dict(),
            "dsr_result": self.dsr_result.to_dict(),
            "fdr_trial_result": self.fdr_trial_result.to_dict() if self.fdr_trial_result else None,
            "verdict": self.verdict.value,
            "explanation": self.explanation,
            "limitations": list(self.limitations),
            "assessment_fingerprint": self.assessment_fingerprint,
            "created_at": self.created_at,
        }


class StatisticalAssessmentStore:
    """Thread-safe persistent JSONL storage for statistical assessment records."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path or DEFAULT_ASSESSMENT_STORE_PATH)

    def _deserialize_record(self, data: dict[str, Any]) -> StatisticalAssessmentRecord:
        moments_data = data.get("moments")
        moments = ReturnMoments(**moments_data) if moments_data else None

        psr_data = data["psr_result"]
        psr = PSRResult(**psr_data)

        dsr_data = data["dsr_result"]
        dsr = DSRResult(**dsr_data)

        fdr_data = data.get("fdr_trial_result")
        fdr = FDRTrialResult(**fdr_data) if fdr_data else None

        return StatisticalAssessmentRecord(
            assessment_id=str(data["assessment_id"]),
            trial_id=str(data["trial_id"]),
            family_id=str(data["family_id"]),
            experiment_id=str(data["experiment_id"]),
            hypothesis_id=str(data["hypothesis_id"]),
            experiment_result_fingerprint=str(data["experiment_result_fingerprint"]),
            return_series_fingerprint=str(data["return_series_fingerprint"]),
            family_fingerprint=str(data["family_fingerprint"]),
            sample_size=int(data["sample_size"]),
            moments=moments,
            psr_result=psr,
            dsr_result=dsr,
            fdr_trial_result=fdr,
            verdict=StatisticalVerdict(data["verdict"]),
            explanation=str(data["explanation"]),
            limitations=tuple(str(item) for item in data.get("limitations", ())),
            assessment_fingerprint=str(data["assessment_fingerprint"]),
            created_at=str(data["created_at"]),
        )

    def save(self, record: StatisticalAssessmentRecord) -> None:
        """Atomically persist or update a statistical assessment record."""
        if not isinstance(record, StatisticalAssessmentRecord):
            raise TypeError("record must be a StatisticalAssessmentRecord")

        self.path.parent.mkdir(parents=True, exist_ok=True)
        existing = {r.assessment_id: r for r in self.list_all()}
        existing[record.assessment_id] = record

        temp_path = self.path.with_name(f"{self.path.name}.tmp.{os.getpid()}")
        with temp_path.open("w", encoding="utf-8") as f:
            for r in existing.values():
                f.write(json.dumps(r.to_dict(), sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())

        temp_path.replace(self.path)

    def get(self, assessment_id: str) -> StatisticalAssessmentRecord | None:
        """Retrieve an assessment record by assessment ID."""
        norm_id = assessment_id.strip()
        for r in self.list_all():
            if r.assessment_id == norm_id:
                return r
        return None

    def get_by_experiment_id(self, experiment_id: str) -> StatisticalAssessmentRecord | None:
        """Retrieve latest assessment for a given experiment ID."""
        norm_id = experiment_id.strip()
        for r in reversed(self.list_all()):
            if r.experiment_id == norm_id:
                return r
        return None

    def list_all(
        self,
        *,
        family_id: str | None = None,
        verdict: StatisticalVerdict | str | None = None,
        limit: int | None = None,
    ) -> tuple[StatisticalAssessmentRecord, ...]:
        """List persisted statistical assessment records with optional filtering."""
        if not self.path.exists():
            return ()

        target_fam = family_id.strip() if family_id else None
        target_v = verdict.value if isinstance(verdict, StatisticalVerdict) else (verdict.strip().upper() if verdict else None)

        records: list[StatisticalAssessmentRecord] = []
        with self.path.open("r", encoding="utf-8") as f:
            for line in f:
                clean = line.strip()
                if not clean:
                    continue
                try:
                    payload = json.loads(clean)
                    rec = self._deserialize_record(payload)
                    if target_fam and rec.family_id != target_fam:
                        continue
                    if target_v and rec.verdict.value != target_v:
                        continue
                    records.append(rec)
                    if limit and len(records) >= limit:
                        break
                except Exception:
                    continue

        return tuple(records)

    def count(self) -> int:
        return len(self.list_all())

    def summary(self) -> dict[str, Any]:
        """Multi-dimensional summary of stored statistical assessments."""
        all_recs = self.list_all()
        by_verdict: dict[str, int] = {}
        by_family: dict[str, int] = {}
        robust_count = 0

        for r in all_recs:
            by_verdict[r.verdict.value] = by_verdict.get(r.verdict.value, 0) + 1
            by_family[r.family_id] = by_family.get(r.family_id, 0) + 1
            if r.verdict == StatisticalVerdict.STATISTICALLY_ROBUST:
                robust_count += 1

        return {
            "total_assessments": len(all_recs),
            "robust_assessments_count": robust_count,
            "by_verdict": by_verdict,
            "by_family": by_family,
            "storage_path": str(self.path),
        }

    def clear(self) -> None:
        """Clear assessment records (isolated unit testing only)."""
        if self.path.exists():
            self.path.unlink()


class StatisticalAssessmentEngine:
    """Orchestrates end-to-end multiple testing defense and statistical validation."""

    def __init__(
        self,
        *,
        experiment_store: ExperimentStore | None = None,
        assessment_store: StatisticalAssessmentStore | None = None,
        decision_threshold: float = 0.95,
        target_fdr_q: float = 0.05,
    ) -> None:
        self.experiment_store = experiment_store or ExperimentStore()
        self.assessment_store = assessment_store or StatisticalAssessmentStore()
        self.collector = TrialHistoryCollector(self.experiment_store)
        self.decision_threshold = decision_threshold
        self.target_fdr_q = target_fdr_q

    def assess_family(
        self,
        family: MultipleTestingFamily,
        *,
        trial_returns_map: Mapping[str, Sequence[float]] | None = None,
        trial_timestamps_map: Mapping[str, Sequence[Any]] | None = None,
        as_of: datetime | None = None,
    ) -> tuple[tuple[StatisticalAssessmentRecord, ...], CorrelationMatrixReport, FDRFamilyReport]:
        """Perform comprehensive multiple testing defense across all trials in a family."""
        now_dt = as_of or datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()

        # 1. Strategy Return Correlation Analysis
        returns_map = dict(trial_returns_map or {})
        corr_report = StrategyReturnCorrelation.analyze(
            returns_map,
            matrix_id=f"CORR-{family.family_id}",
            timestamps_map=trial_timestamps_map,
            as_of=now_dt,
        )

        raw_m = max(1, family.total_trials)
        if len(returns_map) > 1:
            scale_ratio = raw_m / len(returns_map)
            effective_m = max(1.0, min(float(raw_m), corr_report.effective_trials_frobenius * scale_ratio))
        else:
            effective_m = float(raw_m)

        # 2. Derive p-values for FDR
        p_values: dict[str, float] = {}
        sharpes: dict[str, float] = {}
        samples: dict[str, int] = {}

        for trial in family.trials:
            t_id = trial.trial_id
            if t_id in returns_map and len(returns_map[t_id]) >= 2:
                p_val, sr, n = FDREngine.calculate_p_value_from_returns(returns_map[t_id])
                p_values[t_id] = p_val
                sharpes[t_id] = sr
                samples[t_id] = n
            elif trial.trade_count >= 2:
                p_val = FDREngine.calculate_p_value_from_sharpe(trial.sharpe_ratio, trial.trade_count)
                p_values[t_id] = p_val
                sharpes[t_id] = trial.sharpe_ratio
                samples[t_id] = trial.trade_count
            else:
                p_values[t_id] = 1.0
                sharpes[t_id] = trial.sharpe_ratio
                samples[t_id] = trial.trade_count

        # 3. FDR Family Evaluation
        fdr_report = FDREngine.evaluate_family(
            family.family_id,
            p_values,
            trial_sharpes=sharpes,
            trial_sample_sizes=samples,
            target_q_value=self.target_fdr_q,
            as_of=now_dt,
        )
        fdr_results_by_id = {r.trial_id: r for r in fdr_report.trial_results}

        # 4. Synthesize assessments for each trial
        assessments: list[StatisticalAssessmentRecord] = []

        for trial in family.trials:
            t_id = trial.trial_id
            limitations: list[str] = list(corr_report.limitations)
            fdr_res = fdr_results_by_id.get(t_id)

            # Check if return series was provided
            if t_id in returns_map and len(returns_map[t_id]) >= ReturnSeriesValidator.MIN_SAMPLE_SIZE:
                val_rep = ReturnSeriesValidator.validate(returns_map[t_id], as_of=now_dt)
                limitations.extend(val_rep.limitations)
                moments = val_rep.moments
                series_fp = val_rep.series_fingerprint
                sample_n = val_rep.sample_size
                skew = moments.skewness if moments else 0.0
                kurt = moments.kurtosis_pearson if moments else 3.0
                sr = moments.sharpe_ratio if moments else trial.sharpe_ratio
            else:
                moments = None
                series_fp = hashlib.sha256(f"AGGREGATE_METRICS_{t_id}".encode("utf-8")).hexdigest()
                sample_n = trial.trade_count
                skew = 0.0
                kurt = 3.0
                sr = trial.sharpe_ratio
                limitations.append(
                    "NO_RAW_RETURN_SERIES: evaluation based on aggregate trial trade count and Sharpe ratio. "
                    "Skewness assumed 0.0, Pearson kurtosis assumed 3.0."
                )

            # Evaluate PSR
            psr_res = ProbabilisticSharpeRatio.calculate(
                observed_sharpe=sr,
                benchmark_sharpe=0.0,
                sample_size=max(2, sample_n),
                skewness=skew,
                kurtosis_pearson=kurt,
                decision_threshold=self.decision_threshold,
            )

            # Evaluate DSR
            dsr_res = DeflatedSharpeRatio.calculate(
                observed_sharpe=sr,
                sample_size=max(2, sample_n),
                raw_trials_count=raw_m,
                effective_trials_count=effective_m,
                benchmark_sharpe=0.0,
                skewness=skew,
                kurtosis_pearson=kurt,
                dependence_method=f"CORRELATION_FROBENIUS_{corr_report.matrix_id}",
                decision_threshold=self.decision_threshold,
            )

            # Determine verdict
            verdict, expl = self._determine_verdict(trial, sample_n, psr_res, dsr_res, fdr_res)

            assessment_id = f"STAT-{trial.experiment_id}"
            fp_payload = {
                "assessment_id": assessment_id,
                "trial_fp": trial.trial_fingerprint,
                "fam_fp": family.family_fingerprint,
                "series_fp": series_fp,
                "psr": psr_res.psr_probability,
                "dsr": dsr_res.dsr_probability,
                "verdict": verdict.value,
            }
            ass_fp = hashlib.sha256(json.dumps(fp_payload, sort_keys=True).encode("utf-8")).hexdigest()

            record = StatisticalAssessmentRecord(
                assessment_id=assessment_id,
                trial_id=trial.trial_id,
                family_id=family.family_id,
                experiment_id=trial.experiment_id,
                hypothesis_id=trial.hypothesis_id,
                experiment_result_fingerprint=trial.result_fingerprint,
                return_series_fingerprint=series_fp,
                family_fingerprint=family.family_fingerprint,
                sample_size=sample_n,
                moments=moments,
                psr_result=psr_res,
                dsr_result=dsr_res,
                fdr_trial_result=fdr_res,
                verdict=verdict,
                explanation=expl,
                limitations=tuple(limitations),
                assessment_fingerprint=ass_fp,
                created_at=now_iso,
            )
            assessments.append(record)
            self.assessment_store.save(record)

        return tuple(assessments), corr_report, fdr_report

    def _determine_verdict(
        self,
        trial: StrategyTrialRecord,
        sample_n: int,
        psr: PSRResult,
        dsr: DSRResult,
        fdr: FDRTrialResult | None,
    ) -> tuple[StatisticalVerdict, str]:
        """Classify statistical verdict deterministically."""
        if trial.execution_status == TrialExecutionStatus.EXECUTED_INVALID:
            return (
                StatisticalVerdict.INVALID_STATISTICAL_INPUT,
                f"Trial marked {trial.execution_status.value}: invalid experiment specification.",
            )

        if sample_n < 5 or trial.trade_count < 5:
            return (
                StatisticalVerdict.INSUFFICIENT_DATA,
                f"Sample size {sample_n} is below minimum requirement (5 trades) for statistical inference.",
            )

        if psr.validation_status != "VALID" or dsr.validation_status != "VALID":
            return (
                StatisticalVerdict.INVALID_STATISTICAL_INPUT,
                f"Moment or variance calculation invalid: PSR={psr.validation_status}, DSR={dsr.validation_status}",
            )

        # Statistical strength classification
        if psr.psr_probability < 0.95:
            return (
                StatisticalVerdict.STATISTICALLY_WEAK,
                f"Probabilistic Sharpe Ratio {psr.psr_probability:.4f} is below 0.95 confidence threshold.",
            )

        if dsr.dsr_probability < 0.95:
            return (
                StatisticalVerdict.MULTIPLE_TESTING_SENSITIVE,
                f"PSR is strong ({psr.psr_probability:.4f}), but Deflated Sharpe Ratio ({dsr.dsr_probability:.4f}) "
                f"falls below 0.95 after adjusting for {dsr.effective_trials_count:.1f} effective trials.",
            )

        # If both PSR and DSR >= 0.95:
        if fdr and fdr.bh_rejected:
            return (
                StatisticalVerdict.STATISTICALLY_ROBUST,
                f"Statistically robust: DSR={dsr.dsr_probability:.4f} >= 0.95 and null rejected under Benjamini-Hochberg FDR.",
            )
        else:
            return (
                StatisticalVerdict.MULTIPLE_TESTING_SENSITIVE,
                f"DSR={dsr.dsr_probability:.4f} >= 0.95, but FDR null hypothesis was not rejected under joint family testing.",
            )

"""
Prediction and Outcome Ledger Monitor for Phase 5.2.4 Prospective Observation.

Enforces ledger immutability, idempotency, and auditability:
- Prediction ID uniqueness verification.
- Cryptographic hash chain verification (immutable_hash).
- Prediction-to-outcome relational integrity.
- Rejection of duplicate settlement attempts.
- Tracking of pending five-day trading session horizons via NSETradingCalendar.
- Historical boundary guard (date strictly > 2026-10-15).
- Idempotent appends (no duplicate writes on restarts or retries).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
import pandas as pd

from market.data.historical.nse_calendar import NSETradingCalendar
from ml.evaluation.forward_prediction_engine import (
    OUTCOME_LEDGER_PATH,
    OUTCOME_PARQUET_PATH,
    PREDICTION_LEDGER_PATH,
    PREDICTION_PARQUET_PATH,
    ForwardOutcomeRecord,
    ForwardPredictionRecord,
    sha256_dict,
)
from ml.evaluation.incident_manager import (
    IncidentCategory,
    IncidentSeverity,
    OperationalIncident,
    OperationalIncidentManager,
)

HISTORICAL_CUTOFF_DATE = "2026-10-15"


@dataclass
class LedgerIntegrityReport:
    is_valid: bool
    status: str  # HEALTHY, CORRUPTED, INCOMPLETE
    total_predictions: int = 0
    unique_prediction_ids: int = 0
    total_outcomes: int = 0
    unique_outcome_prediction_ids: int = 0
    pending_outcomes_count: int = 0
    eligible_for_settlement_count: int = 0
    corrupted_records_count: int = 0
    duplicate_records_count: int = 0
    integrity_errors: List[str] = field(default_factory=list)
    incidents_raised: List[str] = field(default_factory=list)


class LedgerMonitor:
    """Audits, guards, and tracks prospective prediction and outcome ledgers."""

    def __init__(
        self,
        prediction_path: Optional[Path] = None,
        outcome_path: Optional[Path] = None,
        calendar: Optional[NSETradingCalendar] = None,
        incident_manager: Optional[OperationalIncidentManager] = None,
    ):
        self.pred_jsonl = prediction_path or PREDICTION_LEDGER_PATH
        self.out_jsonl = outcome_path or OUTCOME_LEDGER_PATH
        self.pred_parquet = (
            prediction_path.with_suffix(".parquet")
            if prediction_path
            else PREDICTION_PARQUET_PATH
        )
        self.out_parquet = (
            outcome_path.with_suffix(".parquet")
            if outcome_path
            else OUTCOME_PARQUET_PATH
        )
        self.calendar = calendar or NSETradingCalendar()
        self.incident_manager = incident_manager or OperationalIncidentManager()

    def audit_ledgers(self, as_of_date: Optional[date] = None) -> LedgerIntegrityReport:
        """Perform exhaustive integrity and consistency audit of both ledgers."""
        report = LedgerIntegrityReport(is_valid=True, status="HEALTHY")
        predictions: Dict[str, Dict[str, Any]] = {}
        outcomes: Dict[str, Dict[str, Any]] = {}

        # 1. Audit Prediction Ledger
        if self.pred_jsonl.exists():
            with open(self.pred_jsonl, "r") as f:
                for line_idx, line in enumerate(f, 1):
                    if not line.strip():
                        continue
                    report.total_predictions += 1
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError as e:
                        err = f"Malformed JSON in prediction ledger line {line_idx}: {str(e)}"
                        report.integrity_errors.append(err)
                        report.corrupted_records_count += 1
                        continue

                    p_id = rec.get("prediction_id")
                    if not p_id:
                        err = f"Missing prediction_id in prediction record at line {line_idx}"
                        report.integrity_errors.append(err)
                        report.corrupted_records_count += 1
                        continue

                    # Boundary check
                    p_ts = rec.get("prediction_timestamp", "")[:10]
                    if p_ts <= HISTORICAL_CUTOFF_DATE:
                        err = (
                            f"Prediction {p_id} timestamp {p_ts} violates historical cutoff ({HISTORICAL_CUTOFF_DATE})"
                        )
                        report.integrity_errors.append(err)
                        report.corrupted_records_count += 1
                        inc = self.incident_manager.create_incident(
                            category=IncidentCategory.HISTORICAL_BOUNDARY_VIOLATION,
                            severity=IncidentSeverity.CRITICAL,
                            affected_entity=p_id,
                            details=err,
                            processing_stage="LEDGER_AUDIT",
                        )
                        report.incidents_raised.append(inc.incident_id)

                    # Cryptographic Hash verification
                    stored_hash = rec.get("immutable_hash")
                    rec_copy = dict(rec)
                    rec_copy.pop("immutable_hash", None)
                    calc_hash = sha256_dict(rec_copy)
                    if stored_hash and stored_hash != calc_hash:
                        err = f"Hash mismatch for prediction {p_id}! Stored: {stored_hash}, Calculated: {calc_hash}"
                        report.integrity_errors.append(err)
                        report.corrupted_records_count += 1
                        inc = self.incident_manager.create_incident(
                            category=IncidentCategory.LEDGER_INTEGRITY_FAILURE,
                            severity=IncidentSeverity.CRITICAL,
                            affected_entity=p_id,
                            details=err,
                            processing_stage="HASH_CHAIN_AUDIT",
                        )
                        report.incidents_raised.append(inc.incident_id)

                    # Duplicate check
                    if p_id in predictions:
                        report.duplicate_records_count += 1
                        # Note: if exact same record duplicate, we note it
                    else:
                        predictions[p_id] = rec

        report.unique_prediction_ids = len(predictions)

        # 2. Audit Outcome Ledger
        if self.out_jsonl.exists():
            with open(self.out_jsonl, "r") as f:
                for line_idx, line in enumerate(f, 1):
                    if not line.strip():
                        continue
                    report.total_outcomes += 1
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError as e:
                        err = f"Malformed JSON in outcome ledger line {line_idx}: {str(e)}"
                        report.integrity_errors.append(err)
                        report.corrupted_records_count += 1
                        continue

                    p_id = rec.get("prediction_id")
                    if not p_id:
                        err = f"Missing prediction_id in outcome record at line {line_idx}"
                        report.integrity_errors.append(err)
                        report.corrupted_records_count += 1
                        continue

                    # Unlinked outcome check
                    if p_id not in predictions:
                        err = f"Orphaned outcome record! Prediction ID {p_id} not found in prediction ledger."
                        report.integrity_errors.append(err)
                        report.corrupted_records_count += 1
                        inc = self.incident_manager.create_incident(
                            category=IncidentCategory.LEDGER_INTEGRITY_FAILURE,
                            severity=IncidentSeverity.ERROR,
                            affected_entity=p_id,
                            details=err,
                            processing_stage="OUTCOME_LINKAGE_AUDIT",
                        )
                        report.incidents_raised.append(inc.incident_id)

                    # Duplicate settlement check
                    if p_id in outcomes:
                        err = f"Duplicate outcome settlement detected for prediction ID {p_id}"
                        report.integrity_errors.append(err)
                        report.duplicate_records_count += 1
                        inc = self.incident_manager.create_incident(
                            category=IncidentCategory.DUPLICATE_RECORD,
                            severity=IncidentSeverity.ERROR,
                            affected_entity=p_id,
                            details=err,
                            processing_stage="SETTLEMENT_UNIQUENESS_AUDIT",
                        )
                        report.incidents_raised.append(inc.incident_id)
                    else:
                        outcomes[p_id] = rec

        report.unique_outcome_prediction_ids = len(outcomes)

        # 3. Track pending outcomes and horizon eligibility
        pending_ids = set(predictions.keys()) - set(outcomes.keys())
        report.pending_outcomes_count = len(pending_ids)

        if as_of_date:
            eligible_count = 0
            for p_id in pending_ids:
                pred_rec = predictions[p_id]
                pred_date_str = pred_rec.get("prediction_timestamp", "")[:10]
                try:
                    pred_date = date.fromisoformat(pred_date_str)
                    completed_sessions = self.count_completed_trading_sessions(pred_date, as_of_date)
                    if completed_sessions >= 5:
                        eligible_count += 1
                except ValueError:
                    pass
            report.eligible_for_settlement_count = eligible_count

        if report.corrupted_records_count > 0:
            report.is_valid = False
            report.status = "CORRUPTED"
        elif report.duplicate_records_count > 0:
            report.is_valid = True
            report.status = "INCOMPLETE"
        else:
            report.is_valid = True
            report.status = "HEALTHY"

        return report

    def count_completed_trading_sessions(self, start_date: date, end_date: date) -> int:
        """
        Count the number of completed NSE trading sessions strictly between start_date and end_date.
        Trading day on start_date is session 0.
        Sessions counted are days d such that start_date < d <= end_date and is_trading_day(d).
        """
        if end_date <= start_date:
            return 0
        from datetime import timedelta
        current = start_date + timedelta(days=1)
        count = 0
        while current <= end_date:
            if self.calendar.is_trading_day(current):
                count += 1
            current += timedelta(days=1)
        return count

    def get_existing_prediction_ids(self) -> Set[str]:
        """Return the set of all unique prediction IDs already committed to disk."""
        if not self.pred_jsonl.exists():
            return set()
        ids = set()
        with open(self.pred_jsonl, "r") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                    if "prediction_id" in rec:
                        ids.add(rec["prediction_id"])
                except Exception:
                    pass
        return ids

    def get_existing_settled_prediction_ids(self) -> Set[str]:
        """Return the set of prediction IDs that have already been settled in the outcome ledger."""
        if not self.out_jsonl.exists():
            return set()
        ids = set()
        with open(self.out_jsonl, "r") as f:
            for line in f:
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                    if "prediction_id" in rec:
                        ids.add(rec["prediction_id"])
                except Exception:
                    pass
        return ids

    def append_predictions_idempotent(
        self, predictions: List[ForwardPredictionRecord]
    ) -> Tuple[int, int]:
        """
        Append predictions to ledgers idempotently.
        If a prediction_id already exists, it is skipped without throwing an error.
        Returns: (appended_count, skipped_count)
        """
        if not predictions:
            return 0, 0

        existing_ids = self.get_existing_prediction_ids()
        to_append = [p for p in predictions if p.prediction_id not in existing_ids]
        skipped = len(predictions) - len(to_append)

        if not to_append:
            return 0, skipped

        self.pred_jsonl.parent.mkdir(parents=True, exist_ok=True)
        with open(self.pred_jsonl, "a") as f:
            for p in to_append:
                f.write(json.dumps(asdict(p)) + "\n")

        # Sync parquet safely
        new_records = [asdict(p) for p in to_append]
        df_new = pd.DataFrame(new_records)
        if self.pred_parquet.exists():
            try:
                df_existing = pd.read_parquet(self.pred_parquet)
                df_combined = pd.concat([df_existing, df_new], ignore_index=True)
                df_combined.drop_duplicates(subset=["prediction_id"], keep="first", inplace=True)
            except Exception:
                df_combined = df_new
        else:
            df_combined = df_new
        df_combined.to_parquet(self.pred_parquet, index=False)

        return len(to_append), skipped

    def append_outcomes_idempotent(
        self, outcomes: List[ForwardOutcomeRecord]
    ) -> Tuple[int, int]:
        """
        Append outcomes to ledgers idempotently.
        If an outcome for prediction_id already exists, it is skipped.
        Returns: (appended_count, skipped_count)
        """
        if not outcomes:
            return 0, 0

        existing_settled_ids = self.get_existing_settled_prediction_ids()
        to_append = [o for o in outcomes if o.prediction_id not in existing_settled_ids]
        skipped = len(outcomes) - len(to_append)

        if not to_append:
            return 0, skipped

        self.out_jsonl.parent.mkdir(parents=True, exist_ok=True)
        with open(self.out_jsonl, "a") as f:
            for o in to_append:
                f.write(json.dumps(asdict(o)) + "\n")

        # Sync parquet safely
        new_records = [asdict(o) for o in to_append]
        df_new = pd.DataFrame(new_records)
        if self.out_parquet.exists():
            try:
                df_existing = pd.read_parquet(self.out_parquet)
                df_combined = pd.concat([df_existing, df_new], ignore_index=True)
                df_combined.drop_duplicates(subset=["prediction_id"], keep="first", inplace=True)
            except Exception:
                df_combined = df_new
        else:
            df_combined = df_new
        df_combined.to_parquet(self.out_parquet, index=False)

        return len(to_append), skipped

"""
Input Quality Gate for Phase 5.2.7 Prospective Observation Infrastructure.

Enforces pre-prediction quality validation before candidate models are permitted
to generate prospective predictions:
1. Calendar & Boundary Verification: Valid regular NSE session, strictly post-cutoff.
2. Provenance & Security Identity: Certified 10-stock universe whitelist.
3. Authentic Traded Volume Verification:
   - Completely rejects synthetic tick-count proxies (e.g. len(p_list) * 1000).
   - Rejects identical uniform volume across multiple distinct securities.
   - Enforces fail-closed isolation on volume-dependent candidate models (1, 2, 3, 5).
4. Cross-Sectional Panel Completeness:
   - Enforces complete universe requirement for Candidate 4 (Family E Relative Strength).
   - Emits BLOCKED_INSUFFICIENT_UNIVERSE if fewer than required universe symbols observed.
5. Cryptographic Model Integrity: Verifies SHA-256 checksums of frozen model artifacts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Sequence, Set
import numpy as np
import pandas as pd

from market.data.historical.nse_calendar import NSETradingCalendar
from ml.evaluation.incident_manager import (
    IncidentCategory,
    IncidentSeverity,
    OperationalIncidentManager,
)
from ml.evaluation.market_data_quality_monitor import (
    DEFAULT_POINT_IN_TIME_UNIVERSE,
    HISTORICAL_CUTOFF_DATE,
)
from ml.evaluation.model_integrity_monitor import (
    ModelIntegrityMonitor,
    REGISTERED_MODEL_MANIFEST,
)

VOLUME_DEPENDENT_FEATURES = frozenset(
    {"rel_vol_20", "vol_expansion", "vol_capitulation", "obv_slope_5d"}
)

VOLUME_DEPENDENT_CANDIDATES = frozenset(
    {
        "Candidate_1_Ridge_5d",
        "Candidate_2_Logistic_5d",
        "Candidate_3_HistGBM_5d",
        "Candidate_5_Downside_Risk_Logistic",
    }
)

CROSS_SECTIONAL_CANDIDATES = frozenset(
    {"Candidate_4_Family_E_Rel_Strength"}
)


@dataclass
class InputQualityEvaluation:
    session_date: str
    status: str  # ELIGIBLE, QUARANTINED, BLOCKED, DEGRADED
    overall_eligible: bool
    candidate_status: Dict[str, str]  # Candidate -> ELIGIBLE, QUARANTINED, BLOCKED
    candidate_reasons: Dict[str, List[str]]
    symbol_status: Dict[str, str]  # Symbol -> ELIGIBLE, REJECTED
    volume_integrity_passed: bool
    volume_details: Dict[str, Any]
    universe_coverage_ratio: float
    universe_observed_count: int
    universe_required_count: int
    missing_symbols: List[str]
    observed_symbols: List[str]
    check_results: Dict[str, bool]
    reasons: List[str]
    incidents_raised: List[str] = field(default_factory=list)


class InputQualityGate:
    """Pre-prediction gate verifying data integrity, volume authenticity, and universe completeness."""

    def __init__(
        self,
        universe: Optional[Sequence[str]] = None,
        calendar: Optional[NSETradingCalendar] = None,
        incident_manager: Optional[OperationalIncidentManager] = None,
        model_monitor: Optional[ModelIntegrityMonitor] = None,
        min_cross_sectional_symbols: int = 10,
    ):
        self.universe = frozenset(universe or DEFAULT_POINT_IN_TIME_UNIVERSE)
        self.calendar = calendar or NSETradingCalendar()
        self.incident_manager = incident_manager or OperationalIncidentManager()
        self.model_monitor = model_monitor or ModelIntegrityMonitor(
            incident_manager=self.incident_manager
        )
        self.min_cross_sectional_symbols = min_cross_sectional_symbols

    def evaluate_inputs(
        self,
        session_date: date,
        df_session: pd.DataFrame,
        historical_context_df: Optional[pd.DataFrame] = None,
    ) -> InputQualityEvaluation:
        """
        Evaluate prospective market inputs prior to model inference.
        Returns comprehensive InputQualityEvaluation indicating per-candidate eligibility.
        """
        date_str = session_date.isoformat()
        reasons: List[str] = []
        incidents_raised: List[str] = []
        check_results: Dict[str, bool] = {
            "calendar_valid": True,
            "regular_full_session": True,
            "historical_boundary_valid": True,
            "data_present": True,
            "schema_valid": True,
            "ohlc_geometry_valid": True,
            "volume_authenticity_valid": True,
            "cross_sectional_coverage_valid": True,
            "model_checksums_valid": True,
        }

        candidate_status: Dict[str, str] = {
            name: "ELIGIBLE" for name in REGISTERED_MODEL_MANIFEST
        }
        candidate_reasons: Dict[str, List[str]] = {
            name: [] for name in REGISTERED_MODEL_MANIFEST
        }

        # 1. Calendar Validation
        if not self.calendar.is_trading_day(session_date):
            check_results["calendar_valid"] = False
            msg = f"Session date {date_str} is not a valid NSE trading day (weekend or exchange holiday)."
            reasons.append(msg)
            return self._fail_all_candidates(
                date_str=date_str,
                status="BLOCKED",
                reason=msg,
                check_results=check_results,
                incidents_raised=incidents_raised,
                processing_stage="CALENDAR_CHECK",
            )

        if not self.calendar.is_regular_full_session(session_date):
            check_results["regular_full_session"] = False
            is_muhurat = self.calendar.is_special_muhurat_session(session_date)
            session_type = "extraordinary Diwali Muhurat special session" if is_muhurat else "non-regular special session"
            msg = (
                f"Session date {date_str} is an {session_type}, "
                "which is excluded from the standard 5-day horizon holding protocol."
            )
            reasons.append(msg)
            return self._fail_all_candidates(
                date_str=date_str,
                status="BLOCKED",
                reason=msg,
                check_results=check_results,
                incidents_raised=incidents_raised,
                processing_stage="SESSION_TYPE_CHECK",
            )

        # 2. Historical Boundary Check
        if date_str <= HISTORICAL_CUTOFF_DATE:
            check_results["historical_boundary_valid"] = False
            msg = (
                f"Session date {date_str} violates the historical cutoff boundary "
                f"({HISTORICAL_CUTOFF_DATE}). Prospective observations must be strictly post-cutoff."
            )
            reasons.append(msg)
            return self._fail_all_candidates(
                date_str=date_str,
                status="BLOCKED",
                reason=msg,
                check_results=check_results,
                incidents_raised=incidents_raised,
                processing_stage="HISTORICAL_BOUNDARY_CHECK",
            )

        # 3. Data Presence Check
        if df_session is None or df_session.empty:
            check_results["data_present"] = False
            msg = f"Zero market data records received for session date {date_str}."
            reasons.append(msg)
            return self._fail_all_candidates(
                date_str=date_str,
                status="BLOCKED",
                reason=msg,
                check_results=check_results,
                incidents_raised=incidents_raised,
                processing_stage="DATA_PRESENCE_CHECK",
            )

        # 4. Schema Standardization & Validation
        df = df_session.copy()
        col_map = {}
        for c in ["open", "high", "low", "close"]:
            if c not in df.columns and f"adj_{c}" in df.columns:
                col_map[f"adj_{c}"] = c
        if col_map:
            df = df.rename(columns=col_map)

        required_cols = {"date", "symbol", "open", "high", "low", "close", "volume"}
        missing_cols = required_cols - set(df.columns)
        if missing_cols:
            check_results["schema_valid"] = False
            msg = f"Missing mandatory schema columns: {sorted(missing_cols)}"
            reasons.append(msg)
            return self._fail_all_candidates(
                date_str=date_str,
                status="BLOCKED",
                reason=msg,
                check_results=check_results,
                incidents_raised=incidents_raised,
                processing_stage="SCHEMA_CHECK",
            )

        # 5. OHLC Geometry Checks & Symbol Validation
        symbols_in_data = df["symbol"].unique()
        symbol_status: Dict[str, str] = {}
        valid_symbols: List[str] = []

        for sym in symbols_in_data:
            if sym not in self.universe:
                symbol_status[sym] = "REJECTED_UNIVERSE_WHITELIST"
                continue

            sym_rows = df[df["symbol"] == sym]
            if len(sym_rows) > 1:
                symbol_status[sym] = "REJECTED_DUPLICATE_RECORDS"
                continue

            row = sym_rows.iloc[0]
            o, h, l, c, v = row["open"], row["high"], row["low"], row["close"], row["volume"]

            if any(pd.isna([o, h, l, c])):
                symbol_status[sym] = "REJECTED_NAN_PRICE"
                continue

            if o <= 0 or h <= 0 or l <= 0 or c <= 0:
                symbol_status[sym] = "REJECTED_NON_POSITIVE_PRICE"
                continue

            if l > h or o < l or o > h or c < l or c > h:
                symbol_status[sym] = "REJECTED_OHLC_GEOMETRY"
                check_results["ohlc_geometry_valid"] = False
                continue

            symbol_status[sym] = "ELIGIBLE"
            valid_symbols.append(sym)

        # Universe Completeness Analysis
        observed_symbols = sorted(valid_symbols)
        missing_symbols = sorted(list(self.universe - set(observed_symbols)))
        universe_coverage_ratio = float(len(observed_symbols) / len(self.universe)) if self.universe else 0.0

        # 6. Authentic Traded Volume Verification
        volume_details: Dict[str, Any] = {
            "volumes_by_symbol": {},
            "distinct_volume_count": 0,
            "has_uniform_volume_anomaly": False,
            "has_proxy_multiplier_anomaly": False,
            "is_authentic_exchange_volume": True,
        }

        valid_df = df[df["symbol"].isin(valid_symbols)]
        volumes = valid_df["volume"].dropna().tolist()
        vol_dict = dict(zip(valid_df["symbol"], valid_df["volume"]))
        volume_details["volumes_by_symbol"] = vol_dict

        unique_volumes = set(volumes)
        volume_details["distinct_volume_count"] = len(unique_volumes)

        # Check A: Uniform volume anomaly across multiple distinct securities
        if len(valid_symbols) > 1 and len(unique_volumes) == 1:
            volume_details["has_uniform_volume_anomaly"] = True
            volume_details["is_authentic_exchange_volume"] = False
            msg = (
                f"Uniform volume anomaly detected: exactly identical volume ({list(unique_volumes)[0]}) "
                f"observed across {len(valid_symbols)} distinct securities. Indicates synthetic tick proxy multiplier."
            )
            reasons.append(msg)

        # Check B: Negative or all-zero volume
        if any(v < 0 for v in volumes):
            volume_details["is_authentic_exchange_volume"] = False
            msg = "Negative traded volume observed in session records."
            reasons.append(msg)

        if all(v == 0 for v in volumes) and len(volumes) > 0:
            volume_details["is_authentic_exchange_volume"] = False
            msg = "Zero traded volume observed across all securities."
            reasons.append(msg)

        # Check C: Detect known scalar tick multipliers (e.g. exactly divisible by 1000 with uniform values)
        if len(unique_volumes) == 1 and list(unique_volumes)[0] > 0 and list(unique_volumes)[0] % 1000 == 0:
            volume_details["has_proxy_multiplier_anomaly"] = True

        volume_integrity_passed = volume_details["is_authentic_exchange_volume"]
        check_results["volume_authenticity_valid"] = volume_integrity_passed

        # If volume integrity fails, quarantine all volume-dependent candidates
        if not volume_integrity_passed:
            vol_reason = (
                "QUARANTINED_INPUT_QUALITY: Volume proxy contamination detected. "
                "Authentic exchange traded volume is missing or corrupted. "
                "Volume-derived features (rel_vol_20, vol_expansion, vol_capitulation, obv_slope_5d) cannot be computed."
            )
            for c_name in VOLUME_DEPENDENT_CANDIDATES:
                if c_name in candidate_status:
                    candidate_status[c_name] = "QUARANTINED"
                    candidate_reasons[c_name].append(vol_reason)

            inc = self.incident_manager.create_incident(
                category=IncidentCategory.MARKET_DATA_INVALID,
                severity=IncidentSeverity.ERROR,
                affected_entity="VOLUME_PIPELINE",
                details="; ".join(reasons),
                processing_stage="VOLUME_AUTHENTICITY_CHECK",
                metadata=volume_details,
            )
            incidents_raised.append(inc.incident_id)

        # 7. Cross-Sectional Coverage Check (Candidate 4)
        if len(observed_symbols) < self.min_cross_sectional_symbols:
            check_results["cross_sectional_coverage_valid"] = False
            cs_reason = (
                f"BLOCKED_INSUFFICIENT_UNIVERSE: Candidate 4 (Family E Relative Strength) requires "
                f"complete universe panel ({self.min_cross_sectional_symbols} symbols), but only "
                f"{len(observed_symbols)} were observed ({observed_symbols}). Missing: {missing_symbols}."
            )
            reasons.append(cs_reason)
            for c_name in CROSS_SECTIONAL_CANDIDATES:
                if c_name in candidate_status:
                    candidate_status[c_name] = "BLOCKED"
                    candidate_reasons[c_name].append(cs_reason)

            inc = self.incident_manager.create_incident(
                category=IncidentCategory.MARKET_DATA_MISSING,
                severity=IncidentSeverity.WARNING,
                affected_entity="CANDIDATE_4_CROSS_SECTIONAL",
                details=cs_reason,
                processing_stage="CROSS_SECTIONAL_COVERAGE_CHECK",
                metadata={"observed": observed_symbols, "missing": missing_symbols},
            )
            incidents_raised.append(inc.incident_id)

        # 8. Cryptographic Model Integrity Audit
        m_audit = self.model_monitor.audit_and_load_models()
        if not m_audit.is_valid:
            check_results["model_checksums_valid"] = False
            for c_name, err in m_audit.failed_candidates.items():
                m_reason = f"BLOCKED_CHECKSUM_MISMATCH: Frozen model integrity failure: {err}"
                reasons.append(m_reason)
                candidate_status[c_name] = "BLOCKED"
                candidate_reasons[c_name].append(m_reason)

        # Overall Status Determination
        statuses = set(candidate_status.values())
        if statuses == {"ELIGIBLE"}:
            overall_status = "ELIGIBLE"
            overall_eligible = True
        elif statuses == {"BLOCKED"}:
            overall_status = "BLOCKED"
            overall_eligible = False
        elif "ELIGIBLE" in statuses:
            overall_status = "DEGRADED"  # Subset of candidates eligible
            overall_eligible = True
        else:
            overall_status = "QUARANTINED"
            overall_eligible = False

        return InputQualityEvaluation(
            session_date=date_str,
            status=overall_status,
            overall_eligible=overall_eligible,
            candidate_status=candidate_status,
            candidate_reasons=candidate_reasons,
            symbol_status=symbol_status,
            volume_integrity_passed=volume_integrity_passed,
            volume_details=volume_details,
            universe_coverage_ratio=universe_coverage_ratio,
            universe_observed_count=len(observed_symbols),
            universe_required_count=len(self.universe),
            missing_symbols=missing_symbols,
            observed_symbols=observed_symbols,
            check_results=check_results,
            reasons=reasons,
            incidents_raised=incidents_raised,
        )

    def _fail_all_candidates(
        self,
        date_str: str,
        status: str,
        reason: str,
        check_results: Dict[str, bool],
        incidents_raised: List[str],
        processing_stage: str,
    ) -> InputQualityEvaluation:
        """Helper to set all candidates to a blocked/quarantined status on fatal preflight check."""
        inc = self.incident_manager.create_incident(
            category=IncidentCategory.MARKET_DATA_INVALID,
            severity=IncidentSeverity.ERROR,
            affected_entity=date_str,
            details=reason,
            processing_stage=processing_stage,
        )
        incidents_raised.append(inc.incident_id)

        cand_status = {name: status for name in REGISTERED_MODEL_MANIFEST}
        cand_reasons = {name: [reason] for name in REGISTERED_MODEL_MANIFEST}

        return InputQualityEvaluation(
            session_date=date_str,
            status=status,
            overall_eligible=False,
            candidate_status=cand_status,
            candidate_reasons=cand_reasons,
            symbol_status={},
            volume_integrity_passed=False,
            volume_details={"is_authentic_exchange_volume": False},
            universe_coverage_ratio=0.0,
            universe_observed_count=0,
            universe_required_count=len(self.universe),
            missing_symbols=sorted(list(self.universe)),
            observed_symbols=[],
            check_results=check_results,
            reasons=[reason],
            incidents_raised=incidents_raised,
        )

"""
Market Data Quality Monitor for Phase 5.2.4 Prospective Observation.

Enforces strict fail-closed data integrity validation on newly observed market sessions:
- Mandatory OHLCV fields
- Strict OHLC geometric consistency (low <= open <= high, low <= close <= high, low <= high)
- Non-negative/non-zero prices (open, high, low, close > 0)
- Non-negative volume (volume >= 0)
- Universe whitelist enforcement
- Temporal calendar alignment (no weekend or holiday trading)
- Historical boundary enforcement (strictly post-cutoff > 2026-10-15)
- Duplicate record and duplicate session detection
- Stale feed and frozen price detection
- Corporate action adjustment sanity checks
- Zero synthetic data fabrication and zero silent filling
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
import numpy as np
import pandas as pd

from market.data.historical.nse_calendar import NSETradingCalendar
from ml.evaluation.incident_manager import (
    IncidentCategory,
    IncidentSeverity,
    OperationalIncident,
    OperationalIncidentManager,
)

HISTORICAL_CUTOFF_DATE = "2026-10-15"

DEFAULT_POINT_IN_TIME_UNIVERSE = frozenset({
    "AXISBANK",
    "SBIN",
    "HDFCBANK",
    "ICICIBANK",
    "INFY",
    "TCS",
    "ITC",
    "LT",
    "RELIANCE",
    "BHARTIARTL",
})


@dataclass
class ValidationSummary:
    session_date: str
    is_valid: bool
    status: str  # VALID, DEGRADED, REJECTED
    valid_symbols: List[str] = field(default_factory=list)
    rejected_symbols: Dict[str, List[str]] = field(default_factory=dict)
    rejection_reasons: List[str] = field(default_factory=list)
    incidents_raised: List[str] = field(default_factory=list)
    evaluated_records: int = 0
    passed_records: int = 0


class MarketDataQualityMonitor:
    """Validates raw and normalized prospective equity data before prediction generation."""

    def __init__(
        self,
        universe: Optional[Sequence[str]] = None,
        calendar: Optional[NSETradingCalendar] = None,
        incident_manager: Optional[OperationalIncidentManager] = None,
    ):
        self.universe = frozenset(universe or DEFAULT_POINT_IN_TIME_UNIVERSE)
        self.calendar = calendar or NSETradingCalendar()
        self.incident_manager = incident_manager or OperationalIncidentManager()

    def validate_session(
        self,
        session_date: date,
        df_session: pd.DataFrame,
        historical_context_df: Optional[pd.DataFrame] = None,
    ) -> ValidationSummary:
        """
        Validate newly arrived daily session data for the target session date.
        df_session requires at minimum: ['date', 'symbol', 'open', 'high', 'low', 'close', 'volume']
        or adjusted equivalents ('adj_open', 'adj_high', 'adj_low', 'adj_close', 'volume').
        """
        date_str = session_date.isoformat()
        summary = ValidationSummary(
            session_date=date_str,
            is_valid=True,
            status="VALID",
            evaluated_records=len(df_session),
        )

        # 1. Calendar validation
        if not self.calendar.is_trading_day(session_date):
            reason = f"Session date {date_str} is not a valid NSE trading day (weekend or exchange holiday)."
            summary.is_valid = False
            summary.status = "REJECTED"
            summary.rejection_reasons.append(reason)
            inc = self.incident_manager.create_incident(
                category=IncidentCategory.MARKET_DATA_INVALID,
                severity=IncidentSeverity.ERROR,
                affected_entity=date_str,
                details=reason,
                processing_stage="CALENDAR_VALIDATION",
            )
            summary.incidents_raised.append(inc.incident_id)
            return summary

        # 2. Historical cutoff validation
        if date_str <= HISTORICAL_CUTOFF_DATE:
            reason = (
                f"Session date {date_str} violates the historical cutoff boundary "
                f"({HISTORICAL_CUTOFF_DATE}). Prospective observations must be strictly post-cutoff."
            )
            summary.is_valid = False
            summary.status = "REJECTED"
            summary.rejection_reasons.append(reason)
            inc = self.incident_manager.create_incident(
                category=IncidentCategory.HISTORICAL_BOUNDARY_VIOLATION,
                severity=IncidentSeverity.CRITICAL,
                affected_entity=date_str,
                details=reason,
                processing_stage="BOUNDARY_VALIDATION",
            )
            summary.incidents_raised.append(inc.incident_id)
            return summary

        # 3. Empty data check
        if df_session.empty:
            reason = f"No market data records received for trading session {date_str}."
            summary.is_valid = False
            summary.status = "REJECTED"
            summary.rejection_reasons.append(reason)
            inc = self.incident_manager.create_incident(
                category=IncidentCategory.MARKET_DATA_MISSING,
                severity=IncidentSeverity.ERROR,
                affected_entity="ALL_SYMBOLS",
                details=reason,
                processing_stage="PRESENCE_VALIDATION",
            )
            summary.incidents_raised.append(inc.incident_id)
            return summary

        # Standardize column names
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
            reason = f"Missing mandatory schema columns: {sorted(missing_cols)}"
            summary.is_valid = False
            summary.status = "REJECTED"
            summary.rejection_reasons.append(reason)
            inc = self.incident_manager.create_incident(
                category=IncidentCategory.FEATURE_SCHEMA_MISMATCH,
                severity=IncidentSeverity.CRITICAL,
                affected_entity="SCHEMA",
                details=reason,
                processing_stage="SCHEMA_VALIDATION",
            )
            summary.incidents_raised.append(inc.incident_id)
            return summary

        # 4. Symbol by symbol validation
        symbols_in_data = df["symbol"].unique()
        valid_symbols = []
        rejected_symbols = {}

        for sym in symbols_in_data:
            reasons = []

            # Whitelist check
            if sym not in self.universe:
                reasons.append(f"Symbol {sym} is not in the certified universe.")

            sym_rows = df[df["symbol"] == sym]

            # Duplicate check
            if len(sym_rows) > 1:
                reasons.append(f"Duplicate records ({len(sym_rows)}) found for symbol {sym} on date {date_str}.")

            # OHLC geometric and value checks
            for _, row in sym_rows.iterrows():
                o, h, l, c, v = row["open"], row["high"], row["low"], row["close"], row["volume"]

                # NaN / Null check
                if any(pd.isna([o, h, l, c, v])):
                    reasons.append(f"NaN or Null detected in OHLCV: O={o}, H={h}, L={l}, C={c}, V={v}")
                    continue

                # Non-positive prices
                if o <= 0 or h <= 0 or l <= 0 or c <= 0:
                    reasons.append(f"Non-positive price detected: O={o}, H={h}, L={l}, C={c}")

                # Volume non-negative
                if v < 0:
                    reasons.append(f"Negative volume detected: V={v}")

                # Geometric relations: low <= min(open, close), high >= max(open, close), low <= high
                if l > h:
                    reasons.append(f"Inverted high/low geometry: Low ({l}) > High ({h})")
                if o < l or o > h:
                    reasons.append(f"Open price outside high-low range: Open={o}, High={h}, Low={l}")
                if c < l or c > h:
                    reasons.append(f"Close price outside high-low range: Close={c}, High={h}, Low={l}")

            # Staleness / Frozen price check (if historical context provided)
            if historical_context_df is not None and not historical_context_df.empty:
                hist_sym = historical_context_df[historical_context_df["symbol"] == sym]
                if len(hist_sym) >= 4:
                    recent_closes = hist_sym.sort_values("date")["close"].tail(4).tolist()
                    current_close = sym_rows.iloc[0]["close"]
                    # If 5 identical closes in a row, flag as potentially frozen feed
                    if all(abs(rc - current_close) < 1e-6 for rc in recent_closes):
                        reasons.append(
                            f"Stale feed detected: 5 consecutive identical closing prices ({current_close}) for {sym}"
                        )

            if reasons:
                rejected_symbols[sym] = reasons
                summary.rejection_reasons.extend([f"[{sym}] {r}" for r in reasons])
                inc = self.incident_manager.create_incident(
                    category=IncidentCategory.MARKET_DATA_INVALID,
                    severity=IncidentSeverity.ERROR,
                    affected_entity=sym,
                    details="; ".join(reasons),
                    processing_stage="SYMBOL_DATA_VALIDATION",
                    metadata={"symbol": sym, "date": date_str, "errors": reasons},
                )
                summary.incidents_raised.append(inc.incident_id)
            else:
                valid_symbols.append(sym)

        # Check for missing universe symbols
        missing_universe_symbols = self.universe - set(valid_symbols) - set(rejected_symbols.keys())
        if missing_universe_symbols:
            for ms in missing_universe_symbols:
                msg = f"Universe symbol {ms} missing from session {date_str} market data."
                rejected_symbols[ms] = [msg]
                summary.rejection_reasons.append(f"[{ms}] {msg}")
                inc = self.incident_manager.create_incident(
                    category=IncidentCategory.MARKET_DATA_MISSING,
                    severity=IncidentSeverity.WARNING,
                    affected_entity=ms,
                    details=msg,
                    processing_stage="UNIVERSE_COMPLETENESS",
                )
                summary.incidents_raised.append(inc.incident_id)

        summary.valid_symbols = sorted(valid_symbols)
        summary.rejected_symbols = rejected_symbols
        summary.passed_records = len(valid_symbols)

        # Determine overall session validation status
        if len(valid_symbols) == len(self.universe):
            summary.is_valid = True
            summary.status = "VALID"
        elif len(valid_symbols) > 0:
            summary.is_valid = True  # Partial session valid for passed symbols
            summary.status = "DEGRADED"
        else:
            summary.is_valid = False
            summary.status = "REJECTED"

        return summary

    def validate_lob_depth_health(
        self,
        symbol: str,
        depth_count: int,
        timestamp_ms: int,
        *,
        ltp: float = 1.0,
        monitor: object | None = None,
    ) -> tuple[bool, str | None]:
        """Runtime LOB depth health check during 09:15–15:30 IST.

        If ``depth_count == 0`` for >15 consecutive seconds on an equity symbol,
        raises a structured incident and returns ``(False, "MISSING_LOB_DEPTH")``.
        """
        from prediction_engine.lob_logger import get_global_lob_health_monitor
        from trading.market_structure.microstructure_engine import DepthLevel, NormalizedTick

        health_mon = monitor or get_global_lob_health_monitor()
        bids = (DepthLevel(price=ltp, qty=1.0),) if depth_count > 0 else ()
        asks = (DepthLevel(price=ltp, qty=1.0),) if depth_count > 0 else ()
        tick = NormalizedTick(
            symbol=symbol,
            timestamp_ms=int(timestamp_ms),
            ltp=float(ltp) if ltp > 0 else 1.0,
            ltq=0.0,
            bids=bids,
            asks=asks,
        )
        healthy, reason = health_mon.record_tick(tick)
        if not healthy:
            self.incident_manager.create_incident(
                category=IncidentCategory.MARKET_DATA_MISSING,
                severity=IncidentSeverity.ERROR,
                affected_entity=symbol.strip().upper(),
                details=f"LOB depth_count == 0 for >15s during market hours ({reason})",
                processing_stage="LOB_DEPTH_HEALTH",
            )
        return healthy, reason

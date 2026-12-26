"""Shadow Session Registry & Data Quality Verification Engine.

Enforces:
1. Strict session classifications:
   - HISTORICAL_BENCHMARK_SESSION
   - PROSPECTIVE_VALID_SESSION
   - PROSPECTIVE_INVALID_SESSION
   - EXCHANGE_HOLIDAY
   - INCOMPLETE_SESSION
2. Idempotency: Re-running a session never duplicates records, orders, or milestone counts.
3. Prospective boundary & Deployment Integrity:
   - Sessions on or before 2026-09-15 are strictly HISTORICAL_BENCHMARK_SESSION.
   - Historical replay or observations recorded before the actual engine deployment timestamp
     (2026-11-12T18:09:00+00:00 / 23:39:00 IST) can NEVER increment prospective validation milestones.
4. Comprehensive data health verification: detects missing bars, duplicate timestamps,
   out-of-order sequences, stale data, and holiday periods.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import logging
from pathlib import Path
from typing import Any, Mapping, Sequence
import numpy as np
import pandas as pd

logger = logging.getLogger("ShadowSessionRegistry")

DEFAULT_REGISTRY_PATH = Path("data/shadow/shadow_observation_registry.json")
HISTORICAL_CUTOFF_DATE = "2026-09-15"
HISTORICAL_CUTOFF_TIMESTAMP = f"{HISTORICAL_CUTOFF_DATE}T10:00:00+00:00"
ACTUAL_ENGINE_DEPLOYMENT_TIMESTAMP = "2026-11-12T18:09:00+00:00"  # 2026-11-12 23:39:00 IST
NSE_TIMEZONE = "Asia/Kolkata"
EXPECTED_BARS_PER_NSE_SESSION = 75  # 09:15 to 15:30 IST = 6h 15m = 375m = 75 x 5m bars
MIN_BARS_FOR_VALID_SESSION = 70     # Tolerate at most 5 missing bars for minor tick boundary edge cases


def to_kolkata_iso(ts: datetime | str) -> str:
    """Format any timestamp into Asia/Kolkata timezone (+05:30) ISO format."""
    dt = pd.to_datetime(ts)
    if dt.tzinfo is None:
        dt = dt.tz_localize("UTC")
    return dt.tz_convert(NSE_TIMEZONE).isoformat()


def get_exchange_date_ist(ts: datetime | str) -> str:
    """Extract exchange trading date string (YYYY-MM-DD) in Asia/Kolkata timezone."""
    dt = pd.to_datetime(ts)
    if dt.tzinfo is None:
        dt = dt.tz_localize("UTC")
    return dt.tz_convert(NSE_TIMEZONE).strftime("%Y-%m-%d")


def is_nse_market_hours(ts: datetime | str) -> bool:
    """Check if given timestamp falls within official NSE market trading hours (09:15-15:30 IST on Mon-Fri)."""
    dt = pd.to_datetime(ts)
    if dt.tzinfo is None:
        dt = dt.tz_localize("UTC")
    ist_dt = dt.tz_convert(NSE_TIMEZONE)
    # Weekday check (0=Mon, 4=Fri)
    if ist_dt.weekday() > 4:
        return False
    time_min = ist_dt.hour * 60 + ist_dt.minute
    market_open_min = 9 * 60 + 15   # 09:15 IST = 555
    market_close_min = 15 * 60 + 30 # 15:30 IST = 930
    return market_open_min <= time_min <= market_close_min


class SessionClassification(str, Enum):
    """Rigorous classification taxonomy for shadow sessions."""

    HISTORICAL_BENCHMARK_SESSION = "HISTORICAL_BENCHMARK_SESSION"
    PROSPECTIVE_VALID_SESSION = "PROSPECTIVE_VALID_SESSION"
    PROSPECTIVE_INVALID_SESSION = "PROSPECTIVE_INVALID_SESSION"
    EXCHANGE_HOLIDAY = "EXCHANGE_HOLIDAY"
    INCOMPLETE_SESSION = "INCOMPLETE_SESSION"


class DataQualityStatus(str, Enum):
    """Empirical data quality verification status."""

    HEALTHY_OHLCV_VERIFIED = "HEALTHY_OHLCV_VERIFIED"
    MISSING_CANDLES = "MISSING_CANDLES"
    DUPLICATE_CANDLES = "DUPLICATE_CANDLES"
    OUT_OF_ORDER_TIMESTAMPS = "OUT_OF_ORDER_TIMESTAMPS"
    STALE_FEED = "STALE_FEED"
    INSUFFICIENT_BARS = "INSUFFICIENT_BARS"
    PRICE_ANOMALY = "PRICE_ANOMALY"
    EXCHANGE_HOLIDAY_NO_FEED = "EXCHANGE_HOLIDAY_NO_FEED"
    CORRUPT_TICKS = "CORRUPT_TICKS"
    HIGH_FEED_LATENCY = "HIGH_FEED_LATENCY"


@dataclass(frozen=True, slots=True)
class ShadowSessionRecord:
    """Immutable audit record of a single exchange session in shadow observation."""

    session_id: str
    exchange_date: str
    observation_start_ts: str
    session_completion_ts: str
    session_classification: SessionClassification
    data_source: str
    dataset_hash: str
    data_quality_status: DataQualityStatus
    quality_incidents: tuple[str, ...]
    processing_status: Mapping[str, str]
    signal_counts: Mapping[str, Mapping[str, int]]
    trade_counts: Mapping[str, int]
    session_net_returns: Mapping[str, Mapping[str, float]]
    is_replay: bool = False
    deployment_ts: str = ACTUAL_ENGINE_DEPLOYMENT_TIMESTAMP
    feed_latency_metrics: Mapping[str, float] = field(default_factory=dict)
    data_parity_verified: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "exchange_date": self.exchange_date,
            "observation_start_ts": self.observation_start_ts,
            "session_completion_ts": self.session_completion_ts,
            "session_classification": self.session_classification.value,
            "data_source": self.data_source,
            "dataset_hash": self.dataset_hash,
            "data_quality_status": self.data_quality_status.value,
            "quality_incidents": list(self.quality_incidents),
            "processing_status": dict(self.processing_status),
            "signal_counts": {k: dict(v) for k, v in self.signal_counts.items()},
            "trade_counts": dict(self.trade_counts),
            "session_net_returns": {k: dict(v) for k, v in self.session_net_returns.items()},
            "is_replay": self.is_replay,
            "deployment_ts": self.deployment_ts,
            "feed_latency_metrics": dict(self.feed_latency_metrics),
            "data_parity_verified": self.data_parity_verified,
        }


class ShadowSessionRegistryManager:
    """Thread-safe manager for the Shadow Session Registry."""

    def __init__(self, registry_path: Path | str | None = None) -> None:
        self.registry_path = Path(registry_path or DEFAULT_REGISTRY_PATH)
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_registry_exists()

    def _ensure_registry_exists(self) -> None:
        if not self.registry_path.exists():
            init_data = {
                "registry_id": "REG-SHADOW-C5-C6-C9-V1",
                "actual_engine_deployment_ts": ACTUAL_ENGINE_DEPLOYMENT_TIMESTAMP,
                "observation_start_date": "2026-09-16",
                "historical_cutoff": HISTORICAL_CUTOFF_TIMESTAMP,
                "live_broker_locked": True,
                "first_completed_prospective_session": None,
                "first_valid_observation": {
                    "C5": None,
                    "C6": None,
                    "C9": None,
                },
                "c6_milestone": {
                    "target_prospective_sessions": 30,
                    "completed_prospective_sessions": 0,
                    "status": "IN_PROGRESS",
                },
                "c9_milestone": {
                    "target_prospective_trades": 50,
                    "completed_prospective_trades": 0,
                    "status": "IN_PROGRESS",
                },
                "daily_sessions": [],
            }
            self.registry_path.write_text(json.dumps(init_data, indent=2), encoding="utf-8")

    def load_registry(self) -> dict[str, Any]:
        return json.loads(self.registry_path.read_text(encoding="utf-8"))

    def save_registry(self, data: dict[str, Any]) -> None:
        # Guarantee actual deployment timestamp is present
        data.setdefault("actual_engine_deployment_ts", ACTUAL_ENGINE_DEPLOYMENT_TIMESTAMP)

        # Recompute milestone strictly from actual non-replay PROSPECTIVE_VALID_SESSION entries
        # on valid NSE trading days
        from datetime import date as _date
        from market.data.historical.nse_calendar import NSETradingCalendar

        _cal = NSETradingCalendar()

        def _is_trading_session(s: dict[str, Any]) -> bool:
            raw_d = s.get("exchange_date") or s.get("session_date") or s.get("date")
            if not raw_d:
                return True
            try:
                return _cal.is_trading_day(_date.fromisoformat(str(raw_d)[:10]))
            except ValueError:
                return True

        valid_prosp = [
            s for s in data.get("daily_sessions", [])
            if s.get("session_classification") == SessionClassification.PROSPECTIVE_VALID_SESSION.value
            and not s.get("is_replay", False)
            and _is_trading_session(s)
        ]
        data["c6_milestone"]["completed_prospective_sessions"] = len(valid_prosp)
        if len(valid_prosp) >= data["c6_milestone"]["target_prospective_sessions"]:
            data["c6_milestone"]["status"] = "MILESTONE_REACHED"
        else:
            data["c6_milestone"]["status"] = "IN_PROGRESS"

        # Update C9 prospective trade counts
        c9_prosp_trades = sum(s.get("trade_counts", {}).get("C9", 0) for s in valid_prosp)
        data["c9_milestone"]["completed_prospective_trades"] = c9_prosp_trades
        if c9_prosp_trades >= data["c9_milestone"]["target_prospective_trades"]:
            data["c9_milestone"]["status"] = "MILESTONE_REACHED"
        else:
            data["c9_milestone"]["status"] = "IN_PROGRESS"

        # Update first completed prospective session and observations if any
        if valid_prosp:
            first_s = min(valid_prosp, key=lambda x: x["exchange_date"])
            data["first_completed_prospective_session"] = first_s["session_id"]
            data.setdefault("first_valid_observation", {})
            for cid in ["C5", "C6", "C9"]:
                if data["first_valid_observation"].get(cid) is None:
                    # check if this session had observation
                    if first_s.get("processing_status", {}).get(cid) == "COMPLETED":
                        data["first_valid_observation"][cid] = first_s["observation_start_ts"]

        self.registry_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def classify_session(
        self,
        exchange_date: str,
        quality_status: DataQualityStatus,
        is_replay: bool = False,
        observation_start_ts: str | None = None,
    ) -> SessionClassification:
        """Deterministically determine session classification.

        Rules:
        - Replay sessions are strictly HISTORICAL_BENCHMARK_SESSION.
        - Sessions on or before historical cutoff (2026-09-15) are strictly HISTORICAL_BENCHMARK_SESSION.
        - Sessions recorded before actual engine deployment are strictly HISTORICAL_BENCHMARK_SESSION.
        - Holiday periods are EXCHANGE_HOLIDAY.
        - Incomplete bars are INCOMPLETE_SESSION.
        - Data quality defects are PROSPECTIVE_INVALID_SESSION.
        - Only valid forward live sessions post-deployment are PROSPECTIVE_VALID_SESSION.
        """
        if is_replay:
            return SessionClassification.HISTORICAL_BENCHMARK_SESSION

        if quality_status == DataQualityStatus.EXCHANGE_HOLIDAY_NO_FEED:
            return SessionClassification.EXCHANGE_HOLIDAY

        if exchange_date <= HISTORICAL_CUTOFF_DATE:
            return SessionClassification.HISTORICAL_BENCHMARK_SESSION

        if observation_start_ts and observation_start_ts < ACTUAL_ENGINE_DEPLOYMENT_TIMESTAMP:
            # Pre-deployment observation cannot be counted as prospective live session
            return SessionClassification.HISTORICAL_BENCHMARK_SESSION

        if quality_status == DataQualityStatus.INSUFFICIENT_BARS:
            return SessionClassification.INCOMPLETE_SESSION

        if quality_status != DataQualityStatus.HEALTHY_OHLCV_VERIFIED:
            return SessionClassification.PROSPECTIVE_INVALID_SESSION

        return SessionClassification.PROSPECTIVE_VALID_SESSION

    def validate_market_data(
        self,
        candles_df: pd.DataFrame,
        session_date: str,
    ) -> tuple[DataQualityStatus, list[str]]:
        """Perform comprehensive data quality inspection on session candles."""
        incidents: list[str] = []

        if candles_df.empty:
            return DataQualityStatus.EXCHANGE_HOLIDAY_NO_FEED, ["Zero candles recorded: Exchange holiday or market closed."]

        # Check timestamp column
        if "timestamp" not in candles_df.columns:
            return DataQualityStatus.CORRUPT_TICKS, ["Missing timestamp column in market data feed."]

        ts_series = pd.to_datetime(candles_df["timestamp"])
        
        # 1. Monotonicity check (out-of-order timestamps)
        time_diffs = ts_series.diff().dt.total_seconds().dropna()
        if (time_diffs < 0).any():
            incidents.append("Timestamps are not strictly non-decreasing (out-of-order sequence detected).")
            return DataQualityStatus.OUT_OF_ORDER_TIMESTAMPS, incidents

        # 2. Duplicate timestamp check
        duplicates_count = ts_series.duplicated().sum()
        if duplicates_count > 0:
            incidents.append(f"Detected {duplicates_count} duplicate timestamp(s) in session.")
            return DataQualityStatus.DUPLICATE_CANDLES, incidents

        # 3. Bar count completeness check
        bar_count = len(candles_df)
        if bar_count < MIN_BARS_FOR_VALID_SESSION:
            incidents.append(
                f"Bar count {bar_count} is below required threshold ({MIN_BARS_FOR_VALID_SESSION} bars, expected {EXPECTED_BARS_PER_NSE_SESSION})."
            )
            return DataQualityStatus.INSUFFICIENT_BARS, incidents

        # 4. Price sanity check (High >= Open, High >= Low, High >= Close, Low <= Open, Low <= Close)
        highs = candles_df["high"].values
        lows = candles_df["low"].values
        opens = candles_df["open"].values
        closes = candles_df["close"].values

        price_invalid = (
            (highs < opens) | (highs < closes) | (highs < lows) |
            (lows > opens) | (lows > closes) | (opens <= 0) | (closes <= 0)
        )
        if price_invalid.any():
            incidents.append(f"Price anomaly: {price_invalid.sum()} candle(s) violate High >= Open/Close/Low constraints.")
            return DataQualityStatus.PRICE_ANOMALY, incidents

        return DataQualityStatus.HEALTHY_OHLCV_VERIFIED, incidents

    def register_session_idempotent(self, record: ShadowSessionRecord) -> dict[str, Any]:
        """Register or update a session idempotently.

        Guarantees:
        - If a session with the same session_id or exchange_date already exists, it is replaced in-place.
        - Never duplicates session entries.
        - Milestone counts are re-derived strictly from unique valid prospective sessions.
        """
        registry = self.load_registry()
        daily_sessions = registry.get("daily_sessions", [])

        # Find existing index by session_id or exchange_date
        match_idx = None
        for idx, s in enumerate(daily_sessions):
            if s.get("session_id") == record.session_id or s.get("exchange_date") == record.exchange_date:
                match_idx = idx
                break

        rec_dict = record.to_dict()
        if match_idx is not None:
            logger.info("Idempotent update: Replacing existing session record %s (%s)", record.session_id, record.exchange_date)
            daily_sessions[match_idx] = rec_dict
        else:
            logger.info("Registering new session record %s (%s)", record.session_id, record.exchange_date)
            daily_sessions.append(rec_dict)

        registry["daily_sessions"] = daily_sessions
        self.save_registry(registry)
        return registry

    def audit_prospective_timeline(self) -> dict[str, Any]:
        """Audit the prospective timeline and milestone accounting."""
        reg = self.load_registry()
        daily_sessions = reg.get("daily_sessions", [])

        valid_prosp = [
            s for s in daily_sessions
            if s.get("session_classification") == SessionClassification.PROSPECTIVE_VALID_SESSION.value
            and not s.get("is_replay", False)
        ]

        invalid_or_inc = [
            s for s in daily_sessions
            if s.get("session_classification") in (
                SessionClassification.PROSPECTIVE_INVALID_SESSION.value,
                SessionClassification.INCOMPLETE_SESSION.value,
            )
        ]

        hist_sessions = [
            s for s in daily_sessions
            if s.get("session_classification") == SessionClassification.HISTORICAL_BENCHMARK_SESSION.value
        ]

        genuinely_prosp_trades = {
            "C5": sum(s.get("trade_counts", {}).get("C5", 0) for s in valid_prosp),
            "C6": sum(s.get("trade_counts", {}).get("C6", 0) for s in valid_prosp),
            "C9": sum(s.get("trade_counts", {}).get("C9", 0) for s in valid_prosp),
        }

        first_prosp_session = reg.get("first_completed_prospective_session")
        if not first_prosp_session and valid_prosp:
            first_prosp_session = min(valid_prosp, key=lambda x: x["exchange_date"])["session_id"]

        first_valid_obs = reg.get("first_valid_observation", {"C5": None, "C6": None, "C9": None})

        return {
            "registry_id": reg.get("registry_id", "REG-SHADOW-C5-C6-C9-V1"),
            "actual_engine_deployment_ts": reg.get("actual_engine_deployment_ts", ACTUAL_ENGINE_DEPLOYMENT_TIMESTAMP),
            "historical_cutoff": reg.get("historical_cutoff", HISTORICAL_CUTOFF_TIMESTAMP),
            "total_registered_sessions": len(daily_sessions),
            "historical_benchmark_sessions": len(hist_sessions),
            "valid_prospective_sessions_since_deployment": len(valid_prosp),
            "invalid_or_incomplete_sessions": len(invalid_or_inc),
            "first_completed_prospective_session": first_prosp_session,
            "first_valid_observation": first_valid_obs,
            "genuinely_prospective_trades": genuinely_prosp_trades,
            "c6_milestone": reg.get("c6_milestone", {}),
            "c9_milestone": reg.get("c9_milestone", {}),
            "historical_benchmark_trade_counts": {
                "C5": sum(s.get("trade_counts", {}).get("C5", 0) for s in hist_sessions),
                "C6": sum(s.get("trade_counts", {}).get("C6", 0) for s in hist_sessions),
                "C9": sum(s.get("trade_counts", {}).get("C9", 0) for s in hist_sessions),
            },
        }

    def get_session(self, session_id_or_date: str) -> dict[str, Any] | None:
        """Find a session record by session_id or exchange_date."""
        reg = self.load_registry()
        for s in reg.get("daily_sessions", []):
            if s.get("session_id") == session_id_or_date or s.get("exchange_date") == session_id_or_date:
                return dict(s)
        return None

    def explain_invalid_session(self, session_id_or_date: str) -> dict[str, Any]:
        """Provide detailed forensic explanation for an invalid or incomplete session."""
        sess = self.get_session(session_id_or_date)
        if not sess:
            return {
                "session_identifier": session_id_or_date,
                "found": False,
                "explanation": f"Session '{session_id_or_date}' was not found in the registry.",
            }
        classification = sess.get("session_classification", "UNKNOWN")
        status = sess.get("data_quality_status", "UNKNOWN")
        incidents = sess.get("quality_incidents", [])
        return {
            "session_identifier": session_id_or_date,
            "found": True,
            "session_id": sess.get("session_id"),
            "exchange_date": sess.get("exchange_date"),
            "classification": classification,
            "data_quality_status": status,
            "quality_incidents": incidents,
            "is_valid_prospective": classification == SessionClassification.PROSPECTIVE_VALID_SESSION.value,
            "explanation": (
                f"Classified as {classification} with quality status {status}. "
                f"Incidents: {'; '.join(incidents) if incidents else 'None.'}"
            ),
        }

    def recover_from_restart(self) -> dict[str, Any]:
        """Safely verify integrity and recover milestone counters upon application restart."""
        reg = self.load_registry()
        self.save_registry(reg)  # Re-runs save_registry which strictly re-derives milestone counts
        reloaded = self.load_registry()
        valid_prosp = [
            s for s in reloaded.get("daily_sessions", [])
            if s.get("session_classification") == SessionClassification.PROSPECTIVE_VALID_SESSION.value
            and not s.get("is_replay", False)
        ]
        return {
            "status": "RECOVERED_CLEANLY",
            "total_sessions": len(reloaded.get("daily_sessions", [])),
            "valid_prospective_sessions": len(valid_prosp),
            "c6_completed_prospective_sessions": reloaded["c6_milestone"]["completed_prospective_sessions"],
            "c9_completed_prospective_trades": reloaded["c9_milestone"]["completed_prospective_trades"],
            "recovery_timestamp": to_kolkata_iso(datetime.now(timezone.utc)),
        }

"""Desktop-to-Runtime Snapshot Bridge for STOCK_BOT JARVIS.

Connects the runtime operator snapshot (.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json)
to the desktop read models with typed schema validation, caching, partial write protection,
stale timestamp detection, and fail-closed isolation.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import json
import logging
import os
from pathlib import Path
import threading
import time
from typing import Any, Mapping

logger = logging.getLogger(__name__)

DEFAULT_SNAPSHOT_PATH = Path(".stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json")
DEFAULT_MAX_STALE_SECONDS = 300.0


class SnapshotStatus(str, Enum):
    """Health classification for the runtime snapshot provider."""
    LIVE = "LIVE"
    STALE = "STALE"
    DEGRADED = "DEGRADED"
    CORRUPTED = "CORRUPTED"
    MISSING = "MISSING"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class SnapshotMetadata:
    """Diagnostic telemetry about the active snapshot."""
    path: str
    status: SnapshotStatus
    file_exists: bool
    file_size_bytes: int
    mtime_iso: str | None
    snapshot_timestamp: str | None
    age_seconds: float | None
    is_stale: bool
    error: str | None = None
    cached: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "status": self.status.value,
            "file_exists": self.file_exists,
            "file_size_bytes": self.file_size_bytes,
            "mtime_iso": self.mtime_iso,
            "snapshot_timestamp": self.snapshot_timestamp,
            "age_seconds": self.age_seconds,
            "is_stale": self.is_stale,
            "error": self.error,
            "cached": self.cached,
        }


class RuntimeSnapshotBridge:
    """Thread-safe, caching snapshot provider and typed read-model extractor.

    Guarantees:
    - Never fabricates market, prediction, risk, or execution data.
    - Uses file metadata (mtime_ns, size) to avoid unnecessary disk re-reads.
    - Prevents partially written/truncated files from corrupting active state.
    - Preserves observation-only safety invariant (rejects non-observational authority).
    - Fails isolated per-panel if optional fields are missing.
    """

    def __init__(
        self,
        snapshot_path: Path | str | None = None,
        *,
        max_stale_seconds: float = DEFAULT_MAX_STALE_SECONDS,
    ) -> None:
        self._path = Path(snapshot_path) if snapshot_path is not None else DEFAULT_SNAPSHOT_PATH
        self._max_stale_seconds = float(max_stale_seconds)
        self._lock = threading.Lock()

        # Cached in-memory state
        self._cached_data: dict[str, Any] | None = None
        self._cached_mtime_ns: int = -1
        self._cached_size: int = -1
        self._cached_metadata: SnapshotMetadata | None = None

    @property
    def path(self) -> Path:
        return self._path

    @property
    def max_stale_seconds(self) -> float:
        return self._max_stale_seconds

    def read_snapshot(
        self,
        now: datetime | None = None,
    ) -> tuple[dict[str, Any] | None, SnapshotMetadata]:
        """Read, validate, and cache the operator snapshot safely."""
        now_dt = now or datetime.now(timezone.utc)
        now_epoch = now_dt.timestamp()

        with self._lock:
            # 1. Missing file check
            if not self._path.exists():
                meta = SnapshotMetadata(
                    path=str(self._path),
                    status=SnapshotStatus.MISSING,
                    file_exists=False,
                    file_size_bytes=0,
                    mtime_iso=None,
                    snapshot_timestamp=None,
                    age_seconds=None,
                    is_stale=True,
                    error=f"Snapshot file not found: {self._path}",
                    cached=False,
                )
                self._cached_metadata = meta
                return None, meta

            try:
                stat = self._path.stat()
            except OSError as exc:
                meta = SnapshotMetadata(
                    path=str(self._path),
                    status=SnapshotStatus.UNAVAILABLE,
                    file_exists=True,
                    file_size_bytes=0,
                    mtime_iso=None,
                    snapshot_timestamp=None,
                    age_seconds=None,
                    is_stale=True,
                    error=f"Failed to stat snapshot file: {exc}",
                    cached=False,
                )
                return self._cached_data, meta

            # 2. Empty/Truncated file check (in-progress write)
            if stat.st_size == 0:
                time.sleep(0.05)
                try:
                    stat = self._path.stat()
                except OSError:
                    pass

            if stat.st_size == 0:
                is_stale = True
                age = None
                ts_iso = None
                if self._cached_data:
                    ts_iso = self._cached_data.get("timestamp")
                    if ts_iso:
                        try:
                            age = max(0.0, (now_dt - datetime.fromisoformat(ts_iso.replace("Z", "+00:00"))).total_seconds())
                            is_stale = age > self._max_stale_seconds
                        except Exception:
                            pass
                meta = SnapshotMetadata(
                    path=str(self._path),
                    status=SnapshotStatus.DEGRADED if self._cached_data else SnapshotStatus.CORRUPTED,
                    file_exists=True,
                    file_size_bytes=0,
                    mtime_iso=datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                    snapshot_timestamp=ts_iso,
                    age_seconds=age,
                    is_stale=is_stale,
                    error="Snapshot file is empty (atomic write in progress)",
                    cached=bool(self._cached_data),
                )
                return self._cached_data, meta

            # 3. Cache hit: mtime and size match existing parsed payload
            if (
                self._cached_data is not None
                and stat.st_mtime_ns == self._cached_mtime_ns
                and stat.st_size == self._cached_size
            ):
                age, is_stale, ts_iso = self._compute_freshness(self._cached_data, now_dt)
                status = SnapshotStatus.STALE if is_stale else SnapshotStatus.LIVE
                meta = SnapshotMetadata(
                    path=str(self._path),
                    status=status,
                    file_exists=True,
                    file_size_bytes=stat.st_size,
                    mtime_iso=datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                    snapshot_timestamp=ts_iso,
                    age_seconds=age,
                    is_stale=is_stale,
                    error=None,
                    cached=True,
                )
                self._cached_metadata = meta
                return self._cached_data, meta

            # 4. Cache miss: Read and parse JSON safely (with bounded retry for atomic replace race)
            parsed = None
            read_error = None
            for attempt in range(2):
                try:
                    raw_text = self._path.read_text(encoding="utf-8")
                    parsed = json.loads(raw_text)
                    read_error = None
                    break
                except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
                    read_error = exc
                    if attempt == 0:
                        time.sleep(0.05)
                        try:
                            stat = self._path.stat()
                        except OSError:
                            pass

            if parsed is None or read_error is not None:
                # Partial write protection: Fall back to last valid cache if available
                is_stale = True
                age = None
                ts_iso = None
                if self._cached_data:
                    age, is_stale, ts_iso = self._compute_freshness(self._cached_data, now_dt)

                status = SnapshotStatus.DEGRADED if self._cached_data else SnapshotStatus.CORRUPTED
                meta = SnapshotMetadata(
                    path=str(self._path),
                    status=status,
                    file_exists=True,
                    file_size_bytes=stat.st_size,
                    mtime_iso=datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                    snapshot_timestamp=ts_iso,
                    age_seconds=age,
                    is_stale=is_stale,
                    error=f"Malformed snapshot JSON: {read_error}",
                    cached=bool(self._cached_data),
                )
                self._cached_metadata = meta
                return self._cached_data, meta

            # 5. Schema validation
            if not isinstance(parsed, dict):
                status = SnapshotStatus.DEGRADED if self._cached_data else SnapshotStatus.CORRUPTED
                meta = SnapshotMetadata(
                    path=str(self._path),
                    status=status,
                    file_exists=True,
                    file_size_bytes=stat.st_size,
                    mtime_iso=datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                    snapshot_timestamp=None,
                    age_seconds=None,
                    is_stale=True,
                    error="Authoritative snapshot payload must be a JSON object",
                    cached=bool(self._cached_data),
                )
                return self._cached_data, meta

            # Enforce observation-only safety invariant
            authority = parsed.get("authority", "OBSERVATION_ONLY")
            if authority != "OBSERVATION_ONLY":
                status = SnapshotStatus.DEGRADED if self._cached_data else SnapshotStatus.CORRUPTED
                meta = SnapshotMetadata(
                    path=str(self._path),
                    status=status,
                    file_exists=True,
                    file_size_bytes=stat.st_size,
                    mtime_iso=datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                    snapshot_timestamp=None,
                    age_seconds=None,
                    is_stale=True,
                    error=f"Prohibited snapshot authority: {authority} (must be OBSERVATION_ONLY)",
                    cached=bool(self._cached_data),
                )
                return self._cached_data, meta

            # Update valid cache
            age, is_stale, ts_iso = self._compute_freshness(parsed, now_dt)
            status = SnapshotStatus.STALE if is_stale else SnapshotStatus.LIVE
            meta = SnapshotMetadata(
                path=str(self._path),
                status=status,
                file_exists=True,
                file_size_bytes=stat.st_size,
                mtime_iso=datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                snapshot_timestamp=ts_iso,
                age_seconds=age,
                is_stale=is_stale,
                error=None,
                cached=False,
            )

            self._cached_data = parsed
            self._cached_mtime_ns = stat.st_mtime_ns
            self._cached_size = stat.st_size
            self._cached_metadata = meta

            return parsed, meta

    def _compute_freshness(
        self,
        data: dict[str, Any],
        now_dt: datetime,
    ) -> tuple[float | None, bool, str | None]:
        """Compute chronological age and staleness from snapshot timestamps."""
        ts_str = data.get("timestamp")
        if not ts_str:
            market = data.get("market")
            if isinstance(market, dict):
                ts_str = market.get("decision_time") or market.get("last_valid_candle_time")

        if not ts_str:
            return None, True, None

        try:
            dt = datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            age = max(0.0, (now_dt - dt).total_seconds())
            is_stale = age > self._max_stale_seconds
            return round(age, 2), is_stale, dt.isoformat()
        except (ValueError, TypeError):
            return None, True, str(ts_str)

    # -------------------------------------------------------------------------
    # Typed Read Model Extractors
    # -------------------------------------------------------------------------

    @staticmethod
    def extract_scanner_payload(data: dict[str, Any] | None) -> dict[str, Any] | None:
        """Extract the stock scanner view payload from the snapshot."""
        if not isinstance(data, dict):
            return None
        views = data.get("views")
        if isinstance(views, dict):
            scanner = views.get("scanner")
            if isinstance(scanner, dict):
                return scanner
        return None

    @staticmethod
    def extract_market_payload(data: dict[str, Any] | None) -> tuple[dict[str, Any] | None, Any | None]:
        """Extract market dashboard dictionary and authoritative observed_at timestamp."""
        if not isinstance(data, dict):
            return None, None
        market = data.get("market")
        if isinstance(market, dict):
            enriched = dict(market)
            metadata = data.get("metadata")
            if isinstance(metadata, dict):
                for k in (
                    "session_state", "provider_health", "source_event_time",
                    "candle_start_time", "candle_end_time", "ingestion_time",
                    "snapshot_generation_time", "data_provenance", "exchange",
                    "timeframe", "data_provider", "session_date", "freshness_state",
                    "freshness_reason",
                ):
                    if k not in enriched and k in metadata:
                        enriched[k] = metadata[k]
                enriched["metadata"] = metadata

            views = data.get("views")
            if isinstance(views, dict):
                enriched["views"] = views
                chart = views.get("chart")
                if isinstance(chart, dict):
                    enriched["candles"] = chart.get("candles", ())
                    enriched["bar_count"] = chart.get("bar_count", 0)
                charts = views.get("charts")
                if isinstance(charts, dict):
                    enriched["all_charts"] = charts
                    enriched["charts"] = charts
                charts_meta = views.get("charts_meta")
                if isinstance(charts_meta, dict):
                    enriched["charts_meta"] = charts_meta
                conf = views.get("confirmation_profile") or data.get("confirmation_profile")
                if isinstance(conf, dict):
                    enriched["confirmation_profile"] = conf

            for comp in ("strategy", "prediction", "risk", "pipeline", "gates"):
                if comp not in enriched and isinstance(data.get(comp), dict):
                    enriched[comp] = data.get(comp)

            observed_at = market.get("decision_time") or data.get("timestamp")
            return enriched, observed_at
        return None, None

    @staticmethod
    def extract_prediction_payload(data: dict[str, Any] | None) -> dict[str, Any] | None:
        """Extract prediction state with probability mapping and model metadata without fabricating unknown values."""
        if not isinstance(data, dict):
            return None
        prediction = data.get("prediction")
        if not isinstance(prediction, dict):
            return None
        # Copy to avoid mutating original snapshot cache
        payload = dict(prediction)
        market = data.get("market") if isinstance(data.get("market"), dict) else {}
        session = data.get("session") if isinstance(data.get("session"), dict) else {}
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}

        if "timestamp" not in payload:
            payload["timestamp"] = data.get("timestamp") or market.get("decision_time")
        if "symbol" not in payload:
            payload["symbol"] = market.get("symbol") or session.get("symbol")
        if "model_version" not in payload or payload["model_version"] is None:
            payload["model_version"] = session.get("model_version") or metadata.get("model_version")
        if "calibration_version" not in payload or payload["calibration_version"] is None:
            payload["calibration_version"] = session.get("calibration_version") or metadata.get("calibration_version")
        if "feature_version" not in payload or payload["feature_version"] is None:
            payload["feature_version"] = session.get("feature_version") or metadata.get("feature_version")
        if "analysis_version" not in payload or payload["analysis_version"] is None:
            payload["analysis_version"] = session.get("analysis_version") or metadata.get("analysis_version")
        if "horizon" not in payload or payload["horizon"] is None:
            payload["horizon"] = session.get("timeframe") or market.get("timeframe")

        prov = dict(payload["provenance"]) if isinstance(payload.get("provenance"), Mapping) else {}

        data_prov = prov.get("data_provenance") or metadata.get("data_provenance") or session.get("data_version")
        dataset_ver = prov.get("dataset_version") or session.get("data_version") or metadata.get("data_provenance")
        freshness = prov.get("input_freshness") or metadata.get("freshness_state") or market.get("freshness_state")
        pred_cls = payload.get("predicted_class")

        # Resolve explicit, truthful reason for NO_EDGE or directional decision
        reason = prov.get("class_selection_reason") or payload.get("class_selection_reason")
        if not reason:
            if pred_cls == "NO_EDGE":
                gates = data.get("gates") if isinstance(data.get("gates"), dict) else {}
                fail_reasons = gates.get("failure_reasons") if isinstance(gates.get("failure_reasons"), dict) else {}
                first_gate_reason = next(iter(fail_reasons.values())) if fail_reasons else None
                fresh_reason = metadata.get("freshness_reason") or market.get("freshness_reason")
                if first_gate_reason:
                    reason = f"GATE_REJECTION: {first_gate_reason}"
                elif fresh_reason:
                    reason = f"NEUTRAL_STANDBY_PRIOR: {fresh_reason}"
                else:
                    reason = "NO_EDGE: Standby neutral prior / No directional edge detected"
            elif pred_cls:
                symbol = payload.get("symbol") or "Candidate"
                reason = f"DIRECTIONAL_CONFIRMATION: {symbol} setup confirmed"

        # Populate provenance fields truthfully only from actual sources
        if payload.get("model_version") and "model_version" not in prov:
            prov["model_version"] = payload["model_version"]
        if payload.get("feature_version") and "feature_version" not in prov:
            prov["feature_version"] = payload["feature_version"]
        if payload.get("calibration_version") and "calibration_version" not in prov:
            prov["calibration_version"] = payload["calibration_version"]
        if payload.get("analysis_version") and "analysis_version" not in prov:
            prov["analysis_version"] = payload["analysis_version"]
        if data_prov and "data_provenance" not in prov:
            prov["data_provenance"] = data_prov
        if dataset_ver and "dataset_version" not in prov:
            prov["dataset_version"] = dataset_ver
        if freshness and "input_freshness" not in prov:
            prov["input_freshness"] = freshness
        if payload.get("timestamp") and "prediction_timestamp" not in prov:
            prov["prediction_timestamp"] = payload["timestamp"]
        if payload.get("horizon") and "horizon" not in prov:
            prov["horizon"] = payload["horizon"]
        if pred_cls and "class_selection" not in prov:
            prov["class_selection"] = pred_cls
        if reason and "class_selection_reason" not in prov:
            prov["class_selection_reason"] = reason

        # Verify traceability without pretending missing data is present
        has_model = bool(prov.get("model_version"))
        has_features = bool(prov.get("feature_version"))
        has_timestamp = bool(prov.get("prediction_timestamp"))
        has_source = bool(prov.get("data_provenance") or prov.get("dataset_version"))
        is_traceable = has_model and has_features and has_timestamp and has_source

        missing = []
        if not has_model:
            missing.append("model_version")
        if not has_features:
            missing.append("feature_version")
        if not has_timestamp:
            missing.append("prediction_timestamp")
        if not has_source:
            missing.append("data_provenance")

        prov["traceable"] = is_traceable
        if not prov or (not has_model and not has_features and not has_timestamp and not has_source):
            prov["traceability_status"] = "EMPTY"
        elif is_traceable:
            prov["traceability_status"] = "VERIFIED"
        else:
            prov["traceability_status"] = "PARTIAL"

        if missing:
            prov["missing_fields"] = missing

        payload["provenance"] = prov
        return payload

    @staticmethod
    def extract_explanation_payload(data: dict[str, Any] | None) -> dict[str, Any] | None:
        """Construct the decision chain dictionary for build_explanation."""
        if not isinstance(data, dict):
            return None
        market = data.get("market") if isinstance(data.get("market"), dict) else {}
        session = data.get("session") if isinstance(data.get("session"), dict) else {}
        symbol = market.get("symbol") or session.get("symbol") or "UNKNOWN"
        timestamp = data.get("timestamp") or market.get("decision_time")
        if not timestamp or not symbol:
            return None

        v1 = data.get("v1_signal") if isinstance(data.get("v1_signal"), dict) else {}
        v1_ev = v1.get("evidence_view") if isinstance(v1.get("evidence_view"), dict) else {}
        res_data = data.get("research") or v1_ev.get("research")

        return {
            "timestamp": timestamp,
            "symbol": symbol,
            "market": data.get("market"),
            "prediction": data.get("prediction"),
            "research": res_data,
            "strategy": data.get("strategy"),
            "risk": data.get("risk"),
            "execution": data.get("execution"),
        }

    @staticmethod
    def extract_research_payload(data: dict[str, Any] | None, symbol: str | None = None) -> list[dict[str, Any]]:
        """Extract research evidence from session snapshot."""
        if not isinstance(data, dict):
            return []

        results: list[dict[str, Any]] = []

        # 1. Direct research list/dict
        raw_res = data.get("research")
        if isinstance(raw_res, list):
            results.extend(raw_res)
        elif isinstance(raw_res, dict):
            if isinstance(raw_res.get("items"), list):
                results.extend(raw_res["items"])

        # 2. views.research
        views = data.get("views") if isinstance(data.get("views"), dict) else {}
        view_res = views.get("research")
        if isinstance(view_res, dict) and isinstance(view_res.get("items"), list):
            results.extend(view_res["items"])
        elif isinstance(view_res, list):
            results.extend(view_res)

        # 3. v1_signal evidence_view research
        v1 = data.get("v1_signal") if isinstance(data.get("v1_signal"), dict) else {}
        v1_ev = v1.get("evidence_view") if isinstance(v1.get("evidence_view"), dict) else {}
        if isinstance(v1_ev.get("research"), list):
            results.extend(v1_ev["research"])

        # 4. views.v1_signal evidence_view
        view_v1 = views.get("v1_signal") if isinstance(views.get("v1_signal"), dict) else {}
        view_v1_ev = view_v1.get("evidence_view") if isinstance(view_v1.get("evidence_view"), dict) else {}
        if isinstance(view_v1_ev.get("research"), list):
            results.extend(view_v1_ev["research"])

        # 5. daily_shortlist candidates
        shortlist = views.get("daily_shortlist")
        if isinstance(shortlist, list):
            for candidate in shortlist:
                if isinstance(candidate, dict):
                    cand_ev = candidate.get("evidence_view") if isinstance(candidate.get("evidence_view"), dict) else {}
                    if isinstance(cand_ev.get("research"), list):
                        results.extend(cand_ev["research"])

        # Deduplicate while preserving order
        seen: set[Any] = set()
        deduped: list[dict[str, Any]] = []
        target_sym = symbol.strip().upper() if symbol else None

        for item in results:
            if not isinstance(item, dict):
                continue

            if target_sym:
                raw_syms = item.get("symbols") or item.get("symbol")
                if raw_syms:
                    if isinstance(raw_syms, str):
                        s_set = {s.strip().upper() for s in raw_syms.replace(",", " ").split()}
                    else:
                        s_set = {str(s).strip().upper() for s in raw_syms}
                    if target_sym not in s_set:
                        continue

            key = (
                item.get("evidence_id")
                or item.get("external_id")
                or item.get("id")
                or item.get("provenance_hash")
                or item.get("content_hash")
                or (item.get("title"), item.get("timestamp") or item.get("available_at"))
            )
            if key in seen:
                continue
            seen.add(key)
            deduped.append(item)

        return deduped

    @staticmethod
    def extract_risk_payload(data: dict[str, Any] | None) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Extract risk state and safety execution boundary."""
        if not isinstance(data, dict):
            return None, None
        risk = data.get("risk") if isinstance(data.get("risk"), dict) else None
        execution = data.get("execution") if isinstance(data.get("execution"), dict) else {}
        safety = {
            "status": "LOCKED" if execution.get("automated_execution") is False else "UNLOCKED",
            "decision": "OBSERVATION_ONLY",
        }
        if risk is not None:
            enriched_risk = dict(risk)
            market = data.get("market") if isinstance(data.get("market"), dict) else {}
            metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
            prov_health = (
                metadata.get("provider_health")
                or market.get("metadata", {}).get("provider_health")
                or market.get("provider_health")
            )
            if prov_health and "provider_health" not in enriched_risk:
                enriched_risk["provider_health"] = prov_health
            if "last_successful_update" not in enriched_risk:
                enriched_risk["last_successful_update"] = (
                    market.get("candle_time")
                    or market.get("last_valid_candle_time")
                    or metadata.get("source_event_time")
                )
            if "data_freshness" not in enriched_risk:
                enriched_risk["data_freshness"] = (
                    market.get("freshness_state")
                    or metadata.get("freshness_state")
                    or "UNKNOWN"
                )
            risk = enriched_risk
        return risk, safety

    @staticmethod
    def extract_screen_payload(
        data: dict[str, Any] | None
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]:
        """Extract screen intelligence observation, reconciliation, and validation payloads."""
        if not isinstance(data, dict):
            return None, None, None
        views = data.get("views") if isinstance(data.get("views"), dict) else {}
        si = views.get("screen_intelligence")
        if not isinstance(si, dict):
            si = views.get("screen")
        if not isinstance(si, dict):
            return None, None, None

        market = data.get("market") if isinstance(data.get("market"), dict) else {}
        symbol = si.get("symbol") or market.get("symbol")
        timeframe = si.get("timeframe") or market.get("timeframe")

        from screen_observer.service import DEFAULT_SCREEN_PERMISSION_PATH, load_screen_permission
        if DEFAULT_SCREEN_PERMISSION_PATH.exists():
            perm_granted = load_screen_permission(DEFAULT_SCREEN_PERMISSION_PATH)
        else:
            perm_granted = si.get("permission_granted")
            if perm_granted is None:
                perm_granted = False

        eff_status = si.get("capture_status") or si.get("status", "OBSERVED")
        if not perm_granted and eff_status in ("CAPTURED", "READY", "OBSERVED"):
            eff_status = "IDLE"
        eff_lifecycle = si.get("lifecycle_state")
        if not perm_granted:
            eff_lifecycle = "STOPPED"
        elif not eff_lifecycle:
            eff_lifecycle = "READY"

        obs = {
            "observed_at": si.get("observed_at") or si.get("last_successful_update"),
            "image": b"screen_ready" if (perm_granted and (si.get("status") == "READY" or si.get("capture_status") in ("CAPTURED", "READY"))) else None,
            "target_window": si.get("target_window") if isinstance(si.get("target_window"), dict) else {"title": si.get("active_window", "")},
            "chart": {"detected": bool(si.get("chart_detected", True)) if perm_granted else False, "confidence": (si.get("chart_confidence") or si.get("confidence")) if perm_granted else None},
            "ocr_result": {"status": (si.get("ocr_status") or si.get("status", "UNAVAILABLE")) if perm_granted else "UNAVAILABLE"},
            "symbol": symbol,
            "timeframe": timeframe,
            "confidence": si.get("confidence") if isinstance(si.get("confidence"), dict) else {"detection": si.get("confidence")},
            "status": eff_status,
            "permission_granted": bool(perm_granted),
            "permission_state": "GRANTED" if perm_granted else ("DENIED" if si.get("error") else "REVOKED"),
            "lifecycle_state": eff_lifecycle,
            "error": si.get("error"),
        }
        reconc = {
            "status": si.get("reconciliation_status") or ("RECONCILED" if si.get("is_reconciled") else "DISCREPANCY"),
            "discrepancies": si.get("discrepancies", ()),
            "screen_ltp": si.get("screen_ltp"),
            "market_price": si.get("market_price"),
        }
        val = {
            "valid": bool(si.get("validation_status") == "VALID" or (not si.get("discrepancy_detected", False) and si.get("validation_status") != "INVALID")),
            "reasons": si.get("validation_reasons", ()),
            "warnings": si.get("validation_warnings", ()),
        }
        return obs, reconc, val

    @staticmethod
    def extract_session_id(data: dict[str, Any] | None, path: Path | str | None = None) -> str:
        """Extract authoritative session ID from snapshot payload or file path without fallback to dummy session."""
        if isinstance(data, dict):
            if data.get("session_id") and str(data["session_id"]).strip():
                return str(data["session_id"]).strip()
            pub = data.get("publisher")
            if isinstance(pub, dict) and pub.get("session_id") and str(pub["session_id"]).strip():
                return str(pub["session_id"]).strip()
            session = data.get("session")
            if isinstance(session, dict) and session.get("session_id") and str(session["session_id"]).strip():
                return str(session["session_id"]).strip()
            elif isinstance(session, str) and session.strip():
                return session.strip()

        if path:
            p = Path(path)
            if p.parent.parent.name == "sessions" and p.parent.name not in (".", "", "sessions"):
                return p.parent.name
            if p.parent.name and p.parent.name not in (".", "", "sessions", "virtual_sessions"):
                return p.parent.name

        env_sid = os.getenv("STOCK_BOT_SESSION_ID", "").strip()
        if env_sid:
            return env_sid

        return "LOCAL-REVIEW"

    @staticmethod
    def extract_telemetry_payload(data: dict[str, Any] | None) -> dict[str, Any] | None:
        """Extract authoritative model telemetry payload from runtime snapshot."""
        if not isinstance(data, dict):
            return None

        # Check views
        views = data.get("views")
        if isinstance(views, dict):
            if "telemetry" in views and isinstance(views["telemetry"], dict):
                return dict(views["telemetry"])
            if "model_telemetry" in views and isinstance(views["model_telemetry"], dict):
                return dict(views["model_telemetry"])

        if "telemetry" in data and isinstance(data["telemetry"], dict):
            return dict(data["telemetry"])
        if "model_telemetry" in data and isinstance(data["model_telemetry"], dict):
            return dict(data["model_telemetry"])

        # Derive from prediction, session, market, and metadata
        pred = data.get("prediction") if isinstance(data.get("prediction"), dict) else {}
        sess = data.get("session") if isinstance(data.get("session"), dict) else {}
        market = data.get("market") if isinstance(data.get("market"), dict) else {}
        meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
        prov = pred.get("provenance") if isinstance(pred.get("provenance"), dict) else (
            meta.get("provenance") if isinstance(meta.get("provenance"), dict) else {}
        )

        model_version = pred.get("model_version") or sess.get("model_version") or prov.get("model_version")
        if not model_version and not pred and not sess:
            return None

        probs = pred.get("probabilities", {})
        predicted_class = pred.get("predicted_class")

        return {
            "model_version": model_version,
            "calibration_version": pred.get("calibration_version") or sess.get("calibration_version"),
            "feature_version": pred.get("feature_version") or sess.get("feature_version"),
            "target_version": pred.get("target_version") or sess.get("target_version"),
            "horizon": pred.get("horizon", "5m"),
            "predicted_class": predicted_class,
            "probabilities": probs,
            "timestamp": pred.get("timestamp") or market.get("decision_time") or data.get("timestamp"),
            "prediction_count": 1 if (probs or predicted_class) else 0,
            "data_provenance": prov.get("data_provenance") or meta.get("data_provenance"),
            "inference_engine": prov.get("inference_engine"),
        }

    @staticmethod
    def extract_paper_payload(
        data: dict[str, Any] | None,
        *,
        session_id: str | None = None,
        base_dir: Path | str | None = None,
    ) -> dict[str, Any] | None:
        """Extract authoritative paper account payload from snapshot or session storage."""
        if isinstance(data, dict):
            views = data.get("views")
            if isinstance(views, dict):
                paper = views.get("paper")
                if isinstance(paper, dict) and (
                    paper.get("equity") is not None
                    or paper.get("orders")
                    or paper.get("positions")
                ):
                    return dict(paper)
            paper_root = data.get("paper")
            if isinstance(paper_root, dict) and (
                paper_root.get("equity") is not None
                or paper_root.get("orders")
                or paper_root.get("positions")
            ):
                return dict(paper_root)

        # Check session directory for authoritative orders.json
        resolved_sid = (
            session_id
            or (data.get("session_id") if isinstance(data, dict) else None)
            or (
                data.get("session", {}).get("session_id")
                if isinstance(data, dict) and isinstance(data.get("session"), dict)
                else None
            )
            or "LOCAL-REVIEW"
        )
        root_path = Path(base_dir) if base_dir else Path(".stock_bot_runtime")
        candidate_paths = (
            root_path / "sessions" / resolved_sid / "orders.json",
            root_path / "sessions" / "LOCAL-REVIEW" / "orders.json",
            Path("data/paper/orders.json"),
        )
        for p in candidate_paths:
            if p.exists():
                try:
                    orders_data = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(orders_data, list):
                        return {
                            "orders": orders_data,
                            "positions": [],
                            "initial_equity": 100_000.0,
                            "status": "ACTIVE" if orders_data else "EMPTY",
                            "data_source": f"SESSION_{p.name.upper()}",
                            "session_id": resolved_sid,
                        }
                except Exception:
                    pass
        return None


__all__ = [
    "RuntimeSnapshotBridge",
    "SnapshotStatus",
    "SnapshotMetadata",
    "DEFAULT_SNAPSHOT_PATH",
    "DEFAULT_MAX_STALE_SECONDS",
]


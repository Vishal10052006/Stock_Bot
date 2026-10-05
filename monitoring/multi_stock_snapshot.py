"""Observation-only multi-stock snapshot for the local V1 dashboard."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping
import hashlib
import json

import pandas as pd

from v1_signal import build_v1_signal_from_decision


def _probabilities(prediction: Any) -> dict[str, float]:
    table = prediction.probabilities
    if len(table) != 1:
        raise ValueError("prediction probabilities must contain exactly one row")
    row = table.iloc[0]
    values = {
        "LONG_SUCCESS": float(row["LONG_SUCCESS"]),
        "SHORT_SUCCESS": float(row["SHORT_SUCCESS"]),
        "NO_EDGE": float(row["NO_EDGE"]),
    }
    if any(value < 0.0 or value > 1.0 for value in values.values()):
        raise ValueError("prediction probabilities must lie in [0, 1]")
    if abs(sum(values.values()) - 1.0) > 1e-6:
        raise ValueError("prediction probabilities must sum to 1")
    return values


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


@dataclass(slots=True)
class MultiStockSnapshotWriter:
    """Atomically publish latest state for every configured watchlist symbol."""

    path: Path | None
    symbols: tuple[str, ...]
    benchmark_symbol: str
    model_version: str
    calibration_version: str | None
    data_version: str
    feature_version: str
    require_live_account_context: bool = True
    nse_candidates: tuple[dict[str, Any], ...] = ()
    portfolio_gate: dict[str, Any] | None = None
    final_candidate_result: dict[str, Any] | None = None
    _records: dict[str, tuple[Any, Any, Any]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.path = None if self.path is None else Path(self.path)
        self.symbols = tuple(
            symbol.strip().upper()
            for symbol in self.symbols
            if symbol.strip()
        )
        if not self.symbols:
            raise ValueError("symbols must not be empty")
        if not self.benchmark_symbol.strip():
            raise ValueError("benchmark_symbol must not be empty")
        normalized_candidates = []
        for item in self.nse_candidates:
            if not isinstance(item, dict):
                raise ValueError("nse_candidates entries must be objects")
            normalized_candidates.append(dict(item))
        self.nse_candidates = tuple(normalized_candidates)
        if self.portfolio_gate is not None:
            self.portfolio_gate = dict(self.portfolio_gate)
        if self.final_candidate_result is not None:
            self.final_candidate_result = dict(self.final_candidate_result)

    def set_final_candidate_result(self, result: Any) -> None:
        """Publish the deterministic U08 final-candidate result."""
        payload = result.as_dict() if hasattr(result, "as_dict") else dict(result)
        self.final_candidate_result = payload
        self._write_payload()

    def write_initial(self) -> None:
        self._write_payload()

    def observe(
        self,
        decision: Any,
        candle: Any,
        *,
        gates: Mapping[str, Any] | None = None,
    ) -> None:
        prediction = decision.prediction
        symbol = str(candle.symbol).strip().upper()
        if symbol not in self.symbols:
            raise ValueError(f"decision symbol is not configured: {symbol}")

        risk_context = getattr(decision, "risk_context", None)
        if self.require_live_account_context and risk_context is None:
            raise ValueError(
                "V1 manual-review snapshots require verified live account context"
            )

        valid_until = pd.Timestamp(prediction.timestamp) + pd.Timedelta(minutes=5)
        gate_data = dict(gates or {})
        signal = build_v1_signal_from_decision(
            decision,
            valid_until=valid_until,
            gates=gate_data,
            research_context=getattr(decision, "research_context", None),
            market_context=getattr(decision, "market_context", None),
            sector_context=getattr(decision, "sector_context", None),
            fundamental_context=getattr(decision, "fundamental_context", None),
        )
        self._records[symbol] = (decision, candle, signal)
        self._write_payload()

    def _row(
        self,
        symbol: str,
        decision: Any,
        candle: Any,
        signal: Any,
    ) -> dict[str, Any]:
        prediction = decision.prediction
        probabilities = _probabilities(prediction)
        strategy = decision.strategy
        direction = getattr(strategy.direction, "value", strategy.direction)
        return {
            "timestamp": pd.Timestamp(prediction.timestamp).isoformat(),
            "symbol": symbol,
            "price": float(candle.close),
            "long_success": probabilities["LONG_SUCCESS"],
            "short_success": probabilities["SHORT_SUCCESS"],
            "no_edge": probabilities["NO_EDGE"],
            "predicted_class": getattr(prediction, "predicted_class", None),
            "regime": getattr(strategy, "regime", None),
            "strategy": direction,
            "strategy_reason": str(getattr(strategy, "rationale", "")),
            "risk_status": str(decision.risk_status),
            "risk_reason": str(decision.risk_reason),
            "manual_execution_status": decision.manual_execution_status,
            "trade_id": decision.trade_id,
            "prediction_model_version": getattr(
                prediction, "model_version", self.model_version
            ),
            "calibration_version": getattr(
                prediction, "calibration_version", self.calibration_version
            ),
            "feature_version": getattr(
                prediction, "feature_version", self.feature_version
            ),
            "signal_strength": (
                max(
                    probabilities["LONG_SUCCESS"],
                    probabilities["SHORT_SUCCESS"],
                )
                - probabilities["NO_EDGE"]
            ),
            "display_signal": signal.signal.value,
            "confidence": signal.confidence,
            "valid_until": signal.valid_until.isoformat(),
            "entry_reference": signal.entry,
            "stop_reference": signal.stop_loss,
            "target_reference": signal.target,
            "risk_reward": signal.risk_reward,
            "v1_signal_id": signal.signal_id,
            "v1_fingerprint": signal.as_dict()["fingerprint"],
            "v1_authority": signal.authority,
            "gates": signal.gates,
            "broker_execution": False,
            "manual_execution": True,
            "authority": "OBSERVATION_ONLY",
        }

    def _write_payload(self) -> None:
        rows = []
        signals = {}
        latest = None

        for symbol, (decision, candle, signal) in self._records.items():
            rows.append(self._row(symbol, decision, candle, signal))
            signals[symbol] = signal.as_dict()
            if (
                latest is None
                or pd.Timestamp(signal.timestamp)
                > pd.Timestamp(latest[2].timestamp)
            ):
                latest = (decision, candle, signal)

        rows.sort(
            key=lambda row: (-float(row["signal_strength"]), row["symbol"])
        )

        if latest is not None:
            decision, candle, signal = latest
            prediction = decision.prediction
            strategy = decision.strategy
            risk_context = getattr(decision, "risk_context", None)
            probabilities = _probabilities(prediction)
            direction = getattr(strategy.direction, "value", strategy.direction)
            timestamp = pd.Timestamp(prediction.timestamp).isoformat()
            selected = signal.as_dict()
            market = {
                "status": "LIVE_MARKET_OBSERVED",
                "symbol": str(candle.symbol).upper(),
                "benchmark_symbol": self.benchmark_symbol.upper(),
                "price": float(candle.close),
                "decision_time": timestamp,
            }
            prediction_view = {
                "status": "OBSERVED",
                "predicted_class": getattr(
                    prediction,
                    "predicted_class",
                    None,
                ),
                "probabilities": probabilities,
                "model_version": getattr(
                    prediction,
                    "model_version",
                    self.model_version,
                ),
                "calibration_version": getattr(
                    prediction,
                    "calibration_version",
                    self.calibration_version,
                ),
            }
            strategy_view = {
                "status": direction,
                "reason": str(getattr(strategy, "rationale", "")),
                "strategy_version": str(
                    getattr(strategy, "strategy_version", "")
                ),
            }
            risk_view = {
                "status": str(decision.risk_status),
                "reason": str(decision.risk_reason),
            }
            timestamp_value = timestamp
        else:
            selected = None
            market = {
                "status": "WAITING_FOR_MARKET",
                "symbol": self.symbols[0],
                "benchmark_symbol": self.benchmark_symbol.upper(),
                "price": None,
                "decision_time": None,
            }
            prediction_view = {"status": "WAITING"}
            strategy_view = {"status": "WAITING"}
            risk_view = {"status": "STANDBY"}
            timestamp_value = None

        payload = {
            "mode": "live_market_manual_review",
            "authority": "OBSERVATION_ONLY",
            "timestamp": timestamp_value,
            "session": {
                "symbol": ",".join(self.symbols),
                "symbols": list(self.symbols),
                "benchmark_symbol": self.benchmark_symbol.upper(),
                "model_version": self.model_version,
                "calibration_version": self.calibration_version,
                "data_version": self.data_version,
                "feature_version": self.feature_version,
            },
            "views": {
                "nse_top": {
                    "status": "READY" if self.nse_candidates else "NO_DATA",
                    "rows": list(self.nse_candidates),
                    "authority": "NSE_SCREEN",
                    "description": "Top NSE universe candidates before STOCK_BOT full analysis.",
                },
                "scanner": {
                    "status": "READY" if rows else "NO_DATA",
                    "timestamp": timestamp_value,
                    "rows": rows,
                    "authority": "OBSERVATION_ONLY",
                },
                "v1_signal": selected,
                "v1_signals": signals,
                "portfolio_gate": self.portfolio_gate or {
                    "status": "UNAVAILABLE",
                    "reason": "No explicit portfolio snapshot was supplied.",
                },
                "final_candidate": self.final_candidate_result or {
                    "status": "WAIT",
                    "selected": None,
                    "eligible": [],
                    "evaluations": [],
                },
            },
            "v1_signal": selected,
            "market": market,
            "pipeline": self._pipeline_view(selected),
            "prediction": prediction_view,
            "strategy": strategy_view,
            "risk": risk_view,
            "execution": {
                "mode": "REAL_MONEY_MANUAL_REVIEW",
                "manual_execution_status": "PENDING_MANUAL_BUY_SELL",
                "broker_orders": 0,
                "automated_execution": False,
            },
            "performance": {
                "status": (
                    "LIVE_ACCOUNT_OBSERVED"
                    if latest is not None
                    else "ACCOUNT_STATE_UNAVAILABLE"
                )
            },
            "metrics": {
                "model.prediction_count": len(self._records),
                "strategy.signal_count": sum(
                    1 for row in rows if row["strategy"] != "NO_TRADE"
                ),
                "execution.manual_actions": 0,
            },
            "health": [
                {
                    "component": "DATA",
                    "status": "OBSERVED" if rows else "WAITING_FOR_MARKET",
                    "message": "Observed from canonical real-market candle.",
                },
                {
                    "component": "FEATURES",
                    "status": "OBSERVED" if rows else "WAITING_FOR_MARKET",
                    "message": "Decision-time feature path observed.",
                },
                {
                    "component": "CAUSALITY",
                    "status": "ENFORCED",
                    "message": "Canonical causal boundary enforced.",
                },
                {
                    "component": "RISK",
                    "status": "OBSERVED" if rows else "WAITING_FOR_MARKET",
                    "message": "Risk result observed; no dashboard authority.",
                },
                {
                    "component": "EXECUTION",
                    "status": "LOCKED",
                    "message": "Manual BUY/SELL only; broker automation remains disabled.",
                },
                {
                    "component": "MODEL",
                    "status": "OBSERVED" if rows else "WAITING_FOR_MARKET",
                    "message": "Prediction output observed.",
                },
            ],
            "events": [],
            "alerts": [],
            "alert_summary": {
                "total": 0,
                "by_severity": {},
                "by_code": {},
            },
        }
        self._write(payload)

    @staticmethod
    def _pipeline_view(signal: dict[str, Any] | None) -> dict[str, dict[str, str]]:
        gates = (signal or {}).get("gates", {})
        states = gates.get("states", {}) if isinstance(gates, Mapping) else {}
        terminal = "WAITING"
        return {
            "research": {
                "status": "VALID" if states.get("research_valid") else terminal,
                "authority": "OBSERVATION",
            },
            "analysis": {
                "status": "VALID" if states.get("analysis_valid") else terminal,
                "authority": "OBSERVATION",
            },
            "market": {
                "status": "FRESH" if states.get("data_fresh") else terminal,
                "authority": "OBSERVATION",
            },
            "prediction": {
                "status": "VALID" if states.get("prediction_valid") else terminal,
                "authority": "OBSERVATION",
            },
            "strategy": {
                "status": "APPROVED" if states.get("strategy_approved") else terminal,
                "authority": "DECISION",
            },
            "risk": {
                "status": "APPROVED" if states.get("risk_approved") else terminal,
                "authority": "GATE",
            },
            "portfolio": {
                "status": "APPROVED" if states.get("portfolio_approved") else terminal,
                "authority": "GATE",
            },
            "execution": {
                "status": "LOCKED",
                "authority": "HUMAN_REVIEW",
            },
        }

    def _write(self, payload: dict[str, Any]) -> None:
        if self.path is None:
            return
        canonical = _canonical(payload)
        payload["fingerprint"] = hashlib.sha256(
            canonical.encode("utf-8")
        ).hexdigest()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f".{self.path.name}.tmp")
        temporary.write_text(
            json.dumps(payload, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        temporary.replace(self.path)


__all__ = ["MultiStockSnapshotWriter"]

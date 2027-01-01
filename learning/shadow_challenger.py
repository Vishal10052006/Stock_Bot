"""Shadow Challenger Evaluator & Governance Promotion Receipt Enforcer (Phase 7).

Design invariants:
- Strictly SHADOW mode: challengers NEVER route orders to live/paper brokers.
- Every challenger comparison writes a SHA-256 receipt to
  ``.stock_bot_runtime/learning/promotion_comparisons.jsonl``.
- Rejects challengers that improve win rate without genuine walk-forward net
  expectancy improvement (``WIN_RATE_ONLY_WITHOUT_WF_EXPECTANCY_GAIN``).
- ``auto_promote()`` fails closed with ``UnverifiedPromotionError`` whenever
  the comparison receipt is missing, invalid, or unapproved.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
from typing import Any
import uuid


DEFAULT_COMPARISON_LOG_PATH = Path(".stock_bot_runtime/learning/promotion_comparisons.jsonl")


class UnverifiedPromotionError(RuntimeError):
    """Raised when attempting promotion without a verified approved WF receipt."""


class ShadowExecutionViolationError(RuntimeError):
    """Raised if anything attempts to route live or paper orders from a shadow challenger."""


@dataclass(frozen=True, slots=True)
class ShadowModelMetrics:
    """Walk-forward OOS metrics for an incumbent or shadow challenger model."""

    model_id: str
    wf_net_expectancy_bps: float
    wf_positive_fold_fraction: float
    win_rate: float
    profit_factor: float
    oos_trades: int
    cost_profile: str = "navia_intraday_equity"
    execution_mode: str = "SHADOW"

    def __post_init__(self) -> None:
        if not self.model_id.strip():
            raise ValueError("model_id must not be empty")
        if self.execution_mode.strip().upper() != "SHADOW":
            raise ShadowExecutionViolationError(
                f"Shadow challengers must keep execution_mode='SHADOW', got {self.execution_mode!r}"
            )
        for fname, val in (
            ("wf_net_expectancy_bps", self.wf_net_expectancy_bps),
            ("wf_positive_fold_fraction", self.wf_positive_fold_fraction),
            ("win_rate", self.win_rate),
            ("profit_factor", self.profit_factor),
        ):
            if val is None or isinstance(val, bool) or not math.isfinite(float(val)):
                raise ValueError(f"{fname} must be finite, got {val!r}")


@dataclass(frozen=True, slots=True)
class ShadowComparisonReceipt:
    """Immutable SHA-256 comparison receipt persisted to JSONL."""

    comparison_id: str
    timestamp_utc: str
    incumbent_id: str
    challenger_id: str
    approved: bool
    reason: str
    wf_expectancy_gain_bps: float
    incumbent_wf_net_bps: float
    challenger_wf_net_bps: float
    win_rate_delta: float
    challenger_positive_fold_fraction: float
    challenger_oos_trades: int
    challenger_profit_factor: float
    cost_profile: str
    execution_mode: str
    order_routed: bool
    receipt_hash: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _compute_receipt_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class ShadowChallengerEvaluator:
    """Compares shadow challengers vs incumbent strictly on WF net expectancy."""

    def __init__(
        self,
        *,
        log_path: str | Path = DEFAULT_COMPARISON_LOG_PATH,
        min_expectancy_gain_bps: float = 0.5,
        min_positive_fold_fraction: float = 0.60,
        min_oos_trades: int = 200,
        min_profit_factor: float = 1.30,
    ) -> None:
        self.log_path = Path(log_path)
        self.min_expectancy_gain_bps = float(min_expectancy_gain_bps)
        self.min_positive_fold_fraction = float(min_positive_fold_fraction)
        self.min_oos_trades = int(min_oos_trades)
        self.min_profit_factor = float(min_profit_factor)
        self.shadow_predictions_recorded: int = 0

    def record_shadow_prediction(
        self,
        *,
        challenger_id: str,
        symbol: str,
        probability: float,
        allow_live_routing: bool = False,
        allow_paper_routing: bool = False,
    ) -> dict[str, Any]:
        """Log a shadow prediction strictly without routing any broker order."""
        if allow_live_routing or allow_paper_routing:
            raise ShadowExecutionViolationError(
                "Shadow challenger is forbidden from routing live or paper orders"
            )
        self.shadow_predictions_recorded += 1
        return {
            "challenger_id": challenger_id,
            "symbol": symbol.strip().upper(),
            "probability": float(probability),
            "execution_mode": "SHADOW",
            "order_routed": False,
        }

    def evaluate_challenger_promotion(
        self,
        *,
        incumbent: ShadowModelMetrics,
        challenger: ShadowModelMetrics,
        comparison_id: str | None = None,
    ) -> ShadowComparisonReceipt:
        """Compare challenger against incumbent and write reproducible JSONL receipt."""
        gain_bps = float(challenger.wf_net_expectancy_bps) - float(incumbent.wf_net_expectancy_bps)
        win_delta = float(challenger.win_rate) - float(incumbent.win_rate)

        if win_delta > 0.0 and gain_bps < self.min_expectancy_gain_bps:
            approved = False
            reason = "WIN_RATE_ONLY_WITHOUT_WF_EXPECTANCY_GAIN"
        elif challenger.wf_net_expectancy_bps <= 0.0:
            approved = False
            reason = "NON_POSITIVE_CHALLENGER_WF_EXPECTANCY"
        elif gain_bps < self.min_expectancy_gain_bps:
            approved = False
            reason = "INSUFFICIENT_WF_EXPECTANCY_GAIN"
        elif challenger.oos_trades < self.min_oos_trades:
            approved = False
            reason = "INSUFFICIENT_SHADOW_OOS_TRADES"
        elif challenger.wf_positive_fold_fraction < self.min_positive_fold_fraction:
            approved = False
            reason = "UNSTABLE_WALK_FORWARD_FOLDS"
        elif challenger.profit_factor <= self.min_profit_factor:
            approved = False
            reason = "PROFIT_FACTOR_BELOW_THRESHOLD"
        else:
            approved = True
            reason = "APPROVED_STRICT_WF_EXPECTANCY_GAIN"

        cid = comparison_id or f"CMP-{uuid.uuid4().hex[:12].upper()}"
        ts_utc = datetime.now(timezone.utc).isoformat()
        core_payload = {
            "comparison_id": cid,
            "timestamp_utc": ts_utc,
            "incumbent_id": incumbent.model_id,
            "challenger_id": challenger.model_id,
            "approved": approved,
            "reason": reason,
            "wf_expectancy_gain_bps": round(gain_bps, 4),
            "incumbent_wf_net_bps": round(float(incumbent.wf_net_expectancy_bps), 4),
            "challenger_wf_net_bps": round(float(challenger.wf_net_expectancy_bps), 4),
            "win_rate_delta": round(win_delta, 4),
            "challenger_positive_fold_fraction": round(float(challenger.wf_positive_fold_fraction), 4),
            "challenger_oos_trades": int(challenger.oos_trades),
            "challenger_profit_factor": round(float(challenger.profit_factor), 4),
            "cost_profile": challenger.cost_profile,
            "execution_mode": "SHADOW",
            "order_routed": False,
        }
        receipt_hash = _compute_receipt_hash(core_payload)
        receipt = ShadowComparisonReceipt(**core_payload, receipt_hash=receipt_hash)

        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(receipt.to_dict(), sort_keys=True) + "\n")

        return receipt

    def auto_promote(
        self,
        *,
        challenger_id: str,
        receipt_hash: str | None = None,
        log_path: str | Path | None = None,
    ) -> dict[str, Any]:
        """Fail closed unless a matching approved comparison receipt exists on disk."""
        target_log = Path(log_path) if log_path is not None else self.log_path
        if not receipt_hash or not str(receipt_hash).strip():
            raise UnverifiedPromotionError("Missing promotion comparison receipt_hash")
        if not target_log.exists():
            raise UnverifiedPromotionError(
                f"Comparison log does not exist: {target_log}"
            )

        matched: dict[str, Any] | None = None
        for line in target_log.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if (
                rec.get("challenger_id") == challenger_id
                and rec.get("receipt_hash") == receipt_hash
            ):
                matched = rec
                break

        if matched is None:
            raise UnverifiedPromotionError(
                f"No logged comparison receipt found for challenger={challenger_id!r}"
            )

        recomputed_payload = {k: v for k, v in matched.items() if k != "receipt_hash"}
        if _compute_receipt_hash(recomputed_payload) != matched.get("receipt_hash"):
            raise UnverifiedPromotionError("Promotion receipt hash verification failed")
        if not bool(matched.get("approved")):
            raise UnverifiedPromotionError(
                f"Challenger {challenger_id!r} receipt was rejected ({matched.get('reason')})"
            )

        return {
            "verified": True,
            "challenger_id": challenger_id,
            "receipt_hash": receipt_hash,
            "promotion_stage": "GOVERNED_CANDIDATE",
            "execution_mode": "SHADOW",
            "order_routed": False,
        }

    def list_recent_comparisons(self, limit: int = 20) -> list[dict[str, Any]]:
        if not self.log_path.exists():
            return []
        rows: list[dict[str, Any]] = []
        for line in self.log_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows[-max(1, limit):]

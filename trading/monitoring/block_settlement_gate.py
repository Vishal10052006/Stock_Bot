"""
trading/monitoring/block_settlement_gate.py

Authoritative Block Settlement Gate and Prospective Governance Controller for STOCK_BOT.
Enforces strict fail-closed criteria before any evaluation block can transition to MATURED or SETTLED:
1. Calendar & Clock: System time must have elapsed past Session 5 close (Nov 26, 2026 15:30:00 IST).
2. Session Coverage: Exactly 5 official NSE trading sessions validated (excluding official holidays).
3. Data Completeness: All universe instruments must have complete authentic candle coverage.
4. Prediction Immutability: Prediction ledger SHA-256 must match authoritative frozen hash.
5. Model Immutability: Candidate model artifacts must match frozen checksums.
6. Execution Safety: Live broker execution must remain disabled (STOCK_BOT_LIVE_BROKER_ENABLED=false).
7. Governance Gate: Model promotion requires 40 independently settled blocks (strictly locked).
"""

from dataclasses import dataclass, field
from datetime import date, datetime
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any, Sequence

from trading.observation.session_scheduler import IST

logger = logging.getLogger("stock_bot.block_settlement_gate")

EXPECTED_B5_PREDICTION_HASH = "384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230"
B5_MATURITY_CUTOFF_ISO = "2026-11-26T15:30:00+05:30"
B5_EXPECTED_SESSIONS: tuple[str, ...] = (
    "2026-11-19",
    "2026-11-20",
    "2026-11-23",
    "2026-11-25",
    "2026-11-26",
)
B5_HOLIDAY: str = "2026-11-24"  # Gurunanak Jayanti

FROZEN_MODEL_HASHES = {
    "candidate1_ridge_5d.joblib": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "candidate2_logistic_5d.joblib": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "candidate3_histgbm_5d.joblib": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "candidate4_family_e_rel_strength.json": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "candidate5_downside_risk_logistic.joblib": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}


class BlockSettlementBlockedError(RuntimeError):
    """Raised when an attempt is made to settle a block whose mandatory gates have not all passed."""

    def __init__(self, message: str, blockers: Sequence[str] | None = None) -> None:
        super().__init__(message)
        self.blockers = tuple(blockers or ())


class PredictionLedgerIntegrityError(ValueError):
    """Raised when the prediction ledger hash or schema does not match the frozen standard."""
    pass


@dataclass(frozen=True, slots=True)
class BlockSettlementGateResult:
    """Structured audit outcome from BlockSettlementGate evaluation."""

    block_id: str
    can_settle: bool
    evaluation_time_iso: str
    maturity_cutoff_iso: str
    blockers: tuple[str, ...]
    passed_gates: tuple[str, ...]
    details: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "block_id": self.block_id,
            "can_settle": self.can_settle,
            "evaluation_time_iso": self.evaluation_time_iso,
            "maturity_cutoff_iso": self.maturity_cutoff_iso,
            "blockers": list(self.blockers),
            "passed_gates": list(self.passed_gates),
            "details": self.details,
        }


class BlockSettlementGate:
    """Evaluates prospective block settlement readiness against non-negotiable governance gates."""

    def __init__(self, repo_root: Path | str | None = None) -> None:
        self.repo_root = Path(repo_root or Path.cwd()).resolve()

    def verify_prediction_ledger_hash(self, ledger_path: Path | str | None = None) -> str:
        """Verify that BLOCK_05_PREDICTION_LEDGER.csv matches its authoritative SHA-256."""
        path = Path(ledger_path or (self.repo_root / "docs" / "BLOCK_05_PREDICTION_LEDGER.csv"))
        if not path.exists():
            raise PredictionLedgerIntegrityError(f"Prediction ledger not found at {path}")

        actual_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual_hash != EXPECTED_B5_PREDICTION_HASH:
            raise PredictionLedgerIntegrityError(
                f"Prediction ledger hash mismatch! Expected {EXPECTED_B5_PREDICTION_HASH}, got {actual_hash}"
            )
        return actual_hash

    def verify_candidate_model_hashes(self) -> dict[str, str]:
        """Verify all 5 candidate models match authoritative frozen hashes."""
        models_dir = self.repo_root / "data/models/phase5_frozen"
        results = {}
        for fname, exp_hash in FROZEN_MODEL_HASHES.items():
            p = models_dir / fname
            if not p.exists():
                raise FileNotFoundError(f"Candidate model artifact missing: {p}")
            actual_hash = hashlib.sha256(p.read_bytes()).hexdigest()
            if actual_hash != exp_hash:
                raise ValueError(f"Tampered candidate model {fname}! Expected {exp_hash}, got {actual_hash}")
            results[fname] = actual_hash
        return results

    def evaluate_settlement_readiness(
        self,
        block_id: str = "BLOCK_05",
        current_time: datetime | None = None,
        prediction_ledger_path: Path | str | None = None,
        completed_sessions: Sequence[str] | None = None,
        instrument_bar_counts: dict[str, int] | None = None,
        expected_bars_per_symbol: int = 375,
    ) -> BlockSettlementGateResult:
        """
        Evaluate whether the specified block can be settled.
        Returns BlockSettlementGateResult detailing passed gates and active blockers.
        """
        eval_time = current_time or datetime.now(IST)
        if eval_time.tzinfo is None:
            eval_time = eval_time.replace(tzinfo=IST)
        else:
            eval_time = eval_time.astimezone(IST)

        eval_time_iso = eval_time.isoformat()
        maturity_dt = datetime.fromisoformat(B5_MATURITY_CUTOFF_ISO)

        blockers = []
        passed = []
        details: dict[str, Any] = {}

        # 1. Prediction Ledger Immutability Gate
        try:
            h = self.verify_prediction_ledger_hash(prediction_ledger_path)
            passed.append("GATE_1_PREDICTION_LEDGER_IMMUTABILITY")
            details["prediction_hash"] = h
        except Exception as exc:
            blockers.append(f"GATE_1_PREDICTION_LEDGER_FAILED: {exc}")

        # 2. Candidate Model Checksums Gate
        try:
            m_hashes = self.verify_candidate_model_hashes()
            passed.append("GATE_2_FROZEN_MODEL_IMMUTABILITY")
            details["model_hashes"] = m_hashes
        except Exception as exc:
            blockers.append(f"GATE_2_FROZEN_MODEL_FAILED: {exc}")

        # 3. Holding Period Maturity Clock Gate
        if eval_time < maturity_dt:
            time_remaining = (maturity_dt - eval_time).total_seconds()
            blockers.append(
                f"GATE_3_MATURITY_CLOCK_LOCKED: Current time {eval_time_iso} is before Session 5 close "
                f"({B5_MATURITY_CUTOFF_ISO}). {time_remaining:.0f}s remaining in holding period."
            )
            details["holding_period_elapsed"] = False
        else:
            passed.append("GATE_3_MATURITY_CLOCK_PASSED")
            details["holding_period_elapsed"] = True

        # 4. Session Schedule & Calendar Gate
        sessions = tuple(completed_sessions or ())
        missing_sessions = [s for s in B5_EXPECTED_SESSIONS if s not in sessions]
        if missing_sessions:
            blockers.append(
                f"GATE_4_SESSION_SCHEDULE_INCOMPLETE: Required 5 sessions {B5_EXPECTED_SESSIONS}, "
                f"missing: {missing_sessions}."
            )
            details["missing_sessions"] = missing_sessions
        else:
            passed.append("GATE_4_SESSION_SCHEDULE_PASSED")

        if B5_HOLIDAY in sessions:
            blockers.append(
                f"GATE_4_HOLIDAY_VIOLATION: Non-trading holiday {B5_HOLIDAY} (Gurunanak Jayanti) "
                f"must not be counted as an active session."
            )

        # 5. Data Coverage Completeness Gate
        bar_counts = instrument_bar_counts or {}
        incomplete_symbols = {}
        for sym, cnt in bar_counts.items():
            if cnt < expected_bars_per_symbol:
                incomplete_symbols[sym] = cnt
        if incomplete_symbols or len(bar_counts) < 11:
            missing_syms = 11 - len(bar_counts)
            blockers.append(
                f"GATE_5_DATA_COVERAGE_INCOMPLETE: Expected 11 instruments with {expected_bars_per_symbol} bars each. "
                f"Incomplete/missing: {incomplete_symbols or f'{missing_syms} instruments unobserved'}."
            )
            details["data_completeness"] = {
                "observed_count": len(bar_counts),
                "incomplete_symbols": incomplete_symbols,
            }
        else:
            passed.append("GATE_5_DATA_COVERAGE_PASSED")

        # 6. Physical Broker Execution Lock
        broker_enabled = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "true"
        if broker_enabled:
            blockers.append("GATE_6_BROKER_SAFETY_VIOLATION: STOCK_BOT_LIVE_BROKER_ENABLED must be false.")
        else:
            passed.append("GATE_6_BROKER_SAFETY_LOCKED")

        # 7. Model Promotion Lock Gate (requires 40 settled blocks)
        sched_state_file = self.repo_root / "paper/sessions/scheduler_state.json"
        total_settled = 0
        if sched_state_file.exists():
            try:
                state_data = json.loads(sched_state_file.read_text(encoding="utf-8"))
                total_settled = state_data.get("active_block_details", {}).get("total_settled_blocks", 4)
            except Exception:
                total_settled = 4
        details["total_settled_blocks"] = total_settled
        if total_settled < 40:
            details["promotion_gate"] = f"BLOCKED: {total_settled}/40 settled blocks (requires 40 blocks)"
            passed.append("GATE_7_PROMOTION_GATE_CORRECTLY_LOCKED")
        else:
            details["promotion_gate"] = "ELIGIBLE_FOR_EVALUATION"

        can_settle = len(blockers) == 0

        return BlockSettlementGateResult(
            block_id=block_id,
            can_settle=can_settle,
            evaluation_time_iso=eval_time_iso,
            maturity_cutoff_iso=B5_MATURITY_CUTOFF_ISO,
            blockers=tuple(blockers),
            passed_gates=tuple(passed),
            details=details,
        )

    def assert_can_settle(
        self,
        block_id: str = "BLOCK_05",
        current_time: datetime | None = None,
        **kwargs: Any,
    ) -> BlockSettlementGateResult:
        """
        Evaluate settlement readiness and raise BlockSettlementBlockedError if blocked.
        """
        res = self.evaluate_settlement_readiness(block_id=block_id, current_time=current_time, **kwargs)
        if not res.can_settle:
            raise BlockSettlementBlockedError(
                f"Settlement blocked for {block_id}: {len(res.blockers)} gate(s) failed.",
                blockers=res.blockers,
            )
        return res

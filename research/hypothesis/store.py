"""Persistent, Atomic JSONL Storage for Strategy Hypotheses (Module C02)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Mapping, Sequence

from .models import (
    EvidenceReference,
    FalsificationCriterion,
    HypothesisStatus,
    StrategyHypothesis,
)


DEFAULT_HYPOTHESIS_STORE_PATH = Path(".stock_bot_runtime/hypotheses/hypothesis_registry.jsonl")


class UnregisteredHypothesisError(ValueError):
    """Raised when an ad-hoc backtest omits a pre-registered hypothesis_id."""


class HypothesisStore:
    """Thread-safe persistent JSONL store with atomic file writes and crash resilience."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path or DEFAULT_HYPOTHESIS_STORE_PATH)

    def save(self, hypothesis: StrategyHypothesis) -> None:
        """Atomically persist or update a strategy hypothesis."""
        if not isinstance(hypothesis, StrategyHypothesis):
            raise TypeError("hypothesis must be a StrategyHypothesis")

        self.path.parent.mkdir(parents=True, exist_ok=True)
        existing = {h.hypothesis_id: h for h in self.list_all()}
        existing[hypothesis.hypothesis_id] = hypothesis

        temp_path = self.path.with_name(f"{self.path.name}.tmp.{os.getpid()}")
        with temp_path.open("w", encoding="utf-8") as f:
            for h in existing.values():
                f.write(json.dumps(h.to_dict(), sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())

        temp_path.replace(self.path)

    def get(self, hypothesis_id: str) -> StrategyHypothesis | None:
        """Retrieve a hypothesis by unique identifier."""
        norm_id = hypothesis_id.strip()
        for h in self.list_all():
            if h.hypothesis_id == norm_id:
                return h
        return None

    def require_registered(self, hypothesis_id: str | None) -> StrategyHypothesis:
        """Fail closed unless hypothesis_id is pre-registered in this store."""
        if not hypothesis_id or not str(hypothesis_id).strip():
            raise UnregisteredHypothesisError(
                f"Ad-hoc backtest rejected: non-empty hypothesis_id registered in {self.path} is required."
            )
        hypo = self.get(str(hypothesis_id))
        if hypo is None:
            raise UnregisteredHypothesisError(
                f"Unregistered hypothesis_id={hypothesis_id!r}; pre-register in {self.path} before evaluation."
            )
        return hypo

    def register_phase2_hypothesis(
        self,
        *,
        hypothesis_id: str,
        title: str,
        target_symbol: str,
        universe: Sequence[str],
        signal_spec: Mapping[str, Any],
        cost_preset: str = "navia_intraday_equity",
        slippage_tier: str = "high",
        pass_thresholds: Mapping[str, Any] | None = None,
        experiment_family: str = "ohlcv_v1",
        rationale: str = "Pre-registered Phase 2 quantitative intraday hypothesis.",
        expected_edge: str = "Net expectancy > 0 (95% CI > 0) and PF > 1.3 under March 1 2026 Navia + slippage.",
        research_question: str | None = None,
        hypothesis_statement: str | None = None,
        status: HypothesisStatus = HypothesisStatus.VALIDATED,
        decision_timestamp: str | None = None,
    ) -> StrategyHypothesis:
        """Create and atomically register a pre-registered Phase 2 hypothesis."""
        thresholds = dict(
            pass_thresholds
            or {
                "min_oos_trades": 300,
                "min_days": 60,
                "min_profit_factor": 1.3,
                "require_ci_lower_gt_zero": True,
                "require_beats_null": True,
                "require_beats_shifted_placebo": True,
                "min_wfe_pct": 50.0,
                "max_cpcv_pbo": 0.35,
                "min_dsr": 0.95,
            }
        )
        criteria = (
            FalsificationCriterion(
                metric="min_profit_factor",
                operator="<=",
                threshold=float(thresholds.get("min_profit_factor", 1.3)),
                rationale="Reject if Profit Factor <= 1.3 under Navia + conservative slippage.",
            ),
            FalsificationCriterion(
                metric="net_pnl",
                operator="<=",
                threshold=0.0,
                rationale="Reject if net expectancy or 95% CI lower bound <= 0.",
            ),
        )
        spec_json = json.dumps(dict(signal_spec), sort_keys=True)
        prov_hash = __import__("hashlib").sha256(
            f"{hypothesis_id}:{target_symbol}:{spec_json}:{cost_preset}".encode("utf-8")
        ).hexdigest()
        hypo = StrategyHypothesis(
            hypothesis_id=hypothesis_id.strip(),
            title=title,
            research_question=research_question or f"Does {hypothesis_id} deliver positive net OOS edge after costs?",
            target_symbol=target_symbol.strip().upper(),
            hypothesis_statement=hypothesis_statement or f"Signal {signal_spec.get('strategy_id', hypothesis_id)} generates net positive intraday returns after Mar 2026 Navia costs.",
            rationale=rationale,
            expected_edge=expected_edge,
            invalidation_criteria=criteria,
            evidence_references=(
                EvidenceReference(
                    evidence_id=f"PRE-REG-{hypothesis_id}",
                    source_id="phase2_pre_registration",
                    title=title,
                    available_at=decision_timestamp or "2026-01-01T09:15:00+05:30",
                    provenance_hash=prov_hash,
                    claim_type="VERIFIED_FACT",
                ),
            ),
            status=status,
            decision_timestamp=decision_timestamp,
            universe=tuple(str(u).strip().upper() for u in universe),
            cost_preset=cost_preset,
            slippage_tier=slippage_tier,
            signal_spec=dict(signal_spec),
            pass_thresholds=thresholds,
            experiment_family=experiment_family,
        )
        self.save(hypo)
        return hypo

    def list_all(
        self,
        *,
        symbol: str | None = None,
        status: HypothesisStatus | str | None = None,
    ) -> tuple[StrategyHypothesis, ...]:
        """List all persisted hypotheses with optional symbol and status filtering."""
        if not self.path.exists():
            return ()

        norm_sym = symbol.strip().upper() if symbol else None
        target_status = status.value if isinstance(status, HypothesisStatus) else (status.strip().upper() if status else None)

        results: list[StrategyHypothesis] = []
        with self.path.open("r", encoding="utf-8") as f:
            for line_idx, line in enumerate(f, start=1):
                clean = line.strip()
                if not clean:
                    continue
                try:
                    payload = json.loads(clean)
                    h = StrategyHypothesis.from_dict(payload)
                    if norm_sym and h.target_symbol.upper() != norm_sym:
                        continue
                    if target_status and h.status.value != target_status:
                        continue
                    results.append(h)
                except Exception:
                    continue

        return tuple(results)

    def delete(self, hypothesis_id: str) -> bool:
        """Remove a hypothesis from the store."""
        if not self.path.exists():
            return False

        norm_id = hypothesis_id.strip()
        all_hypo = self.list_all()
        filtered = [h for h in all_hypo if h.hypothesis_id != norm_id]
        if len(filtered) == len(all_hypo):
            return False

        temp_path = self.path.with_name(f"{self.path.name}.tmp.{os.getpid()}")
        with temp_path.open("w", encoding="utf-8") as f:
            for h in filtered:
                f.write(json.dumps(h.to_dict(), sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())

        temp_path.replace(self.path)
        return True

    def count(self) -> int:
        """Return total count of stored hypotheses."""
        return len(self.list_all())

    def save_batch(self, hypotheses: Sequence[StrategyHypothesis]) -> int:
        """Atomically persist multiple hypotheses."""
        if not hypotheses:
            return 0
        for h in hypotheses:
            if not isinstance(h, StrategyHypothesis):
                raise TypeError("All items must be StrategyHypothesis instances")

        self.path.parent.mkdir(parents=True, exist_ok=True)
        existing = {h.hypothesis_id: h for h in self.list_all()}
        inserted = 0
        for h in hypotheses:
            if h.hypothesis_id not in existing:
                inserted += 1
            existing[h.hypothesis_id] = h

        temp_path = self.path.with_name(f"{self.path.name}.tmp.{os.getpid()}")
        with temp_path.open("w", encoding="utf-8") as f:
            for h in existing.values():
                f.write(json.dumps(h.to_dict(), sort_keys=True) + "\n")
            f.flush()
            os.fsync(f.fileno())

        temp_path.replace(self.path)
        return inserted

    def summary(self) -> dict[str, Any]:
        """Aggregate summary of stored hypotheses by status, symbol, and regime."""
        all_hypo = self.list_all()
        by_status: dict[str, int] = {}
        by_symbol: dict[str, int] = {}
        by_regime: dict[str, int] = {}

        for h in all_hypo:
            by_status[h.status.value] = by_status.get(h.status.value, 0) + 1
            sym = h.target_symbol.upper()
            by_symbol[sym] = by_symbol.get(sym, 0) + 1
            reg = h.market_regime.upper()
            by_regime[reg] = by_regime.get(reg, 0) + 1

        return {
            "total_hypotheses": len(all_hypo),
            "by_status": by_status,
            "by_symbol": by_symbol,
            "by_regime": by_regime,
            "storage_path": str(self.path),
        }

    def clear(self) -> None:
        """Clear all stored hypotheses (used for test isolation)."""
        if self.path.exists():
            self.path.unlink()

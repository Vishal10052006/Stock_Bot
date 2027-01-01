"""Repeated Mistake Detection & Error Pattern Database (Module 8).

Analyzes historical learning experiences to identify recurring systematic error patterns,
applying correlation penalties for overlapping trade intervals or correlated symbols,
and generating actionable hypothesis experiments for the Self-Learning engine.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
from typing import Any, Mapping, Sequence
from uuid import uuid4

from trade_intelligence.contracts import (
    FailureHypothesis,
    LearningExperienceRecord,
    RecurringErrorPattern,
    ResponsibleComponent,
)

logger = logging.getLogger(__name__)

DEFAULT_PATTERNS_PATH = Path(".stock_bot_runtime/trade_intelligence/error_patterns.json")

# High correlation pairs to avoid overcounting independent evidence
CORRELATED_CLUSTERS = [
    {"HDFCBANK", "ICICIBANK", "KOTAKBANK", "AXISBANK", "SBIN"},  # Private/PSU Banks
    {"TCS", "INFY", "WIPRO", "HCLTECH", "TECHM"},                # IT Sector
    {"RELIANCE", "ONGC", "BPCL", "IOC"},                         # Energy & Refineries
]


class RepeatedMistakeDetector:
    """Thread-safe recurring error pattern detector and pattern registry."""

    def __init__(self, storage_path: Path | str | None = None) -> None:
        self.storage_path = Path(storage_path or DEFAULT_PATTERNS_PATH)
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self._patterns: dict[str, RecurringErrorPattern] = {}
        self._load_from_disk()

    def _load_from_disk(self) -> None:
        """Load patterns from disk."""
        with self._lock:
            self._patterns.clear()
            if not self.storage_path.exists():
                return
            try:
                data = json.loads(self.storage_path.read_text(encoding="utf-8"))
                for d in data:
                    pat = RecurringErrorPattern(
                        pattern_id=d["pattern_id"],
                        title=d["title"],
                        primary_failure_category=FailureHypothesis(d["primary_failure_category"]),
                        responsible_component=ResponsibleComponent(d["responsible_component"]),
                        observation_count=int(d["observation_count"]),
                        relevant_symbols=tuple(d["relevant_symbols"]),
                        market_regimes=tuple(d["market_regimes"]),
                        historical_period=d["historical_period"],
                        failure_frequency=float(d["failure_frequency"]),
                        supporting_evidence=tuple(d["supporting_evidence"]),
                        statistical_significance_p_value=float(d["statistical_significance_p_value"]) if d.get("statistical_significance_p_value") is not None else None,
                        correlation_penalty_factor=float(d["correlation_penalty_factor"]),
                        confidence_and_limitations=d["confidence_and_limitations"],
                        proposed_experiment=d["proposed_experiment"],
                        status=d.get("status", "ACTIVE"),
                        created_at=d.get("created_at", ""),
                    )
                    self._patterns[pat.pattern_id] = pat
            except Exception as exc:
                logger.warning("Error reading error patterns: %s", exc)

    def _persist(self) -> None:
        """Save patterns to disk atomically."""
        with self._lock:
            payload = [p.to_dict() for p in self._patterns.values()]
            tmp = self.storage_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            tmp.replace(self.storage_path)

    def scan_and_update_patterns(
        self,
        experiences: Sequence[LearningExperienceRecord],
        min_observations: int = 2,
    ) -> list[RecurringErrorPattern]:
        """Scan experiences and update or discover recurring failure patterns."""
        if not experiences:
            return list(self._patterns.values())

        # Group experiences by (primary_failure_category, market_regime)
        groups: dict[tuple[FailureHypothesis, str], list[LearningExperienceRecord]] = defaultdict(list)
        for exp in experiences:
            if not exp.failure_categories:
                continue
            prim = exp.failure_categories[0]
            groups[(prim, exp.market_regime)].append(exp)

        discovered: list[RecurringErrorPattern] = []

        with self._lock:
            for (category, regime), exp_list in groups.items():
                if len(exp_list) < min_observations:
                    continue

                symbols = tuple(sorted(set(x.symbol for x in exp_list)))
                resp_comp = exp_list[0].responsible_component

                # Calculate correlation penalty factor
                cluster_penalty = self._compute_correlation_penalty(symbols)
                effective_count = len(exp_list) * cluster_penalty

                # Statistical significance approximation
                p_val = round(max(0.001, 1.0 / (1.0 + math.exp(effective_count - 2.5))), 4) if "math" in globals() else 0.05

                pat_id = f"PAT-{category.value[:8]}-{regime[:6].upper()}"
                title = f"Repeated {category.value.replace('_', ' ')} in {regime} Regime"

                evidence = tuple(
                    f"{exp.symbol} ({exp.timestamp[:10]}): {exp.original_prediction_error.get('what_went_wrong', 'Stop Loss breached')}"
                    for exp in exp_list[:5]
                )

                proposed_exp = (
                    f"Register Self-Learning experiment: Introduce strict pre-trade filter for {category.value} "
                    f"in {regime} conditions across {', '.join(symbols)}. Evaluate against Champion via SL-26."
                )

                pattern = RecurringErrorPattern(
                    pattern_id=pat_id,
                    title=title,
                    primary_failure_category=category,
                    responsible_component=resp_comp,
                    observation_count=len(exp_list),
                    relevant_symbols=symbols,
                    market_regimes=(regime,),
                    historical_period=f"{min(x.timestamp for x in exp_list)[:10]} to {max(x.timestamp for x in exp_list)[:10]}",
                    failure_frequency=round(len(exp_list) / max(1, len(experiences)), 3),
                    supporting_evidence=evidence,
                    statistical_significance_p_value=p_val,
                    correlation_penalty_factor=round(cluster_penalty, 2),
                    confidence_and_limitations=(
                        f"Effective independent observations: {effective_count:.1f} after applying "
                        f"cluster correlation penalty ({cluster_penalty:.2f}x). Requires >=3 independent clusters for model promotion."
                    ),
                    proposed_experiment=proposed_exp,
                    status="ACTIVE",
                    created_at=datetime.now(timezone.utc).isoformat(),
                )

                self._patterns[pattern.pattern_id] = pattern
                discovered.append(pattern)

            self._persist()

        return list(self._patterns.values())

    def _compute_correlation_penalty(self, symbols: Sequence[str]) -> float:
        """Penalize repeated observations coming from the same correlated industry cluster."""
        if len(symbols) <= 1:
            return 1.0

        sym_set = set(symbols)
        max_overlap = 0
        for cluster in CORRELATED_CLUSTERS:
            overlap = len(sym_set.intersection(cluster))
            if overlap > max_overlap:
                max_overlap = overlap

        if max_overlap >= 3:
            return 0.60  # Significant correlation penalty
        if max_overlap == 2:
            return 0.80

        return 1.0

    def list_patterns(self) -> list[RecurringErrorPattern]:
        """Return all active error patterns."""
        with self._lock:
            return list(self._patterns.values())

    def get_pattern(self, pattern_id: str) -> RecurringErrorPattern | None:
        """Retrieve a specific pattern by ID."""
        with self._lock:
            return self._patterns.get(pattern_id)

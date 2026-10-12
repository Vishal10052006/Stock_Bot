"""Walk-forward validation and comparative ablation engines for Module M5.

Supports:
1. Chronological walk-forward split validation without future lookahead.
2. Controlled ablation experiments (e.g. M3 News Risk Gate ON vs OFF) under identical market data.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Mapping, Sequence
import pandas as pd

from market.candles.models import Candle
from research.contracts import ResearchDocument
from research.contracts.models import ResearchEvent
from trading.replay.contracts import ReplayConfig, ReplayResult
from trading.replay.engine import HistoricalReplayEngine


@dataclass(frozen=True, slots=True)
class WalkForwardSplit:
    """One chronological walk-forward fold specification."""

    fold_index: int
    train_start: datetime
    train_end: datetime
    test_start: datetime
    test_end: datetime

    def to_dict(self) -> dict[str, Any]:
        return {
            "fold_index": self.fold_index,
            "train_start": self.train_start.isoformat(),
            "train_end": self.train_end.isoformat(),
            "test_start": self.test_start.isoformat(),
            "test_end": self.test_end.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class WalkForwardResult:
    """Outcome of a multi-fold walk-forward validation run."""

    splits: tuple[WalkForwardSplit, ...]
    fold_results: tuple[ReplayResult, ...]

    @property
    def total_test_trades(self) -> int:
        return sum(r.metrics.total_trades_count for r in self.fold_results)

    @property
    def cumulative_net_pnl(self) -> float:
        return sum(r.metrics.total_net_pnl for r in self.fold_results)

    def to_dict(self) -> dict[str, Any]:
        return {
            "splits": [s.to_dict() for s in self.splits],
            "fold_results": [r.to_dict() for r in self.fold_results],
            "total_test_trades": self.total_test_trades,
            "cumulative_net_pnl": self.cumulative_net_pnl,
        }


class WalkForwardValidator:
    """Partitions historical timelines into chronological folds and executes replay on each fold."""

    @staticmethod
    def generate_splits(
        start_time: datetime,
        end_time: datetime,
        train_duration: timedelta,
        test_duration: timedelta,
        step_duration: timedelta | None = None,
    ) -> tuple[WalkForwardSplit, ...]:
        """Generate rolling chronological splits with zero lookahead."""
        step = step_duration or test_duration
        splits: list[WalkForwardSplit] = []

        cur_train_start = start_time
        fold_idx = 1
        while True:
            cur_train_end = cur_train_start + train_duration
            cur_test_start = cur_train_end
            cur_test_end = cur_test_start + test_duration

            if cur_test_end > end_time:
                break

            splits.append(
                WalkForwardSplit(
                    fold_index=fold_idx,
                    train_start=cur_train_start,
                    train_end=cur_train_end,
                    test_start=cur_test_start,
                    test_end=cur_test_end,
                )
            )
            fold_idx += 1
            cur_train_start += step

        return tuple(splits)

    def run_walk_forward(
        self,
        base_config: ReplayConfig,
        splits: Sequence[WalkForwardSplit],
        candles_by_symbol: Mapping[str, Sequence[Candle]],
        research_documents: Sequence[ResearchDocument] = (),
        research_events: Sequence[ResearchEvent] = (),
    ) -> WalkForwardResult:
        """Execute replay independently across each out-of-sample test split."""
        fold_results: list[ReplayResult] = []

        for split in splits:
            fold_cfg = ReplayConfig(
                replay_id=f"{base_config.replay_id}_fold_{split.fold_index}",
                start_time=split.test_start,
                end_time=split.test_end,
                symbols=base_config.symbols,
                dataset_id=base_config.dataset_id,
                research_source=base_config.research_source,
                decision_timeframe_minutes=base_config.decision_timeframe_minutes,
                feature_version=base_config.feature_version,
                model_version=base_config.model_version,
                strategy_version=base_config.strategy_version,
                risk_policy_version=base_config.risk_policy_version,
                news_risk_policy_version=base_config.news_risk_policy_version,
                decision_policy_version=base_config.decision_policy_version,
                initial_capital=base_config.initial_capital,
                slippage_bps=base_config.slippage_bps,
                fee_bps=base_config.fee_bps,
                news_risk_enabled=base_config.news_risk_enabled,
                fail_safe_on_unknown=base_config.fail_safe_on_unknown,
                random_seed=base_config.random_seed,
            )

            engine = HistoricalReplayEngine(
                config=fold_cfg,
                candles_by_symbol=candles_by_symbol,
                research_documents=research_documents,
                research_events=research_events,
            )
            res = engine.run(resume=False)
            fold_results.append(res)

        return WalkForwardResult(splits=tuple(splits), fold_results=tuple(fold_results))


@dataclass(frozen=True, slots=True)
class AblationComparison:
    """Auditable comparison of baseline run vs ablated run."""

    name: str
    baseline_result: ReplayResult
    ablated_result: ReplayResult

    @property
    def delta_eligible(self) -> int:
        return (
            self.baseline_result.metrics.eligible_for_review_count
            - self.ablated_result.metrics.eligible_for_review_count
        )

    @property
    def delta_blocked(self) -> int:
        return (
            self.baseline_result.metrics.blocked_count
            - self.ablated_result.metrics.blocked_count
        )

    @property
    def delta_trades(self) -> int:
        return (
            self.baseline_result.metrics.total_trades_count
            - self.ablated_result.metrics.total_trades_count
        )

    @property
    def delta_net_pnl(self) -> float:
        return (
            self.baseline_result.metrics.total_net_pnl
            - self.ablated_result.metrics.total_net_pnl
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "delta_eligible": self.delta_eligible,
            "delta_blocked": self.delta_blocked,
            "delta_trades": self.delta_trades,
            "delta_net_pnl": self.delta_net_pnl,
            "baseline": self.baseline_result.to_dict(),
            "ablated": self.ablated_result.to_dict(),
        }


class AblationEngine:
    """Executes controlled comparative experiments with identical historical data."""

    def compare_news_risk_gate(
        self,
        base_config: ReplayConfig,
        candles_by_symbol: Mapping[str, Sequence[Candle]],
        research_documents: Sequence[ResearchDocument] = (),
        research_events: Sequence[ResearchEvent] = (),
    ) -> AblationComparison:
        """Run identical historical replay with NewsRiskGate ENABLED vs DISABLED."""
        # 1. Baseline: news risk enabled
        cfg_enabled = ReplayConfig(
            replay_id=f"{base_config.replay_id}_news_enabled",
            start_time=base_config.start_time,
            end_time=base_config.end_time,
            symbols=base_config.symbols,
            news_risk_enabled=True,
            initial_capital=base_config.initial_capital,
            slippage_bps=base_config.slippage_bps,
            fee_bps=base_config.fee_bps,
            random_seed=base_config.random_seed,
        )
        engine_enabled = HistoricalReplayEngine(
            config=cfg_enabled,
            candles_by_symbol=candles_by_symbol,
            research_documents=research_documents,
            research_events=research_events,
        )
        res_enabled = engine_enabled.run(resume=False)

        # 2. Ablated: news risk disabled
        cfg_disabled = ReplayConfig(
            replay_id=f"{base_config.replay_id}_news_disabled",
            start_time=base_config.start_time,
            end_time=base_config.end_time,
            symbols=base_config.symbols,
            news_risk_enabled=False,
            initial_capital=base_config.initial_capital,
            slippage_bps=base_config.slippage_bps,
            fee_bps=base_config.fee_bps,
            random_seed=base_config.random_seed,
        )
        engine_disabled = HistoricalReplayEngine(
            config=cfg_disabled,
            candles_by_symbol=candles_by_symbol,
            research_documents=research_documents,
            research_events=research_events,
        )
        res_disabled = engine_disabled.run(resume=False)

        return AblationComparison(
            name="NEWS_RISK_GATE_ABLATION",
            baseline_result=res_enabled,
            ablated_result=res_disabled,
        )

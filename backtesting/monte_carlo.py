"""AB-42 deterministic Monte Carlo trade-sequence scenario analysis.

This module provides high-performance, vectorized Monte Carlo resampling of
realized trade sequences for backtest evaluation and paper trading analysis.

It assesses path-dependency risk, maximum drawdown distributions, equity
recovery dynamics, and ruin probabilities under empirical trade returns.

Safety invariants:
- Resamples ONLY completed, realized trade returns (no lookahead bias).
- Preserves explicit cost basis (net P&L after statutory Indian fees vs gross).
- Strictly deterministic when seeded.
- Zero broker execution or strategy mutation authority.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import time
from typing import Any, Sequence

import numpy as np

from trading.paper.lifecycle import TradeOutcome


@dataclass(frozen=True, slots=True)
class DistributionPercentiles:
    """Summary statistics and empirical percentiles for a distribution."""

    mean: float
    std: float
    median: float
    p05: float
    p25: float
    p75: float
    p95: float
    min: float
    max: float

    def to_dict(self) -> dict[str, float]:
        """Return JSON-safe dictionary of percentiles."""
        return {
            "mean": self.mean,
            "std": self.std,
            "median": self.median,
            "p05": self.p05,
            "p25": self.p25,
            "p75": self.p75,
            "p95": self.p95,
            "min": self.min,
            "max": self.max,
        }


@dataclass(frozen=True, slots=True)
class MonteCarloConfig:
    """Configuration for Monte Carlo trade-sequence simulation."""

    num_simulations: int = 10_000
    initial_equity: float = 100_000.0  # INR
    ruin_equity_threshold: float = 80_000.0  # INR capital floor triggering ruin (e.g. 20% drawdown breach)
    confidence_level: float = 0.95
    seed: int | None = 42
    cost_basis: str = "net"  # 'net' (standard: includes Indian fees/slippage) or 'gross'
    sample_curves_count: int = 10

    def __post_init__(self) -> None:
        if not isinstance(self.num_simulations, int) or self.num_simulations <= 0:
            raise ValueError("num_simulations must be a positive integer")

        if not math.isfinite(self.initial_equity) or self.initial_equity <= 0.0:
            raise ValueError("initial_equity must be positive and finite")

        if not math.isfinite(self.ruin_equity_threshold) or self.ruin_equity_threshold < 0.0:
            raise ValueError("ruin_equity_threshold must be non-negative and finite")

        if self.ruin_equity_threshold >= self.initial_equity:
            raise ValueError("ruin_equity_threshold must be strictly less than initial_equity")

        if not math.isfinite(self.confidence_level) or not (0.0 < self.confidence_level < 1.0):
            raise ValueError("confidence_level must be in the open interval (0.0, 1.0)")

        if self.cost_basis not in ("net", "gross"):
            raise ValueError(f"cost_basis must be 'net' or 'gross', got '{self.cost_basis}'")

        if not isinstance(self.sample_curves_count, int) or self.sample_curves_count < 0:
            raise ValueError("sample_curves_count must be a non-negative integer")


@dataclass(frozen=True, slots=True)
class MonteCarloResult:
    """Immutable, auditable outcome of Monte Carlo trade sequence simulation."""

    config: MonteCarloConfig
    sample_size: int
    num_simulations: int
    terminal_equity: DistributionPercentiles
    terminal_return_pct: DistributionPercentiles
    max_drawdown_amount: DistributionPercentiles
    max_drawdown_pct: DistributionPercentiles
    longest_drawdown_trades: DistributionPercentiles
    ruin_probability: float
    ruin_definition: str
    recovery_rate: float
    positive_terminal_rate: float
    percentile_curves: dict[str, tuple[float, ...]]
    sample_equity_curves: tuple[tuple[float, ...], ...]
    computation_time_seconds: float

    def to_dict(self) -> dict[str, Any]:
        """Convert result to a JSON-safe dictionary."""
        return {
            "config": {
                "num_simulations": self.config.num_simulations,
                "initial_equity": self.config.initial_equity,
                "ruin_equity_threshold": self.config.ruin_equity_threshold,
                "confidence_level": self.config.confidence_level,
                "seed": self.config.seed,
                "cost_basis": self.config.cost_basis,
                "sample_curves_count": self.config.sample_curves_count,
            },
            "sample_size": self.sample_size,
            "num_simulations": self.num_simulations,
            "terminal_equity": self.terminal_equity.to_dict(),
            "terminal_return_pct": self.terminal_return_pct.to_dict(),
            "max_drawdown_amount": self.max_drawdown_amount.to_dict(),
            "max_drawdown_pct": self.max_drawdown_pct.to_dict(),
            "longest_drawdown_trades": self.longest_drawdown_trades.to_dict(),
            "ruin_probability": self.ruin_probability,
            "ruin_definition": self.ruin_definition,
            "recovery_rate": self.recovery_rate,
            "positive_terminal_rate": self.positive_terminal_rate,
            "percentile_curves": {
                k: list(v) for k, v in self.percentile_curves.items()
            },
            "sample_equity_curves": [
                list(c) for c in self.sample_equity_curves
            ],
            "computation_time_seconds": self.computation_time_seconds,
        }


def _compute_percentiles(arr: np.ndarray) -> DistributionPercentiles:
    """Compute standard summary percentiles for a 1D array."""
    if len(arr) == 0:
        return DistributionPercentiles(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)

    pcts = np.percentile(arr, [5, 25, 50, 75, 95])
    return DistributionPercentiles(
        mean=float(np.mean(arr)),
        std=float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0,
        median=float(pcts[2]),
        p05=float(pcts[0]),
        p25=float(pcts[1]),
        p75=float(pcts[3]),
        p95=float(pcts[4]),
        min=float(np.min(arr)),
        max=float(np.max(arr)),
    )


def run_monte_carlo_simulation(
    trades: Sequence[TradeOutcome] | Sequence[float] | np.ndarray,
    config: MonteCarloConfig | None = None,
) -> MonteCarloResult:
    """Run a deterministic, vectorized Monte Carlo trade-sequence permutation analysis.

    Parameters
    ----------
    trades : Sequence[TradeOutcome] | Sequence[float] | np.ndarray
        Historical realized trades. If TradeOutcome instances are passed,
        net_pnl (or gross_pnl if configured) is extracted. If float sequences are
        passed, values are treated as trade P&Ls denominated in INR.
    config : MonteCarloConfig | None
        Simulation configuration parameters. Defaults to 10,000 simulations,
        ₹100,000 initial equity, ₹80,000 ruin floor, seed 42.

    Returns
    -------
    MonteCarloResult
        Immutable result object containing full statistical distributions,
        percentile equity curves, ruin probability, and recovery metrics.
    """
    t_start = time.perf_counter()
    eff_config = config or MonteCarloConfig()

    # 1. Input Extraction and Validation
    if trades is None or len(trades) == 0:
        raise ValueError("trade outcomes or returns cannot be empty")

    trade_list = list(trades)
    first_item = trade_list[0]

    if isinstance(first_item, TradeOutcome):
        if eff_config.cost_basis == "net":
            raw_pnls = [t.net_pnl for t in trade_list]  # type: ignore[union-attr]
        else:
            raw_pnls = [t.gross_pnl for t in trade_list]  # type: ignore[union-attr]
    else:
        try:
            raw_pnls = [float(x) for x in trade_list]
        except (TypeError, ValueError) as exc:
            raise ValueError(f"trades must contain numbers or TradeOutcome objects: {exc}") from exc

    pnls = np.asarray(raw_pnls, dtype=np.float64)

    if len(pnls) == 0:
        raise ValueError("trade outcomes or returns cannot be empty")

    if not np.all(np.isfinite(pnls)):
        raise ValueError("trade values must be finite numbers (no NaN or Inf allowed)")

    sample_size = len(pnls)
    num_sim = eff_config.num_simulations
    init_eq = eff_config.initial_equity

    # 2. Vectorized Bootstrap Resampling
    rng = np.random.default_rng(eff_config.seed)
    sampled_indices = rng.integers(0, sample_size, size=(num_sim, sample_size))
    sim_pnls = pnls[sampled_indices]  # shape: (num_sim, sample_size)

    # 3. Vectorized Equity Curves: shape (num_sim, sample_size + 1)
    equity_curves = np.empty((num_sim, sample_size + 1), dtype=np.float64)
    equity_curves[:, 0] = init_eq
    np.cumsum(sim_pnls, axis=1, out=equity_curves[:, 1:])
    equity_curves[:, 1:] += init_eq

    # 4. Terminal Equity and Returns
    terminal_equities = equity_curves[:, -1]
    terminal_returns_pct = (terminal_equities - init_eq) / init_eq * 100.0

    terminal_equity_dist = _compute_percentiles(terminal_equities)
    terminal_return_dist = _compute_percentiles(terminal_returns_pct)

    # 5. Peak and Drawdown Calculations
    peaks = np.maximum.accumulate(equity_curves, axis=1)
    drawdown_amounts = peaks - equity_curves  # shape: (num_sim, sample_size + 1)
    drawdown_pcts = np.where(peaks > 0.0, drawdown_amounts / peaks, 0.0)

    max_dd_amounts = np.max(drawdown_amounts, axis=1)
    max_dd_pcts = np.max(drawdown_pcts, axis=1)

    max_dd_amount_dist = _compute_percentiles(max_dd_amounts)
    max_dd_pct_dist = _compute_percentiles(max_dd_pcts)

    # 6. Longest Drawdown Run (in trade count)
    in_drawdown = equity_curves < peaks
    curr_runs = np.zeros(num_sim, dtype=np.int32)
    max_runs = np.zeros(num_sim, dtype=np.int32)

    for col in range(in_drawdown.shape[1]):
        col_dd = in_drawdown[:, col]
        curr_runs[col_dd] += 1
        curr_runs[~col_dd] = 0
        np.maximum(max_runs, curr_runs, out=max_runs)

    longest_dd_dist = _compute_percentiles(max_runs.astype(np.float64))

    # 7. Ruin Probability
    min_equities = np.min(equity_curves, axis=1)
    ruined_paths = min_equities <= eff_config.ruin_equity_threshold
    ruin_probability = float(np.mean(ruined_paths))
    ruin_definition = (
        f"Equity reaching or breaching ruin_equity_threshold of ₹{eff_config.ruin_equity_threshold:,.2f} "
        f"(initial capital: ₹{init_eq:,.2f}, max tolerated loss: "
        f"₹{init_eq - eff_config.ruin_equity_threshold:,.2f} / "
        f"{(init_eq - eff_config.ruin_equity_threshold) / init_eq * 100:.1f}%) "
        f"at any point during the {sample_size}-trade horizon."
    )

    # 8. Recovery Rate from Deepest Drawdown
    max_dd_indices = np.argmax(drawdown_amounts, axis=1)  # step index of worst trough
    steps = np.arange(equity_curves.shape[1])
    after_trough = steps[None, :] > max_dd_indices[:, None]
    curves_after_trough = np.where(after_trough, equity_curves, -np.inf)
    max_equity_after = np.max(curves_after_trough, axis=1)
    peak_at_trough = np.take_along_axis(peaks, max_dd_indices[:, None], axis=1).squeeze(1)

    # Recovered if no drawdown experienced, or if subsequent equity >= peak prior to trough
    recovered_paths = (max_dd_amounts == 0.0) | (max_equity_after >= peak_at_trough)
    recovery_rate = float(np.mean(recovered_paths))

    positive_terminal_rate = float(np.mean(terminal_equities >= init_eq))

    # 9. Percentile Curves (Equity Cones)
    p_all = np.percentile(equity_curves, [5, 25, 50, 75, 95], axis=0)
    percentile_curves = {
        "p05": tuple(float(x) for x in p_all[0]),
        "p25": tuple(float(x) for x in p_all[1]),
        "p50": tuple(float(x) for x in p_all[2]),
        "p75": tuple(float(x) for x in p_all[3]),
        "p95": tuple(float(x) for x in p_all[4]),
    }

    # 10. Sample Equity Curves for Visualization
    sample_count = min(eff_config.sample_curves_count, num_sim)
    sample_curves = tuple(
        tuple(float(v) for v in equity_curves[idx])
        for idx in range(sample_count)
    )

    computation_time = float(time.perf_counter() - t_start)

    return MonteCarloResult(
        config=eff_config,
        sample_size=sample_size,
        num_simulations=num_sim,
        terminal_equity=terminal_equity_dist,
        terminal_return_pct=terminal_return_dist,
        max_drawdown_amount=max_dd_amount_dist,
        max_drawdown_pct=max_dd_pct_dist,
        longest_drawdown_trades=longest_dd_dist,
        ruin_probability=ruin_probability,
        ruin_definition=ruin_definition,
        recovery_rate=recovery_rate,
        positive_terminal_rate=positive_terminal_rate,
        percentile_curves=percentile_curves,
        sample_equity_curves=sample_curves,
        computation_time_seconds=computation_time,
    )


def simulate_backtest_result(
    result: Any,
    config: MonteCarloConfig | None = None,
) -> MonteCarloResult:
    """Convenience adapter to simulate Monte Carlo paths directly from a BacktestResult.

    Parameters
    ----------
    result : BacktestResult
        A completed backtest result containing .outcomes
    config : MonteCarloConfig | None
        Simulation configuration options.

    Returns
    -------
    MonteCarloResult
        The resulting scenario analysis.
    """
    if not hasattr(result, "outcomes"):
        raise ValueError("result object must have an 'outcomes' attribute with TradeOutcome items")

    return run_monte_carlo_simulation(result.outcomes, config=config)

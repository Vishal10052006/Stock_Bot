"""Deterministic Offline Replay Harness with Candle Exits (SB-PAPER-01.3.9).

Executes reproducible offline paper-trading replays over strategy-ready datasets
enriched with 5-minute OHLC candle data, verifying multi-trade capture,
take-profit/stop-loss settlements, and account ledger invariants.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import sys
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from paper.runtime import PaperTradingConfig, PaperTradingRuntime
from trading.paper.decision_loop import PaperDecisionLoop, PaperDecisionRun
from trading.paper.exit_engine import ExitReason, PaperExitEngine
from trading.paper.lifecycle import TradeOutcome
from trading.risk.engine import RiskConfig, RiskEngine

logger = logging.getLogger("replay_harness")

REQUIRED_STRATEGY_COLS = {
    "timestamp",
    "symbol",
    "close",
    "regime",
    "regime_probability",
    "vwap_distance_pct",
    "rvol_20",
    "higher_high",
    "higher_low",
    "lower_low",
    "lower_high",
}

REQUIRED_OHLC_COLS = {"timestamp", "symbol", "open", "high", "low", "close"}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_ohlcv_path(
    strategy_ready_path: Path | str,
    explicit_ohlcv_path: Path | str | None = None,
) -> Path:
    """Resolve OHLCV source path from explicit argument or manifest lineage."""
    if explicit_ohlcv_path is not None:
        path = Path(explicit_ohlcv_path)
        if not path.is_file():
            raise FileNotFoundError(f"Explicit OHLCV file not found: {path}")
        return path

    sr_path = Path(strategy_ready_path)
    manifest_candidates = [
        sr_path.with_suffix(sr_path.suffix + ".manifest.json"),
        sr_path.parent / (sr_path.name + ".manifest.json"),
    ]

    for m_path in manifest_candidates:
        if m_path.is_file():
            try:
                manifest_data = json.loads(m_path.read_text(encoding="utf-8"))
                ohlcv_rel = manifest_data.get("source", {}).get("ohlcv_path")
                if ohlcv_rel:
                    candidate = Path(ohlcv_rel)
                    if not candidate.is_absolute():
                        candidate = REPO_ROOT / candidate
                    if candidate.is_file():
                        return candidate
            except Exception as exc:
                logger.warning("Failed parsing manifest %s: %s", m_path, exc)

    raise FileNotFoundError(
        f"Could not resolve OHLCV dataset for {strategy_ready_path}. "
        "Please provide --ohlcv explicitly."
    )


def enrich_and_validate_ohlc(
    strategy_df: pd.DataFrame,
    ohlcv_path: Path | str | None = None,
    strategy_path: Path | str | None = None,
) -> pd.DataFrame:
    """Ensure strategy dataframe contains valid, causal OHLC columns.
    
    If open, high, low are missing, causally joins from ohlcv_path.
    """
    if not isinstance(strategy_df, pd.DataFrame):
        raise TypeError("strategy_df must be a pandas DataFrame")
    if strategy_df.empty:
        raise ValueError("strategy_df is empty")

    missing_strat = REQUIRED_STRATEGY_COLS - set(strategy_df.columns)
    if missing_strat:
        raise ValueError(f"Strategy dataset missing required columns: {sorted(missing_strat)}")

    df = strategy_df.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df["symbol"] = df["symbol"].astype(str).str.strip().str.upper()

    has_ohlc = {"open", "high", "low", "close"}.issubset(df.columns)

    if not has_ohlc:
        resolved_ohlc_path = resolve_ohlcv_path(
            strategy_ready_path=strategy_path or "strategy_ready.parquet",
            explicit_ohlcv_path=ohlcv_path,
        )
        ohlc_df = pd.read_parquet(resolved_ohlc_path)
        missing_ohlc = {"timestamp", "symbol", "open", "high", "low"} - set(ohlc_df.columns)
        if missing_ohlc:
            raise ValueError(
                f"OHLCV dataset {resolved_ohlc_path} missing columns: {sorted(missing_ohlc)}"
            )

        ohlc_clean = ohlc_df[["timestamp", "symbol", "open", "high", "low"]].copy()
        ohlc_clean["timestamp"] = pd.to_datetime(ohlc_clean["timestamp"], utc=True)
        ohlc_clean["symbol"] = ohlc_clean["symbol"].astype(str).str.strip().str.upper()

        initial_len = len(df)
        df = pd.merge(
            df,
            ohlc_clean,
            on=["timestamp", "symbol"],
            how="inner",
        )
        if len(df) != initial_len:
            raise ValueError(
                f"OHLC join row count mismatch: expected {initial_len}, got {len(df)}"
            )

    # Sort strictly chronologically
    df = df.sort_values(["timestamp", "symbol"], kind="stable").reset_index(drop=True)

    # Validate OHLC invariants
    for col in ("open", "high", "low", "close"):
        vals = pd.to_numeric(df[col], errors="coerce")
        if vals.isna().any():
            raise ValueError(f"OHLC column {col!r} contains invalid non-numeric or NaN values")
        if (vals <= 0).any():
            raise ValueError(f"OHLC column {col!r} must contain positive finite values")

    open_s = df["open"].astype(float)
    high_s = df["high"].astype(float)
    low_s = df["low"].astype(float)
    close_s = df["close"].astype(float)

    if (high_s < open_s).any() or (high_s < close_s).any():
        raise ValueError("high price must be greater than or equal to open and close")
    if (low_s > open_s).any() or (low_s > close_s).any():
        raise ValueError("low price must be less than or equal to open and close")
    if (low_s > high_s).any():
        raise ValueError("low price must be less than or equal to high price")

    return df


@dataclass(frozen=True)
class OfflineReplayConfig:
    """Configuration for offline empirical paper replay."""

    strategy_ready_path: Path
    ohlcv_path: Path | None = None
    initial_equity: float = 100_000.0
    fee_bps: float = 2.0
    slippage_bps: float = 3.0
    allow_resize: bool = False
    risk_per_trade: float = 0.005
    max_gross_exposure: float = 0.75
    session_cutoff_time: str | None = "15:15"
    market_timezone: str = "Asia/Kolkata"
    max_holding_bars: int = 75
    auto_finalize: bool = True
    dataset_version: str = "strategy-ready-v2"
    code_version: str = "SB-PAPER-01.3.9"


@dataclass(frozen=True)
class ReplayMetrics:
    """Summary metrics of the completed replay run."""

    total_rows: int
    signals_count: int
    orders_count: int
    filled_orders_count: int
    completed_trades: int
    open_positions_end: int
    win_count: int
    loss_count: int
    scratch_count: int
    win_rate: float
    gross_pnl: float
    net_pnl: float
    total_fees: float
    total_slippage: float
    profit_factor: float
    starting_equity: float
    ending_equity: float
    max_drawdown: float
    max_drawdown_pct: float
    exit_reasons: dict[str, int]
    symbols_traded: dict[str, int]
    directions_traded: dict[str, int]
    avg_holding_minutes: float
    rejection_reasons: dict[str, int]


@dataclass(frozen=True)
class OfflineReplayResult:
    """Complete result object returned by the offline replay harness."""

    run_id: str
    config: OfflineReplayConfig
    metrics: ReplayMetrics
    outcomes: tuple[TradeOutcome, ...]
    run: PaperDecisionRun

    def to_dict(self) -> dict[str, Any]:
        """Convert result to structured dictionary for serialization."""
        return {
            "claim_boundary": (
                "Deterministic offline paper replay with candle exits; "
                "reproduces paper execution, risk gates, and trade settlements "
                "without live broker orders."
            ),
            "run_id": self.run_id,
            "dataset": {
                "strategy_ready_path": str(self.config.strategy_ready_path),
                "strategy_ready_sha256": _sha256(self.config.strategy_ready_path),
                "ohlcv_path": str(self.config.ohlcv_path) if self.config.ohlcv_path else None,
                "dataset_version": self.config.dataset_version,
                "total_rows": self.metrics.total_rows,
            },
            "configuration": {
                "initial_equity": self.config.initial_equity,
                "fee_bps": self.config.fee_bps,
                "slippage_bps": self.config.slippage_bps,
                "allow_resize": self.config.allow_resize,
                "risk_per_trade": self.config.risk_per_trade,
                "max_gross_exposure": self.config.max_gross_exposure,
                "session_cutoff_time": self.config.session_cutoff_time,
                "market_timezone": self.config.market_timezone,
                "max_holding_bars": self.config.max_holding_bars,
                "code_version": self.config.code_version,
            },
            "funnel": {
                "total_rows": self.metrics.total_rows,
                "signals": self.metrics.signals_count,
                "orders": self.metrics.orders_count,
                "fills": self.metrics.filled_orders_count,
                "closed_trades": self.metrics.completed_trades,
                "open_positions_end": self.metrics.open_positions_end,
            },
            "performance": {
                "starting_equity": self.metrics.starting_equity,
                "ending_equity": self.metrics.ending_equity,
                "net_pnl": self.metrics.net_pnl,
                "gross_pnl": self.metrics.gross_pnl,
                "total_fees": self.metrics.total_fees,
                "total_slippage": self.metrics.total_slippage,
                "win_count": self.metrics.win_count,
                "loss_count": self.metrics.loss_count,
                "scratch_count": self.metrics.scratch_count,
                "win_rate": self.metrics.win_rate,
                "profit_factor": self.metrics.profit_factor if not np.isinf(self.metrics.profit_factor) else None,
                "max_drawdown": self.metrics.max_drawdown,
                "max_drawdown_pct": self.metrics.max_drawdown_pct,
                "avg_holding_minutes": self.metrics.avg_holding_minutes,
            },
            "breakdowns": {
                "exit_reasons": self.metrics.exit_reasons,
                "symbols_traded": self.metrics.symbols_traded,
                "directions_traded": self.metrics.directions_traded,
                "signal_rejection_reasons": self.metrics.rejection_reasons,
            },
            "outcomes": [
                {
                    "symbol": oc.symbol,
                    "direction": oc.direction.value,
                    "entry_time": oc.entry_time.isoformat(),
                    "exit_time": oc.exit_time.isoformat(),
                    "entry_price": oc.entry_price,
                    "exit_price": oc.exit_price,
                    "quantity": oc.quantity,
                    "gross_pnl": oc.gross_pnl,
                    "fees": oc.fees,
                    "slippage_cost": oc.slippage_cost,
                    "net_pnl": oc.net_pnl,
                    "holding_minutes": oc.holding_minutes,
                    "exit_reason": oc.exit_reason,
                    "mae": oc.mae,
                    "mfe": oc.mfe,
                }
                for oc in self.outcomes
            ],
        }

    def to_markdown(self) -> str:
        """Render a clean Markdown summary report."""
        lines = [
            f"# STOCK_BOT — Offline Replay Harness Report ({self.config.code_version})",
            f"**Run ID:** `{self.run_id}`  ",
            f"**Dataset:** `{self.config.strategy_ready_path.name}` ({self.metrics.total_rows:,} rows)  ",
            f"**Allow Resize:** `{self.config.allow_resize}`  ",
            "",
            "## 1. Funnel & Execution Summary",
            "",
            "| Funnel Stage | Count | Ratio / Notes |",
            "|---|---|---|",
            f"| Total Input Rows | {self.metrics.total_rows:,} | 100.0% |",
            f"| Strategy Signals | {self.metrics.signals_count:,} | {self.metrics.signals_count / self.metrics.total_rows * 100:.2f}% |",
            f"| Orders Authorized | {self.metrics.orders_count:,} | {self.metrics.orders_count / max(1, self.metrics.signals_count) * 100:.2f}% of signals |",
            f"| Orders Filled | {self.metrics.filled_orders_count:,} | 100.0% of authorized |",
            f"| Completed Trades | {self.metrics.completed_trades:,} | Settlements captured |",
            f"| Open Positions at End | {self.metrics.open_positions_end:,} | Final session close |",
            "",
            "## 2. Performance & Accounting Reconciliation",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| Starting Equity | ₹{self.metrics.starting_equity:,.2f} |",
            f"| Ending Equity | ₹{self.metrics.ending_equity:,.2f} |",
            f"| Gross P&L | ₹{self.metrics.gross_pnl:,.2f} |",
            f"| Total Fees | ₹{self.metrics.total_fees:,.2f} |",
            f"| Total Slippage | ₹{self.metrics.total_slippage:,.2f} |",
            f"| Net P&L | ₹{self.metrics.net_pnl:,.2f} |",
            f"| Win Count / Loss Count | {self.metrics.win_count} / {self.metrics.loss_count} ({self.metrics.scratch_count} scratch) |",
            f"| Win Rate | {self.metrics.win_rate * 100:.2f}% |",
            f"| Profit Factor | {self.metrics.profit_factor:.2f} |",
            f"| Max Drawdown | ₹{self.metrics.max_drawdown:,.2f} ({self.metrics.max_drawdown_pct * 100:.2f}%) |",
            f"| Avg Holding Time | {self.metrics.avg_holding_minutes:.1f} mins |",
            "",
            "## 3. Exit Reasons Breakdown",
            "",
            "| Exit Reason | Count | Share |",
            "|---|---|---|",
        ]
        total_oc = max(1, len(self.outcomes))
        for reason, count in sorted(self.metrics.exit_reasons.items(), key=lambda x: -x[1]):
            lines.append(f"| {reason} | {count} | {count / total_oc * 100:.1f}% |")

        lines.extend([
            "",
            "## 4. Completed Trade Settlements",
            "",
            "| Symbol | Dir | Entry Time (UTC) | Exit Time (UTC) | Entry ₹ | Exit ₹ | Qty | Net P&L ₹ | Reason |",
            "|---|---|---|---|---|---|---|---|---|",
        ])
        for oc in self.outcomes:
            lines.append(
                f"| {oc.symbol} | {oc.direction.value} | {oc.entry_time.strftime('%Y-%m-%d %H:%M')} | "
                f"{oc.exit_time.strftime('%Y-%m-%d %H:%M')} | {oc.entry_price:.2f} | {oc.exit_price:.2f} | "
                f"{oc.quantity:.0f} | {oc.net_pnl:+.2f} | {oc.exit_reason} |"
            )

        return "\n".join(lines) + "\n"


def run_offline_replay(config: OfflineReplayConfig) -> OfflineReplayResult:
    """Execute complete offline replay with candle exits on strategy dataset."""
    sr_path = Path(config.strategy_ready_path)
    if not sr_path.is_file():
        raise FileNotFoundError(f"Strategy ready dataset not found: {sr_path}")

    raw_df = pd.read_parquet(sr_path)
    df = enrich_and_validate_ohlc(
        strategy_df=raw_df,
        ohlcv_path=config.ohlcv_path,
        strategy_path=sr_path,
    )

    runtime_config = PaperTradingConfig(
        initial_equity=config.initial_equity,
        fee_bps=config.fee_bps,
        slippage_bps=config.slippage_bps,
    )
    runtime = PaperTradingRuntime(config=runtime_config)

    risk_config = RiskConfig(
        risk_per_trade=config.risk_per_trade,
        max_gross_exposure=config.max_gross_exposure,
        allow_resize=config.allow_resize,
    )

    exit_engine = PaperExitEngine(
        fee_bps=config.fee_bps,
        slippage_bps=config.slippage_bps,
        max_holding_bars=config.max_holding_bars,
        session_cutoff_time=config.session_cutoff_time,
        market_timezone=config.market_timezone,
    )

    loop = PaperDecisionLoop(
        runtime=runtime,
        risk_config=risk_config,
        exit_engine=exit_engine,
        candle_exits=True,
        session_cutoff_time=config.session_cutoff_time,
        market_timezone=config.market_timezone,
        max_holding_bars=config.max_holding_bars,
        auto_finalize=config.auto_finalize,
    )

    run = loop.run(df)

    # Compute metrics
    signal_steps = [s for s in run.steps if s.strategy.direction.value != "NO_TRADE"]
    order_steps = [s for s in run.steps if s.order is not None]
    filled_steps = [s for s in order_steps if s.order.status.value == "FILLED"]

    rejections = Counter(
        s.risk.reason for s in signal_steps if s.risk.status.value != "APPROVED"
    )

    outcomes = run.outcomes
    completed_trades = len(outcomes)
    win_count = sum(1 for oc in outcomes if oc.net_pnl > 0)
    loss_count = sum(1 for oc in outcomes if oc.net_pnl < 0)
    scratch_count = sum(1 for oc in outcomes if oc.net_pnl == 0)
    win_rate = win_count / completed_trades if completed_trades > 0 else 0.0

    gross_pnl = sum(oc.gross_pnl for oc in outcomes)
    net_pnl = sum(oc.net_pnl for oc in outcomes)
    total_fees = sum(oc.fees for oc in outcomes)
    total_slippage = sum(oc.slippage_cost for oc in outcomes)

    gross_gains = sum(oc.gross_pnl for oc in outcomes if oc.gross_pnl > 0)
    gross_losses = sum(abs(oc.gross_pnl) for oc in outcomes if oc.gross_pnl < 0)
    if gross_losses > 0:
        profit_factor = gross_gains / gross_losses
    elif gross_gains > 0:
        profit_factor = float("inf")
    else:
        profit_factor = 0.0

    exit_reasons = dict(sorted(Counter(oc.exit_reason or "UNKNOWN" for oc in outcomes).items()))
    symbols_traded = dict(sorted(Counter(oc.symbol for oc in outcomes).items()))
    directions_traded = dict(sorted(Counter(oc.direction.value for oc in outcomes).items()))

    avg_holding = (
        float(np.mean([oc.holding_minutes for oc in outcomes]))
        if completed_trades > 0
        else 0.0
    )

    # Equity curve and drawdown
    last_prices = loop._last_prices or {s: float(p) for s, p in zip(df["symbol"], df["close"])}
    account_eq, realized_tot, unrealized_tot, _ = runtime.account_snapshot(last_prices)

    equities = list(run.equity_observations)
    if not equities:
        equities = [config.initial_equity]
    if abs(equities[-1] - account_eq) > 1e-4:
        equities.append(account_eq)

    peak = equities[0]
    max_dd = 0.0
    max_dd_pct = 0.0
    for eq in equities:
        if eq > peak:
            peak = eq
        dd = peak - eq
        dd_pct = dd / peak if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
        if dd_pct > max_dd_pct:
            max_dd_pct = dd_pct
    ending_eq = account_eq

    # Invariant verification: account equity reconciliation
    expected_ending_eq = config.initial_equity + net_pnl + unrealized_tot
    if abs(ending_eq - expected_ending_eq) > 1e-2:
        raise ValueError(
            f"Accounting ledger mismatch: ending_equity={ending_eq:.2f}, "
            f"expected={expected_ending_eq:.2f} (diff={abs(ending_eq - expected_ending_eq):.4f})"
        )

    metrics = ReplayMetrics(
        total_rows=len(df),
        signals_count=len(signal_steps),
        orders_count=len(order_steps),
        filled_orders_count=len(filled_steps),
        completed_trades=completed_trades,
        open_positions_end=len(runtime.positions),
        win_count=win_count,
        loss_count=loss_count,
        scratch_count=scratch_count,
        win_rate=win_rate,
        gross_pnl=gross_pnl,
        net_pnl=net_pnl,
        total_fees=total_fees,
        total_slippage=total_slippage,
        profit_factor=profit_factor,
        starting_equity=config.initial_equity,
        ending_equity=ending_eq,
        max_drawdown=max_dd,
        max_drawdown_pct=max_dd_pct,
        exit_reasons=exit_reasons,
        symbols_traded=symbols_traded,
        directions_traded=directions_traded,
        avg_holding_minutes=avg_holding,
        rejection_reasons=dict(sorted(rejections.items())),
    )

    return OfflineReplayResult(
        run_id=run.run_id,
        config=config,
        metrics=metrics,
        outcomes=outcomes,
        run=run,
    )

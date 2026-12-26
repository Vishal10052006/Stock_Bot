"""Central configuration for Full-Auto Intraday Momentum Scalping & Prediction Engine.

Safety default: PAPER_TRADING = True (dry-run / simulated execution using live Bid/Ask).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

TRAINING_UNIVERSE_25: tuple[str, ...] = (
    "RELIANCE",
    "HDFCBANK",
    "ICICIBANK",
    "SBIN",
    "AXISBANK",
    "KOTAKBANK",
    "INFY",
    "TCS",
    "HCLTECH",
    "LT",
    "BAJFINANCE",
    "TATASTEEL",
    "TATAMOTORS",
    "M&M",
    "MARUTI",
    "BHARTIARTL",
    "SUNPHARMA",
    "ITC",
    "HINDALCO",
    "JSWSTEEL",
    "ADANIENT",
    "ADANIPORTS",
    "NTPC",
    "POWERGRID",
    "TRENT",
)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass(frozen=True, slots=True)
class ScalpingConfig:
    """Immutable configuration for scalping execution, risk, costs, and ML pipeline."""

    # Safety & Mode
    paper_trading: bool = True
    capital_inr: float = 100_000.0
    risk_per_trade_pct: float = 0.005  # 0.50% capital risk per trade
    max_open_positions: int = 3

    # Core Risk-to-Reward (2-10 min Momentum Scalping)
    live_watchlist_size: int = 8
    max_trades_per_day: int = 10
    per_symbol_cooldown_minutes: int = 15
    hard_sl_pct: float = 0.0030        # 0.30% Hard Stop-Loss (fallback when use_atr_barriers=False)
    auto_target_pct: float = 0.0045    # 0.45% Auto-Target (1:1.5 R:R fallback)
    atr_sl_mult: float = 1.2           # Dynamic ATR SL multiplier
    atr_target_mult: float = 2.2       # Dynamic ATR Target multiplier
    use_atr_barriers: bool = True      # ATR-scaled triple barriers enabled by default
    min_sl_bps: float = 15.0           # Floor SL at 15 bps
    max_sl_bps: float = 80.0           # Cap SL at 80 bps
    min_tp_bps: float = 25.0           # Floor TP at 25 bps
    max_tp_bps: float = 160.0          # Cap TP at 160 bps
    net_edge_cost_mult: float = 2.5    # Require expected_target_bps >= 2.5 * round_trip_cost_bps
    min_ev_bps: float = 3.0            # Minimum calibrated net expected value (bps) per trade
    entry_order_style: str = "MARKETABLE_LIMIT_PROTECTED"  # "MARKETABLE_LIMIT_PROTECTED" or "PASSIVE_LIMIT_MICROPRICE"
    passive_fill_timeout_sec: float = 5.0
    time_stop_seconds: int = 900       # 15 minutes vertical barrier
    square_off_hour_ist: int = 15
    square_off_minute_ist: int = 15    # 15:15 IST hard auto-flatten

    # Trailing Stop-Loss (HOLD / Runner Mode)
    runner_breakeven_trigger_pct: float = 0.0030  # Move SL to breakeven at +0.30%
    runner_trail_step_pct: float = 0.0015         # Trail by 0.15% steps
    min_sl_mod_move_pct: float = 0.0010           # Min 0.10% move before modifying SL
    min_sl_mod_atr_mult: float = 0.5              # Or 0.5 ATR move

    # Chop / Session Regime Filter (IST HH:MM)
    block_open_start: tuple[int, int] = (9, 15)
    block_open_end: tuple[int, int] = (9, 20)
    block_close_start: tuple[int, int] = (15, 10)
    block_close_end: tuple[int, int] = (15, 30)

    # Navia Cost Model (Round-trip)
    brokerage_inr: float = 0.0
    statutory_cost_pct: float = 0.000355  # 0.0355% round-trip (STT + NSE + SEBI + Stamp + GST)
    slippage_pct: float = 0.000300        # 0.0300% simulated round-trip slippage

    # Navia Rate-Limit & Daily Loss Guardrails (SEBI/NSE <= 8 OPS headroom; 3% SQLite daily loss cap)
    max_orders_per_sec: int = 8
    max_orders_per_day: int = 3_000
    max_modifications_per_order: int = 25
    daily_loss_kill_pct: float = 0.03     # -3.0% of capital hard kill-switch
    forbid_plain_market_orders: bool = True
    spread_bps_cap: float = 25.0

    # Prediction Engine Thresholds
    meta_prob_threshold: float = 0.62     # P(Target before SL after costs) >= 0.62
    zscore_clip: float = 3.0
    embargo_bars: int = 15

    # Paths
    lob_log_dir: Path = field(default_factory=lambda: Path("data/lob_logs"))
    model_dir: Path = field(default_factory=lambda: Path("data/models/scalping"))
    state_dir: Path = field(default_factory=lambda: Path(".stock_bot_runtime/scalping"))

    @property
    def total_roundtrip_cost_pct(self) -> float:
        return self.statutory_cost_pct + self.slippage_pct

    def compute_atr_barriers(self, atr_pct: float) -> tuple[float, float]:
        """Return (sl_pct, tp_pct) scaled by ATR and clamped to [min, max] bps bounds."""
        if not self.use_atr_barriers or atr_pct <= 0:
            return float(self.hard_sl_pct), float(self.auto_target_pct)
        sl_bps = min(self.max_sl_bps, max(self.min_sl_bps, atr_pct * self.atr_sl_mult * 10000.0))
        tp_bps = min(self.max_tp_bps, max(self.min_tp_bps, atr_pct * self.atr_target_mult * 10000.0))
        return sl_bps / 10000.0, tp_bps / 10000.0

    def estimate_round_trip_cost_bps(self, spread_pct: float = 0.0) -> float:
        """Exact estimated round-trip cost in bps (statutory + slippage + live spread)."""
        brokerage_bps = (2.0 * self.brokerage_inr / max(self.capital_inr, 1.0)) * 10000.0
        return (
            brokerage_bps
            + (self.statutory_cost_pct + self.slippage_pct + max(0.0, float(spread_pct))) * 10000.0
        )

    @staticmethod
    def compute_net_ev_bps(
        p_cal: float,
        sl_bps: float,
        tp_bps: float,
        round_trip_cost_bps: float,
    ) -> float:
        """Calibrated net expected value in bps."""
        p = min(max(float(p_cal), 0.0), 1.0)
        return p * float(tp_bps) - (1.0 - p) * float(sl_bps) - float(round_trip_cost_bps)


def get_scalping_config() -> ScalpingConfig:
    """Load ScalpingConfig from environment with safe PAPER_TRADING=True default."""
    return ScalpingConfig(
        paper_trading=_env_bool("PAPER_TRADING", True),
        capital_inr=_env_float("SCALPING_CAPITAL_INR", 100_000.0),
        live_watchlist_size=_env_int("SCALPING_LIVE_WATCHLIST_SIZE", 8),
        max_trades_per_day=_env_int("SCALPING_MAX_TRADES_PER_DAY", 10),
        per_symbol_cooldown_minutes=_env_int("SCALPING_PER_SYMBOL_COOLDOWN_MINUTES", 15),
        hard_sl_pct=_env_float("SCALPING_HARD_SL_PCT", 0.0030),
        auto_target_pct=_env_float("SCALPING_AUTO_TARGET_PCT", 0.0045),
        atr_sl_mult=_env_float("SCALPING_ATR_SL_MULT", 1.2),
        atr_target_mult=_env_float("SCALPING_ATR_TARGET_MULT", 2.2),
        use_atr_barriers=_env_bool("SCALPING_USE_ATR_BARRIERS", True),
        min_ev_bps=_env_float("SCALPING_MIN_EV_BPS", 3.0),
        entry_order_style=os.environ.get("SCALPING_ENTRY_ORDER_STYLE", "MARKETABLE_LIMIT_PROTECTED").strip().upper(),
        passive_fill_timeout_sec=_env_float("SCALPING_PASSIVE_FILL_TIMEOUT_SEC", 5.0),
        time_stop_seconds=_env_int("SCALPING_TIME_STOP_SECONDS", 900),
        meta_prob_threshold=_env_float("SCALPING_META_PROB_THRESHOLD", 0.62),
        max_orders_per_sec=_env_int("SCALPING_MAX_ORDERS_PER_SEC", 8),
        daily_loss_kill_pct=_env_float("SCALPING_DAILY_LOSS_KILL_PCT", 0.03),
        forbid_plain_market_orders=_env_bool("SCALPING_FORBID_PLAIN_MARKET_ORDERS", True),
        spread_bps_cap=_env_float("SCALPING_SPREAD_BPS_CAP", 25.0),
        lob_log_dir=Path(os.environ.get("SCALPING_LOB_LOG_DIR", "data/lob_logs")),
        model_dir=Path(os.environ.get("SCALPING_MODEL_DIR", "data/models/scalping")),
        state_dir=Path(os.environ.get("SCALPING_STATE_DIR", ".stock_bot_runtime/scalping")),
    )

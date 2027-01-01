"""Stage 3 — Fail-Closed Pre-Trade Risk Management System (RMS).

Intercepts every OrderIntent and emits RiskApproved or RiskRejected.
Enforces:
- Price-band collars & single-order notional caps
- Concurrent open-position & sector concentration caps
- NSE Peak Margin (20% upfront / 5x cap on Group I) & T2T/ESM/Segment-T hard blocks
- India VIX crisis breaker (>25 block new entries, >30 flatten/halt, fail-closed on stale VIX)
- Portfolio kill switches: Daily <= 3%, Weekly <= 6%, Max DD >= 10% (SQLite latched)
- IST session clock gate: block new entries >= 14:45 IST, forced flatten >= 15:10 IST
- Deterministic client-side token-bucket rate limiter capped at 8 OPS per segment
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
import math
from pathlib import Path
import sqlite3
import threading
from typing import Any
from zoneinfo import ZoneInfo

from engine.events import OrderIntent, RiskApproved, RiskRejected


IST = ZoneInfo("Asia/Kolkata")
BLOCKED_SURVEILLANCE_SEGMENTS = frozenset({"T2T", "ESM", "SEGMENT_T", "T", "Z"})


@dataclass(frozen=True, slots=True)
class RMSConfig:
    max_order_notional_inr: float = 500_000.0
    max_open_positions: int = 5
    max_sector_exposure_fraction: float = 0.35
    peak_margin_fraction: float = 0.20          # 20% upfront / 5x max leverage
    risk_per_trade_fraction: float = 0.005      # 0.25% - 0.50% risk per trade
    max_spread_bps: float = 25.0                # Reject wide spreads on liquid cash equities
    min_depth_multiple: float = 5.0             # Require top-5 LOB qty >= 5x order qty
    min_adv_14d: float = 200_000.0              # Minimum 14d ADV filter
    require_lob_depth: bool = False             # Strict LOB depth requirement for live scalping
    vix_entry_block_threshold: float = 25.0
    vix_reduce_threshold: float = 25.0
    vix_flatten_threshold: float = 30.0
    vix_reduce_only_above_25: bool = False      # Phase 6: 50% size in (25, 30], block+flatten > 30
    vix_stale_grace_seconds: float = 300.0
    require_vix_for_entry: bool = True
    max_daily_loss_fraction: float = 0.03       # 3.0% (Rs 600 on Rs 20k)
    max_weekly_loss_fraction: float = 0.06      # 6.0%
    max_drawdown_halt_fraction: float = 0.10    # 10.0% persistently latched
    consecutive_loss_cooldown_trigger: int = 2
    consecutive_loss_cooldown_minutes: int = 30
    consecutive_loss_halt_trigger: int = 3
    entry_cutoff_ist: time = time(14, 45)
    forced_flatten_ist: time = time(15, 10)
    max_ops_per_sec: float = 8.0                # Headroom below NSE 10 OPS ceiling
    max_mods_per_order: int = 25
    no_plain_market_orders: bool = True
    default_collar_pct: float = 0.10            # +/-10% if exchange bands omitted

    @classmethod
    def live_nse_equity(cls, **overrides: Any) -> "RMSConfig":
        """Canonical Phase 6 NSE Equity Cash Intraday MIS preset."""
        defaults: dict[str, Any] = {
            "require_lob_depth": True,
            "vix_reduce_only_above_25": True,
            "vix_reduce_threshold": 25.0,
            "vix_entry_block_threshold": 30.0,
            "vix_flatten_threshold": 30.0,
            "max_ops_per_sec": 8.0,
            "max_spread_bps": 25.0,
            "min_depth_multiple": 5.0,
            "min_adv_14d": 200_000.0,
            "max_daily_loss_fraction": 0.03,
            "max_weekly_loss_fraction": 0.06,
            "max_drawdown_halt_fraction": 0.10,
            "consecutive_loss_cooldown_trigger": 2,
            "consecutive_loss_cooldown_minutes": 30,
            "consecutive_loss_halt_trigger": 3,
        }
        defaults.update(overrides)
        return cls(**defaults)


@dataclass(slots=True)
class PortfolioRiskState:
    equity_inr: float = 100_000.0
    day_start_equity_inr: float = 100_000.0
    week_start_equity_inr: float = 100_000.0
    peak_equity_inr: float = 100_000.0
    available_margin_inr: float = 100_000.0
    daily_pnl_inr: float = 0.0
    weekly_pnl_inr: float = 0.0
    open_positions: int = 0
    sector_exposure_inr: dict[str, float] | None = None
    last_reference_prices: dict[str, float] | None = None


class TokenBucketRateLimiter:
    """Deterministic event-time token bucket capped at 8 OPS per segment."""

    def __init__(self, rate_per_sec: float = 8.0) -> None:
        self.rate = max(0.1, float(rate_per_sec))
        self.capacity = self.rate
        self._tokens: dict[str, float] = {}
        self._last_ts: dict[str, float] = {}

    def allow(self, segment: str, event_ts: datetime) -> bool:
        now_s = event_ts.timestamp()
        last = self._last_ts.get(segment)
        tokens = self._tokens.get(segment, self.capacity)
        if last is not None and now_s > last:
            tokens = min(self.capacity, tokens + (now_s - last) * self.rate)
        self._last_ts[segment] = now_s if last is None else max(last, now_s)
        if tokens >= 1.0:
            self._tokens[segment] = tokens - 1.0
            return True
        self._tokens[segment] = tokens
        return False


class PreTradeRMS:
    """Deterministic fail-closed Pre-Trade Risk Management System."""

    def __init__(
        self,
        config: RMSConfig | None = None,
        *,
        db_path: str | Path = ".stock_bot_runtime/rms_state.db",
    ) -> None:
        self.config = config or RMSConfig()
        self._db_path = Path(db_path)
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._rate_limiter = TokenBucketRateLimiter(self.config.max_ops_per_sec)
        self._latest_vix: float | None = None
        self._latest_vix_ts: datetime | None = None
        self._drawdown_latched: bool = False
        self._ops_peak: float = 0.0
        self._init_db()
        self._drawdown_latched = self._load_drawdown_latch()

    def _init_db(self) -> None:
        with sqlite3.connect(self._db_path) as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rms_latch (
                    key TEXT PRIMARY KEY,
                    value INTEGER NOT NULL,
                    reason TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rms_loss_streak (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    trade_date TEXT NOT NULL,
                    consecutive_losses INTEGER NOT NULL DEFAULT 0,
                    cooldown_until_iso TEXT NOT NULL DEFAULT '',
                    halted INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def _load_drawdown_latch(self) -> bool:
        with sqlite3.connect(self._db_path) as conn:
            row = conn.execute("SELECT value FROM rms_latch WHERE key='max_dd_halt'").fetchone()
            return bool(row and int(row[0]) == 1)

    def _persist_drawdown_latch(self, latched: bool, reason: str, ts: datetime) -> None:
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                """
                INSERT INTO rms_latch(key, value, reason, updated_at)
                VALUES('max_dd_halt', ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value=excluded.value,
                    reason=excluded.reason,
                    updated_at=excluded.updated_at
                """,
                (1 if latched else 0, reason, ts.isoformat()),
            )
            conn.commit()
        self._drawdown_latched = latched

    def reset_drawdown_latch(self, operator_id: str, event_ts: datetime) -> None:
        if not operator_id.strip():
            raise ValueError("operator_id is required to reset drawdown latch")
        self._persist_drawdown_latch(False, f"MANUAL_RESET:{operator_id}", event_ts)

    @property
    def is_drawdown_latched(self) -> bool:
        return self._drawdown_latched

    def _load_loss_streak(self, trade_date: str) -> tuple[int, datetime | None, bool]:
        with sqlite3.connect(self._db_path) as conn:
            row = conn.execute(
                "SELECT trade_date, consecutive_losses, cooldown_until_iso, halted FROM rms_loss_streak WHERE id = 1"
            ).fetchone()
            if row is None or str(row[0]) != trade_date:
                return 0, None, False
            cd_dt = datetime.fromisoformat(str(row[2])) if row[2] else None
            return int(row[1]), cd_dt, bool(int(row[3]) == 1)

    def _persist_loss_streak(
        self,
        *,
        trade_date: str,
        consecutive_losses: int,
        cooldown_until: datetime | None,
        halted: bool,
        updated_ts: datetime,
    ) -> None:
        with sqlite3.connect(self._db_path) as conn:
            conn.execute(
                """
                INSERT INTO rms_loss_streak(id, trade_date, consecutive_losses, cooldown_until_iso, halted, updated_at)
                VALUES(1, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    trade_date=excluded.trade_date,
                    consecutive_losses=excluded.consecutive_losses,
                    cooldown_until_iso=excluded.cooldown_until_iso,
                    halted=excluded.halted,
                    updated_at=excluded.updated_at
                """,
                (
                    trade_date,
                    int(consecutive_losses),
                    cooldown_until.isoformat() if cooldown_until is not None else "",
                    1 if halted else 0,
                    updated_ts.isoformat(),
                ),
            )
            conn.commit()

    def record_trade_outcome(self, pnl_inr: float, event_ts: datetime) -> dict[str, Any]:
        """Update SQLite-persisted consecutive-loss streak and cooldown/halt latches."""
        ts_ist = event_ts.astimezone(IST)
        today = ts_ist.strftime("%Y-%m-%d")
        with self._lock:
            streak, cooldown_until, halted = self._load_loss_streak(today)
            if not math.isfinite(float(pnl_inr)):
                # Fail closed on non-finite P&L
                halted = True
                self._persist_loss_streak(
                    trade_date=today,
                    consecutive_losses=max(streak, self.config.consecutive_loss_halt_trigger),
                    cooldown_until=None,
                    halted=True,
                    updated_ts=ts_ist,
                )
                return {"trade_date": today, "consecutive_losses": streak, "cooldown_active": False, "halted": True}

            if float(pnl_inr) > 0.0:
                streak = 0
                cooldown_until = None
            elif float(pnl_inr) < 0.0:
                streak += 1
                if streak >= self.config.consecutive_loss_halt_trigger:
                    halted = True
                    cooldown_until = None
                elif streak >= self.config.consecutive_loss_cooldown_trigger:
                    cooldown_until = ts_ist + timedelta(minutes=int(self.config.consecutive_loss_cooldown_minutes))

            self._persist_loss_streak(
                trade_date=today,
                consecutive_losses=streak,
                cooldown_until=cooldown_until,
                halted=halted,
                updated_ts=ts_ist,
            )
            return {
                "trade_date": today,
                "consecutive_losses": streak,
                "cooldown_until": cooldown_until.isoformat() if cooldown_until else None,
                "cooldown_active": bool(cooldown_until is not None and ts_ist < cooldown_until),
                "halted": halted,
            }

    def get_loss_streak_status(self, now_ts: datetime | None = None) -> dict[str, Any]:
        ts_ist = (now_ts or datetime.now(IST)).astimezone(IST)
        today = ts_ist.strftime("%Y-%m-%d")
        with self._lock:
            streak, cd_dt, halted = self._load_loss_streak(today)
            return {
                "trade_date": today,
                "consecutive_losses": streak,
                "cooldown_until": cd_dt.isoformat() if cd_dt else None,
                "cooldown_active": bool(cd_dt is not None and ts_ist < cd_dt),
                "halted": halted,
            }

    def compute_fixed_fraction_qty(
        self,
        *,
        equity_inr: float,
        entry_price: float,
        stop_price: float | None = None,
        atr_value: float | None = None,
        atr_stop_mult: float = 1.5,
        available_margin_inr: float | None = None,
        risk_fraction: float | None = None,
        event_ts: datetime | None = None,
    ) -> int:
        """Compute exact 1-share integer quantity using 0.25%-0.5% risk & NSE 20% Peak Margin."""
        for name, val in (("equity_inr", equity_inr), ("entry_price", entry_price)):
            if val is None or isinstance(val, bool) or not math.isfinite(float(val)) or float(val) <= 0.0:
                return 0
        eff_risk = self.config.risk_per_trade_fraction if risk_fraction is None else float(risk_fraction)
        if not math.isfinite(eff_risk) or eff_risk <= 0.0 or eff_risk > 0.05:
            return 0

        if stop_price is not None and math.isfinite(float(stop_price)):
            stop_dist = abs(float(entry_price) - float(stop_price))
        elif atr_value is not None and math.isfinite(float(atr_value)) and float(atr_value) > 0.0:
            stop_dist = float(atr_value) * max(0.1, float(atr_stop_mult))
        else:
            return 0

        if not math.isfinite(stop_dist) or stop_dist <= 0.0:
            return 0

        risk_budget = float(equity_inr) * eff_risk
        raw_qty = math.floor((risk_budget + 1e-12) / stop_dist)

        # VIX > 25 halves size when vix_reduce_only_above_25 is active; VIX > 30 blocks to 0
        if self._latest_vix is not None:
            if self._latest_vix > self.config.vix_flatten_threshold:
                return 0
            if self.config.vix_reduce_only_above_25 and self._latest_vix > self.config.vix_reduce_threshold:
                raw_qty = int(math.floor(raw_qty * 0.5))

        eff_margin = float(equity_inr) if available_margin_inr is None else float(available_margin_inr)
        if not math.isfinite(eff_margin) or eff_margin <= 0.0:
            return 0
        margin_cap_qty = int(math.floor((eff_margin + 1e-12) / (float(entry_price) * self.config.peak_margin_fraction)))
        notional_cap_qty = int(math.floor((self.config.max_order_notional_inr + 1e-12) / float(entry_price)))
        return max(0, min(int(raw_qty), margin_cap_qty, notional_cap_qty))

    def get_risk_utilization(
        self,
        state: PortfolioRiskState | None = None,
        *,
        now_ts: datetime | None = None,
    ) -> dict[str, Any]:
        ts_ist = (now_ts or datetime.now(IST)).astimezone(IST)
        streak = self.get_loss_streak_status(ts_ist)
        daily_loss_pct = 0.0
        if state is not None and state.day_start_equity_inr > 0 and math.isfinite(state.daily_pnl_inr):
            daily_loss_pct = max(0.0, (-state.daily_pnl_inr) / state.day_start_equity_inr)
        vix_state = "UNKNOWN"
        if self._latest_vix is not None:
            if self._latest_vix > self.config.vix_flatten_threshold:
                vix_state = "FLATTEN_CRISIS"
            elif self._latest_vix > self.config.vix_reduce_threshold:
                vix_state = "REDUCED_50PCT" if self.config.vix_reduce_only_above_25 else "BLOCK_NEW_ENTRIES"
            else:
                vix_state = "NORMAL"
        return {
            "daily_loss_pct": round(daily_loss_pct * 100.0, 3),
            "daily_loss_limit_pct": round(self.config.max_daily_loss_fraction * 100.0, 2),
            "consecutive_losses": streak["consecutive_losses"],
            "cooldown_active": streak["cooldown_active"],
            "session_loss_halt": streak["halted"],
            "drawdown_latched": self._drawdown_latched,
            "ops_limit": self.config.max_ops_per_sec,
            "vix_latest": self._latest_vix,
            "vix_state": vix_state,
        }

    def update_vix(self, vix_value: float, event_ts: datetime) -> None:
        if math.isfinite(float(vix_value)) and float(vix_value) > 0:
            self._latest_vix = float(vix_value)
            self._latest_vix_ts = event_ts

    def should_flatten_all(self, event_ts: datetime) -> tuple[bool, str]:
        """Check whether VIX > 30 or IST >= 15:10 mandates immediate portfolio flatten."""
        ts_ist = event_ts.astimezone(IST)
        if ts_ist.time() >= self.config.forced_flatten_ist:
            return True, "FORCED_EOD_FLATTEN_1510_IST"
        if self._latest_vix is not None and self._latest_vix > self.config.vix_flatten_threshold:
            return True, f"INDIA_VIX_CRISIS_FLATTEN:{self._latest_vix:.2f}"
        return False, "OK"

    def evaluate(
        self,
        intent: OrderIntent,
        state: PortfolioRiskState,
        *,
        segment: str = "NSE_EQ",
    ) -> RiskApproved | RiskRejected:
        ts = intent.event_ts
        ts_ist = ts.astimezone(IST)

        # Fail closed on non-finite price/qty/band/quote/liquidity fields
        for fname, fval in (
            ("quantity", intent.quantity),
            ("reference_price", intent.reference_price),
            ("best_bid", intent.best_bid),
            ("best_ask", intent.best_ask),
            ("size_multiplier", intent.size_multiplier),
        ):
            if fval is None or isinstance(fval, bool) or not math.isfinite(float(fval)):
                return RiskRejected(intent, "INVALID_MARKET_DATA_NAN", f"Non-finite intent.{fname}", ts)

        # Rate limiter (applies to all wire submissions)
        if not self._rate_limiter.allow(segment, ts):
            return RiskRejected(intent, "RATE_LIMIT_8_OPS", "Exceeded 8 OPS token bucket", ts)

        # Price-band collar sanity
        if intent.upper_band is not None and intent.reference_price > intent.upper_band:
            return RiskRejected(intent, "PRICE_BAND_UPPER", "Price exceeds upper circuit band", ts)
        if intent.lower_band is not None and intent.reference_price < intent.lower_band:
            return RiskRejected(intent, "PRICE_BAND_LOWER", "Price below lower circuit band", ts)
        if state.last_reference_prices and intent.symbol in state.last_reference_prices:
            prev_px = state.last_reference_prices[intent.symbol]
            if prev_px > 0 and abs(intent.reference_price - prev_px) / prev_px > self.config.default_collar_pct:
                return RiskRejected(intent, "PRICE_COLLAR_BREACH", "Deviated > default collar from ref price", ts)

        # Risk-reducing EXIT / FLATTEN orders bypass entry-only gates
        if intent.purpose in {"EXIT", "FLATTEN"}:
            return RiskApproved(intent, intent.quantity, 0.0, ts, reason="RISK_REDUCING_EXIT")

        # --- ENTRY-ONLY FAIL-CLOSED GATES ---
        # 1. Finite portfolio state check
        for val_name, val in (
            ("equity_inr", state.equity_inr),
            ("day_start_equity_inr", state.day_start_equity_inr),
            ("week_start_equity_inr", state.week_start_equity_inr),
            ("peak_equity_inr", state.peak_equity_inr),
            ("available_margin_inr", state.available_margin_inr),
            ("daily_pnl_inr", state.daily_pnl_inr),
            ("weekly_pnl_inr", state.weekly_pnl_inr),
        ):
            if val is None or isinstance(val, bool) or not math.isfinite(float(val)):
                return RiskRejected(intent, "INVALID_RISK_STATE", f"Non-finite {val_name}", ts)

        # 2. Session clock gate (block new entries >= 14:45 IST)
        if ts_ist.time() >= self.config.entry_cutoff_ist:
            return RiskRejected(intent, "SESSION_ENTRY_CUTOFF_1445_IST", "Past 14:45 IST entry cutoff", ts)

        # 3. Surveillance segment gate (hard-block T2T, ESM, Segment-T)
        seg_norm = intent.surveillance_segment.strip().upper()
        if seg_norm in BLOCKED_SURVEILLANCE_SEGMENTS:
            return RiskRejected(intent, f"SURVEILLANCE_BLOCK_{seg_norm}", f"Blocked segment {seg_norm}", ts)

        # 4. Pre-trade spread & LOB liquidity gates
        if intent.lob_missing:
            return RiskRejected(intent, "MISSING_LOB_DEPTH", "LOB depth snapshot missing", ts)
        quote_supplied = (intent.best_bid != 0.0) or (intent.best_ask != 0.0)
        if quote_supplied or self.config.require_lob_depth:
            if intent.best_bid <= 0.0 or intent.best_ask <= intent.best_bid:
                return RiskRejected(intent, "INVALID_BOOK_CROSSED_OR_ZERO", f"Invalid bid/ask ({intent.best_bid}/{intent.best_ask})", ts)
            mid = 0.5 * (intent.best_bid + intent.best_ask)
            spread_bps = ((intent.best_ask - intent.best_bid) / mid) * 10_000.0
            if not math.isfinite(spread_bps) or spread_bps > self.config.max_spread_bps:
                return RiskRejected(intent, "SPREAD_TOO_WIDE", f"Spread {spread_bps:.2f} bps > {self.config.max_spread_bps:.2f} bps", ts)

        if intent.top5_depth_qty is not None:
            if isinstance(intent.top5_depth_qty, bool) or not math.isfinite(float(intent.top5_depth_qty)):
                return RiskRejected(intent, "INVALID_MARKET_DATA_NAN", "Non-finite top5_depth_qty", ts)
            min_req_depth = float(self.config.min_depth_multiple) * float(intent.quantity)
            if float(intent.top5_depth_qty) < min_req_depth:
                return RiskRejected(
                    intent,
                    "INSUFFICIENT_TOP5_DEPTH",
                    f"top5_depth_qty {intent.top5_depth_qty:.1f} < {self.config.min_depth_multiple:.1f}x qty ({min_req_depth:.1f})",
                    ts,
                )
        elif self.config.require_lob_depth:
            return RiskRejected(intent, "MISSING_LOB_DEPTH", "top5_depth_qty required for live entry", ts)

        if intent.adv_14d is not None:
            if isinstance(intent.adv_14d, bool) or not math.isfinite(float(intent.adv_14d)):
                return RiskRejected(intent, "INVALID_MARKET_DATA_NAN", "Non-finite adv_14d", ts)
            if float(intent.adv_14d) < float(self.config.min_adv_14d):
                return RiskRejected(
                    intent,
                    "INSUFFICIENT_ADV_14D",
                    f"adv_14d {intent.adv_14d:.0f} < min {self.config.min_adv_14d:.0f}",
                    ts,
                )
        elif self.config.require_lob_depth:
            return RiskRejected(intent, "INSUFFICIENT_ADV_14D", "adv_14d required for live entry", ts)

        # 5. India VIX crisis & staleness gate
        eff_mult = float(intent.size_multiplier)
        if self._latest_vix is None or self._latest_vix_ts is None:
            if self.config.require_vix_for_entry:
                return RiskRejected(intent, "VIX_FEED_MISSING", "Fail-closed: India VIX missing", ts)
        else:
            age_s = (ts - self._latest_vix_ts).total_seconds()
            if age_s > self.config.vix_stale_grace_seconds:
                return RiskRejected(intent, "VIX_FEED_STALE", f"India VIX stale ({age_s:.0f}s)", ts)
            if self._latest_vix > self.config.vix_flatten_threshold:
                return RiskRejected(intent, "INDIA_VIX_CRISIS_BLOCK", f"VIX {self._latest_vix:.2f} > {self.config.vix_flatten_threshold}", ts)
            if self.config.vix_reduce_only_above_25:
                if self._latest_vix > self.config.vix_reduce_threshold:
                    eff_mult *= 0.5
            elif self._latest_vix > self.config.vix_entry_block_threshold:
                return RiskRejected(intent, "INDIA_VIX_CRISIS_BLOCK", f"VIX {self._latest_vix:.2f} > 25", ts)

        # 6. Portfolio kill switches & SQLite-persisted consecutive-loss cooldown
        if self._drawdown_latched:
            return RiskRejected(intent, "MAX_DRAWDOWN_LATCHED_HALT", "10% drawdown halt latched", ts)
        if state.peak_equity_inr > 0:
            dd = (state.peak_equity_inr - state.equity_inr) / state.peak_equity_inr
            if dd >= self.config.max_drawdown_halt_fraction:
                self._persist_drawdown_latch(True, f"DD={dd:.4f}", ts)
                return RiskRejected(intent, "MAX_DRAWDOWN_LATCHED_HALT", f"Drawdown {dd:.2%} >= 10%", ts)

        if state.day_start_equity_inr > 0 and state.daily_pnl_inr <= -(state.day_start_equity_inr * self.config.max_daily_loss_fraction):
            return RiskRejected(intent, "DAILY_LOSS_LIMIT_3PCT", "Daily loss >= 3%", ts)

        if state.week_start_equity_inr > 0 and state.weekly_pnl_inr <= -(state.week_start_equity_inr * self.config.max_weekly_loss_fraction):
            return RiskRejected(intent, "WEEKLY_LOSS_LIMIT_6PCT", "Weekly loss >= 6%", ts)

        loss_status = self.get_loss_streak_status(ts)
        if loss_status["halted"]:
            return RiskRejected(
                intent,
                f"CONSECUTIVE_LOSS_HALT_{self.config.consecutive_loss_halt_trigger}",
                f"Session halted after {loss_status['consecutive_losses']} consecutive losses",
                ts,
            )
        if loss_status["cooldown_active"]:
            return RiskRejected(
                intent,
                f"CONSECUTIVE_LOSS_COOLDOWN_{self.config.consecutive_loss_cooldown_minutes}M",
                f"Cooldown until {loss_status['cooldown_until']} after {loss_status['consecutive_losses']} consecutive losses",
                ts,
            )

        # Apply VIX / scaling multiplier cleanly at 1-share granularity
        approved_qty = float(intent.quantity) if eff_mult >= 0.999999 else float(math.floor(float(intent.quantity) * eff_mult))
        if approved_qty <= 0.0:
            return RiskRejected(intent, "VIX_REDUCED_SIZE_ZERO", "Scaled quantity < 1 share after VIX reduction", ts)

        # 7. Single-order notional & concurrent open-position cap
        notional = approved_qty * intent.reference_price
        if notional > self.config.max_order_notional_inr:
            return RiskRejected(intent, "NOTIONAL_CAP_EXCEEDED", f"Notional {notional:.2f} > cap", ts)
        if state.open_positions >= self.config.max_open_positions:
            return RiskRejected(intent, "MAX_OPEN_POSITIONS", "Concurrent open position cap reached", ts)

        # 8. Sector concentration cap
        if state.sector_exposure_inr is not None and state.equity_inr > 0:
            cur_sec = float(state.sector_exposure_inr.get(intent.sector, 0.0))
            if (cur_sec + notional) / state.equity_inr > self.config.max_sector_exposure_fraction:
                return RiskRejected(intent, "SECTOR_CONCENTRATION_CAP", f"Sector {intent.sector} cap exceeded", ts)

        # 9. NSE Peak Margin (minimum 20% upfront / 5x cap)
        required_margin = notional * self.config.peak_margin_fraction
        if state.available_margin_inr < required_margin:
            return RiskRejected(
                intent,
                "PEAK_MARGIN_INSUFFICIENT",
                f"Available margin {state.available_margin_inr:.2f} < required {required_margin:.2f}",
                ts,
            )

        reason = "APPROVED_VIX_REDUCED_50PCT" if eff_mult < 0.999999 else "APPROVED"
        return RiskApproved(intent, approved_qty, required_margin, ts, reason=reason, size_multiplier=eff_mult)

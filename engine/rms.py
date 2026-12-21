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
from datetime import datetime, time
import math
from pathlib import Path
import sqlite3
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
    vix_entry_block_threshold: float = 25.0
    vix_flatten_threshold: float = 30.0
    vix_stale_grace_seconds: float = 300.0
    require_vix_for_entry: bool = True
    max_daily_loss_fraction: float = 0.03       # 3.0%
    max_weekly_loss_fraction: float = 0.06      # 6.0%
    max_drawdown_halt_fraction: float = 0.10    # 10.0% persistently latched
    entry_cutoff_ist: time = time(14, 45)
    forced_flatten_ist: time = time(15, 10)
    max_ops_per_sec: float = 8.0                # Headroom below NSE 10 OPS ceiling
    default_collar_pct: float = 0.10            # +/-10% if exchange bands omitted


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
        self._rate_limiter = TokenBucketRateLimiter(self.config.max_ops_per_sec)
        self._latest_vix: float | None = None
        self._latest_vix_ts: datetime | None = None
        self._drawdown_latched: bool = False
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
            if not math.isfinite(float(val)):
                return RiskRejected(intent, "INVALID_RISK_STATE", f"Non-finite {val_name}", ts)

        # 2. Session clock gate (block new entries >= 14:45 IST)
        if ts_ist.time() >= self.config.entry_cutoff_ist:
            return RiskRejected(intent, "SESSION_ENTRY_CUTOFF_1445_IST", "Past 14:45 IST entry cutoff", ts)

        # 3. Surveillance segment gate (hard-block T2T, ESM, Segment-T)
        seg_norm = intent.surveillance_segment.strip().upper()
        if seg_norm in BLOCKED_SURVEILLANCE_SEGMENTS:
            return RiskRejected(intent, f"SURVEILLANCE_BLOCK_{seg_norm}", f"Blocked segment {seg_norm}", ts)

        # 4. India VIX crisis & staleness gate
        if self._latest_vix is None or self._latest_vix_ts is None:
            if self.config.require_vix_for_entry:
                return RiskRejected(intent, "VIX_FEED_MISSING", "Fail-closed: India VIX missing", ts)
        else:
            age_s = (ts - self._latest_vix_ts).total_seconds()
            if age_s > self.config.vix_stale_grace_seconds:
                return RiskRejected(intent, "VIX_FEED_STALE", f"India VIX stale ({age_s:.0f}s)", ts)
            if self._latest_vix > self.config.vix_entry_block_threshold:
                return RiskRejected(intent, "INDIA_VIX_CRISIS_BLOCK", f"VIX {self._latest_vix:.2f} > 25", ts)

        # 5. Portfolio kill switches (Daily <= 3%, Weekly <= 6%, Max DD >= 10% latched)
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

        # 6. Single-order notional & concurrent open-position cap
        notional = intent.quantity * intent.reference_price
        if notional > self.config.max_order_notional_inr:
            return RiskRejected(intent, "NOTIONAL_CAP_EXCEEDED", f"Notional {notional:.2f} > cap", ts)
        if state.open_positions >= self.config.max_open_positions:
            return RiskRejected(intent, "MAX_OPEN_POSITIONS", "Concurrent open position cap reached", ts)

        # 7. Sector concentration cap
        if state.sector_exposure_inr is not None and state.equity_inr > 0:
            cur_sec = float(state.sector_exposure_inr.get(intent.sector, 0.0))
            if (cur_sec + notional) / state.equity_inr > self.config.max_sector_exposure_fraction:
                return RiskRejected(intent, "SECTOR_CONCENTRATION_CAP", f"Sector {intent.sector} cap exceeded", ts)

        # 8. NSE Peak Margin (minimum 20% upfront / 5x cap)
        required_margin = notional * self.config.peak_margin_fraction
        if state.available_margin_inr < required_margin:
            return RiskRejected(
                intent,
                "PEAK_MARGIN_INSUFFICIENT",
                f"Available margin {state.available_margin_inr:.2f} < required {required_margin:.2f}",
                ts,
            )

        return RiskApproved(intent, intent.quantity, required_margin, ts, reason="APPROVED")

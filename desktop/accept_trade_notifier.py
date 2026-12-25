"""Detects ACCEPT TRADE button activation transitions and dispatches alerts."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from threading import RLock
import time
from typing import Any, Callable, Mapping, Sequence
import urllib.request

from jarvis.tasks.notifications import (
    Notification,
    NotificationManager,
    NotificationSeverity,
    NotificationType,
)
from market.monitoring_watchlist import (
    get_current_session_date,
    get_monitoring_watchlist_service,
)

_IST = timezone(timedelta(hours=5, minutes=30))
_ACTIONABLE_DIRS = frozenset({"LONG", "SHORT", "BUY", "SELL"})
_BLOCKED_TOKENS = ("BLOCKED", "REJECT", "NO_TRADE", "WAIT")
_CONFIRMED_TOKENS = ("CONFIRMED", "APPROVED", "ELIGIBLE")


def _load_runtime_nifty_candles(max_bars: int = 40) -> list[dict[str, Any]] | None:
    """Load recent NIFTY 50 5m candles from today's observation ledger when charts omit NIFTY 50."""
    try:
        from pathlib import Path
        import json

        today_tag = datetime.now(_IST).strftime("%Y%m%d")
        obs_path = Path(f".stock_bot_runtime/production_observation/SESSION-{today_tag}-STAGE-B/observation_candles.jsonl")
        if not obs_path.exists():
            return None
        bars: list[dict[str, Any]] = []
        with obs_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if '"NIFTY 50"' not in line:
                    continue
                rec = json.loads(line)
                if rec.get("symbol") == "NIFTY 50":
                    bars.append(rec)
        return bars[-max_bars:] if bars else None
    except Exception:
        return None


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num


def is_accept_active(setup: Mapping[str, Any] | None) -> bool:
    """Return True when the setup satisfies the UI ACCEPT TRADE activation rules."""
    if not isinstance(setup, Mapping):
        return False

    direction = str(setup.get("direction") or setup.get("signal") or "STAND_ASIDE").strip().upper()
    if direction not in _ACTIONABLE_DIRS:
        return False

    setup_status = str(setup.get("setup_status") or "").strip().upper()
    is_blocked = (
        any(tok in setup_status for tok in _BLOCKED_TOKENS)
        or setup.get("market_structure_blocked") is True
        or setup.get("is_entry_eligible") is False
    )
    if is_blocked:
        return False

    is_confirmed = setup_status == "VALID_SETUP" or any(tok in setup_status for tok in _CONFIRMED_TOKENS)
    if not is_confirmed:
        return False

    entry = _to_float(setup.get("entry"))
    stop_loss = _to_float(setup.get("stop_loss"))
    return entry is not None and entry > 0 and stop_loss is not None and stop_loss > 0


def _extract_rvol(setup: Mapping[str, Any]) -> float | None:
    for key in ("rvol", "relative_volume"):
        val = _to_float(setup.get(key))
        if val is not None:
            return val
    ms = setup.get("market_structure")
    if isinstance(ms, Mapping):
        for key in ("rvol", "relative_volume"):
            val = _to_float(ms.get(key))
            if val is not None:
                return val
    return None


def _compute_risk_reward(setup: Mapping[str, Any]) -> float | None:
    rr = _to_float(setup.get("risk_reward"))
    if rr is not None and rr > 0:
        return rr
    entry = _to_float(setup.get("entry"))
    stop_loss = _to_float(setup.get("stop_loss"))
    target_2 = _to_float(setup.get("target_2")) or _to_float(setup.get("target_1"))
    if entry and stop_loss and target_2:
        risk = abs(entry - stop_loss)
        if risk > 0:
            return round(abs(target_2 - entry) / risk, 2)
    return None


def evaluate_entry_quality_guard(
    setup: Mapping[str, Any] | None,
    *,
    sym_candles: Sequence[Mapping[str, Any]] | None = None,
    nifty_candles: Sequence[Mapping[str, Any]] | None = None,
    max_vwap_stretch_pct: float = 0.0120,
    min_obstacle_r: float = 0.35,
) -> tuple[bool, str | None]:
    """Reject chased vertical peaks, zero-room obstacles, adverse regime/index trends, and NIFTY ceiling/floor traps."""
    if not isinstance(setup, Mapping):
        return False, "Missing setup payload"

    direction = str(setup.get("direction") or setup.get("signal") or "").strip().upper()
    entry = _to_float(setup.get("entry"))
    stop_loss = _to_float(setup.get("stop_loss"))
    current_price = _to_float(setup.get("price"))
    if entry is None or stop_loss is None:
        return True, None

    # 0. Index / Sector alignment check when regime metadata is present
    nifty_trend = str(setup.get("nifty_trend") or setup.get("nifty_trend_at_entry") or "").strip().upper()
    sector_trend = str(setup.get("sector_trend") or setup.get("sector_trend_at_entry") or "").strip().upper()
    if direction in ("LONG", "BUY"):
        if "BEARISH" in nifty_trend:
            return False, f"NIFTY trend adverse for LONG ({nifty_trend})"
        if "LAGGING" in sector_trend:
            return False, f"Sector trend lagging for LONG ({sector_trend})"
    elif direction in ("SHORT", "SELL"):
        if "BULLISH" in nifty_trend:
            return False, f"NIFTY trend adverse for SHORT ({nifty_trend})"
        if "LEADING" in sector_trend:
            return False, f"Sector trend leading for SHORT ({sector_trend})"

    risk = abs(entry - stop_loss)
    if entry > 0 and risk > 0 and (risk / entry) < 0.0020:
        return False, f"Stop-loss too tight ({(risk / entry) * 100:.2f}% < 0.20%)"

    # 0b. Opening-bell volatility guard (block 09:15-09:29 IST opening auction whips)
    raw_ts = setup.get("candle_timestamp") or setup.get("observed_at")
    if isinstance(raw_ts, str) and raw_ts.strip():
        try:
            dt_ist = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
            if dt_ist.tzinfo is None:
                dt_ist = dt_ist.replace(tzinfo=timezone.utc)
            dt_ist = dt_ist.astimezone(_IST)
            hm = dt_ist.hour * 60 + dt_ist.minute
            if 9 * 60 <= hm < 9 * 60 + 30:
                return False, "Opening-bell volatility window (before 09:30 IST) — wait for range to settle"
            if hm >= 15 * 60 + 15:
                return False, "Post-cutoff / closing-auction candle (after 15:15 IST) — no intraday entry"
        except ValueError:
            pass

    ref_price = entry
    if current_price is not None and current_price > 0:
        if direction in ("LONG", "BUY") and current_price > entry:
            ref_price = current_price
        elif direction in ("SHORT", "SELL") and current_price < entry:
            ref_price = current_price

    # 1. Immediate structural obstacle check (insufficient R-room before resistance/support)
    if risk > 0:
        if direction in ("LONG", "BUY"):
            res = setup.get("nearest_resistance")
            if isinstance(res, Mapping):
                res_lvl = _to_float(res.get("low") or res.get("level"))
                if res_lvl is not None and 0 <= (res_lvl - ref_price) / risk < min_obstacle_r:
                    return False, "Overhead resistance too close (<0.35R room)"
        elif direction in ("SHORT", "SELL"):
            sup = setup.get("nearest_support")
            if isinstance(sup, Mapping):
                sup_lvl = _to_float(sup.get("high") or sup.get("level"))
                if sup_lvl is not None and 0 <= (ref_price - sup_lvl) / risk < min_obstacle_r:
                    return False, "Underlying support too close (<0.35R room)"

    # 2. Overextended VWAP distance / vertical consecutive-bar chase check
    vwap = _to_float(setup.get("vwap"))
    if isinstance(sym_candles, (list, tuple)) and len(sym_candles) >= 2:
        parsed_bars: list[tuple[float, float, float, float, float, str]] = []
        for bar in sym_candles:
            if not isinstance(bar, Mapping):
                continue
            o = _to_float(bar.get("open"))
            h = _to_float(bar.get("high"))
            l = _to_float(bar.get("low"))
            c = _to_float(bar.get("close"))
            v = _to_float(bar.get("volume")) or 0.0
            ts_raw = str(bar.get("timestamp") or bar.get("candle_timestamp") or bar.get("time") or "")
            date_prefix = ts_raw[:10] if len(ts_raw) >= 10 and ts_raw[4:5] == "-" else ""
            if None in (o, h, l, c) or c <= 0:
                continue
            parsed_bars.append((o, h, l, c, max(0.0, v), date_prefix))
        if (vwap is None or vwap <= 0) and parsed_bars:
            latest_date = parsed_bars[-1][5]
            session_bars = [b for b in parsed_bars if not latest_date or b[5] == latest_date]
            pv_sum = 0.0
            vol_sum = 0.0
            for _o, h, l, c, v, _d in session_bars:
                if v > 0:
                    pv_sum += ((h + l + c) / 3.0) * v
                    vol_sum += v
            if vol_sum > 0:
                vwap = pv_sum / vol_sum
        if len(parsed_bars) >= 2:
            last_range = parsed_bars[-1][1] - parsed_bars[-1][2]
            if risk > 0 and last_range > 3.5 * risk:
                return False, "Trigger candle range exceeds 3.5x stop-loss — opening/spike volatility too high"
            consec = 0
            base_open = parsed_bars[-1][0]
            for o, _h, _l, c, _v, _d in reversed(parsed_bars[-6:]):
                if direction in ("LONG", "BUY") and c > o:
                    consec += 1
                    base_open = o
                elif direction in ("SHORT", "SELL") and c < o:
                    consec += 1
                    base_open = o
                else:
                    break
            if consec >= 4 and base_open > 0:
                impulse_pct = abs(parsed_bars[-1][3] - base_open) / base_open
                if impulse_pct >= 0.0065:
                    return False, f"Vertical {consec}-bar chase ({impulse_pct * 100:.2f}%) without pullback"
            if consec >= 2 and base_open > 0:
                impulse_pct = abs(parsed_bars[-1][3] - base_open) / base_open
                if impulse_pct >= 0.0080:
                    return False, f"Vertical {consec}-bar spike ({impulse_pct * 100:.2f}%) without pullback"

    if vwap is not None and vwap > 0:
        if direction in ("LONG", "BUY"):
            stretch = (ref_price - vwap) / vwap
            if stretch > max_vwap_stretch_pct:
                return False, f"Extended +{stretch * 100:.2f}% above VWAP — wait for pullback"
        elif direction in ("SHORT", "SELL"):
            stretch = (vwap - ref_price) / vwap
            if stretch > max_vwap_stretch_pct:
                return False, f"Extended -{stretch * 100:.2f}% below VWAP — wait for pullback"

    # 2b. Day-range exhaustion trap check (avoid shorting exact day-low / buying exact day-high)
    if isinstance(sym_candles, (list, tuple)) and len(sym_candles) >= 10 and vwap is not None and vwap > 0:
        sess_bars = [
            b for b in sym_candles
            if isinstance(b, Mapping) and None not in (_to_float(b.get("high")), _to_float(b.get("low")))
        ]
        if len(sess_bars) >= 10:
            latest_ts = str(sess_bars[-1].get("timestamp") or sess_bars[-1].get("time") or "")
            latest_d = latest_ts[:10] if len(latest_ts) >= 10 and latest_ts[4:5] == "-" else ""
            today_bars = [
                b for b in sess_bars
                if not latest_d or str(b.get("timestamp") or b.get("time") or "").startswith(latest_d)
            ]
            if len(today_bars) >= 10:
                d_high = max(float(_to_float(b.get("high")) or 0.0) for b in today_bars)
                d_low = min(float(_to_float(b.get("low")) or 0.0) for b in today_bars)
                d_rng = d_high - d_low
                if d_high > 0 and d_rng > 0 and (d_rng / d_high) >= 0.010:
                    pos_in_rng = (ref_price - d_low) / d_rng
                    if direction in ("SHORT", "SELL") and pos_in_rng <= 0.15 and ((vwap - ref_price) / vwap) > 0.0085:
                        return False, "Exhausted at intraday low — wait for VWAP bounce"
                    if direction in ("LONG", "BUY") and pos_in_rng >= 0.85 and ((ref_price - vwap) / vwap) > 0.0085:
                        return False, "Exhausted at intraday high — wait for VWAP pullback"

    # 3. Benchmark NIFTY 50 intraday ceiling/floor guard (prevent buying stock into NIFTY resistance)
    if isinstance(nifty_candles, (list, tuple)) and len(nifty_candles) >= 8:
        nbars: list[tuple[float, float, float, float]] = []
        for bar in nifty_candles[-30:]:
            if not isinstance(bar, Mapping):
                continue
            o = _to_float(bar.get("open"))
            h = _to_float(bar.get("high"))
            l = _to_float(bar.get("low"))
            c = _to_float(bar.get("close"))
            if None in (o, h, l, c) or c <= 0 or h <= 0 or l <= 0:
                continue
            nbars.append((o, h, l, c))
        if len(nbars) >= 8:
            swing_high = max(b[1] for b in nbars[:-1])
            swing_low = min(b[2] for b in nbars[:-1])
            last_o, _last_h, _last_l, last_c = nbars[-1]
            prev_c = nbars[-2][3]
            if direction in ("LONG", "BUY") and swing_high > swing_low:
                near_res = ((swing_high - last_c) / swing_high) <= 0.0008 and ((last_c - swing_low) / swing_low) >= 0.0030
                overbought_ceiling = ((swing_high - last_c) / swing_high) <= 0.0015 and ((last_c - swing_low) / swing_low) >= 0.0090
                rejecting_res = last_c < last_o and last_c < prev_c and ((swing_high - max(b[1] for b in nbars[-2:])) / swing_high) <= 0.0012
                two_red_off_high = (
                    len(nbars) >= 3
                    and last_c < last_o
                    and nbars[-2][3] < nbars[-2][0]
                    and last_c < prev_c
                    and ((swing_high - max(b[1] for b in nbars[-3:])) / swing_high) <= 0.0025
                )
                nifty_downtrend = len(nbars) >= 8 and last_c < nbars[-4][3] and ((swing_high - last_c) / swing_high) >= 0.0035
                if near_res or overbought_ceiling or rejecting_res or two_red_off_high or nifty_downtrend:
                    return False, "NIFTY 50 pressing/rejecting intraday resistance or in downtrend"
            elif direction in ("SHORT", "SELL") and swing_high > swing_low:
                near_sup = ((last_c - swing_low) / swing_low) <= 0.0008 and ((swing_high - last_c) / swing_high) >= 0.0030
                oversold_floor = ((last_c - swing_low) / swing_low) <= 0.0015 and ((swing_high - last_c) / swing_high) >= 0.0090
                bouncing_sup = last_c > last_o and last_c > prev_c and ((min(b[2] for b in nbars[-2:]) - swing_low) / swing_low) <= 0.0012
                two_green_off_low = (
                    len(nbars) >= 3
                    and last_c > last_o
                    and nbars[-2][3] > nbars[-2][0]
                    and last_c > prev_c
                    and ((min(b[2] for b in nbars[-3:]) - swing_low) / swing_low) <= 0.0025
                )
                nifty_uptrend = len(nbars) >= 8 and last_c > nbars[-4][3] and ((last_c - swing_low) / swing_low) >= 0.0035
                if near_sup or oversold_floor or bouncing_sup or two_green_off_low or nifty_uptrend:
                    return False, "NIFTY 50 pressing/bouncing off intraday support or in uptrend"

    # 4. Contextual Liquidity Sweep Guard (block stop-hunt traps & SLs inside swept liquidity)
    if isinstance(sym_candles, (list, tuple)) and len(sym_candles) >= 6:
        try:
            from trading.market_structure.liquidity_sweep import evaluate_liquidity_sweep_guard

            ls_ok, ls_reason, _ls_ctx = evaluate_liquidity_sweep_guard(
                direction, sym_candles=sym_candles, stop_loss=stop_loss
            )
            if not ls_ok:
                return False, ls_reason
        except Exception:
            pass

    # 5. Order-Flow Delta & Absorption Guard (block entries into heavy opposing absorption/delta)
    if isinstance(sym_candles, (list, tuple)) and len(sym_candles) >= 2:
        try:
            from trading.market_structure.order_flow import evaluate_order_flow_alignment

            of_ok, of_reason, _flow = evaluate_order_flow_alignment(direction, sym_candles=sym_candles)
            if not of_ok:
                return False, of_reason
        except Exception:
            pass

    return True, None


def is_best_trade_quality(
    setup: Mapping[str, Any] | None,
    *,
    min_rvol: float = 0.55,
    min_risk_reward: float = 0.5,
    sym_candles: Sequence[Mapping[str, Any]] | None = None,
    nifty_candles: Sequence[Mapping[str, Any]] | None = None,
) -> bool:
    """Return True only when an active setup meets volume, risk/reward, and anti-chase thresholds."""
    if not is_accept_active(setup) or not isinstance(setup, Mapping):
        return False

    rvol = _extract_rvol(setup)
    if rvol is not None and rvol < min_rvol:
        return False

    regime = str(setup.get("market_regime") or setup.get("regime") or "").strip().upper()
    if any(tok in regime for tok in ("RANGE", "SIDEWAYS")) and rvol is not None and rvol < 1.35:
        return False

    explicit_rr = _to_float(setup.get("risk_reward"))
    if explicit_rr is not None and explicit_rr > 0 and explicit_rr < min_risk_reward:
        return False

    entry = _to_float(setup.get("entry"))
    stop_loss = _to_float(setup.get("stop_loss"))
    target_2 = _to_float(setup.get("target_2"))
    target_1 = _to_float(setup.get("target_1"))
    current_price = _to_float(setup.get("price"))
    direction = str(setup.get("direction") or setup.get("signal") or "").strip().upper()
    if entry and stop_loss:
        risk = abs(entry - stop_loss)
        if risk > 0:
            # Check live effective R:R if current_price has already chased past entry
            ref_price = entry
            if current_price is not None and current_price > 0:
                if direction in ("LONG", "BUY") and current_price > entry:
                    ref_price = current_price
                elif direction in ("SHORT", "SELL") and current_price < entry:
                    ref_price = current_price
            live_risk = abs(ref_price - stop_loss)
            if live_risk <= 0:
                return False
            if (abs(ref_price - entry) / risk) > 0.50:
                return False
            if target_2 is not None and target_2 > 0:
                if (abs(target_2 - ref_price) / live_risk) < min_risk_reward:
                    return False
            elif target_1 is not None and target_1 > 0:
                if (abs(target_1 - ref_price) / live_risk) < min_risk_reward:
                    return False

    guard_ok, _reason = evaluate_entry_quality_guard(
        setup,
        sym_candles=sym_candles,
        nifty_candles=nifty_candles,
    )
    return guard_ok


def _format_price(val: Any) -> str:
    num = _to_float(val)
    if num is None or num <= 0:
        return "N/A"
    return f"₹{num:,.2f}"


def _format_ist_time(raw_ts: Any) -> str:
    if isinstance(raw_ts, str) and raw_ts.strip():
        try:
            dt = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(_IST).strftime("%H:%M:%S IST")
        except ValueError:
            return raw_ts.strip()
    return datetime.now(_IST).strftime("%H:%M:%S IST")


def extract_scanner_source(snap_data: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """Locate the scanner dict inside a runtime snapshot (supports views.scanner, scanner, or top-level)."""
    if not isinstance(snap_data, Mapping):
        return None
    for candidate in (
        snap_data.get("scanner"),
        (snap_data.get("views") or {}).get("scanner") if isinstance(snap_data.get("views"), Mapping) else None,
        snap_data.get("stock_scanner"),
        snap_data,
    ):
        if isinstance(candidate, Mapping) and ("rows" in candidate or "top_candidates" in candidate):
            return candidate
    return None


def extract_qualified_scanner_symbols(scanner_state: Mapping[str, Any] | None) -> list[str]:
    """Extract unique qualified stock symbols from a Stock Scanner state payload."""
    if not isinstance(scanner_state, Mapping):
        return []

    symbols: list[str] = []
    seen: set[str] = set()

    top_candidates = scanner_state.get("top_candidates")
    if isinstance(top_candidates, (list, tuple)):
        for cand in top_candidates:
            if not isinstance(cand, Mapping):
                continue
            sym = str(cand.get("symbol") or "").strip().upper()
            if sym and sym not in seen:
                seen.add(sym)
                symbols.append(sym)
        return symbols

    rows = scanner_state.get("rows")
    if isinstance(rows, (list, tuple)):
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            sym = str(row.get("symbol") or "").strip().upper()
            if not sym or sym in seen:
                continue
            if row.get("qualified") is True or is_accept_active(row):
                seen.add(sym)
                symbols.append(sym)
    return symbols


DEFAULT_ENGAGEMENT_HISTORY_PATH = Path(".stock_bot_runtime") / "channel_engagement_history.json"


def _load_engagement_history(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"morning_dates": [], "closing_dates": [], "used_hashes": [], "daily_counts": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {
                "morning_dates": list(data.get("morning_dates") or []),
                "closing_dates": list(data.get("closing_dates") or []),
                "used_hashes": list(data.get("used_hashes") or []),
                "daily_counts": dict(data.get("daily_counts") or {}),
            }
    except Exception:
        pass
    return {"morning_dates": [], "closing_dates": [], "used_hashes": [], "daily_counts": {}}


def _save_engagement_history(path: Path, data: Mapping[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(path)
    except Exception:
        pass


def _content_hash(text: str) -> str:
    return hashlib.sha256(text.strip().lower().encode("utf-8")).hexdigest()[:16]


_HINGLISH_EMOJI_POOL: tuple[str, ...] = (
    "😂", "🤣", "😜", "🤑", "🚀", "📉", "📈", "🔥", "💥", "⚡",
    "🎯", "🏆", "💎", "🧠", "👀", "🫡", "🤝", "🙏", "☕", "🍿",
    "🤡", "💀", "😭", "🥹", "😤", "😎", "🤯", "🥳", "🤩", "🫶",
    "💯", "🛑", "🚨", "⚠️", "🔔", "📊", "💹", "💰", "💸", "💳",
    "🏦", "🐂", "🐻", "🪤", "🐢", "🐍", "🦁", "🐯", "🦉", "👑",
    "🎉", "✨", "💫", "🌟", "💣", "🧨",
)


def _pick_emojis(seed: int, count: int = 3) -> list[str]:
    n = len(_HINGLISH_EMOJI_POOL)
    return [_HINGLISH_EMOJI_POOL[(seed * 7 + i * 13) % n] for i in range(count)]


def fetch_internet_trading_joke(
    used_hashes: set[str],
    *,
    http_get: Callable[[str], bytes] | None = None,
) -> str | None:
    """Fetch top-upvoted viral trading joke from Reddit (prioritizing IndianStreetBets)."""
    def _default_get(url: str) -> bytes:
        req = urllib.request.Request(
            url,
            method="GET",
            headers={"Accept": "application/json", "User-Agent": "StockBot-Engagement/1.0"},
        )
        with urllib.request.urlopen(req, timeout=4.5) as resp:
            return resp.read()

    getter = http_get or _default_get
    endpoints = (
        "https://www.reddit.com/r/IndianStreetBets/hot.json?limit=25",
        "https://www.reddit.com/r/tradingmemes/hot.json?limit=25",
    )
    for url in endpoints:
        try:
            raw = getter(url)
            data = json.loads(raw.decode("utf-8", errors="ignore"))
            children = ((data.get("data") or {}).get("children")) if isinstance(data, Mapping) else None
            if not isinstance(children, list):
                continue
            ranked = sorted(
                (c.get("data") for c in children if isinstance(c, Mapping) and isinstance(c.get("data"), Mapping)),
                key=lambda p: int(p.get("ups") or p.get("score") or 0),
                reverse=True,
            )
            for post in ranked:
                if post.get("over_18"):
                    continue
                title = str(post.get("title") or "").strip()
                if title and 15 <= len(title) <= 220 and _content_hash(title) not in used_hashes:
                    return title
        except Exception:
            continue
    return None


def fetch_internet_trading_meme(
    used_hashes: set[str],
    *,
    http_get: Callable[[str], bytes] | None = None,
) -> tuple[str, str] | None:
    """Fetch a fresh trading meme/GIF from public Reddit JSON feeds without repeating."""
    def _default_get(url: str) -> bytes:
        req = urllib.request.Request(
            url,
            method="GET",
            headers={"Accept": "application/json", "User-Agent": "StockBot-Engagement/1.0"},
        )
        with urllib.request.urlopen(req, timeout=4.5) as resp:
            return resp.read()

    getter = http_get or _default_get
    feeds = (
        "https://www.reddit.com/r/tradingmemes/hot.json?limit=15",
        "https://www.reddit.com/r/IndianStreetBets/hot.json?limit=15",
    )
    for url in feeds:
        try:
            raw = getter(url)
            data = json.loads(raw.decode("utf-8", errors="ignore"))
            children = ((data.get("data") or {}).get("children")) if isinstance(data, Mapping) else None
            if not isinstance(children, list):
                continue
            for item in children:
                post = item.get("data") if isinstance(item, Mapping) else None
                if not isinstance(post, Mapping) or post.get("over_18"):
                    continue
                title = str(post.get("title") or "").strip()
                media_url = str(post.get("url_overridden_by_dest") or post.get("url") or "").strip()
                if not title or len(title) > 220:
                    continue
                if media_url.lower().endswith(".gif") and _content_hash(media_url) not in used_hashes:
                    return media_url, title
        except Exception:
            continue
    return None


def _is_nse_trading_day(d: Any) -> bool:
    """Return True when ``d`` (date/datetime) is a weekday and not an NSE holiday."""
    target_date = d.date() if isinstance(d, datetime) else d
    if target_date.weekday() >= 5:
        return False
    try:
        from trading.observation.session_scheduler import is_nse_holiday

        if is_nse_holiday(target_date):
            return False
    except Exception:
        pass
    return True


class AcceptTradeNotifier:
    """Tracks per-symbol ACCEPT TRADE state, auto-pins qualified scanner stocks, and emits alerts."""

    def __init__(
        self,
        notification_manager: NotificationManager,
        *,
        cooldown_seconds: float = 300.0,
        alert_hold_seconds: float = 600.0,
        min_rvol: float = 0.55,
        min_risk_reward: float = 0.5,
        strict_quality_gate: bool = True,
        engagement_interval_seconds: float = 2100.0,
        engagement_history_path: Path | None = None,
        http_get: Callable[[str], bytes] | None = None,
        clock: Callable[[], float] | None = None,
        watchlist_service: Any | None = None,
    ) -> None:
        self._notification_manager = notification_manager
        self._cooldown_seconds = float(cooldown_seconds)
        self._alert_hold_seconds = float(alert_hold_seconds)
        self._min_rvol = float(min_rvol)
        self._min_risk_reward = float(min_risk_reward)
        self._strict_quality_gate = bool(strict_quality_gate)
        self._engagement_interval_seconds = float(engagement_interval_seconds)
        self._history_path = Path(engagement_history_path) if engagement_history_path is not None else DEFAULT_ENGAGEMENT_HISTORY_PATH
        self._http_get = http_get
        self._clock = clock or time.monotonic
        self._watchlist_service = watchlist_service
        self._lock = RLock()
        self._active_symbols: dict[str, bool] = {}
        self._last_sent: dict[str, tuple[tuple[Any, ...], float]] = {}
        self._alerted_setups: dict[str, tuple[dict[str, Any], float]] = {}
        self._auto_pinned: set[tuple[str, str]] = set()
        hist = _load_engagement_history(self._history_path)
        self._morning_update_dates: set[str] = set(hist["morning_dates"])
        self._closing_wrap_dates: set[str] = set(hist["closing_dates"])
        self._used_content_hashes: set[str] = set(hist["used_hashes"])
        self._last_channel_activity_ts: float | None = None
        self._engagement_index_by_date: dict[str, int] = {str(k): int(v) for k, v in hist["daily_counts"].items()}

    def _persist_engagement_history(self) -> None:
        _save_engagement_history(
            self._history_path,
            {
                "morning_dates": sorted(self._morning_update_dates)[-30:],
                "closing_dates": sorted(self._closing_wrap_dates)[-30:],
                "used_hashes": list(self._used_content_hashes)[-500:],
                "daily_counts": dict(list(self._engagement_index_by_date.items())[-30:]),
            },
        )

    def emit_morning_update_if_due(
        self,
        market_state: Mapping[str, Any] | None,
        scanner_state: Mapping[str, Any] | None = None,
        *,
        charts: Mapping[str, Any] | None = None,
        now_ist: datetime | None = None,
    ) -> Notification | None:
        """Push a once-per-day Morning Market Update when live market opens."""
        if not isinstance(market_state, Mapping):
            return None
        now_ist = now_ist or datetime.now(_IST)
        if not _is_nse_trading_day(now_ist):
            return None
        session_lbl = str(
            market_state.get("market_session")
            or market_state.get("session_status")
            or ""
        ).upper()
        freshness = str(market_state.get("freshness_state") or market_state.get("data_freshness") or "").upper()
        feed_st = str(market_state.get("feed_status") or "").upper()
        if any(tok in session_lbl for tok in ("CLOSED", "HOLIDAY", "WEEKEND", "POST_MARKET", "PRE_OPEN", "PRE_MARKET", "OFF_HOURS")):
            return None
        if any(tok in freshness for tok in ("STALE", "CLOSED", "OFFLINE", "DISCONNECTED")):
            return None
        is_open_session = any(tok in session_lbl for tok in ("OPEN", "ENTRY_WINDOW", "LIVE_MARKET"))
        is_live_connected = (freshness == "LIVE" and feed_st == "CONNECTED")
        if not is_open_session and not is_live_connected:
            return None
        if not session_lbl:
            session_lbl = "LIVE_MARKET_OPEN"

        if not (9 <= now_ist.hour <= 10 and (now_ist.hour > 9 or now_ist.minute >= 0)):
            return None
        today_key = now_ist.strftime("%Y-%m-%d")

        with self._lock:
            if today_key in self._morning_update_dates:
                return None
            self._morning_update_dates.add(today_key)
            self._last_channel_activity_ts = self._clock()
            self._persist_engagement_history()

        qualified = extract_qualified_scanner_symbols(scanner_state)
        picks_str = ", ".join(qualified) if qualified else "watching the opening range settle"
        pinned = market_state.get("pinned_symbols") or []
        pinned_str = ", ".join(str(s) for s in pinned) if pinned else "building today's radar"

        msg = (
            f"☕ Good morning traders! ({today_key} · {now_ist.strftime('%H:%M IST')})\n\n"
            f"👀 Early Radar: {picks_str}\n"
            f"📌 Watchlist: {pinned_str}\n\n"
            "Markets love trapping impatient entries in the first 15 minutes—let's let the dust settle. "
            "We'll strike only when price + volume actually line up. 🎯"
        )
        preferred = list(qualified or []) + [str(s).upper() for s in (pinned or []) if s]
        proof_png = self._render_radar_proof_png(market_state, charts, preferred_symbols=preferred)
        meta: dict[str, Any] = {"telegram": True, "event": "morning_update", "date": today_key}
        if proof_png:
            meta["image_bytes"] = proof_png
        return self._notification_manager.emit(
            NotificationType.MARKET_ALERT,
            NotificationSeverity.INFO,
            title="☕ MORNING DESK CHECK-IN — NSE OPEN",
            message=msg,
            correlation_id=f"morning_update:{today_key}",
            metadata=meta,
        )

    def _render_radar_proof_png(
        self,
        market_state: Mapping[str, Any],
        charts: Mapping[str, Any] | None,
        preferred_symbols: Sequence[str] | None = None,
    ) -> bytes | None:
        if not isinstance(charts, Mapping):
            return None
        setups = market_state.get("multi_trade_setups") if isinstance(market_state.get("multi_trade_setups"), Mapping) else {}
        chosen_sym = None
        chosen_setup: Mapping[str, Any] = {}

        # 1. Strictly prefer symbols actively shown on the screen / mentioned in the message
        candidates_order: list[str] = []
        for s in (preferred_symbols or ()):
            su = str(s).strip().upper()
            if su and su not in candidates_order:
                candidates_order.append(su)
        focus_sym = str(market_state.get("symbol") or "").strip().upper()
        if focus_sym and focus_sym not in candidates_order:
            candidates_order.append(focus_sym)
        for p in (market_state.get("pinned_symbols") or []):
            pu = str(p).strip().upper()
            if pu and pu not in candidates_order:
                candidates_order.append(pu)

        for sym in candidates_order:
            c = charts.get(sym)
            if isinstance(c, (list, tuple)) and len(c) >= 2:
                chosen_sym = sym
                chosen_setup = setups.get(sym) if isinstance(setups.get(sym), Mapping) else {}
                break

        # 2. Fallback to highest-RVOL monitored setup only if no preferred/screen symbol had candles
        if not chosen_sym:
            ranked: list[tuple[float, str, Mapping[str, Any]]] = []
            for sym, s in setups.items():
                if not isinstance(s, Mapping):
                    continue
                c = charts.get(sym)
                if not isinstance(c, (list, tuple)) or len(c) < 2:
                    continue
                rv = _extract_rvol(s) or 0.0
                ranked.append((rv, str(sym), s))
            if ranked:
                ranked.sort(key=lambda x: x[0], reverse=True)
                _, chosen_sym, chosen_setup = ranked[0]
        if not chosen_sym:
            return None
        candles = charts.get(chosen_sym)
        if not isinstance(candles, (list, tuple)) or len(candles) < 2:
            return None
        try:
            from desktop.chart_snapshot import render_trade_setup_chart_png

            return render_trade_setup_chart_png(
                chosen_sym,
                candles,
                direction=str(chosen_setup.get("direction") or "STAND_ASIDE"),
                entry=_to_float(chosen_setup.get("entry")),
                stop_loss=_to_float(chosen_setup.get("stop_loss")),
                target_1=_to_float(chosen_setup.get("target_1")),
                target_2=_to_float(chosen_setup.get("target_2")),
                current_price=_to_float(chosen_setup.get("price")),
                status=str(chosen_setup.get("setup_status") or "WATCHING LIVE"),
            )
        except Exception:
            return None

    @staticmethod
    def _format_today_trades_line(
        today_trades: Sequence[Any] | None,
        market_state: Mapping[str, Any],
        today_key: str,
    ) -> str:
        """Summarize today's actual trades (from lifecycle records or market_state) for channel updates."""
        raw_items: list[Any] = []
        if isinstance(today_trades, (list, tuple)):
            raw_items.extend(today_trades)
        elif isinstance(market_state.get("today_trades"), (list, tuple)):
            raw_items.extend(market_state.get("today_trades") or [])
        if not raw_items:
            return ""
        parts: list[str] = []
        for item in raw_items:
            if isinstance(item, Mapping):
                sym = str(item.get("symbol") or "").strip().upper()
                direction = str(item.get("direction") or "").strip().upper()
                status_raw = item.get("outcome") or item.get("current_trade_status") or item.get("status") or "OPEN"
                acc_at = str(item.get("accepted_at") or item.get("executed_at") or "").strip()
            else:
                sym = str(getattr(item, "symbol", "") or "").strip().upper()
                direction = str(getattr(item, "direction", "") or "").strip().upper()
                status_raw = getattr(item, "outcome", None) or getattr(item, "current_trade_status", None) or "OPEN"
                acc_at = str(getattr(item, "accepted_at", "") or getattr(item, "executed_at", "") or "").strip()
            if not sym:
                continue
            if acc_at:
                try:
                    dt = datetime.fromisoformat(acc_at.replace("Z", "+00:00"))
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=_IST)
                    if dt.astimezone(_IST).strftime("%Y-%m-%d") != today_key:
                        continue
                except Exception:
                    pass
            st_val = str(getattr(status_raw, "value", status_raw) or "OPEN").replace("_", " ").upper()
            dir_str = f"{direction} · " if direction else ""
            parts.append(f"{sym} ({dir_str}{st_val})")
        if not parts:
            return ""
        shown = ", ".join(parts[:4])
        extra = f" +{len(parts) - 4} more" if len(parts) > 4 else ""
        return f"✅ Today's Actual Trades ({len(parts)}): {shown}{extra}"

    def emit_channel_engagement_if_due(
        self,
        market_state: Mapping[str, Any] | None,
        scanner_state: Mapping[str, Any] | None = None,
        *,
        charts: Mapping[str, Any] | None = None,
        today_trades: Sequence[Any] | None = None,
        now_ist: datetime | None = None,
    ) -> Notification | None:
        """Keep the channel lively with witty radar updates, polls, and trading GIFs during quiet stretches."""
        if not isinstance(market_state, Mapping):
            return None

        cur_ist = now_ist or datetime.now(_IST)
        if not _is_nse_trading_day(cur_ist):
            return None

        session_lbl = str(
            market_state.get("market_session") or market_state.get("session_status") or ""
        ).upper()
        freshness = str(
            market_state.get("freshness_state") or market_state.get("data_freshness") or ""
        ).upper()
        if any(tok in session_lbl for tok in ("HOLIDAY", "WEEKEND")):
            return None

        today_key = cur_ist.strftime("%Y-%m-%d")
        hm = cur_ist.hour * 60 + cur_ist.minute
        today_trades_line = self._format_today_trades_line(today_trades, market_state, today_key)
        today_trades_block = f"{today_trades_line}\n" if today_trades_line else ""

        # End-of-day wrap-up (15:20 – 15:45 IST)
        if 15 * 60 + 20 <= hm <= 15 * 60 + 45:
            with self._lock:
                if today_key in self._closing_wrap_dates:
                    return None
                self._closing_wrap_dates.add(today_key)
                self._last_channel_activity_ts = self._clock()
                self._persist_engagement_history()
            return self._notification_manager.emit(
                NotificationType.MARKET_ALERT,
                NotificationSeverity.INFO,
                title="🔔 CLOSING BELL — THAT'S A WRAP!",
                message=(
                    f"📊 Market closed for {today_key}.\n"
                    f"{today_trades_block}\n"
                    "Whether we caught a clean move or protected our capital from a choppy trap, "
                    "surviving to trade tomorrow is always a win. 🛡️\n\n"
                    "Drop a 🔥 if you stayed disciplined today—see you sharp at 9:15 AM!"
                ),
                correlation_id=f"closing_wrap:{today_key}",
                metadata={"telegram": True, "event": "closing_wrap", "date": today_key},
            )

        # Mid-session engagement only during active cash hours (09:30 – 15:00 IST)
        if not (9 * 60 + 30 <= hm <= 15 * 60):
            return None

        if any(tok in session_lbl for tok in ("CLOSED", "HOLIDAY", "WEEKEND", "POST_MARKET", "PRE_OPEN", "PRE_MARKET", "OFF_HOURS")):
            return None
        if any(tok in freshness for tok in ("STALE", "CLOSED", "OFFLINE", "DISCONNECTED")):
            return None

        now_mono = self._clock()
        with self._lock:
            if self._last_channel_activity_ts is None:
                self._last_channel_activity_ts = now_mono
                return None
            if (now_mono - self._last_channel_activity_ts) < self._engagement_interval_seconds:
                return None
            step = self._engagement_index_by_date.get(today_key, 0)
            if step >= 10:
                return None
            self._engagement_index_by_date[today_key] = step + 1
            self._last_channel_activity_ts = now_mono
            used_snapshot = set(self._used_content_hashes)
            self._persist_engagement_history()

        setups = market_state.get("multi_trade_setups") if isinstance(market_state.get("multi_trade_setups"), Mapping) else {}
        radar_syms: list[str] = []
        rvol_vals: list[float] = []
        radar_sym_names: list[str] = []
        for sym, s in setups.items():
            if not isinstance(s, Mapping):
                continue
            rv = _extract_rvol(s)
            if rv is not None:
                rvol_vals.append(rv)
            st = str(s.get("setup_status") or "").upper()
            if st not in ("NO_TRADE", "BLOCKED", ""):
                radar_syms.append(f"{sym} ({st.replace('_', ' ').lower()})")
                radar_sym_names.append(str(sym).upper())
        avg_rvol = (sum(rvol_vals) / len(rvol_vals)) if rvol_vals else 0.25
        radar_text = ", ".join(radar_syms[:3]) if radar_syms else "NIFTY heavyweights"
        qualified = extract_qualified_scanner_symbols(scanner_state)
        q_text = ", ".join(qualified) if qualified else "no clean breakout yet"

        preferred_eng = radar_sym_names[:3] + list(qualified or [])
        proof_png = self._render_radar_proof_png(market_state, charts, preferred_symbols=preferred_eng)
        proof_meta = {"image_bytes": proof_png} if proof_png else {}

        e1, e2, e3 = _pick_emojis(step + cur_ist.day, 3)
        slot = step % 7
        if slot == 0:
            live_joke = fetch_internet_trading_joke(used_snapshot, http_get=self._http_get)
            if live_joke:
                with self._lock:
                    self._used_content_hashes.add(_content_hash(live_joke))
                    self._persist_engagement_history()
                joke_block = f"{e1} Viral Desk Joke: {live_joke} {e2}\n\n"
            else:
                hinglish_jokes = [
                    f"Arre bhai, volume itna slow hai (avg RVOL ~{avg_rvol:.2f}x) ki kachhua bhi overtake kar de 🐢😂 — yahan trade liya toh broker ko chai-samosa sponsor karna padega! ☕💸",
                    f"Market aaj full 'Hum Saath Saath Hain' sideways chal raha hai (RVOL ~{avg_rvol:.2f}x) 🍿😅 — jab tak volume na aaye, ungli keyboard se door rakho bhai! 🛑🫡",
                    f"Bina volume ke breakout pe entry lena matlab 'Aa bail mujhe maar' 🐂💥 — patience rakho, asli move aane pe Maahi aapko bata degi! 🚨🎯",
                    f"Trader life: Subah se 5m candle dekh rahe hain jaise crush ka 'typing...' dikh raha ho 👀🤣 — par entry tabhi jab confirmation mile! 💯🚀",
                ]
                joke_block = hinglish_jokes[(step + cur_ist.day) % len(hinglish_jokes)] + "\n\n"
            return self._notification_manager.emit(
                NotificationType.MARKET_ALERT,
                NotificationSeverity.INFO,
                title=f"{e1} Market Pulse & Hinglish Desk Humor {e3}",
                message=(
                    f"{joke_block}"
                    f"{today_trades_block}"
                    f"👀 Radar pe: {radar_text} (avg RVOL ~{avg_rvol:.2f}x)\n"
                    f"🎯 Scanner watch: {q_text}\n\n"
                    f"{e2} Sabar ka fal meetha hota hai bhai—real volume aane do!"
                ),
                correlation_id=f"engage:{today_key}:{step}",
                metadata={"telegram": True, "event": "channel_engagement", "slot": "sarcasm_radar", **proof_meta},
            )
        if slot == 1:
            live_meme = fetch_internet_trading_meme(used_snapshot, http_get=self._http_get)
            if live_meme:
                gif_url, caption = live_meme
            else:
                gifs = [
                    ("https://media.giphy.com/media/JIX9t2j0ZTN9S/giphy.gif", f"Main subah se 5-minute candle dekh raha hoon ki kab 1.2x volume aayega... {e1}💻"),
                    ("https://media.giphy.com/media/l0HlBO7eyXzSZkJri/giphy.gif", f"40 minute se market sideways hai aur hum log breakout ka wait kar rahe hain {e2}🍿"),
                    ("https://media.giphy.com/media/QMHoU66sBXqqLqYvGO/giphy.gif", f"0.25x RVOL chop mein zabardasti trade lene wale traders: 'Sab theek hai bhai!' {e3}☕"),
                ]
                gif_url, caption = gifs[(step + cur_ist.day) % len(gifs)]
            with self._lock:
                self._used_content_hashes.add(_content_hash(gif_url))
                self._persist_engagement_history()
            return self._notification_manager.emit(
                NotificationType.MARKET_ALERT,
                NotificationSeverity.INFO,
                title=f"{e1} Desk Mood Abhi {e2}",
                message=f"{caption}\n\n{today_trades_block}👀 Radar: {radar_text}. Alert rehna bhai log! {e3}",
                correlation_id=f"engage:{today_key}:{step}",
                metadata={"telegram": True, "event": "channel_engagement", "slot": "gif", "animation_url": gif_url},
            )
        if slot == 2:
            polls = [
                {
                    "question": f"Market aaj aankh-micholi khel raha hai {e1} Aapka kya plan hai bhai?",
                    "options": ["🐂 Breakout ka wait", "🐻 Short dekh raha hoon", "☕ Chai piyo & chill karo", "💀 Overtrade ho gaya bhai"],
                },
                {
                    "question": f"Sach bolna—aaj patience kaisa chal raha hai? {e2}",
                    "options": ["🧘 Full Zen mode (0 faltu trade)", "👀 Buy button pe ungli hai", "🛑 Maahi signal ka wait", "🍿 Bas market drama dekh raha"],
                },
            ]
            poll_cfg = polls[(step + cur_ist.day) % len(polls)]
            return self._notification_manager.emit(
                NotificationType.MARKET_ALERT,
                NotificationSeverity.INFO,
                title=f"{e1} Quick Hinglish Poll {e2}",
                message=poll_cfg["question"],
                correlation_id=f"engage:{today_key}:{step}",
                metadata={"telegram": True, "event": "channel_engagement", "slot": "poll", "poll": poll_cfg},
            )
        if slot == 3:
            return self._notification_manager.emit(
                NotificationType.MARKET_ALERT,
                NotificationSeverity.INFO,
                title=f"{e1} Boredom Tax Alert! {e2}",
                message=(
                    f"Boriyat mein trade lena matlab market ko free mein donation dena {e3}\n\n"
                    f"{today_trades_block}"
                    f"• Radar pe nazar: {radar_text} 🔍\n"
                    "• Golden Rule: 'No Trade' bhi ek profitable position hai! 🛡️💎\n\n"
                    "👍 Dabao agar abhi bhi discipline ke saath wait kar rahe ho!"
                ),
                correlation_id=f"engage:{today_key}:{step}",
                metadata={"telegram": True, "event": "channel_engagement", "slot": "psychology"},
            )
        if slot == 4:
            return self._notification_manager.emit(
                NotificationType.MARKET_ALERT,
                NotificationSeverity.INFO,
                title=f"{e1} Live Watchlist Radar Check {e2}",
                message=(
                    f"{today_trades_block}"
                    f"🎯 Scanner Focus: {q_text}\n"
                    f"📌 Price Action: {radar_text}\n\n"
                    "Abhi green light nahi hai—fakeout mein nahi fasna hai bhai! 🚫🪤\n"
                    f"Jaise hi volume + structure match hoga, Maahi aapko bata degi! {e3}"
                ),
                correlation_id=f"engage:{today_key}:{step}",
                metadata={"telegram": True, "event": "channel_engagement", "slot": "radar_check", **proof_meta},
            )
        if slot == 5:
            quiz_poll = {
                "question": f"{e1} Trader Quiz: Resistance toot raha hai par RVOL sirf 0.25x hai—ye kya hota hai?",
                "options": ["🪤 Pakka bull trap hai bhai!", "🚀 Seedha moon jayega", "🤷 Coin flip, chhod do", "💸 SL hit guaranteed"],
            }
            return self._notification_manager.emit(
                NotificationType.MARKET_ALERT,
                NotificationSeverity.INFO,
                title="🧠 Trader IQ Check",
                message=quiz_poll["question"],
                correlation_id=f"engage:{today_key}:{step}",
                metadata={"telegram": True, "event": "channel_engagement", "slot": "quiz_poll", "poll": quiz_poll},
            )
        return self._notification_manager.emit(
            NotificationType.MARKET_ALERT,
            NotificationSeverity.INFO,
            title="☕ Mid-Session Chai & Capital Check",
            message=(
                "Half the battle in intraday trading is NOT losing money during dead hours! ⏳💰\n\n"
                f"{today_trades_block}"
                f"• Avg Market RVOL: {avg_rvol:.2f}x 📊\n"
                f"• Radar: {radar_text} 👀\n\n"
                "Drop a 🔥 in comments if your capital is still 100% safe today!"
            ),
            correlation_id=f"engage:{today_key}:{step}",
            metadata={"telegram": True, "event": "channel_engagement", "slot": "chai_check"},
        )

    def get_active_alerted_setups(self) -> dict[str, dict[str, Any]]:
        """Return setups recently alerted to Telegram within the hold window so UI keeps Accept unlocked."""
        now = self._clock()
        with self._lock:
            expired = [sym for sym, (_, ts) in self._alerted_setups.items() if (now - ts) > self._alert_hold_seconds]
            for sym in expired:
                self._alerted_setups.pop(sym, None)
            return {sym: dict(payload) for sym, (payload, _) in self._alerted_setups.items()}

    def process_scanner_state(self, scanner_state: Mapping[str, Any] | None) -> list[str]:
        """Auto-pin newly qualified scanner stocks to the Market Dashboard watchlist."""
        qualified = extract_qualified_scanner_symbols(scanner_state)
        if not qualified:
            return []

        svc = self._watchlist_service or get_monitoring_watchlist_service()
        session_date = get_current_session_date()
        newly_pinned: list[str] = []

        with self._lock:
            existing_pinned = {
                str(rec.symbol).strip().upper()
                for rec in svc.get_pinned_records(session_date=session_date)
            }
            for sym in qualified:
                key = (session_date, sym)
                if key in self._auto_pinned:
                    continue
                self._auto_pinned.add(key)
                if sym not in existing_pinned:
                    svc.pin_symbol(sym, user_id="scanner_auto")
                    existing_pinned.add(sym)
                    newly_pinned.append(sym)

        return newly_pinned

    def process_market_state(
        self,
        market_state: Mapping[str, Any] | None,
        *,
        charts: Mapping[str, Any] | None = None,
    ) -> list[Notification]:
        """Inspect market dashboard state and emit notifications for newly active ACCEPT TRADE setups."""
        if not isinstance(market_state, Mapping):
            return []

        sess_state = str(market_state.get("session_state") or "").strip().upper()
        if sess_state in ("CLOSED", "POST_MARKET", "MARKET_CLOSED", "PRE_OPEN", "HOLIDAY"):
            return []

        setups: dict[str, Mapping[str, Any]] = {}
        multi = market_state.get("multi_trade_setups")
        if isinstance(multi, Mapping):
            for sym, setup in multi.items():
                if isinstance(setup, Mapping):
                    setups[str(sym).upper()] = setup

        if not setups:
            primary_sym = str(market_state.get("symbol") or "").strip().upper()
            primary_setup = market_state.get("trade_setup")
            if primary_sym and isinstance(primary_setup, Mapping):
                setups[primary_sym] = primary_setup

        emitted: list[Notification] = []
        now = self._clock()

        nifty_candles: Sequence[Mapping[str, Any]] | None = None
        if isinstance(charts, Mapping):
            raw_nifty = (
                charts.get("NIFTY 50")
                or charts.get("NIFTY50")
                or charts.get("NIFTY")
                or charts.get("^NSEI")
            )
            if isinstance(raw_nifty, (list, tuple)):
                nifty_candles = raw_nifty
        if nifty_candles is None:
            raw_mkt_nifty = market_state.get("nifty_candles")
            if isinstance(raw_mkt_nifty, (list, tuple)):
                nifty_candles = raw_mkt_nifty
        if nifty_candles is None and charts is not None:
            nifty_candles = _load_runtime_nifty_candles()

        with self._lock:
            # Rank newly eligible best-trade candidates by (rvol, risk_reward) so best trade goes first
            candidates: list[tuple[tuple[int, float, float], str, Mapping[str, Any], float | None, bool]] = []
            for sym, setup in setups.items():
                raw_sym_c = charts.get(sym) if isinstance(charts, Mapping) else None
                sym_candles = raw_sym_c if isinstance(raw_sym_c, (list, tuple)) else None
                rvol_val = _extract_rvol(setup)
                rr_val = _compute_risk_reward(setup)
                is_best = is_best_trade_quality(
                    setup,
                    min_rvol=self._min_rvol,
                    min_risk_reward=self._min_risk_reward,
                    sym_candles=sym_candles,
                    nifty_candles=nifty_candles,
                )
                if self._strict_quality_gate:
                    active = is_best
                else:
                    active = (
                        is_accept_active(setup)
                        and (rvol_val is None or rvol_val >= self._min_rvol)
                        and (rr_val is None or rr_val >= self._min_risk_reward)
                    )
                was_active = self._active_symbols.get(sym, False)
                self._active_symbols[sym] = active

                if not active or was_active:
                    continue

                rvol_score = rvol_val if rvol_val is not None else 1.0
                rr_score = rr_val or 1.5
                candidates.append(((1 if is_best else 0, rvol_score, rr_score), sym, setup, rvol_val, is_best))

            candidates.sort(key=lambda item: item[0], reverse=True)
            for idx, ((_best_flag, rvol_score, rr_score), sym, setup, rvol_val, is_best) in enumerate(candidates):
                direction = str(setup.get("direction") or setup.get("signal") or "").strip().upper()
                status = str(setup.get("setup_status") or "CONFIRMED SETUP").strip()
                entry = _to_float(setup.get("entry"))
                stop_loss = _to_float(setup.get("stop_loss"))
                target_1 = _to_float(setup.get("target_1"))
                target_2 = _to_float(setup.get("target_2"))

                sig = (sym, direction, status, entry, stop_loss, target_1)
                prev = self._last_sent.get(sym)
                if prev is not None:
                    prev_sig, prev_ts = prev
                    if prev_sig == sig and (now - prev_ts) < self._cooldown_seconds:
                        continue

                entry_zone = str(setup.get("entry_zone") or "").strip() or _format_price(entry)
                alert_time_str = _format_ist_time(
                    market_state.get("observed_at") or market_state.get("timestamp")
                )
                raw_candle_ts = setup.get("candle_timestamp")
                candle_time_str = _format_ist_time(raw_candle_ts) if raw_candle_ts else None
                decision_id = str(setup.get("decision_id") or f"ACCEPT-{sym}")
                is_scalp = rr_score < 1.25
                is_top_pick = is_best and idx == 0 and not is_scalp
                dir_emoji = "📈" if direction in ("LONG", "BUY") else "📉"
                dir_tag = " (🏆 BEST TRADE)" if is_top_pick else (" (⚡ SCALP)" if is_scalp else "")

                lines = [
                    f"{dir_emoji} Direction: {direction}{dir_tag}",
                    f"✅ Status: {status}",
                    f"💰 Entry: {entry_zone}",
                    f"🛑 Stop Loss: {_format_price(stop_loss)}",
                ]
                if is_scalp:
                    lines.append("⚠️ SCALPING / SMALL MOVE — BE CAREFUL (Book at Target 1 & trail SL)")
                if target_1 is not None and target_1 > 0:
                    t_line = f"🎯 Target 1: {_format_price(target_1)}"
                    if target_2 is not None and target_2 > 0:
                        t_line += f"  |  Target 2: {_format_price(target_2)}"
                    lines.append(t_line)
                rvol_text = f"{rvol_val:.2f}x" if rvol_val is not None else "N/A"
                lines.append(f"📊 Quality: R:R 1:{rr_score:.2f}  |  RVOL {rvol_text}")
                if isinstance(charts, Mapping):
                    _sym_c_of = charts.get(sym)
                    if isinstance(_sym_c_of, (list, tuple)) and len(_sym_c_of) >= 2:
                        try:
                            from trading.market_structure.order_flow import compute_candle_order_flow

                            _of = compute_candle_order_flow(_sym_c_of)
                            if _of.source != "UNAVAILABLE":
                                lines.append(f"🌊 Order Flow: {_of.imbalance_ratio * 100:+.1f}% ({_of.bias})")
                        except Exception:
                            pass
                lines.append(f"⏰ Alerted: {alert_time_str}")
                if candle_time_str:
                    lines.append(f"🕯️ Candle: {candle_time_str}")

                chart_png: bytes | None = None
                if isinstance(charts, Mapping):
                    sym_candles = charts.get(sym)
                    if isinstance(sym_candles, (list, tuple)) and len(sym_candles) >= 2:
                        try:
                            from desktop.chart_snapshot import render_trade_setup_chart_png

                            chart_png = render_trade_setup_chart_png(
                                sym,
                                sym_candles,
                                direction=direction,
                                entry=entry,
                                stop_loss=stop_loss,
                                target_1=target_1,
                                target_2=target_2,
                                current_price=_to_float(setup.get("price")),
                                status=status,
                            )
                        except Exception:
                            chart_png = None

                notif_meta: dict[str, Any] = {
                    "telegram": True,
                    "event": "accept_trade_activated",
                    "symbol": sym,
                    "direction": direction,
                    "decision_id": decision_id,
                    "best_trade": is_top_pick,
                    "risk_reward": rr_score,
                    "rvol": rvol_score,
                }
                if chart_png:
                    notif_meta["image_bytes"] = chart_png

                notif = self._notification_manager.emit(
                    NotificationType.DECISION_ALERT,
                    NotificationSeverity.INFO,
                    title=f"{'🏆 BEST ' if is_top_pick else '🚨 '}ACCEPT TRADE ACTIVE: {sym}",
                    message="\n".join(lines),
                    correlation_id=f"accept_trade:{decision_id}:{direction}:{entry}:{stop_loss}",
                    metadata=notif_meta,
                )
                self._last_sent[sym] = (sig, now)
                self._last_channel_activity_ts = now
                self._alerted_setups[sym] = (
                    {
                        "symbol": sym,
                        "direction": direction,
                        "setup_status": status,
                        "entry": entry,
                        "entry_zone": entry_zone,
                        "stop_loss": stop_loss,
                        "target_1": target_1,
                        "target_2": target_2,
                        "target_3": _to_float(setup.get("target_3")),
                        "risk_reward": rr_score,
                        "rvol": rvol_score,
                        "decision_id": decision_id,
                        "alerted_at": alert_time_str,
                        "best_trade": is_top_pick,
                    },
                    now,
                )
                emitted.append(notif)

        return emitted

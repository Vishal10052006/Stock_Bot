#!/usr/bin/env python3
"""Backfill multi-year 5m OHLCV bars from Upstox V3, merge live observation sessions, and build strategy-ready features."""

from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
import sys
import time
from urllib.parse import quote
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trading.observation.universe import FULL_11_INSTRUMENT_UNIVERSE, FULL_INSTRUMENT_MAP

IST = ZoneInfo("Asia/Kolkata")
RAW_OUT_PATH = REPO_ROOT / "data/paper/ohlcv_5m_20220101_20261208.parquet"
READY_OUT_PATH = REPO_ROOT / "data/paper/strategy_ready_5m_20220101_20261208.parquet"

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("Backfill5mMultiYear")


def load_token() -> str:
    env_file = REPO_ROOT / ".env"
    if not env_file.exists():
        return ""
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("UPSTOX_ACCESS_TOKEN="):
            return line.split("=", 1)[1].strip().strip("'\"")
    return ""


def fetch_chunk(
    session: requests.Session,
    symbol: str,
    instrument_key: str,
    from_date: str,
    to_date: str,
) -> list[list]:
    clean_key = quote(instrument_key, safe="")
    url = f"https://api.upstox.com/v3/historical-candle/{clean_key}/minutes/5/{to_date}/{from_date}"
    for attempt in range(3):
        try:
            resp = session.get(url, timeout=20.0)
            if resp.status_code == 200:
                return resp.json().get("data", {}).get("candles", []) or []
            if resp.status_code in (429, 500, 502, 503, 504):
                time.sleep(1.5 * (attempt + 1))
                continue
            logger.warning("%s %s->%s HTTP %s: %s", symbol, from_date, to_date, resp.status_code, resp.text[:120])
            return []
        except requests.RequestException as exc:
            logger.warning("%s %s->%s err (try %d): %s", symbol, from_date, to_date, attempt + 1, exc)
            time.sleep(1.5 * (attempt + 1))
    return []


def backfill_upstox_5m(token: str, start_date: dt.date, end_date: dt.date) -> pd.DataFrame:
    """Fetch 5-minute OHLCV candles in 25-day chunks across all 11 instruments."""
    sess = requests.Session()
    sess.headers.update(
        {
            "Accept": "application/json",
            "Authorization": f"Bearer {token}",
            "Api-Version": "3.0",
            "User-Agent": "STOCK_BOT/1.0",
        }
    )

    chunks: list[tuple[str, str]] = []
    cur = start_date
    while cur <= end_date:
        nxt = min(cur + dt.timedelta(days=24), end_date)
        chunks.append((cur.isoformat(), nxt.isoformat()))
        cur = nxt + dt.timedelta(days=1)

    rows: list[dict] = []
    for sym in FULL_11_INSTRUMENT_UNIVERSE:
        ikey = FULL_INSTRUMENT_MAP[sym]
        sym_count = 0
        for f_str, t_str in chunks:
            candles = fetch_chunk(sess, sym, ikey, f_str, t_str)
            for c in candles:
                if len(c) < 6:
                    continue
                rows.append(
                    {
                        "timestamp": c[0],
                        "symbol": sym,
                        "open": float(c[1]),
                        "high": float(c[2]),
                        "low": float(c[3]),
                        "close": float(c[4]),
                        "volume": float(c[5]),
                    }
                )
                sym_count += 1
            time.sleep(0.08)
        logger.info("Fetched %d raw 5m bars for %s", sym_count, sym)

    if not rows:
        return pd.DataFrame(columns=["timestamp", "symbol", "open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    return df


def load_live_observation_sessions() -> pd.DataFrame:
    """Load all recorded live 5m bars from .stock_bot_runtime/production_observation/SESSION-*/."""
    obs_root = REPO_ROOT / ".stock_bot_runtime/production_observation"
    rows: list[dict] = []
    if not obs_root.exists():
        return pd.DataFrame(columns=["timestamp", "symbol", "open", "high", "low", "close", "volume"])

    for path in sorted(obs_root.glob("SESSION-*/observation_candles.jsonl")):
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ts = rec.get("timestamp") or rec.get("candle_timestamp") or rec.get("start_time")
                sym = rec.get("symbol")
                if not ts or not sym:
                    continue
                rows.append(
                    {
                        "timestamp": ts,
                        "symbol": str(sym).strip().upper(),
                        "open": float(rec["open"]),
                        "high": float(rec["high"]),
                        "low": float(rec["low"]),
                        "close": float(rec["close"]),
                        "volume": float(rec.get("volume") or 0.0),
                    }
                )
    if not rows:
        return pd.DataFrame(columns=["timestamp", "symbol", "open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    logger.info("Loaded %d live observation 5m bars across sessions", len(df))
    return df


def build_strategy_ready_features(ohlcv: pd.DataFrame) -> pd.DataFrame:
    """Compute causal intraday features matching strategy_ready_20260803_20260915_v2.parquet."""
    equities = ohlcv[ohlcv["symbol"] != "NIFTY 50"].copy()
    equities = equities.sort_values(["symbol", "timestamp"]).reset_index(drop=True)
    equities["ist_date"] = equities["timestamp"].dt.tz_convert(IST).dt.date

    parts: list[pd.DataFrame] = []
    for sym, grp in equities.groupby("symbol", sort=False):
        g = grp.copy()
        prev_close = g["close"].shift(1)
        tr = pd.concat(
            [
                g["high"] - g["low"],
                (g["high"] - prev_close).abs(),
                (g["low"] - prev_close).abs(),
            ],
            axis=1,
        ).max(axis=1)
        g["atr_14"] = tr.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
        atr_pct = (g["atr_14"] / g["close"].replace(0, np.nan)) * 100.0

        # Intraday VWAP reset per IST session date
        tp = (g["high"] + g["low"] + g["close"]) / 3.0
        pv = tp * g["volume"]
        cum_pv = pv.groupby(g["ist_date"]).cumsum()
        cum_vol = g["volume"].groupby(g["ist_date"]).cumsum().replace(0, np.nan)
        vwap = cum_pv / cum_vol
        g["vwap_distance_pct"] = ((g["close"] - vwap) / vwap) * 100.0

        avg_vol_20 = g["volume"].shift(1).rolling(20, min_periods=5).mean().replace(0, np.nan)
        g["rvol_20"] = (g["volume"] / avg_vol_20).fillna(1.0).clip(0.0, 20.0)

        g["swing_high"] = g["high"].rolling(5, min_periods=1).max()
        g["swing_low"] = g["low"].rolling(5, min_periods=1).min()
        g["support_20"] = g["low"].rolling(20, min_periods=1).min()
        g["resistance_20"] = g["high"].rolling(20, min_periods=1).max()

        g["higher_high"] = (g["high"] > g["high"].shift(1)).fillna(False).astype("boolean")
        g["higher_low"] = (g["low"] > g["low"].shift(1)).fillna(False).astype("boolean")
        g["lower_low"] = (g["low"] < g["low"].shift(1)).fillna(False).astype("boolean")
        g["lower_high"] = (g["high"] < g["high"].shift(1)).fillna(False).astype("boolean")

        ema_fast = g["close"].ewm(span=8, adjust=False).mean()
        ema_slow = g["close"].ewm(span=21, adjust=False).mean()
        slope_pct = ((ema_fast - ema_slow) / ema_slow.replace(0, np.nan)) * 100.0
        vol_med = atr_pct.rolling(100, min_periods=20).median()

        regime = np.where(
            atr_pct > (vol_med * 1.35),
            "HIGH_VOLATILITY",
            np.where(
                atr_pct < (vol_med * 0.72),
                "LOW_VOLATILITY",
                np.where(
                    slope_pct > 0.22,
                    "TREND_UP",
                    np.where(slope_pct < -0.22, "TREND_DOWN", "RANGE"),
                ),
            ),
        )
        g["regime"] = pd.Series(regime, index=g.index, dtype="string")
        g["regime_probability"] = 0.85
        parts.append(g)

    out = pd.concat(parts, ignore_index=True)
    cols = [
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
        "atr_14",
        "swing_high",
        "swing_low",
        "support_20",
        "resistance_20",
    ]
    out = out[cols].dropna(subset=["atr_14", "vwap_distance_pct"]).sort_values(["timestamp", "symbol"]).reset_index(drop=True)
    out["timestamp"] = out["timestamp"].dt.as_unit("us")
    return out


def main() -> int:
    token = load_token()
    if not token:
        logger.error("UPSTOX_ACCESS_TOKEN missing in .env")
        return 1

    start_d = dt.date(2022, 1, 1)
    end_d = dt.date(2026, 12, 8)
    logger.info("Starting 5m backfill %s -> %s for %d instruments...", start_d, end_d, len(FULL_11_INSTRUMENT_UNIVERSE))

    hist_df = backfill_upstox_5m(token, start_d, end_d)
    live_df = load_live_observation_sessions()

    combined = pd.concat([hist_df, live_df], ignore_index=True)
    combined = (
        combined.drop_duplicates(subset=["symbol", "timestamp"], keep="last")
        .sort_values(["symbol", "timestamp"])
        .reset_index(drop=True)
    )
    RAW_OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    combined.to_parquet(RAW_OUT_PATH, index=False)
    logger.info("Saved raw OHLCV parquet: %s (%d rows, %s -> %s)", RAW_OUT_PATH, len(combined), combined["timestamp"].min(), combined["timestamp"].max())

    ready_df = build_strategy_ready_features(combined)
    ready_df.to_parquet(READY_OUT_PATH, index=False)
    logger.info("Saved strategy-ready parquet: %s (%d rows, %s -> %s)", READY_OUT_PATH, len(ready_df), ready_df["timestamp"].min(), ready_df["timestamp"].max())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
